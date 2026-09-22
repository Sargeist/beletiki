"""Разбор дат из свободного текста: '10.10', '10-25.10', 'октябрь', '+30'."""
from __future__ import annotations

import calendar as pycalendar
import re
from datetime import date, timedelta

MONTHS = {
    "январ": 1, "феврал": 2, "март": 3, "апрел": 4, "ма": 5, "июн": 6,
    "июл": 7, "август": 8, "сентябр": 9, "октябр": 10, "ноябр": 11, "декабр": 12,
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11,
    "december": 12,
}


class DateParseError(ValueError):
    pass


def _year_for(month: int, day: int, today: date) -> int:
    """Если дата уже прошла в этом году — значит, имеется в виду следующий."""
    candidate = date(today.year, month, min(day, pycalendar.monthrange(today.year, month)[1]))
    return today.year if candidate >= today else today.year + 1


def _month_range(month: int, year: int) -> tuple[date, date]:
    last = pycalendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last)


def parse_range(text: str, today: date | None = None) -> tuple[date, date]:
    """Возвращает (начало, конец) окна дат."""
    today = today or date.today()
    raw = text.strip().lower().replace("ё", "е")
    if not raw:
        raise DateParseError("пустая строка")

    # "+30" / "30 дней" — ближайшие N дней
    m = re.fullmatch(r"\+\s*(\d{1,3})", raw) or re.fullmatch(
        r"(\d{1,3})\s*(?:дн\w*|days?|д)", raw
    )
    if m:
        days = int(m.group(1))
        if 1 <= days <= 365:
            return today + timedelta(days=1), today + timedelta(days=days)

    if raw in {"завтра", "tomorrow"}:
        d = today + timedelta(days=1)
        return d, d
    if raw in {"выходные", "weekend"}:
        sat = today + timedelta(days=(5 - today.weekday()) % 7 or 7)
        return sat, sat + timedelta(days=1)
    if raw in {"месяц", "ближайший месяц"}:
        return today + timedelta(days=1), today + timedelta(days=30)

    # название месяца, опционально с годом: "октябрь", "октябрь 2026"
    for stem, month in MONTHS.items():
        if raw.startswith(stem):
            tail = raw[len(stem):].strip(" .г")
            year = int(tail) if tail.isdigit() and len(tail) == 4 else None
            if year is None:
                year = today.year if month >= today.month else today.year + 1
            start, end = _month_range(month, year)
            return max(start, today + timedelta(days=1)), end

    # диапазон через разделитель
    parts = re.split(r"\s*(?:-|—|–|до|по|\.\.)\s*", raw)
    if len(parts) == 2 and all(parts):
        left, right = parts
        end = _parse_single(right, today)
        start = _parse_single(left, today, hint_month=end.month, hint_year=end.year)
        if start > end:
            start, end = end, start
        return start, end

    single = _parse_single(raw, today)
    return single, single


def _parse_single(
    text: str, today: date, hint_month: int | None = None, hint_year: int | None = None
) -> date:
    raw = text.strip().strip(".")

    # ISO: 2026-10-15
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", raw)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))

    # 15.10.2026 / 15.10.26
    m = re.fullmatch(r"(\d{1,2})[./](\d{1,2})[./](\d{2,4})", raw)
    if m:
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if year < 100:
            year += 2000
        return date(year, month, day)

    # 15.10
    m = re.fullmatch(r"(\d{1,2})[./](\d{1,2})", raw)
    if m:
        day, month = int(m.group(1)), int(m.group(2))
        return date(_year_for(month, day, today), month, day)

    # просто число — день в месяце-подсказке или в ближайшем
    m = re.fullmatch(r"(\d{1,2})", raw)
    if m:
        day = int(m.group(1))
        month = hint_month or today.month
        year = hint_year or _year_for(month, day, today)
        last = pycalendar.monthrange(year, month)[1]
        return date(year, month, min(day, last))

    # "15 октября"
    m = re.fullmatch(r"(\d{1,2})\s+([а-яa-z]+)", raw)
    if m:
        day = int(m.group(1))
        word = m.group(2)
        for stem, month in MONTHS.items():
            if word.startswith(stem):
                return date(_year_for(month, day, today), month, day)

    raise DateParseError(f"не понял дату: {text}")


def human(start: date, end: date) -> str:
    if start == end:
        return f"{start:%d.%m.%Y}"
    if (start.year, start.month) == (end.year, end.month):
        return f"{start:%d}–{end:%d.%m.%Y}"
    return f"{start:%d.%m} – {end:%d.%m.%Y}"
