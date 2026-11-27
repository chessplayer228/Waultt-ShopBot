"""Unit tests for bot catalog, storage, and customer/admin flows."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from bot.catalog import CATEGORIES, PRODUCTS, get_product, get_products_by_category
from bot.config import Config
from bot.handlers import BotApp
from bot.storage import (
    ORDER_AWAITING_RECEIPT,
    ORDER_COMPLETED,
    ORDER_PENDING_REVIEW,
    ORDER_REJECTED,
    Storage,
)
from bot.texts import (
    BTN_INFO,
    BTN_MY_ORDERS,
    BTN_SHOP,
    BTN_SUPPORT,
    BTN_TERMS,
    INFO_TEXT,
    TERMS_TEXT,
)


class FakeTelegramClient:
    """In-memory stub recording all Telegram Bot API calls."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._next_msg_id = 100

    def _record(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        self._next_msg_id += 1
        self.calls.append((method, payload))
        return {"message_id": self._next_msg_id, "chat": {"id": payload.get("chat_id")}}

    def send_message(
        self,
        chat_id: int,
        text: str,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str = "HTML",
        reply_to_message_id: int | None = None,
    ) -> dict[str, Any]:
        return self._record(
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": text,
                "reply_markup": reply_markup,
                "parse_mode": parse_mode,
                "reply_to_message_id": reply_to_message_id,
            },
        )

    def edit_message_text(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str = "HTML",
    ) -> dict[str, Any]:
        return self._record(
            "editMessageText",
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text,
                "reply_markup": reply_markup,
            },
        )

    def send_photo(
        self,
        chat_id: int,
        photo_file_id: str,
        caption: str | None = None,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str = "HTML",
    ) -> dict[str, Any]:
        return self._record(
            "sendPhoto",
            {
                "chat_id": chat_id,
                "photo": photo_file_id,
                "caption": caption,
                "reply_markup": reply_markup,
            },
        )

    def send_document(
        self,
        chat_id: int,
        document_file_id: str,
        caption: str | None = None,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str = "HTML",
    ) -> dict[str, Any]:
        return self._record(
            "sendDocument",
            {
                "chat_id": chat_id,
                "document": document_file_id,
                "caption": caption,
                "reply_markup": reply_markup,
            },
        )

    def copy_message(
        self,
        chat_id: int,
        from_chat_id: int,
        message_id: int,
        caption: str | None = None,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str = "HTML",
    ) -> dict[str, Any]:
        return self._record(
            "copyMessage",
            {
                "chat_id": chat_id,
                "from_chat_id": from_chat_id,
                "message_id": message_id,
                "caption": caption,
                "reply_markup": reply_markup,
            },
        )

    def answer_callback_query(
        self,
        callback_query_id: str,
        text: str | None = None,
        show_alert: bool = False,
    ) -> bool:
        self.calls.append(
            (
                "answerCallbackQuery",
                {
                    "callback_query_id": callback_query_id,
                    "text": text,
                    "show_alert": show_alert,
                },
            )
        )
        return True


def make_message_update(
    user_id: int,
    text: str | None = None,
    username: str = "buyer",
    full_name: str = "Alihan",
    message_id: int = 1,
    photo_id: str | None = None,
    reply_to_message_id: int | None = None,
) -> dict[str, Any]:
    msg: dict[str, Any] = {
        "message_id": message_id,
        "from": {
            "id": user_id,
            "is_bot": False,
            "first_name": full_name,
            "username": username,
        },
        "chat": {"id": user_id, "type": "private"},
    }
    if text is not None:
        msg["text"] = text
    if photo_id is not None:
        msg["photo"] = [{"file_id": photo_id}]
    if reply_to_message_id is not None:
        msg["reply_to_message"] = {"message_id": reply_to_message_id}
    return {"update_id": 1, "message": msg}


def make_callback_update(
    user_id: int,
    data: str,
    message_id: int = 50,
    username: str = "buyer",
) -> dict[str, Any]:
    return {
        "update_id": 2,
        "callback_query": {
            "id": "cb_1",
            "from": {
                "id": user_id,
                "is_bot": False,
                "first_name": "Alihan",
                "username": username,
            },
            "message": {"message_id": message_id, "chat": {"id": user_id, "type": "private"}},
            "data": data,
        },
    }


class TestBotShop(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        db_file = str(Path(self.tmpdir.name) / "test.db")
        self.config = Config(
            bot_token="123:test",
            admin_id=999,
            kaspi_details="Kaspi Gold: +7 777 111 22 33",
            db_path=db_file,
        )
        self.storage = Storage(db_file)
        self.api = FakeTelegramClient()
        self.app = BotApp(self.config, self.storage, self.api)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_catalog_contains_required_categories_and_prices(self) -> None:
        cat_ids = {c.id for c in CATEGORIES}
        self.assertEqual(cat_ids, {"chatgpt", "gemini", "claude", "spotify"})

        self.assertEqual(get_product("gemini_ai_plus_6m").price_kzt, 2890)
        self.assertEqual(get_product("chatgpt_plus_1m").price_kzt, 7380)
        self.assertEqual(get_product("chatgpt_upi").price_kzt, 3475)
        self.assertEqual(get_product("spotify_3m").price_kzt, 1740)
        self.assertEqual(len(PRODUCTS), 4)
        self.assertEqual(len(get_products_by_category("claude")), 0)

    def test_info_and_terms_texts(self) -> None:
        self.app.handle_update(make_message_update(101, BTN_INFO))
        self.assertEqual(self.api.calls[-1][1]["text"], INFO_TEXT)
        self.assertIn("Перевод на карту проверяется администратором вручную", INFO_TEXT)

        self.app.handle_update(make_message_update(101, BTN_TERMS))
        self.assertEqual(self.api.calls[-1][1]["text"], TERMS_TEXT)
        self.assertIn("не несёт ответственности за товар после его получения", TERMS_TEXT)

    def test_full_purchase_receipt_and_admin_delivery_flow(self) -> None:
        buyer_id = 101
        admin_id = 999

        # Open shop -> select ChatGPT -> select ChatGPT UPI -> Buy
        self.app.handle_update(make_message_update(buyer_id, BTN_SHOP))
        self.app.handle_update(make_callback_update(buyer_id, "cat:chatgpt"))
        self.app.handle_update(make_callback_update(buyer_id, "prod:chatgpt_upi"))
        self.app.handle_update(make_callback_update(buyer_id, "buy:chatgpt_upi:kaspi"))

        order = self.storage.get_latest_awaiting_order(buyer_id)
        self.assertIsNotNone(order)
        assert order is not None
        self.assertEqual(order.status, ORDER_AWAITING_RECEIPT)
        self.assertEqual(order.price_kzt, 3475)

        # Buyer sends receipt photo
        self.api.calls.clear()
        self.app.handle_update(make_message_update(buyer_id, photo_id="photo_file_123"))

        updated = self.storage.get_order(order.id)
        assert updated is not None
        self.assertEqual(updated.status, ORDER_PENDING_REVIEW)
        self.assertEqual(updated.receipt_file_id, "photo_file_123")

        admin_photo_calls = [
            c for c in self.api.calls if c[0] == "sendPhoto" and c[1]["chat_id"] == admin_id
        ]
        self.assertEqual(len(admin_photo_calls), 1)
        self.assertIn(f"#{order.id}", admin_photo_calls[0][1]["caption"])

        # Admin clicks "Выдать товар" and sends credentials
        self.api.calls.clear()
        self.app.handle_update(make_callback_update(admin_id, f"adm:deliver:{order.id}", username="admin"))
        self.app.handle_update(
            make_message_update(admin_id, "login: test@mail.com / pass: 12345", username="admin")
        )

        completed = self.storage.get_order(order.id)
        assert completed is not None
        self.assertEqual(completed.status, ORDER_COMPLETED)
        self.assertEqual(completed.delivery_text, "login: test@mail.com / pass: 12345")

        buyer_msgs = [
            c[1]["text"]
            for c in self.api.calls
            if c[0] == "sendMessage" and c[1]["chat_id"] == buyer_id
        ]
        self.assertTrue(any("login: test@mail.com / pass: 12345" in m for m in buyer_msgs))

    def test_support_forward_and_admin_native_reply(self) -> None:
        buyer_id = 202
        admin_id = 999

        self.app.handle_update(make_message_update(buyer_id, BTN_SUPPORT))
        self.api.calls.clear()
        self.app.handle_update(make_message_update(buyer_id, "Здравствуйте, как оплатить?"))

        forwarded = [
            c for c in self.api.calls if c[0] == "sendMessage" and c[1]["chat_id"] == admin_id
        ]
        self.assertEqual(len(forwarded), 1)
        admin_msg_id = self.api._next_msg_id - 1  # message_id of message sent to admin

        # Admin replies directly using Telegram Reply to that forwarded message
        self.api.calls.clear()
        self.app.handle_update(
            make_message_update(
                admin_id,
                "Переведите на Kaspi и отправьте чек.",
                username="admin",
                reply_to_message_id=admin_msg_id,
            )
        )

        buyer_replies = [
            c[1]["text"]
            for c in self.api.calls
            if c[0] == "sendMessage" and c[1]["chat_id"] == buyer_id
        ]
        self.assertEqual(len(buyer_replies), 1)
        self.assertIn("Переведите на Kaspi и отправьте чек.", buyer_replies[0])

    def test_admin_reject_and_non_admin_blocked(self) -> None:
        buyer_id = 303
        admin_id = 999

        self.app.handle_update(make_message_update(buyer_id, BTN_SHOP))
        self.app.handle_update(make_callback_update(buyer_id, "buy:spotify_3m:kaspi"))
        order = self.storage.get_latest_awaiting_order(buyer_id)
        assert order is not None

        # Non-admin cannot trigger adm:deliver
        self.api.calls.clear()
        self.app.handle_update(make_callback_update(buyer_id, f"adm:deliver:{order.id}"))
        self.assertEqual(self.storage.get_order(order.id).status, ORDER_AWAITING_RECEIPT)

        # Admin rejects via /reject command
        self.app.handle_update(
            make_message_update(admin_id, f"/reject {order.id} Не найден перевод", username="admin")
        )
        rejected = self.storage.get_order(order.id)
        assert rejected is not None
        self.assertEqual(rejected.status, ORDER_REJECTED)
        self.assertEqual(rejected.admin_note, "Не найден перевод")

        # User sees order in "Мои заказы"
        self.api.calls.clear()
        self.app.handle_update(make_message_update(buyer_id, BTN_MY_ORDERS))
        self.assertIn("Spotify — 3 месяца", self.api.calls[-1][1]["text"])


if __name__ == "__main__":
    unittest.main()
