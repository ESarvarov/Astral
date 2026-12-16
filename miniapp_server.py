import hmac
import json
import math
import os
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Literal
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qsl
import requests

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Query, Response
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from telegram import Bot
from telegram.error import TelegramError
from telegram.ext import Application

from publicaml import ScreeningUnavailable, check_tron_address, format_screening
import account_preferences as preferences
import buy_demo
from swap_test_adapter import ROUTE as TEST_SWAP_ROUTE
from miniapp_swap import StaleScreen, init_sessions, swap_screen
from wallet_address import valid_currency_address, valid_wallet_address

from bot import (
    ALLOWED,
    ALLOWED_BUY_CRYPTO,
    PAYMENT_METHODS,
    get_buy_payment_details,
    ALLOWED_SELL_CRYPTO,
    CRYPTO_NETWORKS,
    SELL_METHOD_CARD,
    SELL_METHOD_QR,
    STATUS_EXPIRED,
    STATUS_PENDING,
    STATUS_SELL_CHECKING,
    status_keyboard_sell,
    _sell_calculate,
    get_conn,
    get_settings,
    is_sell_order_expired,
    submit_pending_order,
    SWAP_NO_ASSETS,
    is_crypto_swap,
    get_effective_exchange_rates,
    get_clean_fees,
    update_order_tx_hash,
    init_db,
    is_user_blocked,
    is_admin,
    publicaml_enabled,
    register_user,
    run_db,
    save_order,
    notify_admins_about_clean_request,
    get_ticket,
    create_ticket,
    _all_admin_ids,
    get_chat_messages,
    save_chat_message,
)

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
MINIAPP_DIR = BASE_DIR / "miniapp"

app = FastAPI(title="Exchange Bot Mini App API")
app.mount("/static", StaticFiles(directory=MINIAPP_DIR), name="miniapp-static")


class OrderRequest(BaseModel):
    telegram_id: int = Field(..., gt=0)
    from_currency: str
    to_currency: str
    amount: float = Field(..., gt=0)
    wallet_address: str = Field(..., min_length=8)

class SaleQuoteRequest(BaseModel):
    currency: str
    network: str
    amount_mode: Literal["crypto", "fiat"] = "crypto"
    amount: float = Field(..., gt=0, allow_inf_nan=False)


class SaleOrderRequest(SaleQuoteRequest):
    payment_method: Literal["card", "qr"]
    wallet_address: str = Field(default="", max_length=120)
    quoted_rate: float = Field(..., gt=0, allow_inf_nan=False)
    quoted_commission: float = Field(..., ge=0, lt=100, allow_inf_nan=False)


SALE_METHODS = {"card": SELL_METHOD_CARD, "qr": SELL_METHOD_QR}
SALE_DEPOSIT_UNAVAILABLE = "Реквизиты для депозита в выбранной сети временно недоступны."


def sale_deposit_details(currency: str, network: str) -> Optional[tuple[str, Optional[str]]]:
    # Оператор задаёт подтверждённые реквизиты для каждой пары актив–сеть.
    # Например, ASTRAL_SELL_USDT_TRC20_ADDRESS и ASTRAL_SELL_USDT_TRC20_MEMO.
    prefix = f"ASTRAL_SELL_{currency}_{network.upper()}"
    address = os.getenv(f"{prefix}_ADDRESS", "").strip()
    if not address or not valid_wallet_address(address, network):
        return None
    memo = os.getenv(f"{prefix}_MEMO", "").strip() or None
    return address, memo


class AmlCheckRequest(BaseModel):
    address: str


class TicketMessage(BaseModel):
    text: str


@app.on_event("startup")
def on_startup() -> None:
    init_db()
    with get_conn() as conn:
        init_sessions(conn)


@app.get("/")
def index() -> FileResponse:
    return FileResponse(MINIAPP_DIR / "index.html")


BUY_NETWORK_UNAVAILABLE = "Эта сеть временно недоступна"


def disabled_buy_networks() -> set[str]:
    return {name.strip().casefold() for name in os.getenv("ASTRAL_BUY_DISABLED_NETWORKS", "").split(",")
            if name.strip()}


def validate_buy_network(currency: str, network: str) -> None:
    if currency not in ALLOWED_BUY_CRYPTO or network not in CRYPTO_NETWORKS[currency]:
        raise HTTPException(400, "Выберите криптовалюту и сеть получения.")
    if network.casefold() in disabled_buy_networks():
        raise HTTPException(503, BUY_NETWORK_UNAVAILABLE)


@app.get("/api/config")
def config() -> Dict[str, Any]:
    disabled = disabled_buy_networks()
    return {
        "allowed": list(ALLOWED),
        "buy": {
            "networks": {c: CRYPTO_NETWORKS[c] for c in ALLOWED_BUY_CRYPTO},
            "methods": PAYMENT_METHODS,
            "unavailable_networks": sorted({network for c in ALLOWED_BUY_CRYPTO
                                            for network in CRYPTO_NETWORKS[c]
                                            if network.casefold() in disabled}),
        },
        "sale": {
            "networks": {
                currency: [
                    {"name": network, "deposit_available": sale_deposit_details(currency, network) is not None}
                    for network in CRYPTO_NETWORKS[currency]
                ]
                for currency in ALLOWED_SELL_CRYPTO
            },
            "payment_methods": SALE_METHODS,
        },
    }


@app.get("/api/clean/fees")
def clean_fees() -> Dict[str, Any]:
    return get_clean_fees()


@app.get("/api/rates")
def rates() -> Dict[str, Any]:
    try:
        return {"rates": get_effective_exchange_rates()}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Не удалось получить курсы: {exc}") from exc


@app.post("/api/order")
def create_order(payload: OrderRequest) -> Dict[str, Any]:
    if is_user_blocked(payload.telegram_id):
        raise HTTPException(status_code=403, detail="Аккаунт заблокирован.")

    from_currency = payload.from_currency.upper()
    to_currency = payload.to_currency.upper()

    if is_crypto_swap(from_currency, to_currency):
        raise HTTPException(status_code=503, detail=SWAP_NO_ASSETS)

    if from_currency not in ALLOWED or to_currency not in ALLOWED:
        raise HTTPException(status_code=400, detail="Неверная валюта.")
    if from_currency == to_currency:
        raise HTTPException(status_code=400, detail="Валюты должны отличаться.")
    if to_currency == "RUB":
        raise HTTPException(status_code=400, detail="Для продажи используйте актуальную форму Mini App.")

    if to_currency != "RUB" and not valid_currency_address(payload.wallet_address.strip(), to_currency):
        raise HTTPException(status_code=400, detail=f"Некорректный адрес для {to_currency}.")

    try:
        rates = get_effective_exchange_rates()
        rate = rates[from_currency] / rates[to_currency]
        total = payload.amount * rate
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Ошибка расчета курса: {exc}") from exc

    register_user(payload.telegram_id)
    order_id = save_order(
        telegram_id=payload.telegram_id,
        from_currency=from_currency,
        to_currency=to_currency,
        amount=payload.amount,
        rate=rate,
        total=total,
        wallet_address=payload.wallet_address.strip(),
    )
    return {
        "order_id": order_id,
        "rate": rate,
        "total": total,
        "status": STATUS_PENDING,
    }

def miniapp_order_owner(init_data: Optional[str]) -> int:
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise HTTPException(status_code=503, detail="Проверка Telegram временно недоступна.")
    try:
        fields = parse_qsl(init_data or "", keep_blank_values=True, strict_parsing=True)
        values = dict(fields)
        if len(values) != len(fields):
            raise ValueError("Duplicate initData fields")
        supplied_hash = values.pop("hash")
        check_string = "\n".join(f"{key}={value}" for key, value in sorted(values.items()))
        secret = hmac.digest(b"WebAppData", token.encode(), "sha256")
        expected_hash = hmac.digest(secret, check_string.encode(), "sha256").hex()
        if not hmac.compare_digest(expected_hash, supplied_hash):
            raise ValueError("Invalid initData signature")
        age_seconds = time.time() - int(values["auth_date"])
        if not 0 <= age_seconds <= 86400:
            raise ValueError("Expired initData")
        user_id = json.loads(values["user"])["id"]
        if type(user_id) is not int or user_id <= 0:
            raise ValueError("Invalid Telegram user ID")
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Откройте Mini App заново через Telegram.") from exc
    return user_id


def sale_quote(payload: SaleQuoteRequest) -> Dict[str, Any]:
    currency = payload.currency.strip().upper()
    if currency not in ALLOWED_SELL_CRYPTO or payload.network not in CRYPTO_NETWORKS[currency]:
        raise HTTPException(status_code=400, detail="Выберите поддерживаемую криптовалюту и сеть.")

    try:
        amount, total, rate, commission = _sell_calculate(currency, payload.amount_mode, payload.amount)
        minimum = float(get_settings()["min_amount_withdraw_rub"])
        if not math.isfinite(minimum) or minimum < 0:
            raise ValueError("Invalid minimum payout")
    except (requests.RequestException, KeyError, TypeError, ValueError, ArithmeticError) as exc:
        raise HTTPException(status_code=503, detail="Расчёт продажи временно недоступен.") from exc
    if not all(math.isfinite(value) and value > 0 for value in (amount, total)):
        raise HTTPException(status_code=400, detail="Укажите другую сумму продажи.")

    return {
        "from_currency": currency,
        "to_currency": "RUB",
        "network": payload.network,
        "amount": amount,
        "total": total,
        "rate": rate,
        "commission_percent": commission,
        "minimum_payout": minimum,
    }


@app.post("/api/sell/quote")
def quote_sale(payload: SaleQuoteRequest) -> Dict[str, Any]:
    return sale_quote(payload)


def sale_owner(init_data: Optional[str]) -> int:
    telegram_id = miniapp_order_owner(init_data)
    if is_user_blocked(telegram_id):
        raise HTTPException(status_code=403, detail="Аккаунт заблокирован.")
    return telegram_id


class BuyOrderRequest(SaleQuoteRequest):
    payment_method: str
    wallet: str = Field(..., min_length=1, max_length=128)
    quoted_rate: float = Field(..., gt=0, allow_inf_nan=False)
    demo_request_id: Optional[str] = Field(None, pattern=r"^[a-f0-9]{32}$")


@app.post("/api/buy/quote")
def buy_quote(payload: SaleQuoteRequest) -> Dict[str, float]:
    validate_buy_network(payload.currency, payload.network)
    try:
        rates = get_effective_exchange_rates()
        rate = rates[payload.currency] / rates["RUB"]
        if not math.isfinite(rate) or rate <= 0:
            raise ValueError
    except (requests.RequestException, ArithmeticError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(503, "Не удалось получить курс. Попробуйте позже.") from exc
    fiat = payload.amount if payload.amount_mode == "fiat" else payload.amount * rate
    crypto = payload.amount if payload.amount_mode == "crypto" else payload.amount / rate
    if not all(math.isfinite(v) and v > 0 for v in (fiat, crypto)):
        raise HTTPException(400, "Не удалось рассчитать эту сумму.")
    return {"fiat": fiat, "crypto": crypto, "rate": rate}


class BuyAddress(BaseModel):
    network: str
    wallet: str = Field(..., min_length=1, max_length=128)


@app.post("/api/buy/address")
def check_buy_address(payload: BuyAddress) -> Dict[str, bool]:
    if not valid_wallet_address(payload.wallet.strip(), payload.network):
        raise HTTPException(400, "Адрес не соответствует выбранной сети. Проверьте адрес кошелька.")
    return {"valid": True}


@app.post("/api/buy/orders")
def create_buy_order(payload: BuyOrderRequest,
                     telegram_init_data: Optional[str] = Header(None, alias="X-Telegram-Init-Data")) -> Dict[str, Any]:
    owner = sale_owner(telegram_init_data)
    if payload.payment_method not in PAYMENT_METHODS:
        raise HTTPException(400, "Выберите способ оплаты.")
    validate_buy_network(payload.currency, payload.network)
    check_buy_address(BuyAddress(wallet=payload.wallet, network=payload.network))
    details = get_buy_payment_details(payload.payment_method)
    if not details and not is_admin(owner):
        raise HTTPException(503, "Реквизиты для оплаты пока недоступны. Заявка не создана.")
    quote = buy_quote(payload)
    if quote["rate"] != payload.quoted_rate:
        raise HTTPException(409, "Курс изменился. Подтвердите новый расчёт.")
    if not details:
        data = {
            "payment_method": payload.payment_method, "currency": payload.currency, "network": payload.network,
            "wallet": payload.wallet.strip(), "pay_amount": quote["fiat"], "receive_amount": quote["crypto"],
            "rate": quote["rate"],
        }
        try:
            with get_conn() as conn:
                return buy_demo.create_demo(conn, owner, payload.demo_request_id, data)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
    register_user(owner)
    order_id = save_order(telegram_id=owner, from_currency="RUB", to_currency=payload.currency,
                          amount=quote["fiat"], rate=quote["rate"], total=quote["crypto"],
                          wallet_address=payload.wallet.strip(), order_type="buy",
                          network=payload.network, payment_method=payload.payment_method)
    return {"id": order_id, "status": STATUS_PENDING, "details": details}


class DemoBuyAction(BaseModel):
    action: Literal["paid", "receipt", "approve", "deliver"]


@app.post("/api/buy/demo/{order_id}")
def update_demo_buy(order_id: str, payload: DemoBuyAction,
                    telegram_init_data: Optional[str] = Header(None, alias="X-Telegram-Init-Data")):
    owner = sale_owner(telegram_init_data)
    if not is_admin(owner):
        raise HTTPException(403, "Тестовая покупка доступна администраторам.")
    try:
        with get_conn() as conn:
            return buy_demo.advance_demo(conn, owner, order_id, payload.action)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.post("/api/sell/orders")
def create_sale_order(
    payload: SaleOrderRequest,
    response: Response,
    telegram_init_data: Optional[str] = Header(None, alias="X-Telegram-Init-Data"),
) -> Dict[str, Any]:
    telegram_id = sale_owner(telegram_init_data)
    currency = payload.currency.strip().upper()
    if currency not in ALLOWED_SELL_CRYPTO or payload.network not in CRYPTO_NETWORKS[currency]:
        raise HTTPException(status_code=400, detail="Выберите поддерживаемую криптовалюту и сеть.")
    deposit = sale_deposit_details(currency, payload.network)
    if deposit is None:
        raise HTTPException(status_code=503, detail=SALE_DEPOSIT_UNAVAILABLE)

    wallet = payload.wallet_address.strip()
    if payload.payment_method == "card":
        if len(re.sub(r"\D", "", wallet)) < 10:
            raise HTTPException(status_code=400, detail="Укажите номер карты или телефон СБП и банк.")
    else:
        wallet = "QR-код в банкомате"

    quote = sale_quote(payload)
    if quote["total"] < quote["minimum_payout"]:
        raise HTTPException(status_code=400, detail=f"Минимальная выплата {quote['minimum_payout']:g} RUB.")
    if (payload.quoted_rate, payload.quoted_commission) != (quote["rate"], quote["commission_percent"]):
        raise HTTPException(status_code=409, detail="Условия изменились. Проверьте и подтвердите новый расчёт.")

    register_user(telegram_id)
    expires_at = (datetime.now(timezone.utc) + timedelta(minutes=60)).isoformat()
    address, memo = deposit
    method = SALE_METHODS[payload.payment_method]
    order_id = save_order(
        telegram_id=telegram_id,
        from_currency=currency,
        to_currency="RUB",
        amount=quote["amount"],
        rate=quote["rate"],
        total=quote["total"],
        wallet_address=wallet,
        order_type="sell",
        network=payload.network,
        payment_method=method,
        expires_at=expires_at,
        deposit_address=address,
        deposit_memo=memo,
    )
    response.headers["Cache-Control"] = "no-store"
    return {
        **quote, "id": order_id, "status": STATUS_PENDING, "payment_method": method,
        "expires_at": expires_at, "deposit_address": address, "deposit_memo": memo,
    }


async def notify_sale_admins(text, markup=None):
    async with Bot(os.environ["BOT_TOKEN"]) as bot:
        for admin in _all_admin_ids():
            try:
                await bot.send_message(admin, text, reply_markup=markup)
            except TelegramError:
                continue


@app.post("/api/sell/orders/{order_id}/sent")
def report_sale_sent(
    order_id: int, tasks: BackgroundTasks,
    telegram_init_data: Optional[str] = Header(None, alias="X-Telegram-Init-Data"),
) -> Dict[str, str]:
    telegram_id = sale_owner(telegram_init_data)
    if not 0 < order_id < 2**63:
        raise HTTPException(status_code=404, detail="Заявка не найдена.")

    with get_conn() as conn:
        row = conn.execute(
            """SELECT status, payment_method, amount, from_currency, total, network, wallet_address FROM orders WHERE id = ? AND telegram_id = ?
               AND order_type = 'sell' AND deposit_address IS NOT NULL AND expires_at IS NOT NULL""",
            (order_id, telegram_id),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Заявка не найдена.")
    if row[0] == STATUS_SELL_CHECKING:
        return {"status": STATUS_SELL_CHECKING}
    if submit_pending_order(order_id, telegram_id, "sell"):
        tasks.add_task(notify_sale_admins, f"Продажа #{order_id}. Клиент сообщил об отправке {row[2]} {row[3]} "
                       f"в сети {row[5]}. К выплате {row[4]} RUB. {row[1]}: {row[6]}",
                       status_keyboard_sell(order_id, is_qr=row[1] == SELL_METHOD_QR))
        return {"status": STATUS_SELL_CHECKING}
    if is_sell_order_expired(order_id):
        raise HTTPException(status_code=409, detail="Срок отправки по заявке истёк.")
    raise HTTPException(status_code=409, detail="Заявка больше не ожидает перевод. Проверьте её статус.")


class PreferenceAction(BaseModel):
    action: Literal["list", "add", "delete", "sound"]
    asset: Optional[str] = Field(None, max_length=24)
    network: Optional[str] = Field(None, max_length=32)
    address: Optional[str] = Field(None, max_length=128)
    favorite_id: Optional[int] = Field(None, ge=1, le=9223372036854775807)
    sound: Optional[bool] = None


@app.post("/api/account/preferences")
def account_preferences(payload: PreferenceAction,
                        telegram_init_data: Optional[str] = Header(None, alias="X-Telegram-Init-Data")):
    owner = sale_owner(telegram_init_data)
    with get_conn() as conn:
        if payload.action == "add":
            pair = (payload.asset, payload.network)
            if (pair != (TEST_SWAP_ROUTE.target, TEST_SWAP_ROUTE.target_network)
                    and payload.network not in CRYPTO_NETWORKS.get(payload.asset, ())):
                raise HTTPException(400, "Выберите поддерживаемый актив и сеть.")
            if not payload.address:
                raise HTTPException(400, "Введите адрес кошелька.")
            try:
                preferences.save_favorite(conn, owner, *pair, payload.address.strip())
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
        elif payload.action == "delete" and payload.favorite_id is not None:
            preferences.delete_favorite(conn, owner, payload.favorite_id)
        elif payload.action == "sound" and payload.sound is not None:
            preferences.set_notification_sound(conn, owner, payload.sound)
        return {
            "favorites": preferences.favorite_addresses(conn, owner, payload.asset, payload.network),
            "sound": preferences.notification_sound(conn, owner),
        }


class SwapAction(BaseModel):
    action: str = Field(..., max_length=32)
    revision: str = Field(default="", max_length=32)
    value: str = Field(default="", max_length=128)


@app.post("/api/swap/step")
def miniapp_swap_step(payload: SwapAction, telegram_init_data: Optional[str] = Header(None, alias="X-Telegram-Init-Data")):
    owner = sale_owner(telegram_init_data)
    try:
        with get_conn() as conn:
            return swap_screen(conn, owner, payload.action, payload.revision, payload.value)
    except StaleScreen as exc:
        raise HTTPException(409, str(exc)) from exc
    except (ValueError, ArithmeticError) as exc:
        raise HTTPException(400, str(exc)) from exc


class SaleHash(BaseModel):
    value: str = Field(..., max_length=160)


@app.post("/api/sell/orders/{order_id}/hash")
def submit_sale_hash(order_id: int, payload: SaleHash, tasks: BackgroundTasks,
                     telegram_init_data: Optional[str] = Header(None, alias="X-Telegram-Init-Data")):
    owner = sale_owner(telegram_init_data)
    if not 0 < order_id < 2**63:
        raise HTTPException(404, "Заявка не найдена.")
    try:
        tx_hash = update_order_tx_hash(order_id, owner, payload.value)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    if tx_hash is None:
        raise HTTPException(409, "Заявка не ожидает проверки поступления.")
    tasks.add_task(notify_sale_admins, f"Продажа #{order_id}. Клиент передал TX Hash: {tx_hash}")
    return {"status": STATUS_SELL_CHECKING}


@app.post("/api/aml/check", response_class=PlainTextResponse)
async def aml_check(
    payload: AmlCheckRequest,
    telegram_init_data: Optional[str] = Header(None, alias="X-Telegram-Init-Data"),
) -> PlainTextResponse:
    telegram_id = miniapp_order_owner(telegram_init_data)
    if await run_db(is_user_blocked, telegram_id):
        raise HTTPException(status_code=403, detail="Аккаунт заблокирован.")
    if not publicaml_enabled():
        raise HTTPException(status_code=503, detail="Проверка AML пока недоступна.")

    address = payload.address.strip()
    if not valid_wallet_address(address, "TRC20"):
        raise HTTPException(
            status_code=400,
            detail="Адрес не распознан. Проверьте адрес TRON (TRC20) и попробуйте снова.",
        )

    try:
        screening = await check_tron_address(address)
    except ScreeningUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail="Сервис AML временно недоступен. Попробуйте позже.",
        ) from exc

    return PlainTextResponse(format_screening(screening), headers={"Cache-Control": "no-store"})


@app.get("/api/my_orders")
def get_my_orders(
    response: Response,
    group: Optional[Literal["active", "closed"]] = None,
    order_id: Optional[int] = Query(None, ge=1, le=999999999999999999),
    offset: int = Query(0, ge=0, le=1000000),
    telegram_init_data: Optional[str] = Header(None, alias="X-Telegram-Init-Data"),
):
    from bot import ACTIVE_ORDER_STATUSES, CLOSED_ORDER_STATUSES, expire_overdue_sell_orders, get_user_orders
    telegram_id = miniapp_order_owner(telegram_init_data)
    blocked = is_user_blocked(telegram_id)
    if order_id is not None and group != "closed":
        raise HTTPException(400, "Поиск доступен только среди закрытых заявок.")
    if group:
        expire_overdue_sell_orders()
    statuses = {"active": ACTIVE_ORDER_STATUSES, "closed": CLOSED_ORDER_STATUSES}.get(group)
    orders = get_user_orders(telegram_id, limit=21, include_sale_details=True,
                             statuses=statuses, order_id=order_id, offset=offset)
    now = datetime.now(timezone.utc)
    result = []
    for row in orders[:20]:
        order_id, currency, target, amount, rate, total, _, status, created_at, order_type, network, method, expiry, address, memo = row
        order = {
            "id": order_id, "from_currency": currency, "to_currency": target,
            "amount": amount, "total": total, "rate": rate, "order_type": order_type, "status": status, "created_at": created_at,
        }
        if order_type == "sell":
            order.update(network=network, payment_method=method, expires_at=expiry)
            if status == STATUS_PENDING and expiry:
                try:
                    deadline = datetime.fromisoformat(expiry)
                except ValueError:
                    deadline = None
                if deadline is not None and deadline.tzinfo is not None:
                    if deadline < now:
                        order["status"] = STATUS_EXPIRED
                    elif address and not blocked:
                        order.update(deposit_address=address, deposit_memo=memo)
        result.append(order)
    response.headers["Cache-Control"] = "no-store"
    return {"orders": result, "has_more": len(orders) > 20}

@app.get("/api/avatar")
def get_avatar(telegram_id: int):
    """
    Безопасная загрузка аватарки.
    Вместо отдачи прямого URL (который содержит токен бота),
    мы скачиваем файл на сервер и отдаем его клиенту.
    """
    token = os.getenv("BOT_TOKEN")
    if not token:
        return {"url": None}
    try:
        # 1. Получаем file_id
        resp = requests.get(
            f"https://api.telegram.org/bot{token}/getUserProfilePhotos",
            params={"user_id": telegram_id, "limit": 1}
        )
        data = resp.json()
        if not data.get("ok") or data.get("result", {}).get("total_count", 0) == 0:
            return {"url": None}
        
        photo_sizes = data["result"]["photos"][0]
        file_id = photo_sizes[-1]["file_id"]
        
        # 2. Получаем путь к файлу
        resp_file = requests.get(
            f"https://api.telegram.org/bot{token}/getFile",
            params={"file_id": file_id}
        )
        file_data = resp_file.json()
        if not file_data.get("ok"):
            return {"url": None}
        
        file_path = file_data["result"]["file_path"]
        
        # 3. Скачиваем картинку (чтобы не палить токен в URL)
        img_url = f"https://api.telegram.org/file/bot{token}/{file_path}"
        img_resp = requests.get(img_url, stream=True)
        if img_resp.status_code != 200:
            return {"url": None}
        
        # Сохраняем локально во временную папку
        local_path = MINIAPP_DIR / f"avatar_{telegram_id}.jpg"
        with open(local_path, "wb") as f:
            for chunk in img_resp.iter_content(1024):
                f.write(chunk)
        
        # Возвращаем локальный URL (безопасный)
        return {"url": f"/static/avatar_{telegram_id}.jpg"}
    except Exception as e:
        print(f"Ошибка получения аватарки: {e}")
        return {"url": None}

@app.post("/api/ticket/start")
async def start_ticket(payload: dict, tasks: BackgroundTasks,
                       telegram_init_data: Optional[str] = Header(None, alias="X-Telegram-Init-Data")):
    telegram_id = miniapp_order_owner(telegram_init_data)
    first_name = payload.get("first_name", "Пользователь")
    username = payload.get("username")
    if not telegram_id:
        raise HTTPException(status_code=400, detail="Не указан telegram_id")
    
    # Проверяем, есть ли уже активный тикет
    existing = get_ticket(telegram_id)
    if existing:
        return {"status": "already_exists", "admin_id": existing[1], "created_at": existing[2]}
    
    # Создаем объект пользователя
    class FakeUser:
        def __init__(self, uid, fname, uname):
            self.id = uid
            self.full_name = fname
            self.username = uname

    user = FakeUser(telegram_id, first_name, username)
    
    # Создаем временный объект Application для отправки сообщения
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise HTTPException(status_code=500, detail="BOT_TOKEN не настроен")

    bot_app = Application.builder().token(token).build()
    
    # Сначала создаем тикет в БАЗЕ, чтобы данные точно сохранились
    admins = _all_admin_ids()
    admin_id = list(admins)[0] if admins else 0
    create_ticket(telegram_id, admin_id, first_name, username)
    
    ticket = get_ticket(telegram_id)
    if ticket is None:
        raise HTTPException(409, "Обращение уже закрыто.")
    tasks.add_task(notify_admins_about_clean_request, bot_app, user, source="через Mini App.")
    return {"status": "created", "admin_id": ticket[1], "created_at": ticket[2]}


@app.get("/api/ticket/status")
def ticket_status(telegram_id: int):
    ticket = get_ticket(telegram_id)
    if not ticket:
        return {"active": False}
    return {"active": True, "admin_id": ticket[1], "created_at": ticket[2]}

@app.post("/api/ticket/send")
def send_ticket_message(
    payload: TicketMessage,
    telegram_init_data: Optional[str] = Header(None, alias="X-Telegram-Init-Data"),
):
    telegram_id = miniapp_order_owner(telegram_init_data)
    ticket = get_ticket(telegram_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Активный диалог не найден")
    if not payload.text.strip():
        raise HTTPException(status_code=400, detail="Введите сообщение.")

    admin_id = ticket[1]
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise HTTPException(status_code=500, detail="BOT_TOKEN не настроен")
    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={
                "chat_id": admin_id,
                "text": f"📨 Сообщение от пользователя (Mini App)\nID: {telegram_id}\n\n{payload.text}",
            },
            timeout=10,
        )
        resp.raise_for_status()
        if resp.json().get("ok") is not True:
            raise ValueError("Telegram rejected the message")
    except (requests.RequestException, ValueError, AttributeError) as exc:
        raise HTTPException(status_code=503, detail="Не удалось подтвердить отправку сообщения оператору.") from exc

    save_chat_message(telegram_id, "user", payload.text)
    return {"status": "sent"}

@app.get("/api/ticket/messages")
def get_ticket_messages(
    response: Response,
    after_id: int = Query(0, ge=0, le=2**63 - 1),
    telegram_init_data: Optional[str] = Header(None, alias="X-Telegram-Init-Data"),
):
    telegram_id = miniapp_order_owner(telegram_init_data)
    page_size = 50
    messages = get_chat_messages(telegram_id, limit=page_size + 1, after_id=after_id)
    response.headers["Cache-Control"] = "no-store"
    return {
        "messages": [
            {"id": row[0], "sender": row[1], "text": row[2], "created_at": row[3]}
            for row in messages[:page_size]
        ],
        "has_more": len(messages) > page_size,
    }

class TicketClosure(BaseModel):
    init_data: str
    created_at: str


@app.post("/api/ticket/close")
def close_ticket_api(payload: TicketClosure, tasks: BackgroundTasks):
    telegram_id = miniapp_order_owner(payload.init_data)
    with get_conn() as conn:
        closed = conn.execute(
            "DELETE FROM support_tickets WHERE user_id = ? AND created_at = ? RETURNING admin_id",
            (telegram_id, payload.created_at),
        ).fetchone()
    if closed and closed[0]:
        tasks.add_task(notify_ticket_closed, closed[0], telegram_id)
    return {"status": "closed"}


async def notify_ticket_closed(admin_id: int, telegram_id: int):
    try:
        # Bot sends to the admin assigned to this ticket.
        await Bot(os.environ["BOT_TOKEN"]).send_message(
            admin_id, f"Пользователь {telegram_id} завершил обращение через Mini App."
        )
    except TelegramError:
        pass


if __name__ == "__main__":
    import uvicorn
    host = os.getenv("MINI_APP_HOST", "0.0.0.0")
    port = int(os.getenv("MINI_APP_PORT", "8080"))
    uvicorn.run("miniapp_server:app", host=host, port=port, reload=False)