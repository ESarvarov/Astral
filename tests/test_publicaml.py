import asyncio
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import httpx
from telegram import Update
from telegram.ext import Application, ApplicationBuilder
from telegram.request import BaseRequest

import bot
import publicaml

ADDRESS = "TQKoDq5aCrWAciiNtete5pDYVN38i4qFN1"
WHEN = datetime(2026, 12, 2, 12, 30, tzinfo=timezone.utc)
TEST_ENV = {"PUBLICAML_ENABLED": "1", "BOT_TOKEN": "12345:Fake-Testing-Token"}


def payload(level="CRITICAL", score=100):
    return {"entities": [{
        "chain": "TRON", "wallet_address": ADDRESS,
        "axes": {"legal_status": {"category": "sanction", "designation": {"authority": "OFAC"}}},
        "risk": {"level": level, "score": score, "scored": True,
                 "breakdown": {"direct_exposure": 100}},
    }], "not_found": []}


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_request_shape_and_result(self):
        def handler(request):
            self.assertEqual(str(request.url), publicaml.URL)
            self.assertEqual(request.method, "POST")
            self.assertEqual(json.loads(request.content)["addresses"],
                             [{"wallet_address": ADDRESS, "chain": "TRON"}])
            self.assertNotIn("Authorization", request.headers)
            return httpx.Response(200, json=payload())

        original = httpx.AsyncClient
        with patch.object(publicaml.httpx, "AsyncClient", side_effect=lambda **kw:
                          original(transport=httpx.MockTransport(handler), **kw)):
            result = await publicaml.check_tron_address(ADDRESS)
        label = publicaml.format_screening(result)
        self.assertIn("Критический (100/100)", label)
        self.assertIn("OFAC", label)
        self.assertIn("Источник: PublicAML", label)
        self.assertIn("UTC", label)

    async def test_bad_checksum_does_not_call_provider(self):
        with patch.object(publicaml.httpx, "AsyncClient") as request:
            with self.assertRaises(ValueError):
                await publicaml.check_tron_address(ADDRESS[:-1] + "2")
            request.assert_not_called()

    async def test_http_and_timeout_are_unavailable(self):
        def failing(request):
            return httpx.Response(503)
        async def slow(request):
            await asyncio.sleep(.2)
            return httpx.Response(200, json=payload())

        original = httpx.AsyncClient
        for handler in (failing, slow):
            with self.subTest(handler=handler.__name__), patch.object(
                publicaml.httpx, "AsyncClient", side_effect=lambda **kw:
                original(transport=httpx.MockTransport(handler), **kw)
            ), patch.object(publicaml, "TIMEOUT_SECONDS", .02):
                with self.assertRaises(publicaml.ScreeningUnavailable):
                    await publicaml.check_tron_address(ADDRESS)

    def test_unknown_is_not_low_risk(self):
        cases = [
            {"entities": []},
            {"entities": [], "not_found": [{"wallet_address": ADDRESS, "chain": "TRON",
                                            "reason": "not_found"}]},
            payload("UNKNOWN", 0),
        ]
        for data in cases:
            with self.subTest(data=data):
                text = publicaml.format_screening(publicaml.parse_screening(data, ADDRESS, WHEN))
                self.assertIn("недостаточно данных", text)
                self.assertNotIn("0/100", text)

    def test_low_is_an_estimate_not_safety_claim(self):
        sample = payload("LOW", 0)
        sample["entities"][0]["axes"] = {}
        sample["entities"][0]["risk"]["breakdown"] = {}
        text = publicaml.format_screening(publicaml.parse_screening(sample, ADDRESS, WHEN))
        self.assertIn("Низкий (0/100)", text)
        self.assertIn("не гарантирует", text)

    def test_wrong_address_or_invalid_format_from_provider_is_not_success(self):
        sample = payload()
        sample["entities"][0]["wallet_address"] = "different"
        for data in (sample, {"entities": [], "not_found": [{
            "wallet_address": ADDRESS, "chain": "TRON", "reason": "invalid_address_format",
        }]}, {"error": "unexpected"}):
            with self.assertRaises(publicaml.ScreeningUnavailable):
                publicaml.parse_screening(data, ADDRESS, WHEN)


class TelegramStub(BaseRequest):
    def __init__(self):
        self.edited = []
        self.deleted = []
        self.sent = []
        self.changed = asyncio.Event()

    @property
    def read_timeout(self):
        return None

    async def initialize(self):
        pass

    async def shutdown(self):
        pass

    async def do_request(self, url, method, request_data=None, **kwargs):
        endpoint = url.rsplit("/", 1)[-1]
        sender = {"id": 12345, "is_bot": True, "first_name": "Test", "username": "astral_test_bot"}
        if endpoint == "getMe":
            result = sender
        elif endpoint == "sendMessage":
            params = request_data.parameters
            self.sent.append(params)
            self.changed.set()
            result = {"message_id": 1000 + len(self.sent), "date": 1796214600,
                      "chat": {"id": params["chat_id"], "type": "private", "first_name": "Tester"},
                      "text": params["text"], "from": sender}
        elif endpoint == "deleteMessage":
            self.deleted.append(request_data.parameters["message_id"])
            result = True
        elif endpoint == "editMessageText":
            self.edited.append(request_data.parameters)
            result = True
        elif endpoint == "answerCallbackQuery":
            result = True
        else:
            raise AssertionError(f"Unexpected Telegram call: {endpoint}")
        return 200, json.dumps({"ok": True, "result": result}).encode()

    async def await_message(self, fragment):
        async def wait():
            while True:
                self.changed.clear()
                match = next((p for p in reversed(self.sent) if fragment in p["text"]), None)
                if match is not None:
                    return match
                await self.changed.wait()
        return await asyncio.wait_for(wait(), timeout=2)


class TelegramFlowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for ctx in (patch.dict(os.environ, TEST_ENV),
                    patch.object(bot, "DB_PATH", str(Path(self.tmp.name) / "test.sqlite")),
                    patch.object(bot, "load_dotenv")):
            ctx.start()
            self.addCleanup(ctx.stop)
        connect = bot.sqlite3.connect

        def connect_test_db(*args, **kwargs):
            kwargs["check_same_thread"] = False
            connection = connect(*args, **kwargs)
            self.addCleanup(connection.close)
            return connection

        sqlite_patch = patch.object(bot.sqlite3, "connect", side_effect=connect_test_db)
        sqlite_patch.start()
        self.addCleanup(sqlite_patch.stop)
        self.telegram = TelegramStub()
        with patch.object(bot, "ApplicationBuilder", return_value=ApplicationBuilder().request(self.telegram).get_updates_request(TelegramStub())):
            with patch.object(Application, "run_polling", autospec=True) as run:
                bot.main()
                self.app = run.call_args.args[0]
        self.counter = 0
        await self.app.initialize()
        await self.app.start()

    async def asyncTearDown(self):
        await self.app.stop()
        await self.app.shutdown()

    async def send(self, text, *, user=100, kind="private"):
        self.counter += 1
        await self.app.process_update(Update.de_json({
            "update_id": self.counter,
            "message": {"message_id": self.counter, "date": 1796214600, "text": text,
                        "chat": {"id": user if kind == "private" else -100, "type": kind},
                        "from": {"id": user, "is_bot": False, "first_name": "Tester"}},
        }, self.app.bot))

    async def press(self, data, *, user):
        self.counter += 1
        await self.app.process_update(Update.de_json({
            "update_id": self.counter,
            "callback_query": {
                "id": str(self.counter), "chat_instance": str(user), "data": data,
                "from": {"id": user, "is_bot": False, "first_name": "Tester"},
                "message": {"message_id": 990, "date": 1796214600,
                            "chat": {"id": user, "type": "private"}},
            },
        }, self.app.bot))

    async def test_aml_after_support_ticket_closes_outside_telegram(self):
        await self.send(bot.BUTTON_AML)
        await self.send(bot.BUTTON_AML_MENU)
        bot.create_ticket(100, 200)
        await self.send("Вопрос оператору")
        self.assertIn("Сообщение передано", self.telegram.sent[-1]["text"])

        # The Mini App removes the ticket in SQLite without changing Telegram state.
        bot.close_ticket(100)
        offset = len(self.telegram.sent)
        await self.send(bot.BUTTON_AML)
        self.assertEqual(len(self.telegram.sent), offset + 1)
        self.assertIn("Отправьте адрес", self.telegram.sent[-1]["text"])
        await self.send("invalid")
        await self.telegram.await_message("Адрес не распознан")

    async def test_admin_reply_is_not_relayed_back_after_self_ticket(self):
        await self.send(bot.BUTTON_AML)
        await self.send(bot.BUTTON_AML_MENU)
        bot.create_ticket(100, 100)
        await self.send("Вопрос оператору")
        with patch.object(bot, "is_admin", return_value=True):
            await self.press("ticket:100", user=100)
            offset = len(self.telegram.sent)
            await self.send("Ответ оператора")
            replies = self.telegram.sent[offset:]
            self.assertEqual(len(replies), 2)
            self.assertIn("Сообщение от поддержки", replies[0]["text"])
            self.assertIn("Отправлено пользователю", replies[1]["text"])

            bot.close_ticket(100)
            offset = len(self.telegram.sent)
            await self.send(bot.BUTTON_A_EXIT)
            self.assertEqual(len(self.telegram.sent), offset + 1)
            self.assertIn("Вы вышли из админки", self.telegram.sent[-1]["text"])
            await self.send(bot.BUTTON_AML)
            self.assertIn("Отправьте адрес", self.telegram.sent[-1]["text"])

    async def test_admin_inline_close_returns_to_panel(self):
        bot.create_ticket(100, 200)
        with patch.object(bot, "is_admin", return_value=True):
            await self.press("ticket:100", user=200)
            await self.press("dialog:exit", user=200)
            self.assertIsNone(bot.get_ticket(100))
            self.assertIn("Возврат в админ-панель", self.telegram.sent[-1]["text"])
            await self.send(bot.BUTTON_A_EXIT, user=200)
            self.assertIn("Вы вышли из админки", self.telegram.sent[-1]["text"])

    async def test_exchange_keeps_reply_keyboard_until_return_to_menu(self):
        for label in (bot.BUTTON_BUY, bot.BUTTON_SELL):
            before = len(self.telegram.sent)
            await self.send(label)
            keyboard_message = self.telegram.sent[before]
            keyboard = keyboard_message["reply_markup"]["keyboard"]
            self.assertEqual([[button["text"] for button in row] for row in keyboard],
                             [[bot.BUTTON_BACK, bot.BUTTON_BACK_TO_MENU]])
            keyboard_message_id = 1001 + before
            self.assertNotIn(keyboard_message_id, self.telegram.deleted)
            await self.send(bot.BUTTON_BACK_TO_MENU)
            self.assertIn(keyboard_message_id, self.telegram.deleted)
            self.assertIn(bot.BUTTON_BUY, [b["text"] for row in self.telegram.sent[-1]["reply_markup"]["keyboard"] for b in row])

    async def test_demo_buy_from_currency_to_completion(self):
        with patch.object(bot, "is_admin", side_effect=lambda user: user == 100), patch.object(
            bot, "get_effective_exchange_rates", return_value={"USDT": 1, "RUB": 0.01}
        ):
            await self.send(bot.BUTTON_BUY)
            for data in ("buy_cur:USDT", "buy_net:TRC20", "buy_pay:СБП", "buy_mode:fiat"):
                await self.press(data, user=100)
            await self.send("500")
            await self.press("buy_rate:confirm", user=100)
            await self.send(ADDRESS)
            await self.press("buy_wallet:confirm", user=100)
            await self.press("buy_final:create", user=100)
            self.assertIn("TEST-SBP", self.telegram.edited[-1]["text"])
            for label, status in (
                ("Я оплатил (тест)", "Ожидает тестового чека"),
                ("Отправить тестовый чек", "ожидает проверки"),
                ("Подтвердить оплату (тест)", "Подготовка к отправке"),
                ("Подтвердить отправку (тест)", "Тестовая заявка выполнена"),
            ):
                rows = self.telegram.edited[-1]["reply_markup"]["inline_keyboard"]
                button = next(b for row in rows for b in row if b["text"] == label)
                await self.press(button["callback_data"], user=100)
                self.assertIn(status, self.telegram.edited[-1]["text"])
            self.assertEqual(bot.get_user_orders(100), [])

    async def test_buy_favorites_require_explicit_selection_and_confirmation(self):
        from account_preferences import save_favorite
        bot.account_preferences_call(save_favorite, 100, "USDT", "TRC20", ADDRESS)
        with patch.object(bot, "get_effective_exchange_rates", return_value={"USDT": 1, "RUB": 0.01}):
            await self.send(bot.BUTTON_BUY)
            for data in ("buy_cur:USDT", "buy_net:TRC20", "buy_pay:СБП", "buy_mode:fiat"):
                await self.press(data, user=100)
            await self.send("500")
            await self.press("buy_rate:confirm", user=100)
            address_screen = self.telegram.edited[-1]
            self.assertIn("buy_address:favorites", str(address_screen["reply_markup"]))
            self.assertNotIn("wallet", self.app.user_data[100]["buy_draft"])
            await self.press("buy_address:favorites", user=100)
            pick = self.telegram.edited[-1]["reply_markup"]["inline_keyboard"][0][0]
            self.assertEqual(pick["text"], ADDRESS)
            await self.press(pick["callback_data"], user=100)
            self.assertIn(ADDRESS, self.telegram.edited[-1]["text"])
            self.assertIn("buy_wallet:confirm", str(self.telegram.edited[-1]["reply_markup"]))
            await self.press("buy_address:network", user=100)
            self.assertNotIn("wallet", self.app.user_data[100]["buy_draft"])
            self.assertNotIn("pay_amount", self.app.user_data[100]["buy_draft"])

    async def test_swap_favorite_is_filtered_and_requires_confirmation(self):
        from account_preferences import save_favorite
        from swap_test_adapter import DESTINATION, ROUTE

        bot.account_preferences_call(save_favorite, 100, ROUTE.target, ROUTE.target_network, DESTINATION)
        draft = bot.SwapDraft()
        draft.selection = [ROUTE.source, ROUTE.source_network, ROUTE.target, ROUTE.target_network]
        draft.stage = "address"
        self.app.user_data[100]["swap_draft"] = draft
        await self.send(bot.BUTTON_SWAP)
        rows = self.telegram.sent[-1]["reply_markup"]["inline_keyboard"]
        button = next(b for row in rows for b in row if b["text"] == "⭐ Выбрать из избранного")
        await self.press(button["callback_data"], user=100)
        self.assertEqual(draft.stage, "address")
        pick = self.telegram.edited[-1]["reply_markup"]["inline_keyboard"][1][0]
        self.assertEqual(pick["text"], DESTINATION)
        await self.press(pick["callback_data"], user=100)
        self.assertEqual(draft.stage, "verify")
        self.assertIsNone(draft.order)
        self.assertIn(DESTINATION, self.telegram.edited[-1]["text"])

    async def test_swap_address_shows_example_even_after_invalid_input(self):
        from swap_test_adapter import DESTINATION, ROUTE

        draft = bot.SwapDraft()
        draft.selection = [ROUTE.source, ROUTE.source_network, ROUTE.target, ROUTE.target_network]
        draft.stage = "address"
        self.app.user_data[100]["swap_draft"] = draft
        await self.send(bot.BUTTON_SWAP)
        self.assertIn(DESTINATION, self.telegram.sent[-1]["text"])
        await self.send("invalid")
        self.assertIn("Проверьте адрес", self.telegram.sent[-1]["text"])
        self.assertIn(DESTINATION, self.telegram.sent[-1]["text"])
        copied = self.telegram.sent[-1]["reply_markup"]["inline_keyboard"][0][0]
        self.assertEqual(copied["text"], "Скопировать адрес")
        self.assertEqual(copied["copy_text"], {"text": DESTINATION})
        await self.send(DESTINATION)
        self.assertEqual(draft.stage, "verify")
        self.assertIn("Проверьте адрес получения", self.telegram.sent[-1]["text"])

    async def test_swap_tx_hash_button_enters_input_and_records_hash(self):
        from decimal import Decimal
        from swap_test_adapter import DESTINATION, ROUTE, TestSwapAdapter

        adapter = TestSwapAdapter()
        draft = bot.SwapDraft()
        draft.selection = [ROUTE.source, ROUTE.source_network, ROUTE.target, ROUTE.target_network]
        draft.quote = adapter.quote(ROUTE, "send", Decimal("10"))
        draft.order = adapter.create_order(100, ROUTE, draft.quote, DESTINATION)
        draft.stage = "checking"
        self.app.user_data[100]["swap_draft"] = draft
        with patch.object(bot, "swap_adapter", adapter):
            await self.send(bot.BUTTON_SWAP)
            rows = self.telegram.sent[-1]["reply_markup"]["inline_keyboard"]
            button = next(b for row in rows for b in row if b["text"] == "Отправить TX Hash")
            before = len(self.telegram.sent)
            await self.press(button["callback_data"], user=100)
            self.assertEqual(draft.stage, "tx_hash")
            self.assertEqual(len(self.telegram.sent), before)
            for invalid in ("TEST-IN-123", "a" * 63, "g" * 64, "0x" + "a" * 64, "а" * 64):
                await self.send(invalid)
                self.assertEqual(draft.stage, "tx_hash")
                self.assertIn("64 символов", self.telegram.sent[-1]["text"])
            valid = "0123456789aBcDeF" * 4
            await self.send(valid)
            self.assertEqual(draft.stage, "checking")
            self.assertEqual(adapter.orders[draft.order[0]].supplied_hash, valid)
            self.assertIn("Проверяем поступление", self.telegram.sent[-1]["text"])

    async def test_swap_reply_keyboard_navigates_and_restores_menu(self):
        for action in (bot.BUTTON_BACK, bot.BUTTON_BACK_TO_MENU):
            before = len(self.telegram.sent)
            await self.send(bot.BUTTON_SWAP)
            keyboard = self.telegram.sent[before]["reply_markup"]["keyboard"]
            self.assertEqual([[button["text"] for button in row] for row in keyboard],
                             [[bot.BUTTON_BACK, bot.BUTTON_BACK_TO_MENU]])
            keyboard_id = 1001 + before
            self.assertNotIn(keyboard_id, self.telegram.deleted)
            await self.send(action)
            self.assertIn(keyboard_id, self.telegram.deleted)
            keyboard = self.telegram.sent[-1]["reply_markup"]["keyboard"]
            self.assertIn(bot.BUTTON_SWAP, [button["text"] for row in keyboard for button in row])

    async def test_main_menu_stays_usable_inside_exchange_steps(self):
        await self.send(bot.BUTTON_BUY)
        await self.telegram.await_message("Какую криптовалюту хотите купить")
        await self.send(bot.BUTTON_SELL)
        await self.telegram.await_message("Какую криптовалюту хотите продать")
        await self.send(bot.BUTTON_AML)
        await self.telegram.await_message("Отправьте адрес")
        await self.send(bot.BUTTON_AML_MENU)
        await self.send(bot.BUTTON_BUY)
        await self.send(bot.BUTTON_WALLET)
        self.assertIn("Мой кошелёк", self.telegram.sent[-1]["text"])
        await self.send(bot.BUTTON_CABINET)
        self.assertIn("Личный кабинет", self.telegram.sent[-1]["text"])

    async def test_menu_to_result_retry_and_back(self):
        gate = asyncio.Event()
        async def fake_check(address):
            self.assertEqual(address, ADDRESS)
            await gate.wait()
            return publicaml.parse_screening(payload(), ADDRESS, WHEN)

        with patch.object(bot, "check_tron_address", side_effect=fake_check) as provider:
            try:
                await self.send(bot.BUTTON_AML)
                prompt = await self.telegram.await_message("Пока доступна сеть TRON (USDT TRC20).")
                self.assertNotIn("PublicAML", prompt["text"])
                await self.send("invalid")
                await self.telegram.await_message("Адрес не распознан")
                provider.assert_not_called()

                await self.send(ADDRESS)
                waiting = await self.telegram.await_message("Проверяем адрес")
                self.assertTrue(waiting["reply_markup"]["remove_keyboard"])
                await self.send(ADDRESS)
                await self.telegram.await_message("Проверка уже идёт")
                # A second private chat can use the bot while the first is waiting.
                await self.send(bot.BUTTON_AML, user=101)
                self.assertEqual(self.telegram.sent[-1]["chat_id"], 101)
            finally:
                gate.set()
            result = await self.telegram.await_message("Критический")
            self.assertEqual(result["chat_id"], 100)
            self.assertIn("Источник: PublicAML", result["text"])
            self.assertIn("02.12.2026 12:30:00 UTC", result["text"])
            self.assertEqual([row[0]["text"] for row in result["reply_markup"]["keyboard"]],
                             [bot.BUTTON_AML_RETRY, bot.BUTTON_AML_MENU])
            provider.assert_awaited_once_with(ADDRESS)
            await self.send(bot.BUTTON_AML_RETRY)
            self.assertIn("Отправьте адрес", self.telegram.sent[-1]["text"])
            await self.send(bot.BUTTON_AML_MENU)
            self.assertIn("Выберите действие", self.telegram.sent[-1]["text"])

    async def test_unavailable_unknown_disabled_and_no_group_processing(self):
        with patch.object(bot, "check_tron_address", side_effect=publicaml.ScreeningUnavailable()) as provider:
            await self.send(bot.BUTTON_AML, kind="group")
            self.assertEqual(self.telegram.sent, [])
            await self.send(bot.BUTTON_AML, user=201)
            await self.send(ADDRESS, user=201)
            await self.telegram.await_message("Сервис AML временно недоступен")
            provider.assert_awaited_once()
        with patch.object(bot, "check_tron_address", return_value=publicaml.Screening(WHEN)):
            await self.send(bot.BUTTON_AML, user=202)
            await self.send(ADDRESS, user=202)
            await self.telegram.await_message("недостаточно данных")
        with patch.dict(os.environ, {"PUBLICAML_ENABLED": "0"}), patch.object(bot, "check_tron_address") as provider:
            await self.send(bot.BUTTON_AML, user=203)
            await self.send(ADDRESS, user=203)
            await self.telegram.await_message("Проверка AML пока недоступна")
            provider.assert_not_called()
