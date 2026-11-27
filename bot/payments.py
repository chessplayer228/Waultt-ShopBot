"""Payment method definitions (Kaspi.kz)."""

from __future__ import annotations

from dataclasses import dataclass

from bot.catalog import Product, format_price
from bot.config import Config


@dataclass(frozen=True)
class PaymentMethod:
    """Describes an available checkout payment method."""

    code: str
    title: str
    enabled: bool = True


KASPI_METHOD = PaymentMethod(code="kaspi", title="💳 Оплата через Kaspi.kz", enabled=True)

PAYMENT_METHODS: tuple[PaymentMethod, ...] = (
    KASPI_METHOD,
)


def build_payment_instructions(
    order_id: int,
    product: Product,
    payment_code: str,
    config: Config,
) -> str:
    """Return user-facing checkout instructions for the chosen payment method."""
    price_str = format_price(product.price_kzt)
    if payment_code == KASPI_METHOD.code:
        return (
            f"🧾 <b>Заказ #{order_id}</b>\n"
            f"Товар: <b>{product.name}</b>\n"
            f"К оплате: <b>{price_str}</b>\n\n"
            f"<b>Реквизиты Kaspi.kz:</b>\n"
            f"<code>{config.kaspi_details}</code>\n\n"
            "📌 <b>Что делать дальше:</b>\n"
            "1. Переведите точную сумму по указанным реквизитам.\n"
            "2. Отправьте <b>чек (скриншот или PDF)</b> прямо в этот чат.\n"
            "3. Администратор проверит перевод вручную и выдаст товар здесь."
        )
    raise ValueError(f"Unsupported payment method: {payment_code}")
