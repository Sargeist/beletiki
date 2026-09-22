"""Хранилище: SQLite. Трекеры, история цен, последние результаты."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Iterator

import config
from sources import Offer, SearchQuery

SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS trackers (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    chat_id       INTEGER NOT NULL,
    origin        TEXT NOT NULL,
    dest_kind     TEXT NOT NULL,          -- country | city
    dest_code     TEXT NOT NULL,
    dest_name     TEXT NOT NULL,
    depart_from   TEXT NOT NULL,
    depart_to     TEXT NOT NULL,
    return_from   TEXT,
    return_to     TEXT,
    currency      TEXT NOT NULL DEFAULT 'EUR',
    direct_only   INTEGER NOT NULL DEFAULT 0,
    max_price     REAL,
    active        INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL,
    last_checked  TEXT,
    best_price    REAL,
    best_offer    TEXT,
    last_alert    TEXT
);

CREATE TABLE IF NOT EXISTS price_points (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    tracker_id  INTEGER NOT NULL REFERENCES trackers(id) ON DELETE CASCADE,
    ts          TEXT NOT NULL,
    price       REAL NOT NULL,
    destination TEXT,
    source      TEXT
);
CREATE INDEX IF NOT EXISTS ix_points_tracker ON price_points(tracker_id, ts);

CREATE TABLE IF NOT EXISTS snapshots (
    tracker_id  INTEGER PRIMARY KEY REFERENCES trackers(id) ON DELETE CASCADE,
    ts          TEXT NOT NULL,
    offers      TEXT NOT NULL,
    calendar    TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    user_id  INTEGER PRIMARY KEY,
    origin   TEXT,
    currency TEXT
);
"""


@dataclass(slots=True)
class Tracker:
    id: int
    user_id: int
    chat_id: int
    origin: str
    dest_kind: str
    dest_code: str
    dest_name: str
    depart_from: date
    depart_to: date
    return_from: date | None
    return_to: date | None
    currency: str
    direct_only: bool
    max_price: float | None
    active: bool
    created_at: datetime
    last_checked: datetime | None
    best_price: float | None
    best_offer: dict[str, Any] | None
    last_alert: datetime | None

    @property
    def one_way(self) -> bool:
        return self.return_from is None

    @property
    def title(self) -> str:
        arrow = "→" if self.one_way else "⇄"
        dates = f"{self.depart_from:%d.%m}"
        if self.depart_to != self.depart_from:
            dates += f"–{self.depart_to:%d.%m}"
        if self.return_from:
            dates += f" / {self.return_from:%d.%m}"
            if self.return_to != self.return_from:
                dates += f"–{self.return_to:%d.%m}"
        return f"{self.origin} {arrow} {self.dest_name}, {dates}"

    def to_query(self) -> SearchQuery:
        return SearchQuery(
            origin=self.origin,
            dest_country=self.dest_code if self.dest_kind == "country" else None,
            dest_city=self.dest_code if self.dest_kind == "city" else None,
            depart_from=self.depart_from,
            depart_to=self.depart_to,
            return_from=self.return_from,
            return_to=self.return_to,
            currency=self.currency,
            direct_only=self.direct_only,
        )


# ---------------------------------------------------------------------------


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    config.ensure_dirs()
    conn = sqlite3.connect(config.DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)


def _d(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _row_to_tracker(row: sqlite3.Row) -> Tracker:
    return Tracker(
        id=row["id"],
        user_id=row["user_id"],
        chat_id=row["chat_id"],
        origin=row["origin"],
        dest_kind=row["dest_kind"],
        dest_code=row["dest_code"],
        dest_name=row["dest_name"],
        depart_from=_d(row["depart_from"]),
        depart_to=_d(row["depart_to"]),
        return_from=_d(row["return_from"]),
        return_to=_d(row["return_to"]),
        currency=row["currency"],
        direct_only=bool(row["direct_only"]),
        max_price=row["max_price"],
        active=bool(row["active"]),
        created_at=_dt(row["created_at"]),
        last_checked=_dt(row["last_checked"]),
        best_price=row["best_price"],
        best_offer=json.loads(row["best_offer"]) if row["best_offer"] else None,
        last_alert=_dt(row["last_alert"]),
    )


# --- трекеры ---------------------------------------------------------------


def add_tracker(
    *,
    user_id: int,
    chat_id: int,
    origin: str,
    dest_kind: str,
    dest_code: str,
    dest_name: str,
    depart_from: date,
    depart_to: date,
    return_from: date | None,
    return_to: date | None,
    currency: str,
    direct_only: bool = False,
    max_price: float | None = None,
) -> int:
    with connect() as conn:
        cur = conn.execute(
            """INSERT INTO trackers
               (user_id, chat_id, origin, dest_kind, dest_code, dest_name,
                depart_from, depart_to, return_from, return_to, currency,
                direct_only, max_price, active, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,1,?)""",
            (
                user_id, chat_id, origin, dest_kind, dest_code, dest_name,
                depart_from.isoformat(), depart_to.isoformat(),
                return_from.isoformat() if return_from else None,
                return_to.isoformat() if return_to else None,
                currency, int(direct_only), max_price,
                datetime.utcnow().isoformat(timespec="seconds"),
            ),
        )
        return int(cur.lastrowid)


def get_tracker(tracker_id: int) -> Tracker | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM trackers WHERE id=?", (tracker_id,)).fetchone()
        return _row_to_tracker(row) if row else None


def list_trackers(user_id: int | None = None, only_active: bool = True) -> list[Tracker]:
    sql = "SELECT * FROM trackers WHERE 1=1"
    args: list[Any] = []
    if user_id is not None:
        sql += " AND user_id=?"
        args.append(user_id)
    if only_active:
        sql += " AND active=1"
    sql += " ORDER BY id"
    with connect() as conn:
        return [_row_to_tracker(r) for r in conn.execute(sql, args)]


def count_trackers(user_id: int) -> int:
    with connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM trackers WHERE user_id=? AND active=1", (user_id,)
        ).fetchone()
        return int(row["n"])


def set_active(tracker_id: int, active: bool) -> None:
    with connect() as conn:
        conn.execute("UPDATE trackers SET active=? WHERE id=?", (int(active), tracker_id))


def delete_tracker(tracker_id: int) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM price_points WHERE tracker_id=?", (tracker_id,))
        conn.execute("DELETE FROM snapshots WHERE tracker_id=?", (tracker_id,))
        conn.execute("DELETE FROM trackers WHERE id=?", (tracker_id,))


def update_after_check(
    tracker_id: int, best_price: float | None, best_offer: Offer | None
) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE trackers SET last_checked=?, best_price=?, best_offer=? WHERE id=?",
            (
                datetime.utcnow().isoformat(timespec="seconds"),
                best_price,
                json.dumps(offer_to_dict(best_offer), ensure_ascii=False) if best_offer else None,
                tracker_id,
            ),
        )


def mark_alert(tracker_id: int) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE trackers SET last_alert=? WHERE id=?",
            (datetime.utcnow().isoformat(timespec="seconds"), tracker_id),
        )


# --- история цен -----------------------------------------------------------


def add_price_point(tracker_id: int, price: float, destination: str, source: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO price_points (tracker_id, ts, price, destination, source) VALUES (?,?,?,?,?)",
            (
                tracker_id,
                datetime.utcnow().isoformat(timespec="seconds"),
                price,
                destination,
                source,
            ),
        )


def price_history(tracker_id: int, limit: int = 2000) -> list[tuple[datetime, float]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT ts, price FROM price_points WHERE tracker_id=? ORDER BY ts DESC LIMIT ?",
            (tracker_id, limit),
        ).fetchall()
    return [(datetime.fromisoformat(r["ts"]), r["price"]) for r in reversed(rows)]


# --- снимки результатов ----------------------------------------------------


def offer_to_dict(offer: Offer) -> dict[str, Any]:
    return {
        "source": offer.source,
        "origin": offer.origin,
        "destination": offer.destination,
        "destination_name": offer.destination_name,
        "depart_at": offer.depart_at.isoformat(),
        "return_at": offer.return_at.isoformat() if offer.return_at else None,
        "price": offer.price,
        "currency": offer.currency,
        "airline": offer.airline,
        "flight_number": offer.flight_number,
        "transfers": offer.transfers,
        "return_transfers": offer.return_transfers,
        "duration_min": offer.duration_min,
        "link": offer.link,
    }


def offer_from_dict(data: dict[str, Any]) -> Offer:
    return Offer(
        source=data["source"],
        origin=data["origin"],
        destination=data["destination"],
        destination_name=data.get("destination_name", data["destination"]),
        depart_at=datetime.fromisoformat(data["depart_at"]),
        return_at=datetime.fromisoformat(data["return_at"]) if data.get("return_at") else None,
        price=data["price"],
        currency=data["currency"],
        airline=data.get("airline", ""),
        flight_number=data.get("flight_number", ""),
        transfers=data.get("transfers", 0),
        return_transfers=data.get("return_transfers", 0),
        duration_min=data.get("duration_min"),
        link=data.get("link", ""),
    )


def save_snapshot(
    tracker_id: int, offers: list[Offer], calendar: dict[date, float] | None = None
) -> None:
    payload = json.dumps([offer_to_dict(o) for o in offers], ensure_ascii=False)
    cal = (
        json.dumps({d.isoformat(): p for d, p in calendar.items()}, ensure_ascii=False)
        if calendar
        else None
    )
    with connect() as conn:
        conn.execute(
            """INSERT INTO snapshots (tracker_id, ts, offers, calendar) VALUES (?,?,?,?)
               ON CONFLICT(tracker_id) DO UPDATE SET ts=excluded.ts,
                   offers=excluded.offers, calendar=excluded.calendar""",
            (tracker_id, datetime.utcnow().isoformat(timespec="seconds"), payload, cal),
        )


def load_snapshot(tracker_id: int) -> tuple[list[Offer], dict[date, float]]:
    with connect() as conn:
        row = conn.execute(
            "SELECT offers, calendar FROM snapshots WHERE tracker_id=?", (tracker_id,)
        ).fetchone()
    if not row:
        return [], {}
    offers = [offer_from_dict(o) for o in json.loads(row["offers"])]
    calendar: dict[date, float] = {}
    if row["calendar"]:
        calendar = {date.fromisoformat(k): v for k, v in json.loads(row["calendar"]).items()}
    return offers, calendar


# --- настройки пользователя ------------------------------------------------


def get_settings(user_id: int) -> tuple[str, str]:
    with connect() as conn:
        row = conn.execute("SELECT origin, currency FROM settings WHERE user_id=?",
                           (user_id,)).fetchone()
    if not row:
        return config.DEFAULT_ORIGIN, config.DEFAULT_CURRENCY
    return (row["origin"] or config.DEFAULT_ORIGIN,
            row["currency"] or config.DEFAULT_CURRENCY)


def save_settings(user_id: int, origin: str | None = None, currency: str | None = None) -> None:
    cur_origin, cur_currency = get_settings(user_id)
    with connect() as conn:
        conn.execute(
            """INSERT INTO settings (user_id, origin, currency) VALUES (?,?,?)
               ON CONFLICT(user_id) DO UPDATE SET origin=excluded.origin,
                   currency=excluded.currency""",
            (user_id, (origin or cur_origin).upper(), (currency or cur_currency).upper()),
        )
