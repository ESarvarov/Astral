"""Offline-only Swap fixture. Contains no real addresses, credentials or network calls."""
import re
from dataclasses import dataclass
from decimal import Decimal
from swap_flow import Quote, Route, Settlement

ROUTE = Route("TEST-A", "TEST-NET-A", "TEST-B", "TEST-NET-B")
RATE = Decimal("2")
MIN_SEND = Decimal("1")
MAX_SEND = Decimal("100")
PRECISION = Decimal("0.01")
INCOMING_CONFIRMATIONS = 2
OUTGOING_CONFIRMATIONS = 3
DESTINATION = "TEST-DESTINATION-B"
DEPOSIT = "TEST-DEPOSIT-A"
MEMO = "TEST-MEMO-1"


@dataclass
class FixtureOrder:
    owner: int
    quote: Quote
    reported: bool = False
    observed: Decimal | None = None
    incoming_confirmations: int = 0
    outgoing_confirmations: int = 0
    outgoing_hash: str = ""
    supplied_hash: str = ""


class TestSwapAdapter:
    enabled = True
    rate = RATE
    quote_revision = 1
    deposit_available = True

    def __init__(self):
        self.orders = {}

    def routes(self):
        return (ROUTE,) if self.enabled else ()

    def reverse_supported(self, route):
        return route in self.routes()

    def quote(self, route, direction, amount):
        if route not in self.routes():
            raise ValueError("Тестовый маршрут недоступен.")
        if not amount.is_finite() or amount < PRECISION or amount > MAX_SEND * max(self.rate, 1):
            raise ValueError("Сумма вне тестового диапазона.")
        send = amount if direction == "send" else amount / self.rate
        receive = amount * self.rate if direction == "send" else amount
        if not MIN_SEND <= send <= MAX_SEND or any(x != x.quantize(PRECISION) for x in (send, receive)):
            raise ValueError("Тестовые пределы 1–100 TEST-A, до двух знаков после запятой.")
        return Quote(send, receive, self.rate, "тестовая комиссия 0", "0 TEST-A", f"fixture-{self.quote_revision}")

    def valid_address(self, route, text):
        return route == ROUTE and text == DESTINATION

    def create_order(self, owner, route, quote, address):
        if not self.deposit_available or not self.valid_address(route, address):
            return None
        number = len(self.orders) + 1
        self.orders[number] = FixtureOrder(owner, quote)
        return number, DEPOSIT, MEMO

    def _order(self, owner, order):
        row = self.orders.get(order[0])
        if not row or row.owner != owner:
            raise ValueError("Заявка не найдена.")
        return row

    def report_sent(self, owner, order):
        self._order(owner, order).reported = True

    def submit_tx_hash(self, owner, order, value):
        row = self._order(owner, order)
        if not re.fullmatch(r"[0-9A-Fa-f]{64}", value):
            raise ValueError("Введите TX Hash из 64 символов: цифры 0–9 и латинские буквы A–F, без префикса 0x.")
        row.supplied_hash = value

    def order_status(self, owner, order):
        row = self._order(owner, order)
        found = row.observed is not None
        if not found or row.incoming_confirmations < INCOMING_CONFIRMATIONS:
            return Settlement("checking", incoming_found=found)
        if row.observed != row.quote.send:
            return Settlement("manual", incoming_found=True, note="Тестовая сумма не совпала с заявкой.")
        if row.outgoing_hash and row.outgoing_confirmations >= OUTGOING_CONFIRMATIONS:
            return Settlement("completed", True, row.outgoing_hash)
        return Settlement("processing", True, row.outgoing_hash, note="Ждём подтверждения тестовой выплаты.")

    def simulate(self, owner, order, stage, action):
        if not order:
            raise ValueError("Тестовая заявка не найдена.")
        row = self._order(owner, order)
        if stage == "checking" and action in ("demoin", "demomismatch"):
            amount = row.quote.send
            if action == "demomismatch":
                amount += PRECISION
            self.observe_incoming(order[0], amount, INCOMING_CONFIRMATIONS)
        elif stage == "processing" and action == "demoout":
            self.observe_outgoing(order[0], f"TEST-OUT-{order[0]}", OUTGOING_CONFIRMATIONS)
        else:
            raise ValueError("Тестовое действие сейчас недоступно.")

    def observe_incoming(self, number, amount, confirmations):
        row = self.orders[number]
        row.observed = amount
        row.incoming_confirmations = confirmations

    def observe_outgoing(self, number, tx_hash, confirmations):
        row = self.orders[number]
        row.outgoing_hash = tx_hash
        row.outgoing_confirmations = confirmations
