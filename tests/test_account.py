import hmac
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

import bot
import miniapp_server


class AccountTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for override in (
            patch.object(bot, "DB_PATH", str(Path(tmp.name) / "account.sqlite")),
            patch.dict(os.environ, {"BOT_TOKEN": "123:account-test"}),
        ):
            override.start()
            self.addCleanup(override.stop)
        connect = bot.sqlite3.connect

        def connect_test_db(*args, **kwargs):
            connection = connect(*args, **kwargs, check_same_thread=False)
            self.addCleanup(connection.close)
            return connection

        override = patch.object(bot.sqlite3, "connect", side_effect=connect_test_db)
        override.start()
        self.addCleanup(override.stop)
        bot.init_db()
        self.closed = self.order(101, bot.STATUS_DONE)
        self.active = self.order(101, bot.STATUS_PENDING)
        self.foreign = self.order(202, bot.STATUS_DONE)
        self.send = AsyncMock()
        self.query = SimpleNamespace(data=None, answer=AsyncMock(), edit_message_text=self.send)
        self.update = SimpleNamespace(
            callback_query=self.query, effective_user=SimpleNamespace(id=101),
            effective_chat=SimpleNamespace(id=101, type="private"), message=None,
            effective_message=SimpleNamespace(reply_text=self.send),
        )
        self.context = SimpleNamespace(user_data={})

    def order(self, owner, status):
        bot.register_user(owner)
        order_id = bot.save_order(owner, "RUB", "BTC", 100, 10000, 0.01, "", order_type="buy")
        bot.update_order_status(order_id, status)
        return order_id

    async def press(self, callback):
        self.query.data = callback
        return await bot.cabinet_callback(self.update, self.context)

    async def test_wallet_and_terms_return_paths(self):
        await self.press("cab:wallet")
        self.assertIn(bot.WALLET_UNAVAILABLE, self.send.await_args.args[0])
        await self.press("cab:wallet_withdraw")
        self.assertIn("Как использовать криптовалюту", self.send.await_args.args[0])
        for branch, reason in (("internal", bot.WITHDRAWAL_INTERNAL_UNAVAILABLE),
                               ("external", bot.WITHDRAWAL_EXTERNAL_UNAVAILABLE)):
            with patch.object(bot, "save_order") as save:
                await self.press("cab:wallet_" + branch)
                self.assertIn(reason, self.send.await_args.args[0])
                save.assert_not_called()
        await self.press("cab:terms")
        self.assertIn("1%", self.send.await_args.args[0])
        self.assertIn("пока не настроены", self.send.await_args.args[0])

    async def test_order_filters_and_closed_search(self):
        await self.press("cab:active:0")
        buttons = self.send.await_args.kwargs["reply_markup"].inline_keyboard
        self.assertIn(f"cab:order:{self.active}", [b.callback_data for row in buttons for b in row])
        await self.press("cab:closed:0")
        buttons = self.send.await_args.kwargs["reply_markup"].inline_keyboard
        links = [b.callback_data for row in buttons for b in row]
        self.assertIn(f"cab:order:{self.closed}", links)
        self.assertNotIn(f"cab:order:{self.foreign}", links)
        self.assertEqual(await self.press("cab:find"), bot.ACCOUNT_SEARCH)
        self.update.message = SimpleNamespace(text="bad", reply_text=self.send)
        self.assertEqual(await bot.closed_order_search(self.update, self.context), bot.ACCOUNT_SEARCH)
        for number in (self.active, self.foreign):
            self.update.message.text = str(number)
            await bot.closed_order_search(self.update, self.context)
            self.assertIn("не найдена", self.send.await_args.args[0])
        self.update.message.text = f"#{self.closed}"
        await bot.closed_order_search(self.update, self.context)
        self.assertIn(f"Заявка №{self.closed}", self.send.await_args.args[0])

    def signed_headers(self, owner=101):
        data = {"auth_date": str(int(time.time())), "user": json.dumps({"id": owner})}
        signature_data = chr(10).join(f"{key}={value}" for key, value in sorted(data.items()))
        secret = hmac.digest(b"WebAppData", os.environ["BOT_TOKEN"].encode(), "sha256")
        data["hash"] = hmac.digest(secret, signature_data.encode(), "sha256").hex()
        return {"X-Telegram-Init-Data": urlencode(data)}

    def test_miniapp_closed_lookup_checks_signature_owner_and_status(self):
        headers = self.signed_headers()
        client = TestClient(miniapp_server.app)
        self.assertEqual(client.get("/api/my_orders").status_code, 401)
        for number, expected in ((self.active, []), (self.foreign, []), (self.closed, [self.closed])):
            response = client.get("/api/my_orders", params={"group": "closed", "order_id": number},
                                  headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual([row["id"] for row in response.json()["orders"]], expected)
        self.assertEqual(client.get("/api/my_orders", params={"order_id": self.active},
                                    headers=headers).status_code, 400)

    def test_shared_favorites_and_notification_settings(self):
        import account_preferences as preferences

        client = TestClient(miniapp_server.app)
        url = "/api/account/preferences"
        owner = self.signed_headers()
        stranger = self.signed_headers(202)
        saved = client.post(url, headers=owner, json={
            "action": "add", "asset": "USDT", "network": "TRC20",
            "address": "TQKoDq5aCrWAciiNtete5pDYVN38i4qFN1",
        })
        self.assertEqual(saved.status_code, 200, saved.text)
        favorite = saved.json()["favorites"][0]
        self.assertEqual(bot.account_preferences_call(preferences.favorite_addresses, 101, "USDT", "TRC20"),
                         [favorite])
        self.assertEqual(client.post(url, headers=owner, json={
            "action": "list", "asset": "BTC", "network": "Bitcoin",
        }).json()["favorites"], [])
        self.assertEqual(client.post(url, headers=stranger, json={
            "action": "delete", "favorite_id": favorite["id"],
        }).json()["favorites"], [])
        self.assertEqual(client.post(url, headers=owner, json={"action": "list"}).json()["favorites"], [favorite])
        client.post(url, headers=owner, json={"action": "sound", "sound": False})
        self.assertFalse(bot.account_preferences_call(preferences.notification_sound, 101))
        self.assertTrue(bot.account_preferences_call(preferences.notification_sound, 202))

    def test_miniapp_swap_saved_address_stays_at_confirmation(self):
        from miniapp_swap import init_sessions
        from swap_test_adapter import DESTINATION, ROUTE

        with bot.get_conn() as conn:
            init_sessions(conn)
        client = TestClient(miniapp_server.app)
        headers = self.signed_headers()
        favorite = client.post("/api/account/preferences", headers=headers, json={
            "action": "add", "asset": ROUTE.target, "network": ROUTE.target_network, "address": DESTINATION,
        }).json()["favorites"][0]
        screen = {"revision": ""}

        def step(action, value=""):
            nonlocal screen
            response = client.post("/api/swap/step", headers=headers, json={
                "action": action, "value": value, "revision": screen["revision"],
            })
            self.assertEqual(response.status_code, 200, response.text)
            screen = response.json()

        for action in ("open", "pick0", "pick0", "pick0", "pick0", "send"):
            step(action)
        step("enter", "10")
        step("confirm")
        self.assertEqual(screen["stage"], "address")
        self.assertEqual(screen["favorites"], [favorite])
        step("favorite", str(favorite["id"]))
        self.assertEqual(screen["stage"], "verify")
        self.assertIn(DESTINATION, screen["text"])
        step("network")
        self.assertEqual(screen["stage"], "route")

    def test_miniapp_demo_purchase_available_to_every_owner(self):
        client = TestClient(miniapp_server.app)
        owner = self.signed_headers(101)
        other_user = self.signed_headers(202)
        client_user = self.signed_headers(303)
        amount = {"currency":"USDT", "network":"TRC20", "amount_mode":"fiat", "amount":500}
        with patch.object(miniapp_server, "get_effective_exchange_rates", return_value={"USDT":1, "RUB":0.01}):
            quote = client.post("/api/buy/quote", json=amount).json()
            address = {"network":"TRC20", "wallet":"TQKoDq5aCrWAciiNtete5pDYVN38i4qFN1"}
            self.assertEqual(client.post("/api/buy/address", json=address).status_code, 200)
            payload = {**amount, **address, "quoted_rate":quote["rate"], "payment_method":"Карта РФ",
                       "demo_request_id":"a" * 32}
            another = client.post("/api/buy/orders", headers=client_user, json=payload)
            self.assertEqual(another.status_code, 200)
            self.assertTrue(another.json()["test"])
            response = client.post("/api/buy/orders", headers=owner, json=payload)
            self.assertEqual(response.status_code, 200, response.text)
            demo = response.json()
            self.assertEqual(demo["details"], "TEST-RU-CARD")
            self.assertTrue(demo["test"])
            self.assertEqual(client.post("/api/buy/orders", headers=owner, json=payload).json()["id"], demo["id"])
            url = "/api/buy/demo/" + demo["id"]
            self.assertEqual(client.post(url, headers=other_user, json={"action":"paid"}).status_code, 404)
            self.assertEqual(client.post(url, headers=client_user, json={"action":"paid"}).status_code, 404)
            with patch.object(miniapp_server, "is_user_blocked", return_value=True):
                self.assertEqual(client.post(url, headers=owner, json={"action":"paid"}).status_code, 403)
            self.assertEqual(client.post(url, headers=owner, json={"action":"deliver"}).json()["stage"], "payment")
            for action, expected in (("paid", "receipt"), ("receipt", "review"),
                                     ("approve", "sending"), ("deliver", "done")):
                for _ in range(2):
                    self.assertEqual(client.post(url, headers=owner, json={"action":action}).json()["stage"], expected)
            self.assertEqual(len(bot.get_user_orders(101)), 2)
