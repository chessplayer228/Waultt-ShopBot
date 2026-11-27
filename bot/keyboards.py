"""Reply and inline keyboard builders."""

from __future__ import annotations

from typing import Any

from bot.catalog import CATEGORIES, Product, format_price
from bot.payments import KASPI_METHOD
from bot.storage import ORDER_STATUS_LABELS, OrderRecord
from bot.texts import (
    BTN_CANCEL,
    BTN_INFO,
    BTN_MY_ORDERS,
    BTN_SHOP,
    BTN_SUPPORT,
    BTN_TERMS,
)


def main_menu_keyboard() -> dict[str, Any]:
    """Persistent bottom reply keyboard for main navigation."""
    return {
        "keyboard": [
            [{"text": BTN_SHOP}, {"text": BTN_MY_ORDERS}],
            [{"text": BTN_INFO}, {"text": BTN_TERMS}],
            [{"text": BTN_SUPPORT}],
        ],
        "resize_keyboard": True,
    }


def cancel_keyboard() -> dict[str, Any]:
    """Reply keyboard shown during support/input mode."""
    return {
        "keyboard": [[{"text": BTN_CANCEL}]],
        "resize_keyboard": True,
        "one_time_keyboard": True,
    }


def shop_categories_keyboard() -> dict[str, Any]:
    """Inline keyboard listing store sections."""
    rows = [
        [{"text": cat.title, "callback_data": f"cat:{cat.id}"}]
        for cat in CATEGORIES
    ]
    return {"inline_keyboard": rows}


def category_products_keyboard(category_id: str, products: list[Product]) -> dict[str, Any]:
    """Inline keyboard listing products inside a category."""
    rows: list[list[dict[str, str]]] = [
        [
            {
                "text": f"{prod.name} — {format_price(prod.price_kzt)}",
                "callback_data": f"prod:{prod.id}",
            }
        ]
        for prod in products
    ]
    if not products:
        rows.append([{"text": "🆘 Уточнить у администратора", "callback_data": "support:open"}])
    rows.append([{"text": "⬅️ Назад к разделам", "callback_data": "shop:root"}])
    return {"inline_keyboard": rows}


def product_detail_keyboard(product: Product) -> dict[str, Any]:
    """Inline keyboard on a product card."""
    return {
        "inline_keyboard": [
            [
                {
                    "text": f"{KASPI_METHOD.title} — {format_price(product.price_kzt)}",
                    "callback_data": f"buy:{product.id}:{KASPI_METHOD.code}",
                }
            ],
            [{"text": "⬅️ Назад", "callback_data": f"cat:{product.category_id}"}],
        ]
    }


def awaiting_receipt_keyboard(order_id: int) -> dict[str, Any]:
    """Inline keyboard shown right after creating an order."""
    return {
        "inline_keyboard": [
            [{"text": "🆘 Вопрос по оплате", "callback_data": "support:open"}],
            [{"text": "🚫 Отменить заказ", "callback_data": f"cancel_order:{order_id}"}],
        ]
    }


def admin_order_actions_keyboard(
    order_id: int,
    user_id: int,
    has_receipt: bool = False,
) -> dict[str, Any]:
    """Inline controls for admin to process an order."""
    rows: list[list[dict[str, str]]] = [
        [
            {"text": "✅ Выдать товар", "callback_data": f"adm:deliver:{order_id}"},
            {"text": "❌ Отклонить", "callback_data": f"adm:reject:{order_id}"},
        ],
        [
            {
                "text": "💬 Написать клиенту",
                "callback_data": f"adm:reply:{user_id}:{order_id}",
            }
        ],
    ]
    if has_receipt:
        rows.append([{"text": "🧾 Показать чек", "callback_data": f"adm:receipt:{order_id}"}])
    return {"inline_keyboard": rows}


def admin_reply_keyboard(user_id: int, order_id: int = 0) -> dict[str, Any]:
    """Inline button on forwarded support messages."""
    return {
        "inline_keyboard": [
            [{"text": "💬 Ответить пользователю", "callback_data": f"adm:reply:{user_id}:{order_id}"}]
        ]
    }


def admin_dashboard_keyboard(counts: dict[str, int]) -> dict[str, Any]:
    """Inline keyboard for /admin dashboard."""
    pending = counts.get("pending_review", 0)
    awaiting = counts.get("awaiting_receipt", 0)
    return {
        "inline_keyboard": [
            [{"text": f"🔎 На проверке ({pending})", "callback_data": "adm:list:pending_review"}],
            [{"text": f"⏳ Ожидают чек ({awaiting})", "callback_data": "adm:list:awaiting_receipt"}],
            [{"text": "📋 Последние 10 заказов", "callback_data": "adm:list:all"}],
        ]
    }


def admin_orders_list_keyboard(orders: list[OrderRecord]) -> dict[str, Any]:
    """Inline buttons to open individual orders from admin list."""
    rows = [
        [
            {
                "text": (
                    f"#{order.id} | {order.product_name} | "
                    f"{ORDER_STATUS_LABELS.get(order.status, order.status)}"
                ),
                "callback_data": f"adm:view:{order.id}",
            }
        ]
        for order in orders
    ]
    rows.append([{"text": "⬅️ Админ-панель", "callback_data": "adm:home"}])
    return {"inline_keyboard": rows}
