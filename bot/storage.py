"""SQLite persistence for users, FSM states, orders, and admin message links."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

ORDER_AWAITING_RECEIPT = "awaiting_receipt"
ORDER_PENDING_REVIEW = "pending_review"
ORDER_COMPLETED = "completed"
ORDER_REJECTED = "rejected"
ORDER_CANCELLED = "cancelled"

ORDER_STATUS_LABELS: dict[str, str] = {
    ORDER_AWAITING_RECEIPT: "⏳ Ожидает чек",
    ORDER_PENDING_REVIEW: "🔎 На проверке у админа",
    ORDER_COMPLETED: "✅ Выполнен",
    ORDER_REJECTED: "❌ Отклонён",
    ORDER_CANCELLED: "🚫 Отменён",
}


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


@dataclass(frozen=True)
class UserRecord:
    """Stored Telegram user and conversation state."""

    user_id: int
    username: str | None
    full_name: str
    state: str | None
    state_data: dict[str, Any]
    accepted_terms_at: str
    created_at: str


@dataclass(frozen=True)
class OrderRecord:
    """Stored customer order."""

    id: int
    user_id: int
    product_id: str
    product_name: str
    category: str
    price_kzt: int
    payment_method: str
    status: str
    receipt_file_id: str | None
    receipt_type: str | None
    delivery_text: str | None
    admin_note: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class AdminLinkRecord:
    """Maps an admin chat message ID back to a customer (and optional order)."""

    admin_message_id: int
    target_user_id: int
    order_id: int | None
    link_type: str


class Storage:
    """Thread-safe SQLite wrapper using short-lived connections per operation."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    full_name TEXT NOT NULL,
                    state TEXT,
                    state_data TEXT NOT NULL DEFAULT '{}',
                    accepted_terms_at TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    product_id TEXT NOT NULL,
                    product_name TEXT NOT NULL,
                    category TEXT NOT NULL,
                    price_kzt INTEGER NOT NULL,
                    payment_method TEXT NOT NULL DEFAULT 'kaspi',
                    status TEXT NOT NULL,
                    receipt_file_id TEXT,
                    receipt_type TEXT,
                    delivery_text TEXT,
                    admin_note TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users (user_id)
                );

                CREATE TABLE IF NOT EXISTS admin_links (
                    admin_message_id INTEGER PRIMARY KEY,
                    target_user_id INTEGER NOT NULL,
                    order_id INTEGER,
                    link_type TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    @staticmethod
    def _row_to_user(row: sqlite3.Row) -> UserRecord:
        try:
            state_data = json.loads(row["state_data"] or "{}")
        except json.JSONDecodeError:
            state_data = {}
        return UserRecord(
            user_id=row["user_id"],
            username=row["username"],
            full_name=row["full_name"],
            state=row["state"],
            state_data=state_data,
            accepted_terms_at=row["accepted_terms_at"],
            created_at=row["created_at"],
        )

    @staticmethod
    def _row_to_order(row: sqlite3.Row) -> OrderRecord:
        return OrderRecord(
            id=row["id"],
            user_id=row["user_id"],
            product_id=row["product_id"],
            product_name=row["product_name"],
            category=row["category"],
            price_kzt=row["price_kzt"],
            payment_method=row["payment_method"],
            status=row["status"],
            receipt_file_id=row["receipt_file_id"],
            receipt_type=row["receipt_type"],
            delivery_text=row["delivery_text"],
            admin_note=row["admin_note"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def upsert_user(self, user_id: int, username: str | None, full_name: str) -> UserRecord:
        """Create or update a user record while preserving existing state."""
        now = utc_now_iso()
        clean_name = full_name.strip() or f"User {user_id}"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO users (user_id, username, full_name, state, state_data, accepted_terms_at, created_at)
                VALUES (?, ?, ?, NULL, '{}', ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    username = excluded.username,
                    full_name = excluded.full_name
                """,
                (user_id, username, clean_name, now, now),
            )
            row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        return self._row_to_user(row)

    def get_user(self, user_id: int) -> UserRecord | None:
        """Fetch a user by Telegram ID."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        return self._row_to_user(row) if row else None

    def set_user_state(
        self,
        user_id: int,
        state: str | None,
        state_data: dict[str, Any] | None = None,
    ) -> None:
        """Update user's current FSM state and payload."""
        serialized = json.dumps(state_data or {}, ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                "UPDATE users SET state = ?, state_data = ? WHERE user_id = ?",
                (state, serialized, user_id),
            )

    def create_order(
        self,
        user_id: int,
        product_id: str,
        product_name: str,
        category: str,
        price_kzt: int,
        payment_method: str = "kaspi",
    ) -> OrderRecord:
        """Insert a new order awaiting payment receipt."""
        now = utc_now_iso()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO orders (
                    user_id, product_id, product_name, category, price_kzt,
                    payment_method, status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    product_id,
                    product_name,
                    category,
                    price_kzt,
                    payment_method,
                    ORDER_AWAITING_RECEIPT,
                    now,
                    now,
                ),
            )
            order_id = cursor.lastrowid
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        return self._row_to_order(row)

    def get_order(self, order_id: int) -> OrderRecord | None:
        """Fetch a single order by ID."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        return self._row_to_order(row) if row else None

    def get_latest_awaiting_order(self, user_id: int) -> OrderRecord | None:
        """Return the user's most recent order waiting for a receipt."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM orders
                WHERE user_id = ? AND status = ?
                ORDER BY id DESC LIMIT 1
                """,
                (user_id, ORDER_AWAITING_RECEIPT),
            ).fetchone()
        return self._row_to_order(row) if row else None

    def attach_receipt(self, order_id: int, file_id: str, receipt_type: str) -> OrderRecord | None:
        """Attach a receipt file_id and transition the order to pending_review."""
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE orders
                SET receipt_file_id = ?, receipt_type = ?, status = ?, updated_at = ?
                WHERE id = ?
                """,
                (file_id, receipt_type, ORDER_PENDING_REVIEW, now, order_id),
            )
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        return self._row_to_order(row) if row else None

    def complete_order(self, order_id: int, delivery_text: str) -> OrderRecord | None:
        """Mark order completed and record what was delivered."""
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE orders
                SET status = ?, delivery_text = ?, updated_at = ?
                WHERE id = ?
                """,
                (ORDER_COMPLETED, delivery_text, now, order_id),
            )
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        return self._row_to_order(row) if row else None

    def reject_order(self, order_id: int, admin_note: str | None = None) -> OrderRecord | None:
        """Mark order rejected with optional reason."""
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE orders
                SET status = ?, admin_note = ?, updated_at = ?
                WHERE id = ?
                """,
                (ORDER_REJECTED, admin_note, now, order_id),
            )
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        return self._row_to_order(row) if row else None

    def cancel_order(self, order_id: int, user_id: int) -> OrderRecord | None:
        """Allow customer to cancel an order that hasn't been completed yet."""
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE orders
                SET status = ?, updated_at = ?
                WHERE id = ? AND user_id = ? AND status IN (?, ?)
                """,
                (ORDER_CANCELLED, now, order_id, user_id, ORDER_AWAITING_RECEIPT, ORDER_PENDING_REVIEW),
            )
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        return self._row_to_order(row) if row else None

    def list_user_orders(self, user_id: int, limit: int = 10) -> list[OrderRecord]:
        """Return recent orders for a specific user."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [self._row_to_order(row) for row in rows]

    def list_orders(self, status: str | None = None, limit: int = 20) -> list[OrderRecord]:
        """Return recent orders globally, optionally filtered by status."""
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM orders WHERE status = ? ORDER BY id DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM orders ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._row_to_order(row) for row in rows]

    def count_orders_by_status(self) -> dict[str, int]:
        """Return order counts grouped by status."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM orders GROUP BY status"
            ).fetchall()
        return {row["status"]: int(row["cnt"]) for row in rows}

    def save_admin_link(
        self,
        admin_message_id: int,
        target_user_id: int,
        order_id: int | None,
        link_type: str,
    ) -> None:
        """Associate an admin chat message with a customer so Reply works automatically."""
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO admin_links
                    (admin_message_id, target_user_id, order_id, link_type, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (admin_message_id, target_user_id, order_id, link_type, now),
            )

    def get_admin_link(self, admin_message_id: int) -> AdminLinkRecord | None:
        """Look up which customer an admin message refers to."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM admin_links WHERE admin_message_id = ?",
                (admin_message_id,),
            ).fetchone()
        if not row:
            return None
        return AdminLinkRecord(
            admin_message_id=row["admin_message_id"],
            target_user_id=row["target_user_id"],
            order_id=row["order_id"],
            link_type=row["link_type"],
        )
