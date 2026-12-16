"""Isolated test purchases, without payment or blockchain integration."""

import json
from uuid import uuid4

DETAILS = {"СБП": "TEST-SBP", "Карта РФ": "TEST-RU-CARD", "Карта Мир": "TEST-MIR"}
STEPS = {
    "payment": ("Ожидает тестовой оплаты", "Я оплатил (тест)", "paid", "receipt"),
    "receipt": ("Ожидает тестового чека", "Отправить тестовый чек", "receipt", "review"),
    "review": ("Тестовый чек получен, ожидает проверки", "Подтвердить оплату (тест)", "approve", "sending"),
    "sending": ("Тестовая оплата подтверждена. Подготовка к отправке", "Подтвердить отправку (тест)", "deliver", "done"),
    "done": ("Тестовая заявка выполнена", None, None, None),
}


def init_demo(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS demo_buy_orders (
            id TEXT PRIMARY KEY,
            owner INTEGER NOT NULL,
            request_id TEXT NOT NULL,
            stage TEXT NOT NULL,
            data TEXT NOT NULL,
            UNIQUE(owner, request_id)
        )
    """)


def _screen(order_id, stage, data):
    status, label, action, _ = STEPS[stage]
    return {
        "id": order_id, "test": True, "stage": stage, "status": status, "next_label": label,
        "action": action, "details": DETAILS[data["payment_method"]], **data,
    }


def create_demo(conn, owner, request_id, data):
    if data["payment_method"] not in DETAILS:
        raise ValueError("Способ оплаты недоступен для теста.")
    request_id = request_id or uuid4().hex
    conn.execute(
        """INSERT INTO demo_buy_orders(id, owner, request_id, stage, data) VALUES (?, ?, ?, 'payment', ?)
           ON CONFLICT(owner, request_id) DO NOTHING""",
        (uuid4().hex, owner, request_id, json.dumps(data, sort_keys=True)),
    )
    order_id, stage, stored = conn.execute(
        "SELECT id, stage, data FROM demo_buy_orders WHERE owner = ? AND request_id = ?", (owner, request_id),
    ).fetchone()
    if json.loads(stored) != data:
        raise ValueError("Параметры изменились. Подтвердите новый расчёт.")
    return _screen(order_id, stage, data)


def advance_demo(conn, owner, order_id, action):
    row = conn.execute(
        "SELECT stage, data FROM demo_buy_orders WHERE owner = ? AND id = ?", (owner, order_id),
    ).fetchone()
    if not row:
        raise LookupError("Тестовая заявка не найдена.")
    stage, data = row
    if action == STEPS[stage][2]:
        next_stage = STEPS[stage][3]
        conn.execute(
            "UPDATE demo_buy_orders SET stage = ? WHERE owner = ? AND id = ? AND stage = ?",
            (next_stage, owner, order_id, stage),
        )
        stage = conn.execute(
            "SELECT stage FROM demo_buy_orders WHERE owner = ? AND id = ?", (owner, order_id),
        ).fetchone()[0]
    return _screen(order_id, stage, json.loads(data))
