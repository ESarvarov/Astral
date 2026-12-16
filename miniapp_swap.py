"""Private Mini App sessions for the bot's offline Swap simulator."""
import json
from dataclasses import asdict
from decimal import Decimal
from uuid import uuid4

import account_preferences as preferences
from swap_flow import Quote, Settlement, SwapDraft
from swap_test_adapter import DESTINATION, FixtureOrder, TestSwapAdapter


def init_sessions(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS miniapp_swap(owner INTEGER PRIMARY KEY, revision TEXT, state TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS miniapp_demo_numbers(id INTEGER PRIMARY KEY AUTOINCREMENT)")


def read_quote(values):
    return Quote(**{**values, **{key: Decimal(values[key]) for key in ("send", "receive", "rate")}})


def restore(state):
    draft, adapter = SwapDraft(), TestSwapAdapter()
    if state:
        data = json.loads(state)
        fields = data["draft"]
        if fields["amount"] is not None:
            fields["amount"] = Decimal(fields["amount"])
        if fields["quote"]:
            fields["quote"] = read_quote(fields["quote"])
        if fields["settlement"]:
            fields["settlement"] = Settlement(**fields["settlement"])
        vars(draft).update(fields)
        if draft.order:
            row = data["order"]
            row["quote"] = read_quote(row["quote"])
            if row["observed"] is not None:
                row["observed"] = Decimal(row["observed"])
            adapter.orders[draft.order[0]] = FixtureOrder(**row)
    return draft, adapter


class StaleScreen(ValueError):
    pass


def swap_screen(conn, owner, action, revision="", value=""):
    conn.execute("BEGIN IMMEDIATE")
    row = conn.execute("SELECT revision,state FROM miniapp_swap WHERE owner=?", (owner,)).fetchone()
    if action != "open" and (not row or revision != row[0]):
        raise StaleScreen("Экран изменился. Откройте актуальный шаг.")
    draft, adapter = restore(row[1] if row else None)
    previous_order = draft.order
    message = ""
    if action == "open":
        draft.paused = False
    elif action == "favorite" and draft.stage == "address":
        route = draft.route()
        favorites = preferences.favorite_addresses(conn, owner, route.target, route.target_network)
        favorite = next((f for f in favorites if str(f["id"]) == value), None)
        if not favorite:
            raise ValueError("Сохранённый адрес недоступен.")
        draft.enter(adapter, favorite["address"], owner)
    elif action == "save_favorite" and draft.stage == "verify":
        route = draft.route()
        preferences.save_favorite(conn, owner, route.target, route.target_network, draft.address)
        message = "Адрес сохранён в избранном."
    elif action == "enter":
        draft.enter(adapter, value.strip(), owner)
    elif action == "demonew" and draft.stage in ("completed", "manual"):
        draft = SwapDraft()
    elif action in ("demoout", "demoin", "demomismatch"):
        adapter.simulate(owner, draft.order, draft.stage, action)
        draft.refresh(adapter, owner)
    elif action == "orders" and draft.order:
        draft.refresh(adapter, owner)
    else:
        message = draft.select(adapter, action, owner) or ""
    if draft.order and not previous_order:
        local_id, address, memo = draft.order
        number = conn.execute("INSERT INTO miniapp_demo_numbers DEFAULT VALUES").lastrowid
        order = adapter.orders.pop(local_id)
        adapter.orders[number] = order
        draft.order = (number, address, memo)
    text, actions = draft.screen(adapter)
    if draft.stage == "checking":
        actions += [("Тест: подтвердить поступление", "demoin"), ("Тест: несовпадение суммы", "demomismatch")]
    elif draft.stage == "processing":
        actions += [("Тест: подтвердить выплату", "demoout")]
    elif draft.stage in ("completed", "manual"):
        actions.append(("Новый тест Swap", "demonew"))
    token = uuid4().hex
    fields = dict(vars(draft), quote=asdict(draft.quote) if draft.quote else None,
                  settlement=asdict(draft.settlement) if draft.settlement else None)
    state = json.dumps({"draft": fields, "order": asdict(adapter.orders[draft.order[0]]) if draft.order else None}, default=str)
    conn.execute("INSERT OR REPLACE INTO miniapp_swap VALUES (?,?,?)", (owner, token, state))
    favorites = []
    if draft.stage == "address":
        route = draft.route()
        favorites = preferences.favorite_addresses(conn, owner, route.target, route.target_network)
    if draft.stage == "verify":
        actions.insert(1, ("⭐ Сохранить в избранное", "save_favorite"))
    return dict(stage=draft.stage, depth=len(draft.selection), text=text, actions=actions,
                revision=token, note=message, favorites=favorites, example=DESTINATION if draft.stage == "address" else "")
