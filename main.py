"""Entrypoint for the Telegram subscription shop bot."""

from __future__ import annotations

import logging
import time

from bot.config import Config
from bot.handlers import BotApp
from bot.storage import Storage
from bot.tg_api import TelegramAPIError, TelegramClient

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def register_bot_commands(api: TelegramClient) -> None:
    """Register slash commands shown in the Telegram menu."""
    try:
        api.set_my_commands(
            [
                {"command": "start", "description": "Открыть главное меню"},
                {"command": "myid", "description": "Показать мой Telegram ID"},
                {"command": "admin", "description": "Панель администратора"},
                {"command": "orders", "description": "Заказы на проверке (админ)"},
            ]
        )
    except TelegramAPIError as exc:
        logger.warning("Failed to set bot commands: %s", exc)


def run() -> None:
    """Load config, initialize SQLite storage, and run long polling."""
    config = Config.from_env()
    storage = Storage(config.db_path)
    api = TelegramClient(config.bot_token)
    app = BotApp(config, storage, api)

    me = api.get_me()
    logger.info("Bot started as @%s (id=%s)", me.get("username"), me.get("id"))
    if config.admin_id == 0:
        logger.warning(
            "ADMIN_ID is 0! Send /myid to the bot and set ADMIN_ID in .env."
        )

    register_bot_commands(api)

    offset: int | None = None
    while True:
        try:
            updates = api.get_updates(offset=offset, timeout=25)
            for update in updates:
                offset = update["update_id"] + 1
                try:
                    app.handle_update(update)
                except Exception:
                    logger.exception("Unhandled error while processing update %s", update.get("update_id"))
        except TelegramAPIError as exc:
            logger.error("Polling error: %s", exc)
            time.sleep(3)
        except KeyboardInterrupt:
            logger.info("Bot stopped by user.")
            break


if __name__ == "__main__":
    run()
