"""Update routing and business logic for customer and admin flows."""

from __future__ import annotations

import html
import logging
from typing import Any

from bot.catalog import (
    format_price,
    get_category,
    get_product,
    get_products_by_category,
)
from bot.config import Config
from bot.keyboards import (
    admin_dashboard_keyboard,
    admin_order_actions_keyboard,
    admin_orders_list_keyboard,
    admin_reply_keyboard,
    awaiting_receipt_keyboard,
    cancel_keyboard,
    category_products_keyboard,
    main_menu_keyboard,
    product_detail_keyboard,
    shop_categories_keyboard,
)
from bot.payments import KASPI_METHOD, build_payment_instructions
from bot.storage import (
    ORDER_AWAITING_RECEIPT,
    ORDER_COMPLETED,
    ORDER_PENDING_REVIEW,
    ORDER_REJECTED,
    ORDER_STATUS_LABELS,
    OrderRecord,
    Storage,
    UserRecord,
)
from bot.texts import (
    BTN_CANCEL,
    BTN_INFO,
    BTN_MY_ORDERS,
    BTN_SHOP,
    BTN_SUPPORT,
    BTN_TERMS,
    INFO_TEXT,
    SUPPORT_PROMPT_TEXT,
    TERMS_TEXT,
    WELCOME_TEXT,
)
from bot.tg_api import TelegramAPIError, TelegramClient

logger = logging.getLogger(__name__)

STATE_SUPPORT = "support"
STATE_AWAITING_RECEIPT = "awaiting_receipt"
STATE_ADMIN_DELIVER = "admin_deliver"
STATE_ADMIN_REJECT = "admin_reject"
STATE_ADMIN_REPLY = "admin_reply"


def _format_user_label(user_id: int, username: str | None, full_name: str) -> str:
    safe_name = html.escape(full_name)
    uname = f"@{html.escape(username)}" if username else "без username"
    return f"{safe_name} ({uname}, ID: <code>{user_id}</code>)"


def _extract_receipt(message: dict[str, Any]) -> tuple[str, str] | None:
    """Return (file_id, receipt_type) if message contains a photo or document."""
    photos = message.get("photo")
    if isinstance(photos, list) and photos:
        return photos[-1]["file_id"], "photo"
    document = message.get("document")
    if isinstance(document, dict) and document.get("file_id"):
        return document["file_id"], "document"
    return None


class BotApp:
    """Stateless-per-update handler dispatching Telegram updates against Storage."""

    def __init__(self, config: Config, storage: Storage, api: TelegramClient) -> None:
        self.config = config
        self.storage = storage
        self.api = api

    def is_admin(self, user_id: int) -> bool:
        """Check whether user_id matches configured ADMIN_ID."""
        return self.config.admin_id != 0 and user_id == self.config.admin_id

    def handle_update(self, update: dict[str, Any]) -> None:
        """Dispatch a single Telegram update."""
        if "message" in update:
            self._handle_message(update["message"])
        elif "callback_query" in update:
            self._handle_callback(update["callback_query"])

    def _register_user(self, tg_user: dict[str, Any]) -> UserRecord:
        first = tg_user.get("first_name", "")
        last = tg_user.get("last_name", "")
        full_name = f"{first} {last}".strip() or tg_user.get("username") or "Покупатель"
        return self.storage.upsert_user(
            user_id=int(tg_user["id"]),
            username=tg_user.get("username"),
            full_name=full_name,
        )

    def _handle_message(self, message: dict[str, Any]) -> None:
        chat = message.get("chat", {})
        if chat.get("type") != "private":
            return

        tg_user = message.get("from")
        if not tg_user or tg_user.get("is_bot"):
            return

        user = self._register_user(tg_user)
        user_id = user.user_id
        text = (message.get("text") or "").strip()

        # Universal commands
        if text == "/myid":
            self.api.send_message(
                user_id,
                f"Ваш Telegram ID: <code>{user_id}</code>",
                reply_markup=main_menu_keyboard(),
            )
            return

        if text.startswith("/start"):
            self.storage.set_user_state(user_id, None)
            self.api.send_message(user_id, WELCOME_TEXT, reply_markup=main_menu_keyboard())
            return

        if text == BTN_CANCEL or text == "/cancel":
            self.storage.set_user_state(user_id, None)
            self.api.send_message(
                user_id,
                "Действие отменено. Вы вернулись в главное меню.",
                reply_markup=main_menu_keyboard(),
            )
            return

        # Admin-specific message flows
        if self.is_admin(user_id) and self._handle_admin_message(user, message, text):
            return

        # Main menu buttons always work and exit support/input states cleanly
        if text == BTN_SHOP:
            self.storage.set_user_state(user_id, None)
            self._send_shop_root(user_id)
            return

        if text == BTN_INFO:
            self.storage.set_user_state(user_id, None)
            self.api.send_message(user_id, INFO_TEXT, reply_markup=main_menu_keyboard())
            return

        if text == BTN_TERMS:
            self.storage.set_user_state(user_id, None)
            self.api.send_message(user_id, TERMS_TEXT, reply_markup=main_menu_keyboard())
            return

        if text == BTN_SUPPORT:
            self._enter_support_mode(user_id)
            return

        if text == BTN_MY_ORDERS:
            self.storage.set_user_state(user_id, None)
            self._send_user_orders(user_id)
            return

        # Support mode forwards text/media to admin
        if user.state == STATE_SUPPORT:
            self._forward_support_message(user, message)
            return

        # Receipt upload (explicit state or user's latest awaiting_receipt order)
        receipt = _extract_receipt(message)
        if receipt is not None:
            order_id = (
                user.state_data.get("order_id")
                if user.state == STATE_AWAITING_RECEIPT
                else None
            )
            order = (
                self.storage.get_order(int(order_id))
                if order_id
                else self.storage.get_latest_awaiting_order(user_id)
            )
            if order and order.user_id == user_id and order.status == ORDER_AWAITING_RECEIPT:
                self._process_receipt(user, order, receipt[0], receipt[1])
                return

        if user.state == STATE_AWAITING_RECEIPT:
            order_id = user.state_data.get("order_id")
            self.api.send_message(
                user_id,
                f"⏳ По заказу <b>#{order_id}</b> ожидается чек об оплате.\n"
                "Пожалуйста, отправьте скриншот (фото) или PDF-чек в этот чат, "
                "либо нажмите «❌ Отмена».",
                reply_markup=main_menu_keyboard(),
            )
            return

        self.api.send_message(
            user_id,
            "Выберите раздел в меню ниже или нажмите «🆘 Связь с админом», если хотите задать вопрос.",
            reply_markup=main_menu_keyboard(),
        )

    def _handle_callback(self, callback: dict[str, Any]) -> None:
        callback_id = callback["id"]
        tg_user = callback.get("from")
        if not tg_user:
            return
        user = self._register_user(tg_user)
        user_id = user.user_id
        data = callback.get("data", "")
        message = callback.get("message") or {}
        chat_id = message.get("chat", {}).get("id", user_id)
        message_id = message.get("message_id")

        try:
            self._dispatch_callback(user, data, chat_id, message_id, callback_id)
        except TelegramAPIError as exc:
            logger.warning("Callback handling API error: %s", exc)
            self._safe_answer_callback(callback_id)

    def _safe_answer_callback(
        self,
        callback_id: str,
        text: str | None = None,
        show_alert: bool = False,
    ) -> None:
        try:
            self.api.answer_callback_query(callback_id, text=text, show_alert=show_alert)
        except TelegramAPIError:
            pass

    def _dispatch_callback(
        self,
        user: UserRecord,
        data: str,
        chat_id: int,
        message_id: int | None,
        callback_id: str,
    ) -> None:
        user_id = user.user_id

        if data == "shop:root":
            self._safe_answer_callback(callback_id)
            if message_id:
                self.api.edit_message_text(
                    chat_id,
                    message_id,
                    "🛒 <b>Магазин подписок</b>\n\nВыберите раздел товаров:",
                    reply_markup=shop_categories_keyboard(),
                )
            else:
                self._send_shop_root(user_id)
            return

        if data.startswith("cat:"):
            category_id = data.split(":", 1)[1]
            category = get_category(category_id)
            if not category:
                self._safe_answer_callback(callback_id, "Раздел не найден", show_alert=True)
                return
            products = get_products_by_category(category_id)
            if products:
                body = f"<b>{category.title}</b>\n{category.description}\n\nВыберите позицию:"
            else:
                body = (
                    f"<b>{category.title}</b>\n{category.description}\n\n"
                    "Позиции в этом разделе доступны по индивидуальному запросу. "
                    "Нажмите кнопку ниже, чтобы написать администратору."
                )
            self._safe_answer_callback(callback_id)
            if message_id:
                self.api.edit_message_text(
                    chat_id,
                    message_id,
                    body,
                    reply_markup=category_products_keyboard(category_id, products),
                )
            return

        if data.startswith("prod:"):
            product_id = data.split(":", 1)[1]
            product = get_product(product_id)
            if not product:
                self._safe_answer_callback(callback_id, "Товар не найден", show_alert=True)
                return
            body = (
                f"💎 <b>{html.escape(product.name)}</b>\n\n"
                f"• Срок: {html.escape(product.duration_label)}\n"
                f"• Стоимость: <b>{format_price(product.price_kzt)}</b>\n\n"
                f"{html.escape(product.description)}\n\n"
                "После нажатия «Купить» вы получите реквизиты Kaspi.kz для оплаты."
            )
            self._safe_answer_callback(callback_id)
            if message_id:
                self.api.edit_message_text(
                    chat_id,
                    message_id,
                    body,
                    reply_markup=product_detail_keyboard(product),
                )
            return

        if data.startswith("buy:"):
            parts = data.split(":")
            if len(parts) != 3:
                self._safe_answer_callback(callback_id, "Некорректный запрос")
                return
            _, product_id, payment_code = parts
            product = get_product(product_id)
            if not product:
                self._safe_answer_callback(callback_id, "Товар не найден", show_alert=True)
                return
            if payment_code != KASPI_METHOD.code:
                self._safe_answer_callback(
                    callback_id,
                    "Этот способ оплаты будет добавлен позже.",
                    show_alert=True,
                )
                return

            order = self.storage.create_order(
                user_id=user_id,
                product_id=product.id,
                product_name=product.name,
                category=product.category_id,
                price_kzt=product.price_kzt,
                payment_method=payment_code,
            )
            self.storage.set_user_state(
                user_id,
                STATE_AWAITING_RECEIPT,
                {"order_id": order.id},
            )
            instructions = build_payment_instructions(order.id, product, payment_code, self.config)
            self._safe_answer_callback(callback_id, f"Заказ #{order.id} создан")
            self.api.send_message(
                user_id,
                instructions,
                reply_markup=awaiting_receipt_keyboard(order.id),
            )
            return

        if data.startswith("cancel_order:"):
            order_id = int(data.split(":", 1)[1])
            order = self.storage.cancel_order(order_id, user_id)
            if not order or order.status != "cancelled":
                self._safe_answer_callback(
                    callback_id,
                    "Этот заказ уже нельзя отменить.",
                    show_alert=True,
                )
                return
            self.storage.set_user_state(user_id, None)
            self._safe_answer_callback(callback_id, f"Заказ #{order_id} отменён")
            if message_id:
                self.api.edit_message_text(
                    chat_id,
                    message_id,
                    f"🚫 Заказ <b>#{order_id}</b> ({html.escape(order.product_name)}) отменён.",
                )
            return

        if data == "support:open":
            self._safe_answer_callback(callback_id)
            self._enter_support_mode(user_id)
            return

        if data.startswith("adm:"):
            if not self.is_admin(user_id):
                self._safe_answer_callback(callback_id, "Нет доступа", show_alert=True)
                return
            self._handle_admin_callback(user_id, data, chat_id, message_id, callback_id)
            return

        self._safe_answer_callback(callback_id)

    def _send_shop_root(self, user_id: int) -> None:
        self.api.send_message(
            user_id,
            "🛒 <b>Магазин подписок</b>\n\nВыберите раздел товаров:",
            reply_markup=shop_categories_keyboard(),
        )

    def _send_user_orders(self, user_id: int) -> None:
        orders = self.storage.list_user_orders(user_id, limit=10)
        if not orders:
            self.api.send_message(
                user_id,
                "📦 У вас пока нет заказов. Перейдите в «🛒 Магазин», чтобы выбрать подписку.",
                reply_markup=main_menu_keyboard(),
            )
            return
        lines = ["📦 <b>Ваши последние заказы:</b>\n"]
        for order in orders:
            status_label = ORDER_STATUS_LABELS.get(order.status, order.status)
            lines.append(
                f"• <b>#{order.id}</b> — {html.escape(order.product_name)} "
                f"({format_price(order.price_kzt)}) — {status_label}"
            )
        self.api.send_message(user_id, "\n".join(lines), reply_markup=main_menu_keyboard())

    def _enter_support_mode(self, user_id: int) -> None:
        self.storage.set_user_state(user_id, STATE_SUPPORT)
        self.api.send_message(
            user_id,
            SUPPORT_PROMPT_TEXT,
            reply_markup=cancel_keyboard(),
        )

    def _forward_support_message(self, user: UserRecord, message: dict[str, Any]) -> None:
        if self.config.admin_id == 0:
            logger.warning("Support message received but ADMIN_ID is 0")
            self.api.send_message(
                user.user_id,
                "⚠️ Администратор ещё не настроил получение сообщений (ADMIN_ID).",
                reply_markup=main_menu_keyboard(),
            )
            self.storage.set_user_state(user.user_id, None)
            return

        sender_label = _format_user_label(user.user_id, user.username, user.full_name)
        header = f"📩 <b>Новое обращение в поддержку</b>\nОт: {sender_label}"
        reply_kb = admin_reply_keyboard(user.user_id)

        text = message.get("text")
        if text:
            sent = self.api.send_message(
                self.config.admin_id,
                f"{header}\n\n💬 {html.escape(text)}",
                reply_markup=reply_kb,
            )
        else:
            caption = message.get("caption")
            full_caption = f"{header}\n\n💬 {html.escape(caption)}" if caption else header
            sent = self.api.copy_message(
                chat_id=self.config.admin_id,
                from_chat_id=user.user_id,
                message_id=message["message_id"],
                caption=full_caption,
                reply_markup=reply_kb,
            )

        self.storage.save_admin_link(
            admin_message_id=sent["message_id"],
            target_user_id=user.user_id,
            order_id=None,
            link_type="support",
        )
        self.storage.set_user_state(user.user_id, None)
        self.api.send_message(
            user.user_id,
            "✅ Ваше сообщение отправлено администратору. Ожидайте ответа прямо здесь!",
            reply_markup=main_menu_keyboard(),
        )

    def _process_receipt(
        self,
        user: UserRecord,
        order: OrderRecord,
        file_id: str,
        receipt_type: str,
    ) -> None:
        updated = self.storage.attach_receipt(order.id, file_id, receipt_type)
        self.storage.set_user_state(user.user_id, None)
        if not updated:
            return

        self.api.send_message(
            user.user_id,
            f"✅ Чек по заказу <b>#{order.id}</b> ({html.escape(order.product_name)}) получен!\n"
            "Он передан администратору на проверку. Как только перевод подтвердится, "
            "подписка/доступ придёт в этот чат.",
            reply_markup=main_menu_keyboard(),
        )

        if self.config.admin_id == 0:
            logger.warning("Order #%s receipt received, but ADMIN_ID is 0", order.id)
            return

        sender_label = _format_user_label(user.user_id, user.username, user.full_name)
        caption = (
            f"🧾 <b>Новый чек по заказу #{order.id}</b>\n\n"
            f"👤 Покупатель: {sender_label}\n"
            f"🛒 Товар: <b>{html.escape(order.product_name)}</b>\n"
            f"💰 Сумма: <b>{format_price(order.price_kzt)}</b>\n"
            f"💳 Способ: {order.payment_method}"
        )
        kb = admin_order_actions_keyboard(order.id, user.user_id, has_receipt=True)
        if receipt_type == "photo":
            sent = self.api.send_photo(
                self.config.admin_id,
                file_id,
                caption=caption,
                reply_markup=kb,
            )
        else:
            sent = self.api.send_document(
                self.config.admin_id,
                file_id,
                caption=caption,
                reply_markup=kb,
            )

        self.storage.save_admin_link(
            admin_message_id=sent["message_id"],
            target_user_id=user.user_id,
            order_id=order.id,
            link_type="order",
        )

    # --- Admin logic ---

    def _handle_admin_message(
        self,
        admin: UserRecord,
        message: dict[str, Any],
        text: str,
    ) -> bool:
        """Handle admin commands, stateful delivery/rejection/reply, and Reply shortcuts."""
        if text == "/admin":
            self.storage.set_user_state(admin.user_id, None)
            self._send_admin_dashboard(admin.user_id)
            return True

        if text == "/orders":
            self.storage.set_user_state(admin.user_id, None)
            self._send_admin_orders_list(admin.user_id, status=ORDER_PENDING_REVIEW)
            return True

        if text.startswith("/order "):
            self.storage.set_user_state(admin.user_id, None)
            raw_id = text.split(maxsplit=1)[1].lstrip("#")
            if raw_id.isdigit():
                self._send_admin_order_card(admin.user_id, int(raw_id))
            else:
                self.api.send_message(admin.user_id, "Использование: /order <номер_заказа>")
            return True

        if text.startswith("/give "):
            self.storage.set_user_state(admin.user_id, None)
            parts = text.split(maxsplit=2)
            if len(parts) < 3 or not parts[1].lstrip("#").isdigit():
                self.api.send_message(
                    admin.user_id,
                    "Использование: <code>/give 12 логин/пароль или ссылка</code>",
                )
                return True
            order_id = int(parts[1].lstrip("#"))
            self._deliver_order_text(admin.user_id, order_id, parts[2])
            return True

        if text.startswith("/reject "):
            self.storage.set_user_state(admin.user_id, None)
            parts = text.split(maxsplit=2)
            if len(parts) < 2 or not parts[1].lstrip("#").isdigit():
                self.api.send_message(
                    admin.user_id,
                    "Использование: <code>/reject 12 причина</code>",
                )
                return True
            order_id = int(parts[1].lstrip("#"))
            reason = parts[2] if len(parts) == 3 else None
            self._reject_order(admin.user_id, order_id, reason)
            return True

        # Active admin FSM input states (when admin clicked Deliver / Reject / Reply)
        if admin.state == STATE_ADMIN_DELIVER:
            order_id = int(admin.state_data["order_id"])
            self.storage.set_user_state(admin.user_id, None)
            self._deliver_order_from_message(admin.user_id, order_id, message)
            return True

        if admin.state == STATE_ADMIN_REJECT:
            order_id = int(admin.state_data["order_id"])
            self.storage.set_user_state(admin.user_id, None)
            reason = None if text in ("", "-") else text
            self._reject_order(admin.user_id, order_id, reason)
            return True

        if admin.state == STATE_ADMIN_REPLY:
            target_user_id = int(admin.state_data["user_id"])
            order_id = int(admin.state_data.get("order_id") or 0)
            self.storage.set_user_state(admin.user_id, None)
            self._send_admin_reply_message(admin.user_id, target_user_id, order_id, message)
            return True

        # Telegram native Reply to a forwarded support message or order notification
        replied = message.get("reply_to_message")
        if isinstance(replied, dict) and replied.get("message_id"):
            link = self.storage.get_admin_link(int(replied["message_id"]))
            if link:
                self._send_admin_reply_message(
                    admin.user_id,
                    link.target_user_id,
                    link.order_id or 0,
                    message,
                )
                return True

        return False

    def _handle_admin_callback(
        self,
        admin_id: int,
        data: str,
        chat_id: int,
        message_id: int | None,
        callback_id: str,
    ) -> None:
        parts = data.split(":")
        action = parts[1] if len(parts) > 1 else ""

        if action == "home":
            self._safe_answer_callback(callback_id)
            counts = self.storage.count_orders_by_status()
            if message_id:
                self.api.edit_message_text(
                    chat_id,
                    message_id,
                    self._format_dashboard_text(counts),
                    reply_markup=admin_dashboard_keyboard(counts),
                )
            return

        if action == "list" and len(parts) == 3:
            status_filter = None if parts[2] == "all" else parts[2]
            orders = self.storage.list_orders(status=status_filter, limit=10)
            self._safe_answer_callback(callback_id)
            title = (
                "📋 <b>Последние заказы:</b>"
                if status_filter is None
                else f"<b>{ORDER_STATUS_LABELS.get(status_filter, status_filter)}</b>:"
            )
            if not orders:
                body = f"{title}\n\nПока пусто."
            else:
                body = f"{title}\n\nНажмите на заказ для управления:"
            if message_id:
                self.api.edit_message_text(
                    chat_id,
                    message_id,
                    body,
                    reply_markup=admin_orders_list_keyboard(orders),
                )
            return

        if action == "view" and len(parts) == 3:
            order_id = int(parts[2])
            self._safe_answer_callback(callback_id)
            self._send_admin_order_card(admin_id, order_id)
            return

        if action == "receipt" and len(parts) == 3:
            order_id = int(parts[2])
            order = self.storage.get_order(order_id)
            if not order or not order.receipt_file_id:
                self._safe_answer_callback(callback_id, "Чек не найден", show_alert=True)
                return
            self._safe_answer_callback(callback_id)
            caption = f"🧾 Чек по заказу <b>#{order.id}</b> ({html.escape(order.product_name)})"
            if order.receipt_type == "photo":
                self.api.send_photo(admin_id, order.receipt_file_id, caption=caption)
            else:
                self.api.send_document(admin_id, order.receipt_file_id, caption=caption)
            return

        if action == "deliver" and len(parts) == 3:
            order_id = int(parts[2])
            order = self.storage.get_order(order_id)
            if not order:
                self._safe_answer_callback(callback_id, "Заказ не найден", show_alert=True)
                return
            self.storage.set_user_state(
                admin_id,
                STATE_ADMIN_DELIVER,
                {"order_id": order_id},
            )
            self._safe_answer_callback(callback_id)
            self.api.send_message(
                admin_id,
                f"📤 Введите данные для выдачи по заказу <b>#{order_id}</b> "
                f"({html.escape(order.product_name)}) — логин/пароль, инвайт-ссылку, "
                f"инструкцию или файл.\n"
                "Следующее ваше сообщение уйдёт покупателю. Для отмены нажмите /cancel.",
            )
            return

        if action == "reject" and len(parts) == 3:
            order_id = int(parts[2])
            order = self.storage.get_order(order_id)
            if not order:
                self._safe_answer_callback(callback_id, "Заказ не найден", show_alert=True)
                return
            self.storage.set_user_state(
                admin_id,
                STATE_ADMIN_REJECT,
                {"order_id": order_id},
            )
            self._safe_answer_callback(callback_id)
            self.api.send_message(
                admin_id,
                f"❌ Укажите причину отклонения заказа <b>#{order_id}</b> "
                f"(или отправьте <code>-</code> без причины).\nДля отмены: /cancel.",
            )
            return

        if action == "reply" and len(parts) == 4:
            target_user_id = int(parts[2])
            order_id = int(parts[3])
            self.storage.set_user_state(
                admin_id,
                STATE_ADMIN_REPLY,
                {"user_id": target_user_id, "order_id": order_id},
            )
            self._safe_answer_callback(callback_id)
            order_hint = f" (по заказу #{order_id})" if order_id else ""
            self.api.send_message(
                admin_id,
                f"💬 Напишите ответ пользователю <code>{target_user_id}</code>{order_hint}.\n"
                "Для отмены: /cancel.",
            )
            return

        self._safe_answer_callback(callback_id)

    @staticmethod
    def _format_dashboard_text(counts: dict[str, int]) -> str:
        return (
            "🛠 <b>Панель администратора</b>\n\n"
            f"• 🔎 На проверке: <b>{counts.get(ORDER_PENDING_REVIEW, 0)}</b>\n"
            f"• ⏳ Ожидают чек: <b>{counts.get(ORDER_AWAITING_RECEIPT, 0)}</b>\n"
            f"• ✅ Выполнено: <b>{counts.get(ORDER_COMPLETED, 0)}</b>\n"
            f"• ❌ Отклонено: <b>{counts.get(ORDER_REJECTED, 0)}</b>\n\n"
            "Быстрые команды:\n"
            "• <code>/orders</code> — заказы на проверке\n"
            "• <code>/order 12</code> — карточка заказа #12\n"
            "• <code>/give 12 данные</code> — выдать заказ #12 в 1 строку\n"
            "• <code>/reject 12 причина</code> — отклонить заказ #12"
        )

    def _send_admin_dashboard(self, admin_id: int) -> None:
        counts = self.storage.count_orders_by_status()
        self.api.send_message(
            admin_id,
            self._format_dashboard_text(counts),
            reply_markup=admin_dashboard_keyboard(counts),
        )

    def _send_admin_orders_list(self, admin_id: int, status: str | None) -> None:
        orders = self.storage.list_orders(status=status, limit=10)
        if not orders:
            self.api.send_message(admin_id, "Заказов с таким статусом пока нет.")
            return
        self.api.send_message(
            admin_id,
            "Выберите заказ для просмотра и выдачи:",
            reply_markup=admin_orders_list_keyboard(orders),
        )

    def _send_admin_order_card(self, admin_id: int, order_id: int) -> None:
        order = self.storage.get_order(order_id)
        if not order:
            self.api.send_message(admin_id, f"Заказ #{order_id} не найден.")
            return
        customer = self.storage.get_user(order.user_id)
        customer_label = (
            _format_user_label(customer.user_id, customer.username, customer.full_name)
            if customer
            else f"<code>{order.user_id}</code>"
        )
        status_label = ORDER_STATUS_LABELS.get(order.status, order.status)
        lines = [
            f"🧾 <b>Заказ #{order.id}</b>",
            f"• Статус: {status_label}",
            f"• Покупатель: {customer_label}",
            f"• Товар: <b>{html.escape(order.product_name)}</b>",
            f"• Сумма: <b>{format_price(order.price_kzt)}</b>",
            f"• Создан (UTC): {order.created_at}",
        ]
        if order.delivery_text:
            lines.append(f"• Выдано: <code>{html.escape(order.delivery_text)}</code>")
        if order.admin_note:
            lines.append(f"• Примечание: {html.escape(order.admin_note)}")

        sent = self.api.send_message(
            admin_id,
            "\n".join(lines),
            reply_markup=admin_order_actions_keyboard(
                order.id,
                order.user_id,
                has_receipt=bool(order.receipt_file_id),
            ),
        )
        self.storage.save_admin_link(
            admin_message_id=sent["message_id"],
            target_user_id=order.user_id,
            order_id=order.id,
            link_type="order",
        )

    def _deliver_order_text(self, admin_id: int, order_id: int, delivery_text: str) -> None:
        order = self.storage.get_order(order_id)
        if not order:
            self.api.send_message(admin_id, f"Заказ #{order_id} не найден.")
            return
        self.api.send_message(
            order.user_id,
            f"🎉 <b>Заказ #{order.id} выполнен!</b>\n"
            f"Товар: <b>{html.escape(order.product_name)}</b>\n\n"
            f"<b>Ваши данные для получения:</b>\n{html.escape(delivery_text)}",
            reply_markup=main_menu_keyboard(),
        )
        self.storage.complete_order(order.id, delivery_text)
        self.api.send_message(
            admin_id,
            f"✅ Товар по заказу <b>#{order.id}</b> отправлен покупателю <code>{order.user_id}</code>.",
        )

    def _deliver_order_from_message(
        self,
        admin_id: int,
        order_id: int,
        message: dict[str, Any],
    ) -> None:
        text = (message.get("text") or "").strip()
        if text:
            self._deliver_order_text(admin_id, order_id, text)
            return

        order = self.storage.get_order(order_id)
        if not order:
            self.api.send_message(admin_id, f"Заказ #{order_id} не найден.")
            return

        caption = (message.get("caption") or "").strip()
        header = (
            f"🎉 <b>Заказ #{order.id} выполнен!</b>\n"
            f"Товар: <b>{html.escape(order.product_name)}</b>"
        )
        full_caption = f"{header}\n\n{html.escape(caption)}" if caption else header
        self.api.copy_message(
            chat_id=order.user_id,
            from_chat_id=admin_id,
            message_id=message["message_id"],
            caption=full_caption,
            reply_markup=main_menu_keyboard(),
        )
        self.storage.complete_order(order.id, caption or "[медиа/файл]")
        self.api.send_message(
            admin_id,
            f"✅ Файл/данные по заказу <b>#{order.id}</b> отправлены покупателю <code>{order.user_id}</code>.",
        )

    def _reject_order(self, admin_id: int, order_id: int, reason: str | None) -> None:
        order = self.storage.get_order(order_id)
        if not order:
            self.api.send_message(admin_id, f"Заказ #{order_id} не найден.")
            return
        self.storage.reject_order(order.id, reason)
        reason_line = f"\nПричина: {html.escape(reason)}" if reason else ""
        self.api.send_message(
            order.user_id,
            f"❌ Оплата по заказу <b>#{order.id}</b> ({html.escape(order.product_name)}) "
            f"не подтверждена.{reason_line}\n\n"
            "Если произошла ошибка, свяжитесь с поддержкой через кнопку «🆘 Связь с админом».",
            reply_markup=main_menu_keyboard(),
        )
        self.api.send_message(
            admin_id,
            f"🚫 Заказ <b>#{order.id}</b> отклонён, клиент уведомлён.",
        )

    def _send_admin_reply_message(
        self,
        admin_id: int,
        target_user_id: int,
        order_id: int,
        message: dict[str, Any],
    ) -> None:
        prefix = (
            f"💬 <b>Ответ администратора (заказ #{order_id}):</b>"
            if order_id
            else "💬 <b>Ответ администратора:</b>"
        )
        text = message.get("text")
        if text:
            self.api.send_message(
                target_user_id,
                f"{prefix}\n\n{html.escape(text)}",
                reply_markup=main_menu_keyboard(),
            )
        else:
            caption = message.get("caption")
            full_caption = f"{prefix}\n\n{html.escape(caption)}" if caption else prefix
            self.api.copy_message(
                chat_id=target_user_id,
                from_chat_id=admin_id,
                message_id=message["message_id"],
                caption=full_caption,
                reply_markup=main_menu_keyboard(),
            )
        self.api.send_message(
            admin_id,
            f"✅ Сообщение доставлено пользователю <code>{target_user_id}</code>.",
        )
