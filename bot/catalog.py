"""Product catalog organized by shop categories."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Category:
    """Storefront section."""

    id: str
    title: str
    description: str


@dataclass(frozen=True)
class Product:
    """Purchasable subscription item."""

    id: str
    category_id: str
    name: str
    price_kzt: int
    duration_label: str
    description: str


CATEGORIES: tuple[Category, ...] = (
    Category(
        id="chatgpt",
        title="🤖 ChatGPT",
        description="Подписки OpenAI ChatGPT.",
    ),
    Category(
        id="gemini",
        title="✨ Gemini",
        description="Подписки Google Gemini AI.",
    ),
    Category(
        id="claude",
        title="🧠 Claude",
        description="Подписки Anthropic Claude.",
    ),
    Category(
        id="spotify",
        title="🎵 Spotify",
        description="Музыкальная подписка Spotify Premium.",
    ),
)

PRODUCTS: tuple[Product, ...] = (
    Product(
        id="chatgpt_plus_1m",
        category_id="chatgpt",
        name="ChatGPT Plus — 1 месяц",
        price_kzt=7380,
        duration_label="1 месяц",
        description="Подписка ChatGPT Plus сроком на 1 месяц.",
    ),
    Product(
        id="chatgpt_upi",
        category_id="chatgpt",
        name="ChatGPT UPI",
        price_kzt=3475,
        duration_label="По тарифу UPI",
        description="Подписка ChatGPT UPI.",
    ),
    Product(
        id="gemini_ai_plus_6m",
        category_id="gemini",
        name="Gemini AI Plus — 6 месяцев",
        price_kzt=2890,
        duration_label="6 месяцев",
        description="Подписка Gemini AI Plus сроком на 6 месяцев.",
    ),
    Product(
        id="spotify_3m",
        category_id="spotify",
        name="Spotify — 3 месяца",
        price_kzt=1740,
        duration_label="3 месяца",
        description="Подписка Spotify сроком на 3 месяца.",
    ),
    # Чтобы добавить позиции для Claude, раскомментируйте и укажите цену:
    # Product(
    #     id="claude_pro_1m",
    #     category_id="claude",
    #     name="Claude Pro — 1 месяц",
    #     price_kzt=9900,
    #     duration_label="1 месяц",
    #     description="Подписка Claude Pro сроком на 1 месяц.",
    # ),
)

_CATEGORIES_BY_ID: dict[str, Category] = {cat.id: cat for cat in CATEGORIES}
_PRODUCTS_BY_ID: dict[str, Product] = {prod.id: prod for prod in PRODUCTS}


def get_category(category_id: str) -> Category | None:
    """Return a category by id."""
    return _CATEGORIES_BY_ID.get(category_id)


def get_product(product_id: str) -> Product | None:
    """Return a product by id."""
    return _PRODUCTS_BY_ID.get(product_id)


def get_products_by_category(category_id: str) -> list[Product]:
    """Return all products belonging to the given category."""
    return [prod for prod in PRODUCTS if prod.category_id == category_id]


def format_price(price_kzt: int) -> str:
    """Format price in tenge with thin space grouping."""
    return f"{price_kzt:,}".replace(",", " ") + " тг"
