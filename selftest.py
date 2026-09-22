"""Самопроверка без сети: парсеры, прогноз, картинки, хранилище."""
from __future__ import annotations

import json
import random
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import charts
import config
import dates as dateparse
import forecast as forecast_mod
import geo
import search
import storage
from source_aviasales import AviasalesProvider
from source_ryanair import RyanairProvider
from sources import Offer, SearchQuery

OUT = Path("/tmp/claude-0/-home-claude/f9b83cf8-59f9-5b15-bf0c-e1a3760ede32/scratchpad")
OUT.mkdir(parents=True, exist_ok=True)

ok = 0
fail = 0


def check(name: str, condition: bool, note: str = "") -> None:
    global ok, fail
    if condition:
        ok += 1
        print(f"  ok   {name}")
    else:
        fail += 1
        print(f"  FAIL {name} {note}")


# ---------------------------------------------------------------------------
print("\n[1] Распознавание мест")
cases = [
    ("Испания", "country", "ES"),
    ("в Испанию", "country", "ES"),
    ("испании", "country", "ES"),
    ("Spain", "country", "ES"),
    ("ES", "country", "ES"),
    ("Италия", "country", "IT"),
    ("в италию", "country", "IT"),
    ("Турцию", "country", "TR"),
    ("Барселона", "city", "BCN"),
    ("в Барселону", "city", "BCN"),
    ("BCN", "city", "BCN"),
    ("Вена", "city", "VIE"),
    ("Братислава", "city", "BTS"),
    ("Тенерифе", "city", "TFS"),
    ("Испаня", "country", "ES"),       # опечатка
    ("португалия", "country", "PT"),
]
for text, kind, code in cases:
    place = geo.resolve(text)
    check(f"{text!r} -> {code}", place is not None and place.kind == kind and place.code == code,
          f"получил {place}")

check("мусор не распознаётся", geo.resolve("asdkjhqwe") is None)
check("города Испании найдены", len(geo.cities_in_country("ES")) >= 8)

# ---------------------------------------------------------------------------
print("\n[2] Разбор дат")
today = date(2026, 9, 22)
date_cases = [
    ("15.10", (date(2026, 10, 15), date(2026, 10, 15))),
    ("10.10-25.10", (date(2026, 10, 10), date(2026, 10, 25))),
    ("10-25.10", (date(2026, 10, 10), date(2026, 10, 25))),
    ("октябрь", (date(2026, 10, 1), date(2026, 10, 31))),
    ("ноябрь 2026", (date(2026, 11, 1), date(2026, 11, 30))),
    ("+30", (date(2026, 9, 23), date(2026, 10, 22))),
    ("2026-12-01", (date(2026, 12, 1), date(2026, 12, 1))),
    ("15.03", (date(2027, 3, 15), date(2027, 3, 15))),   # прошедший месяц -> след. год
    ("15 октября", (date(2026, 10, 15), date(2026, 10, 15))),
    ("01.02.2027", (date(2027, 2, 1), date(2027, 2, 1))),
]
for text, expected in date_cases:
    try:
        got = dateparse.parse_range(text, today=today)
    except Exception as exc:
        got = f"ошибка: {exc}"
    check(f"{text!r}", got == expected, f"получил {got}, ждал {expected}")

try:
    dateparse.parse_range("не дата", today=today)
    check("мусор отклоняется", False)
except dateparse.DateParseError:
    check("мусор отклоняется", True)

# ---------------------------------------------------------------------------
print("\n[3] Парсинг ответов источников (настоящая структура API)")

ryanair_payload = {
    "fares": [
        {
            "outbound": {
                "departureAirport": {"countryName": "Slovakia", "iataCode": "BTS",
                                     "name": "Bratislava"},
                "arrivalAirport": {"countryName": "Spain", "iataCode": "BCN",
                                   "name": "Barcelona"},
                "departureDate": "2026-10-17T22:45:00",
                "arrivalDate": "2026-10-18T01:20:00",
                "price": {"value": 14.99, "currencyCode": "EUR"},
                "flightNumber": "FR5719",
            },
            "inbound": {
                "departureAirport": {"iataCode": "BCN", "name": "Barcelona"},
                "arrivalAirport": {"iataCode": "BTS", "name": "Bratislava"},
                "departureDate": "2026-10-24T19:30:00",
                "arrivalDate": "2026-10-24T22:00:00",
                "price": {"value": 33.39, "currencyCode": "EUR"},
                "flightNumber": "FR5718",
            },
            "summary": {"price": {"value": 48.38, "currencyCode": "EUR"},
                        "tripDurationDays": 7},
        },
        {"outbound": {}, "summary": {}},   # битое предложение не должно ронять
    ]
}

query = SearchQuery(
    origin="BTS", dest_country="ES", dest_city=None,
    depart_from=date(2026, 10, 10), depart_to=date(2026, 10, 25),
    return_from=date(2026, 10, 20), return_to=date(2026, 10, 28),
)
ry = RyanairProvider.__new__(RyanairProvider)
parsed = [ry._parse_fare(f, query) for f in ryanair_payload["fares"]]
good = [p for p in parsed if p]
check("Ryanair: разобрал 1 из 2", len(good) == 1)
check("Ryanair: цена — сумма рейса туда-обратно", good and abs(good[0].price - 48.38) < 0.01)
check("Ryanair: обратный рейс на месте", good and good[0].return_at == datetime(2026, 10, 24, 19, 30))
check("Ryanair: ссылка на бронь построена", good and good[0].link.startswith("https://"))

avia_item = {
    "origin": "BTS", "destination": "MAD", "origin_airport": "BTS",
    "destination_airport": "MAD", "price": 96, "airline": "W6",
    "flight_number": "2284", "departure_at": "2026-10-15T07:00:00+02:00",
    "return_at": "2026-10-22T14:30:00+02:00", "transfers": 1,
    "return_transfers": 0, "duration": 320,
    "link": "/search/BTS1510MAD22101?t=abc",
}
av = AviasalesProvider.__new__(AviasalesProvider)
av.token = "x"
av.enabled = True
offer = av._parse(avia_item, query)
check("Aviasales: разобрал предложение", offer is not None)
check("Aviasales: абсолютная ссылка", offer and offer.link.startswith("https://www.aviasales.com/"))
check("Aviasales: пересадки учтены", offer and offer.transfers == 1)

out_of_window = dict(avia_item, departure_at="2026-12-01T07:00:00+02:00")
check("Aviasales: дата вне окна отброшена", av._parse(out_of_window, query) is None)

# ---------------------------------------------------------------------------
print("\n[4] Дедупликация и выбор лучшего")
base = datetime(2026, 10, 15, 7, 0)
dupes = [
    Offer("Ryanair", "BTS", "BCN", "Барселона", base, None, 42.0, "EUR", "FR", "FR5719"),
    Offer("Aviasales", "BTS", "BCN", "Барселона", base, None, 39.0, "EUR", "FR", "FR5719"),
    Offer("Aviasales", "BTS", "MAD", "Мадрид", base, None, 96.0, "EUR", "W6", "2284"),
]
deduped = search.dedupe(dupes)
check("одинаковый рейс схлопнут", len(deduped) == 2)
check("оставлен дешёвый", deduped[0].price == 39.0)
check("cheapest работает", search.cheapest(deduped).price == 39.0)
check("по одному на город", len(search.cheapest_per_destination(dupes)) == 2)

# ---------------------------------------------------------------------------
print("\n[5] Прогноз")
check("кривая: последние дни дороже, чем за 45", forecast_mod.lead_factor(2) > forecast_mod.lead_factor(45))
check("кривая: минимум в районе 45 дней",
      forecast_mod.lead_factor(45) < forecast_mod.lead_factor(120))

start = datetime(2026, 9, 1, 9, 0)
rng = random.Random(7)
falling = [(start + timedelta(hours=6 * i), 200 - 1.6 * i + rng.uniform(-4, 4)) for i in range(48)]
fc_fall = forecast_mod.build(falling, date(2026, 12, 20), now=start + timedelta(hours=6 * 47))
check("падающий ряд -> отрицательный тренд", fc_fall.slope_per_day < 0)
check("падающий ряд -> есть коридор", fc_fall.has_forecast and len(fc_fall.lower) == len(fc_fall.central))
check("коридор корректен", all(l <= c <= u for l, c, u in
                               zip(fc_fall.lower, fc_fall.central, fc_fall.upper)))
check("вердикт про ожидание", fc_fall.verdict in {"wait", "watch", "buy"})

rising = [(start + timedelta(hours=6 * i), 120 + 2.2 * i + rng.uniform(-3, 3)) for i in range(48)]
fc_rise = forecast_mod.build(rising, date(2026, 11, 10), now=start + timedelta(hours=6 * 47))
check("растущий ряд -> вердикт 'брать'", fc_rise.verdict == "buy", fc_rise.headline)

soon = forecast_mod.build(falling, date(2026, 9, 15), now=start + timedelta(hours=6 * 47))
check("вылет скоро -> 'брать сейчас'", soon.verdict == "buy", soon.headline)

empty = forecast_mod.build([], date(2026, 12, 1))
check("пустая история не падает", empty.verdict == "watch" and not empty.has_forecast)

one = forecast_mod.build([(start, 100.0)], date(2026, 12, 1), now=start)
check("одна точка не падает", one.current == 100.0)

# ---------------------------------------------------------------------------
print("\n[6] Хранилище")
config.DATA_DIR = OUT / "db"
config.DB_PATH = config.DATA_DIR / "test.db"
if config.DB_PATH.exists():
    config.DB_PATH.unlink()
storage.init_db()

tid = storage.add_tracker(
    user_id=1, chat_id=1, origin="BTS", dest_kind="country", dest_code="ES",
    dest_name="Испания", depart_from=date(2026, 10, 10), depart_to=date(2026, 10, 25),
    return_from=date(2026, 10, 20), return_to=date(2026, 10, 28), currency="EUR",
)
tracker = storage.get_tracker(tid)
check("трекер сохранён", tracker is not None and tracker.dest_code == "ES")
check("заголовок читаемый", "BTS ⇄ Испания" in tracker.title, tracker.title)
check("запрос собирается", tracker.to_query().dest_country == "ES")

storage.save_snapshot(tid, dupes, {date(2026, 10, 12): 39.0, date(2026, 10, 13): 55.0})
loaded, cal = storage.load_snapshot(tid)
check("снимок читается обратно", len(loaded) == 3 and len(cal) == 2)
check("ссылка и время пережили сериализацию", loaded[0].depart_at == base)

for i in range(10):
    storage.add_price_point(tid, 100 - i, "BCN", "Ryanair")
check("история пишется", len(storage.price_history(tid)) == 10)

storage.update_after_check(tid, 39.0, dupes[1])
check("лучшая цена записана", storage.get_tracker(tid).best_price == 39.0)
storage.set_active(tid, False)
check("пауза работает", not storage.get_tracker(tid).active)
check("список активных пуст", len(storage.list_trackers(1, only_active=True)) == 0)
storage.set_active(tid, True)
storage.save_settings(7, origin="VIE", currency="USD")
check("настройки сохраняются", storage.get_settings(7) == ("VIE", "USD"))

# ---------------------------------------------------------------------------
print("\n[7] Картинки")
random.seed(11)
cities = [("BCN", "Барселона", 38), ("VLC", "Валенсия", 44), ("AGP", "Малага", 51),
          ("MAD", "Мадрид", 63), ("PMI", "Пальма", 72), ("ALC", "Аликанте", 79),
          ("SVQ", "Севилья", 96), ("IBZ", "Ибица", 118), ("TFS", "Тенерифе", 141),
          ("BIO", "Бильбао", 154)]
table_offers = [
    Offer(
        "Ryanair" if i % 2 else "Aviasales", "BTS", code, name,
        datetime(2026, 10, 10 + i, 6 + i, 45), datetime(2026, 10, 20 + i, 19, 30),
        float(price), "EUR", "Ryanair (FR)" if i % 2 else "Wizz Air (W6)",
        f"FR{5000+i}", 0 if i % 2 else 1, 0, 155 + i * 12,
        "https://www.ryanair.com/",
    )
    for i, (code, name, price) in enumerate(cities)
]
png = charts.price_table(table_offers, "BTS ⇄ Испания, 10–25.10.2026", "EUR")
(OUT / "table.png").write_bytes(png)
check("таблица нарисована", len(png) > 20000, f"{len(png)} байт")

cal_data = {}
for i in range(62):
    day = date(2026, 10, 1) + timedelta(days=i)
    weekend = 1.35 if day.weekday() in (4, 6) else 1.0
    cal_data[day] = round(random.uniform(30, 85) * weekend, 0)
del cal_data[date(2026, 10, 8)]
del cal_data[date(2026, 11, 3)]
png = charts.price_calendar(cal_data, "BTS → Барселона: цена по дням", "EUR")
(OUT / "calendar.png").write_bytes(png)
check("календарь нарисован", len(png) > 20000, f"{len(png)} байт")

hist_start = datetime(2026, 9, 8, 8, 0)
history = []
price = 128.0
for i in range(72):
    price += random.uniform(-4.5, 3.2)
    price = max(52, price)
    history.append((hist_start + timedelta(hours=4 * i), round(price, 2)))
fc = forecast_mod.build(history, date(2026, 11, 20), now=history[-1][0])
png = charts.history_forecast(history, fc, "BTS ⇄ Испания: история и прогноз", "EUR")
(OUT / "forecast.png").write_bytes(png)
check("график прогноза нарисован", len(png) > 20000, f"{len(png)} байт")
print(f"       вердикт: {fc.verdict} — {fc.headline}")
print(f"       {fc.detail}")

insight = forecast_mod.weekday_insight(cal_data)
check("подсказка про дни недели есть", bool(insight), insight)
print(f"       {insight}")

# ---------------------------------------------------------------------------
print(f"\n{'='*58}\nИтого: {ok} ок, {fail} провалов")
print(f"Картинки: {OUT}")
sys.exit(1 if fail else 0)
