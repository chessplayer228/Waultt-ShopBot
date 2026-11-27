"""Minimal, zero-dependency Telegram Bot API client using stdlib urllib."""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Any

logger = logging.getLogger(__name__)


class TelegramAPIError(RuntimeError):
    """Raised when Telegram Bot API returns an error response."""

    def __init__(self, method: str, description: str, error_code: int | None = None) -> None:
        super().__init__(f"Telegram API error in {method} ({error_code}): {description}")
        self.method = method
        self.description = description
        self.error_code = error_code


class TelegramClient:
    """Thin JSON-over-HTTPS wrapper for Telegram Bot API."""

    def __init__(self, token: str, timeout: int = 35) -> None:
        self.base_url = f"https://api.telegram.org/bot{token}"
        self.timeout = timeout

    def call(self, method: str, payload: dict[str, Any] | None = None) -> Any:
        """Execute a Telegram Bot API method and return its `result` field."""
        url = f"{self.base_url}/{method}"
        body = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            url=url,
            data=body,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                err_json = json.loads(raw)
                raise TelegramAPIError(
                    method,
                    err_json.get("description", raw),
                    err_json.get("error_code", exc.code),
                ) from exc
            except json.JSONDecodeError:
                raise TelegramAPIError(method, raw, exc.code) from exc
        except urllib.error.URLError as exc:
            raise TelegramAPIError(method, f"Network error: {exc.reason}") from exc

        data = json.loads(raw)
        if not data.get("ok"):
            raise TelegramAPIError(
                method,
                data.get("description", "Unknown error"),
                data.get("error_code"),
            )
        return data.get("result")

    def get_me(self) -> dict[str, Any]:
        """Fetch bot profile info."""
        return self.call("getMe")

    def get_updates(self, offset: int | None = None, timeout: int = 25) -> list[dict[str, Any]]:
        """Long-poll updates from Telegram."""
        payload: dict[str, Any] = {
            "timeout": timeout,
            "allowed_updates": ["message", "callback_query"],
        }
        if offset is not None:
            payload["offset"] = offset
        return self.call("getUpdates", payload)

    def send_message(
        self,
        chat_id: int,
        text: str,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str = "HTML",
        reply_to_message_id: int | None = None,
    ) -> dict[str, Any]:
        """Send a text message."""
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": parse_mode,
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        if reply_to_message_id is not None:
            payload["reply_to_message_id"] = reply_to_message_id
        return self.call("sendMessage", payload)

    def edit_message_text(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str = "HTML",
    ) -> dict[str, Any]:
        """Edit an existing message's text and inline keyboard."""
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "parse_mode": parse_mode,
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        return self.call("editMessageText", payload)

    def send_photo(
        self,
        chat_id: int,
        photo_file_id: str,
        caption: str | None = None,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str = "HTML",
    ) -> dict[str, Any]:
        """Send a photo by Telegram file_id."""
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "photo": photo_file_id,
            "parse_mode": parse_mode,
        }
        if caption:
            payload["caption"] = caption
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        return self.call("sendPhoto", payload)

    def send_document(
        self,
        chat_id: int,
        document_file_id: str,
        caption: str | None = None,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str = "HTML",
    ) -> dict[str, Any]:
        """Send a document by Telegram file_id."""
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "document": document_file_id,
            "parse_mode": parse_mode,
        }
        if caption:
            payload["caption"] = caption
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        return self.call("sendDocument", payload)

    def copy_message(
        self,
        chat_id: int,
        from_chat_id: int,
        message_id: int,
        caption: str | None = None,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str = "HTML",
    ) -> dict[str, Any]:
        """Copy a message (supports text, media, voice, etc.) without forward header."""
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "from_chat_id": from_chat_id,
            "message_id": message_id,
        }
        if caption is not None:
            payload["caption"] = caption
            payload["parse_mode"] = parse_mode
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        return self.call("copyMessage", payload)

    def answer_callback_query(
        self,
        callback_query_id: str,
        text: str | None = None,
        show_alert: bool = False,
    ) -> Any:
        """Acknowledge an inline button press."""
        payload: dict[str, Any] = {
            "callback_query_id": callback_query_id,
            "show_alert": show_alert,
        }
        if text:
            payload["text"] = text
        return self.call("answerCallbackQuery", payload)

    def set_my_commands(self, commands: list[dict[str, str]]) -> Any:
        """Register slash commands in the Telegram menu."""
        return self.call("setMyCommands", {"commands": commands})
