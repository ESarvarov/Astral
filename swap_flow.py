from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from wallet_address import valid_wallet_address


@dataclass(frozen=True)
class Route:
    source: str
    source_network: str
    target: str
    target_network: str

    def labels(self):
        return self.source, self.source_network, self.target, self.target_network


@dataclass(frozen=True)
class Quote:
    send: Decimal
    receive: Decimal
    rate: Decimal
    fees: str
    network_fee: str = ""
    reference: str = ""


@dataclass(frozen=True)
class Settlement:
    state: str
    incoming_found: bool = False
    outgoing_hash: str = ""
    outgoing_url: str = ""
    note: str = ""


class SwapDraft:
    titles = (
        "Какую криптовалюту хотите отдать?",
        "Выберите сеть отправки.",
        "Какую криптовалюту хотите получить?",
        "Выберите сеть получения.",
    )

    @staticmethod
    def _valid_destination(adapter, route, address):
        if route.target_network.startswith("TEST-NET-"):
            return adapter.valid_address(route, address)
        return valid_wallet_address(address, route.target_network) and adapter.valid_address(route, address)

    def __init__(self):
        self.selection = []
        self.stage = "route"
        self.direction = None
        self.amount = None
        self.quote = None
        self.address = None
        self.order = None
        self.settlement = None
        self.paused = False

    def options(self, adapter):
        depth = len(self.selection)
        return tuple(dict.fromkeys(
            route.labels()[depth] for route in adapter.routes()
            if route.labels()[:depth] == tuple(self.selection)
        ))

    def route(self):
        return Route(*self.selection)

    def back(self):
        if self.stage == "route":
            if self.selection:
                self.selection.pop()
            else:
                self.paused = True
        elif self.stage == "mode":
            self.stage = "route"
            self.selection.pop()
        else:
            self.stage = {"amount":"mode", "quote":"amount", "address":"quote",
                          "verify":"address", "final":"verify"}.get(self.stage, self.stage)

    def select(self, adapter, action, owner):
        if action == "menu":
            self.paused = True
            return
        if action == "back" and self.stage == "tx_hash":
            self.stage = "checking"
        elif action == "back":
            self.back()
        elif action in ("direction", "network", "amount", "address"):
            allowed = {"quote": {"direction","amount"}, "address":{"network"},
                       "verify":{"network","address"}, "final":{"direction","amount","address"}}
            if action not in allowed.get(self.stage, ()):
                raise ValueError("Кнопка устарела.")
            self.quote = None if action != "address" else self.quote
            if action in ("direction", "network"):
                self.selection = [] if action == "direction" else self.selection[:3]
                self.address = None
                self.stage = "route"
            else:
                self.stage = "mode" if action == "amount" else "address"
        elif self.stage == "route" and action.startswith("pick"):
            options = self.options(adapter)
            index = int(action[4:])
            if not 0 <= index < len(options):
                raise ValueError("Направление сейчас недоступно.")
            self.selection.append(options[index])
            if len(self.selection) == 4:
                self.stage = "mode"
        elif self.stage == "mode" and action in ("send", "receive"):
            if action == "receive" and not adapter.reverse_supported(self.route()):
                raise ValueError("Обратный расчёт для направления недоступен.")
            self.direction = action
            self.stage = "amount"
        elif action == "confirm" and self.stage in ("quote", "final"):
            route = self.route()
            if route not in adapter.routes():
                raise ValueError("Направление сейчас недоступно.")
            current = adapter.quote(route, self.direction, self.amount)
            if current != self.quote:
                self.quote = current
                self.stage = "quote"
                return "Условия изменились. Подтвердите новый расчёт."
            if self.stage == "quote":
                self.stage = "address"
            else:
                if not self._valid_destination(adapter, route, self.address or ''):
                    self.stage = 'address'
                    return 'Проверьте адрес и отправьте его снова.'
                order = adapter.create_order(owner, route, current, self.address)
                if not order:
                    raise ValueError("Ошибка: реквизиты для отправки не выдались.")
                self.order = order
                self.stage = "deposit"
        elif self.stage == "verify" and action == "confirm":
            self.stage = "final"
        elif action == "status" and self.stage in ("checking", "processing", "completed", "manual"):
            self.refresh(adapter, owner)
        elif action == "tx_hash" and self.stage == "checking" and not (
            self.settlement and self.settlement.incoming_found
        ):
            self.stage = "tx_hash"
        elif self.stage == "deposit" and action == "sent":
            adapter.report_sent(owner, self.order)
            self.stage = "checking"
        else:
            raise ValueError("Кнопка устарела.")

    def refresh(self, adapter, owner):
        settlement = adapter.order_status(owner, self.order)
        if settlement.state not in ("checking", "processing", "completed", "manual"):
            raise ValueError("Статус заявки сейчас недоступен.")
        self.settlement = settlement
        self.stage = settlement.state

    def enter(self, adapter, text, owner=None):
        if self.stage == "amount":
            try:
                amount = Decimal(text.replace(",", "."))
                if not amount.is_finite() or amount <= 0:
                    raise InvalidOperation
            except InvalidOperation:
                raise ValueError("Введите корректную положительную сумму.") from None
            self.quote = adapter.quote(self.route(), self.direction, amount)
            self.amount = amount
            self.stage = "quote"
        elif self.stage == "address":
            if not self._valid_destination(adapter, self.route(), text):
                raise ValueError("Проверьте адрес и отправьте его снова.")
            self.address = text
            self.stage = "verify"
        elif self.stage == "tx_hash":
            adapter.submit_tx_hash(owner, self.order, text.strip())
            self.refresh(adapter, owner)
        else:
            raise ValueError("Выберите действие на экране Swap.")

    def screen(self, adapter):
        stage = self.stage
        back = [("Назад", "back"), ("В меню", "menu")]
        if stage == "route":
            depth = len(self.selection)
            return self.titles[depth], [(value, f"pick{i}") for i, value in enumerate(self.options(adapter))] + back
        if stage == "mode":
            return "Какую сумму хотите указать?", [("Сумму, которую отдаю","send"),
                   ("Сумму, которую хочу получить","receive")] + back
        if stage == "amount":
            route = self.route()
            asset = route.source if self.direction == "send" else route.target
            return f"Введите сумму в {asset}.", back
        if stage in ("quote", "final"):
            route, quote = self.route(), self.quote
            output = (f"Отдаёте: {quote.send} {route.source}. Сеть: {route.source_network}.\n"
                      f"Получаете: {quote.receive} {route.target}. Сеть: {route.target_network}.\n"
                      f"Курс и комиссии: {quote.rate}, {quote.fees}.")
            if quote.network_fee:
                output += f"\nКомиссия сети: {quote.network_fee}."
            buttons = [("Изменить сумму","amount"),("Изменить направление","direction")]
            if stage == "final":
                return f"Проверьте данные перед созданием Swap-заявки:\n{output}\nАдрес получения: {self.address}", [
                    ("Подтвердить условия и создать заявку","confirm"),("Изменить адрес","address")] + buttons + back
            return f"Проверьте условия Swap:\n{output}\nПодтвердите расчёт, чтобы продолжить.", [
                ("Подтвердить расчёт","confirm")] + buttons + back
        if stage == "address":
            return f"Укажите адрес кошелька для получения {self.route().target}. Сеть: {self.route().target_network}.", [
                ("Изменить сеть получения","network")] + back
        if stage == "verify":
            return f"Проверьте адрес получения: {self.address}\n{self.route().target}, сеть {self.route().target_network}.", [
                ("Подтвердить адрес","confirm"),("Изменить адрес","address"),("Изменить сеть получения","network")] + back
        if stage == "deposit":
            number, address, memo = self.order
            route = self.route()
            return (f"Заявка №{number} создана.\nК отправке: {self.quote.send} {route.source}. Сеть: {route.source_network}.\n"
                    f"Адрес: {address}" + (f"\nMemo: {memo}" if memo else "")), [
                        ("Я отправил криптовалюту","sent"),("В меню","menu")]
        if stage == "tx_hash":
            return "Отправьте TX Hash из 64 символов (0–9, A–F), без префикса 0x. Сам хеш не подтверждает поступление.", back
        number = self.order[0]
        route = self.route()
        details = self.settlement
        buttons = [("Обновить статус", "status"), ("Мои заявки", "orders"), ("В меню", "menu")]
        if stage == "checking":
            if not details or not details.incoming_found:
                buttons.insert(0, ("Отправить TX Hash", "tx_hash"))
            return f"Проверяем поступление {self.quote.send} {route.source} по заявке №{number}. Сеть: {route.source_network}.", buttons
        if stage == "manual":
            return f"Заявка №{number} на ручной проверке. {details.note}", buttons
        tx = ""
        if details.outgoing_hash:
            tx = f"\nХеш исходящей транзакции: {details.outgoing_hash}"
            if details.outgoing_url:
                tx += f"\n{details.outgoing_url}"
        if stage == "processing":
            return (f"Поступление по заявке №{number} подтверждено. Swap в обработке.\n"
                    f"К получению: {self.quote.receive} {route.target}. Сеть: {route.target_network}. Адрес: {self.address}."
                    f"{tx}\n{details.note}").strip(), buttons
        return (f"Swap-заявка №{number} выполнена.\nОтправлено: {self.quote.send} {route.source}.\n"
                f"Получено: {self.quote.receive} {route.target}. Сеть: {route.target_network}. Адрес: {self.address}.{tx}"), buttons
