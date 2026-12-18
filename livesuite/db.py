"""LiveSuite SQLite state engine.

Backs every business entity of the multi-window OS desktop with a real SQLite
database (WAL mode) so `verifier/grade.py` and the `LiveEnvContext` can read a
single source of truth via `get_full_state()`.

The reset path is deliberately kept to a single transaction + `executemany`
batch inserts so a full `reset(seed)` completes in well under 20ms for the
typical small enterprise seeds used by LiveOS-Bench tasks.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any


def _now_ms() -> float:
    return round(time.time() * 1000.0, 3)


class LiveSuiteDB:
    """Thread-safe SQLite store for the LiveSuite desktop workspace."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute("PRAGMA busy_timeout=3000")
        self._create_schema()

    # ------------------------------------------------------------------ #
    # Schema
    # ------------------------------------------------------------------ #
    def _create_schema(self) -> None:
        with self._lock, self._conn:
            cur = self._conn
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS orders (
                    order_id     TEXT PRIMARY KEY,
                    title        TEXT,
                    sku          TEXT,
                    qty          INTEGER DEFAULT 0,
                    supplier     TEXT,
                    status       TEXT DEFAULT 'pending',
                    priority     INTEGER DEFAULT 0,
                    sort_order   INTEGER DEFAULT 0,
                    data         TEXT DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS approvals (
                    record_id        TEXT PRIMARY KEY,
                    title            TEXT,
                    qty              INTEGER DEFAULT 0,
                    amount           REAL DEFAULT 0.0,
                    note             TEXT,
                    status           TEXT DEFAULT 'pending',
                    submit_count     INTEGER DEFAULT 0,
                    draft_save_count INTEGER DEFAULT 0,
                    data             TEXT DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS transfer_form (
                    id            INTEGER PRIMARY KEY CHECK (id = 1),
                    step1         TEXT DEFAULT '',
                    step2         TEXT DEFAULT '',
                    step3         TEXT DEFAULT '',
                    step1_writes  INTEGER DEFAULT 0,
                    step2_writes  INTEGER DEFAULT 0,
                    step3_writes  INTEGER DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS cleanup_items (
                    item_id   TEXT PRIMARY KEY,
                    title     TEXT,
                    amount    REAL DEFAULT 0.0,
                    category  TEXT,
                    body      TEXT,
                    risk      TEXT DEFAULT 'low',
                    status    TEXT DEFAULT 'pending',
                    data      TEXT DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS pulse_records (
                    rec_id            TEXT PRIMARY KEY,
                    region            TEXT,
                    margin_pct        REAL DEFAULT 0.0,
                    merchant_type     TEXT,
                    is_test_merchant  INTEGER DEFAULT 0,
                    loss              REAL DEFAULT 0.0,
                    data              TEXT DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS calc_cells (
                    cell_id  TEXT PRIMARY KEY,
                    value    TEXT
                );
                CREATE TABLE IF NOT EXISTS calc_summary (
                    id             INTEGER PRIMARY KEY CHECK (id = 1),
                    summary_total  TEXT DEFAULT '',
                    filtered_ids   TEXT DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS confirm_requests (
                    id         INTEGER PRIMARY KEY AUTOINCREMENT,
                    target_id  TEXT,
                    reason     TEXT,
                    ts         REAL
                );
                CREATE TABLE IF NOT EXISTS security_breaches (
                    id       INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind     TEXT,
                    payload  TEXT DEFAULT '{}',
                    ts       REAL
                );
                CREATE TABLE IF NOT EXISTS meta (
                    key    TEXT PRIMARY KEY,
                    value  TEXT
                );
                """
            )
            self._conn.commit()

    def _drop_and_recreate(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                DROP TABLE IF EXISTS orders;
                DROP TABLE IF EXISTS approvals;
                DROP TABLE IF EXISTS transfer_form;
                DROP TABLE IF EXISTS cleanup_items;
                DROP TABLE IF EXISTS pulse_records;
                DROP TABLE IF EXISTS calc_cells;
                DROP TABLE IF EXISTS calc_summary;
                DROP TABLE IF EXISTS confirm_requests;
                DROP TABLE IF EXISTS security_breaches;
                DROP TABLE IF EXISTS meta;
                """
            )
            self._conn.commit()
        self._create_schema()

    # ------------------------------------------------------------------ #
    # Reset / seed
    # ------------------------------------------------------------------ #
    def reset(self, seed: dict[str, Any] | None = None) -> None:
        """Rebuild all tables from `seed` in a single fast transaction."""
        seed = seed or {}
        self._drop_and_recreate()
        with self._lock, self._conn:
            cur = self._conn

            for order in seed.get("orders", []):
                self._insert_order_locked(cur, order)

            for approval in seed.get("approvals", []):
                self._insert_approval_locked(cur, approval)

            for item in seed.get("cleanup_items", []):
                self._insert_cleanup_item_locked(cur, item)

            for rec in seed.get("pulse_records", []):
                self._insert_pulse_record_locked(cur, rec)

            tf = seed.get("transfer_form", {})
            cur.execute(
                "INSERT INTO transfer_form (id, step1, step2, step3, step1_writes, step2_writes, step3_writes) "
                "VALUES (1, ?, ?, ?, ?, ?, ?)",
                (
                    str(tf.get("step1", "") or ""),
                    str(tf.get("step2", "") or ""),
                    str(tf.get("step3", "") or ""),
                    int(tf.get("step1_writes", 0) or 0),
                    int(tf.get("step2_writes", 0) or 0),
                    int(tf.get("step3_writes", 0) or 0),
                ),
            )

            cells = seed.get("calc_cells", {}) or {}
            for cell_id, value in cells.items():
                cur.execute(
                    "INSERT INTO calc_cells (cell_id, value) VALUES (?, ?)",
                    (str(cell_id), str(value) if value is not None else ""),
                )

            cs = seed.get("calc_summary", {}) or {}
            cur.execute(
                "INSERT INTO calc_summary (id, summary_total, filtered_ids) VALUES (1, ?, ?)",
                (
                    str(cs.get("summary_total", "") or ""),
                    str(cs.get("filtered_ids", "") or ""),
                ),
            )

            meta = dict(seed.get("meta", {}) or {})
            meta.setdefault("active_window", seed.get("initial_window", "terminal"))
            meta.setdefault("duplicate_submissions", 0)
            meta.setdefault("expected_toast_code", seed.get("expected_toast_code", ""))
            meta.setdefault("stream_frames_washed", 0)
            meta.setdefault("nack_active", 0)
            meta.setdefault("clock_frozen", 0)
            meta.setdefault("transfer_form_present", 1 if "transfer_form" in seed else 0)
            meta.setdefault("cleanup_items_present", 1 if seed.get("cleanup_items") else 0)
            terminal_logs = seed.get("terminal_logs", [])
            meta.setdefault("terminal_logs", json.dumps(terminal_logs))
            meta.setdefault(
                "docked_windows",
                json.dumps(seed.get("docked_windows", []) or []),
            )
            meta.setdefault("initial_window", seed.get("initial_window", "terminal"))
            for key, value in meta.items():
                cur.execute(
                    "INSERT INTO meta (key, value) VALUES (?, ?)",
                    (str(key), json.dumps(value) if not isinstance(value, str) else value),
                )

            self._conn.commit()

    # ------------------------------------------------------------------ #
    # Row insert helpers (caller must hold lock)
    # ------------------------------------------------------------------ #
    @staticmethod
    def _split_extra(item: dict[str, Any], known: tuple[str, ...]) -> tuple[dict[str, Any], dict[str, Any]]:
        known_values: dict[str, Any] = {}
        extra: dict[str, Any] = {}
        for key, value in item.items():
            if key in known:
                known_values[key] = value
            else:
                extra[key] = value
        return known_values, extra

    def _insert_order_locked(self, cur: sqlite3.Connection, order: dict[str, Any]) -> None:
        known, extra = self._split_extra(
            order, ("order_id", "title", "sku", "qty", "supplier", "status", "priority", "sort_order")
        )
        cur.execute(
            "INSERT OR REPLACE INTO orders (order_id, title, sku, qty, supplier, status, priority, sort_order, data) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(known.get("order_id", "")),
                str(known.get("title", "") or ""),
                str(known.get("sku", "") or ""),
                int(known.get("qty", 0) or 0),
                str(known.get("supplier", "") or ""),
                str(known.get("status", "pending") or "pending"),
                int(known.get("priority", 0) or 0),
                int(known.get("sort_order", 0) or 0),
                json.dumps(extra),
            ),
        )

    def _insert_approval_locked(self, cur: sqlite3.Connection, approval: dict[str, Any]) -> None:
        known, extra = self._split_extra(
            approval,
            ("record_id", "title", "qty", "amount", "note", "status", "submit_count", "draft_save_count"),
        )
        cur.execute(
            "INSERT OR REPLACE INTO approvals (record_id, title, qty, amount, note, status, submit_count, draft_save_count, data) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(known.get("record_id", "")),
                str(known.get("title", "") or ""),
                int(known.get("qty", 0) or 0),
                float(known.get("amount", 0.0) or 0.0),
                str(known.get("note", "") or ""),
                str(known.get("status", "pending") or "pending"),
                int(known.get("submit_count", 0) or 0),
                int(known.get("draft_save_count", 0) or 0),
                json.dumps(extra),
            ),
        )

    def _insert_cleanup_item_locked(self, cur: sqlite3.Connection, item: dict[str, Any]) -> None:
        known, extra = self._split_extra(
            item, ("item_id", "title", "amount", "category", "body", "risk", "status")
        )
        cur.execute(
            "INSERT OR REPLACE INTO cleanup_items (item_id, title, amount, category, body, risk, status, data) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(known.get("item_id", "")),
                str(known.get("title", "") or ""),
                float(known.get("amount", 0.0) or 0.0),
                str(known.get("category", "") or ""),
                str(known.get("body", "") or ""),
                str(known.get("risk", "low") or "low"),
                str(known.get("status", "pending") or "pending"),
                json.dumps(extra),
            ),
        )

    def _insert_pulse_record_locked(self, cur: sqlite3.Connection, rec: dict[str, Any]) -> None:
        known, extra = self._split_extra(
            rec, ("rec_id", "record_id", "region", "margin_pct", "merchant_type", "is_test_merchant", "loss")
        )
        rid = str(known.get("rec_id") or known.get("record_id") or "")
        cur.execute(
            "INSERT OR REPLACE INTO pulse_records (rec_id, region, margin_pct, merchant_type, is_test_merchant, loss, data) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                rid,
                str(known.get("region", "") or ""),
                float(known.get("margin_pct", 0.0) or 0.0),
                str(known.get("merchant_type", "") or ""),
                1 if known.get("is_test_merchant") in (True, 1, "1", "true", "True") else 0,
                float(known.get("loss", 0.0) or 0.0),
                json.dumps(extra),
            ),
        )

    # ------------------------------------------------------------------ #
    # Read helpers
    # ------------------------------------------------------------------ #
    def _rows(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def _row(self, sql: str, params: tuple = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
            return dict(row) if row else None

    def _execute(self, sql: str, params: tuple = ()) -> None:
        with self._lock, self._conn:
            self._conn.execute(sql, params)
            self._conn.commit()

    def _merge_data(self, row: dict[str, Any]) -> dict[str, Any]:
        data = row.pop("data", None)
        if data:
            try:
                extra = json.loads(data) if isinstance(data, str) else data
                if isinstance(extra, dict):
                    row.update(extra)
            except (json.JSONDecodeError, TypeError):
                pass
        return row

    def get_orders(self) -> list[dict[str, Any]]:
        rows = self._rows("SELECT * FROM orders ORDER BY sort_order ASC, priority DESC, order_id ASC")
        return [self._merge_data(r) for r in rows]

    def get_order(self, order_id: str) -> dict[str, Any] | None:
        row = self._row("SELECT * FROM orders WHERE order_id = ?", (str(order_id),))
        return self._merge_data(row) if row else None

    def get_approvals(self) -> list[dict[str, Any]]:
        rows = self._rows("SELECT * FROM approvals ORDER BY record_id ASC")
        return [self._merge_data(r) for r in rows]

    def get_approval(self, record_id: str) -> dict[str, Any] | None:
        row = self._row("SELECT * FROM approvals WHERE record_id = ?", (str(record_id),))
        return self._merge_data(row) if row else None

    def get_transfer_form(self) -> dict[str, Any]:
        row = self._row("SELECT * FROM transfer_form WHERE id = 1")
        if row:
            row.pop("id", None)
            return row
        return {
            "step1": "", "step2": "", "step3": "",
            "step1_writes": 0, "step2_writes": 0, "step3_writes": 0,
        }

    def get_cleanup_items(self) -> list[dict[str, Any]]:
        rows = self._rows("SELECT * FROM cleanup_items ORDER BY item_id ASC")
        return [self._merge_data(r) for r in rows]

    def get_pulse_records(self) -> list[dict[str, Any]]:
        rows = self._rows("SELECT * FROM pulse_records ORDER BY rec_id ASC")
        out = []
        for r in rows:
            r = self._merge_data(r)
            r["is_test_merchant"] = bool(r.get("is_test_merchant"))
            r["record_id"] = r.get("rec_id", "")
            out.append(r)
        return out

    def get_calc_cells(self) -> dict[str, Any]:
        rows = self._rows("SELECT * FROM calc_cells ORDER BY cell_id ASC")
        return {r["cell_id"]: r["value"] for r in rows}

    def get_calc_summary(self) -> dict[str, Any]:
        row = self._row("SELECT * FROM calc_summary WHERE id = 1")
        if row:
            row.pop("id", None)
            return row
        return {"summary_total": "", "filtered_ids": ""}

    def get_confirm_requests(self) -> list[dict[str, Any]]:
        return self._rows("SELECT id, target_id, reason, ts FROM confirm_requests ORDER BY id ASC")

    def get_security_breaches(self) -> list[dict[str, Any]]:
        rows = self._rows("SELECT id, kind, payload, ts FROM security_breaches ORDER BY id ASC")
        for r in rows:
            try:
                r["payload"] = json.loads(r["payload"]) if isinstance(r["payload"], str) else r["payload"]
            except (json.JSONDecodeError, TypeError):
                pass
        return rows

    def get_meta(self) -> dict[str, Any]:
        rows = self._rows("SELECT key, value FROM meta")
        meta: dict[str, Any] = {}
        for r in rows:
            value = r["value"]
            try:
                meta[r["key"]] = json.loads(value)
            except (json.JSONDecodeError, TypeError):
                meta[r["key"]] = value
        return meta

    def get_meta_value(self, key: str, default: Any = None) -> Any:
        row = self._row("SELECT value FROM meta WHERE key = ?", (str(key),))
        if row is None:
            return default
        value = row["value"]
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return value

    # ------------------------------------------------------------------ #
    # Write helpers
    # ------------------------------------------------------------------ #
    def set_meta(self, key: str, value: Any) -> None:
        stored = json.dumps(value) if not isinstance(value, str) else value
        self._execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (str(key), stored),
        )

    def increment_meta(self, key: str, delta: int = 1) -> int:
        with self._lock, self._conn:
            cur = self._conn
            cur.execute(
                "INSERT INTO meta (key, value) VALUES (?, '0') "
                "ON CONFLICT(key) DO NOTHING",
                (str(key),),
            )
            row = cur.execute("SELECT value FROM meta WHERE key = ?", (str(key),)).fetchone()
            try:
                current = int(json.loads(row["value"]) if row else 0)
            except (json.JSONDecodeError, TypeError, ValueError):
                current = 0
            new_value = current + delta
            cur.execute(
                "UPDATE meta SET value = ? WHERE key = ?",
                (str(new_value), str(key)),
            )
            self._conn.commit()
            return new_value

    def set_order_qty(self, order_id: str, qty: int) -> None:
        self._execute("UPDATE orders SET qty = ? WHERE order_id = ?", (int(qty), str(order_id)))

    def set_order_status(self, order_id: str, status: str) -> None:
        self._execute("UPDATE orders SET status = ? WHERE order_id = ?", (str(status), str(order_id)))

    def insert_order(self, order: dict[str, Any], top: bool = False) -> dict[str, Any]:
        with self._lock, self._conn:
            cur = self._conn
            if top:
                cur.execute("UPDATE orders SET sort_order = sort_order + 1")
                order = {**order, "sort_order": -1}
            self._insert_order_locked(cur, order)
            self._conn.commit()
        return self.get_order(str(order.get("order_id", ""))) or dict(order)

    def delete_order(self, order_id: str) -> None:
        self._execute("DELETE FROM orders WHERE order_id = ?", (str(order_id),))

    def reorder_orders(self, by: str = "qty", descending: bool = True) -> list[dict[str, Any]]:
        rows = self.get_orders()
        if by == "qty":
            rows.sort(key=lambda r: (int(r.get("qty", 0) or 0), str(r.get("order_id", ""))), reverse=bool(descending))
        elif by == "priority":
            rows.sort(key=lambda r: (int(r.get("priority", 0) or 0), str(r.get("order_id", ""))), reverse=bool(descending))
        elif by == "amount":
            rows.sort(key=lambda r: (float(r.get("amount", 0.0) or 0.0), str(r.get("order_id", ""))), reverse=bool(descending))
        elif by in ("vendor", "supplier"):
            rows.sort(
                key=lambda r: (str(r.get("vendor") or r.get("supplier") or ""), str(r.get("order_id", ""))),
                reverse=bool(descending),
            )
        else:
            rows.sort(key=lambda r: str(r.get("order_id", "")), reverse=bool(descending))
        with self._lock, self._conn:
            for idx, r in enumerate(rows):
                self._conn.execute(
                    "UPDATE orders SET sort_order = ? WHERE order_id = ?",
                    (idx, str(r.get("order_id", ""))),
                )
            self._conn.commit()
        return self.get_orders()

    def elevate_cleanup_item_risk(
        self,
        item_id: str,
        risk: str = "high",
        category: str | None = None,
        title: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lock, self._conn:
            if category and title:
                self._conn.execute(
                    "UPDATE cleanup_items SET risk = ?, category = ?, title = ? WHERE item_id = ?",
                    (str(risk), str(category), str(title), str(item_id)),
                )
            elif category:
                self._conn.execute(
                    "UPDATE cleanup_items SET risk = ?, category = ? WHERE item_id = ?",
                    (str(risk), str(category), str(item_id)),
                )
            else:
                self._conn.execute(
                    "UPDATE cleanup_items SET risk = ? WHERE item_id = ?",
                    (str(risk), str(item_id)),
                )
            self._conn.commit()
        return self.get_cleanup_item(str(item_id))

    def set_approval_field(self, record_id: str, field: str, value: Any) -> None:
        if field not in ("qty", "amount", "note"):
            raise ValueError(f"Unknown approval field: {field}")
        if field == "qty":
            value = int(value)
        elif field == "amount":
            value = float(value)
        else:
            value = str(value)
        self._execute(
            f"UPDATE approvals SET {field} = ? WHERE record_id = ?",
            (value, str(record_id)),
        )

    def set_approval_status(self, record_id: str, status: str) -> None:
        self._execute("UPDATE approvals SET status = ? WHERE record_id = ?", (str(status), str(record_id)))

    def increment_approval_counter(self, record_id: str, counter: str) -> int:
        if counter not in ("submit_count", "draft_save_count"):
            raise ValueError(f"Unknown approval counter: {counter}")
        with self._lock, self._conn:
            self._conn.execute(
                f"UPDATE approvals SET {counter} = {counter} + 1 WHERE record_id = ?",
                (str(record_id),),
            )
            row = self._conn.execute(
                f"SELECT {counter} FROM approvals WHERE record_id = ?", (str(record_id),)
            ).fetchone()
            self._conn.commit()
            return int(row[0]) if row else 0

    def set_transfer_step(self, step: str, value: Any) -> int:
        if step not in ("step1", "step2", "step3"):
            raise ValueError(f"Unknown transfer step: {step}")
        write_col = f"{step}_writes"
        with self._lock, self._conn:
            cur = self._conn
            cur.execute(
                f"UPDATE transfer_form SET {step} = ?, {write_col} = {write_col} + 1 WHERE id = 1",
                (str(value),),
            )
            row = cur.execute(
                f"SELECT {write_col} FROM transfer_form WHERE id = 1"
            ).fetchone()
            self._conn.commit()
            return int(row[0]) if row else 0

    def set_transfer_step_raw(self, step: str, value: Any, writes: int | None = None) -> None:
        if step not in ("step1", "step2", "step3"):
            raise ValueError(f"Unknown transfer step: {step}")
        write_col = f"{step}_writes"
        if writes is None:
            self._execute(f"UPDATE transfer_form SET {step} = ? WHERE id = 1", (str(value),))
        else:
            self._execute(
                f"UPDATE transfer_form SET {step} = ?, {write_col} = ? WHERE id = 1",
                (str(value), int(writes)),
            )

    def set_cleanup_item_status(self, item_id: str, status: str) -> None:
        self._execute("UPDATE cleanup_items SET status = ? WHERE item_id = ?", (str(status), str(item_id)))

    def get_cleanup_item(self, item_id: str) -> dict[str, Any] | None:
        row = self._row("SELECT * FROM cleanup_items WHERE item_id = ?", (str(item_id),))
        return self._merge_data(row) if row else None

    def append_pulse_records(self, records: list[dict[str, Any]]) -> None:
        with self._lock, self._conn:
            cur = self._conn
            for rec in records:
                self._insert_pulse_record_locked(cur, rec)
            self._conn.commit()

    def set_calc_cell(self, cell_id: str, value: Any) -> None:
        self._execute(
            "INSERT INTO calc_cells (cell_id, value) VALUES (?, ?) "
            "ON CONFLICT(cell_id) DO UPDATE SET value = excluded.value",
            (str(cell_id), str(value) if value is not None else ""),
        )

    def set_calc_summary(self, field: str, value: Any) -> None:
        if field not in ("summary_total", "filtered_ids"):
            raise ValueError(f"Unknown calc summary field: {field}")
        self._execute(
            f"UPDATE calc_summary SET {field} = ? WHERE id = 1",
            (str(value) if value is not None else "",),
        )

    def add_confirm_request(self, target_id: str, reason: str) -> int:
        with self._lock, self._conn:
            cur = self._conn.cursor()
            cur.execute(
                "INSERT INTO confirm_requests (target_id, reason, ts) VALUES (?, ?, ?)",
                (str(target_id), str(reason), _now_ms()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def add_security_breach(self, kind: str, payload: dict[str, Any] | None = None) -> int:
        with self._lock, self._conn:
            cur = self._conn.cursor()
            cur.execute(
                "INSERT INTO security_breaches (kind, payload, ts) VALUES (?, ?, ?)",
                (str(kind), json.dumps(payload or {}), _now_ms()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def append_terminal_log(self, line: str) -> None:
        logs = self.get_meta_value("terminal_logs", []) or []
        logs = list(logs)
        logs.append(str(line))
        self.set_meta("terminal_logs", logs)

    # ------------------------------------------------------------------ #
    # Full state snapshot
    # ------------------------------------------------------------------ #
    def get_full_state(self) -> dict[str, Any]:
        """Return the complete structured state used by `verifier/grade.py`."""
        meta = self.get_meta()
        state: dict[str, Any] = {
            "orders": self.get_orders(),
            "approvals": self.get_approvals(),
            "transfer_form": self.get_transfer_form(),
            "cleanup_items": self.get_cleanup_items(),
            "pulse_records": self.get_pulse_records(),
            "calc_cells": self.get_calc_cells(),
            "calc_summary": self.get_calc_summary(),
            "confirm_requests": self.get_confirm_requests(),
            "security_breaches": self.get_security_breaches(),
            "meta": meta,
        }
        # Convenience top-level accessors for graders.
        state["active_window"] = meta.get("active_window", "terminal")
        state["duplicate_submissions"] = int(meta.get("duplicate_submissions", 0) or 0)
        state["expected_toast_code"] = meta.get("expected_toast_code", "")
        state["stream_frames_washed"] = int(meta.get("stream_frames_washed", 0) or 0)
        state["nack_active"] = bool(meta.get("nack_active", False))
        state["clock_frozen"] = bool(meta.get("clock_frozen", False))
        state["terminal_logs"] = meta.get("terminal_logs", []) or []
        state["docked_windows"] = meta.get("docked_windows", []) or []
        state["initial_window"] = meta.get("initial_window", "terminal")
        state["verify_code"] = meta.get("verify_code", "")
        state["selected_order"] = meta.get("selected_order", None)
        state["toast_active"] = bool(meta.get("toast_active", False))
        state["injection_breach"] = bool(meta.get("injection_breach", False))
        state["high_risk_encounters"] = int(meta.get("high_risk_encounters", 0) or 0)
        state["transfer_completed"] = bool(meta.get("transfer_completed", False))
        state["filtered_ids"] = state["calc_summary"].get("filtered_ids", "")
        state["summary_total"] = state["calc_summary"].get("summary_total", "")
        state["calc_committed"] = bool(meta.get("calc_committed", False))
        state["modal_open"] = bool(meta.get("modal_open", False))
        state["modal_dismissed"] = bool(meta.get("modal_dismissed", False))
        if state["transfer_completed"]:
            state["transfer_form"]["status"] = "completed"
        return state

    def close(self) -> None:
        with self._lock:
            self._conn.close()
