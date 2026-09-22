"""Живая проверка источников без Telegram.

Дёргает настоящие API и показывает, что они реально отдали: сколько
предложений, за какое время, какие цены. Заодно рисует все три картинки
в папку probe_out, чтобы посмотреть их глазами.

Примеры:
    python probe.py                          # BTS -> Испания, ближайшие 30 дней
    python probe.py BTS Испания +45
    python probe.py BTS Барселона 10.10-25.10
    python probe.py VIE Италия октябрь --back +7
    python probe.py BTS BCN +30 --json       # сырой ответ, если что-то не так
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import config
import dates as dateparse
import forecast as forecast_mod
import geo
import search
from sources import Offer, SearchQuery, build_client, build_providers

OUT = Path(__file__).parent / "probe_out"


def line(char: str = "─", width: int = 76) -> None:
    print(char * width)


def money(value: float, currency: str) -> str:
    return f"{value:,.0f}".replace(",", " ") + " " + currency


async def main() -> int:
    ap = argparse.ArgumentParser(description="Живая проверка источников цен")
    ap.add_argument("origin", nargs="?", default=config.DEFAULT_ORIGIN,
                    help="откуда: BTS, Вена, VIE…")
    ap.add_argument("dest", nargs="?", default="Испания",
                    help="куда: страна или город")
    ap.add_argument("when", nargs="?", default="+30",
                    help="когда: +30, 10.10-25.10, октябрь…")
    ap.add_argument("--back", default=None,
                    help="обратно: +7, 25.10-30.10 (по умолчанию — в одну сторону)")
    ap.add_argument("--currency", default=config.DEFAULT_CURRENCY)
    ap.add_argument("--json", action="store_true", help="показать сырые предложения")
    ap.add_argument("--no-charts", action="store_true", help="не рисовать картинки")
    args = ap.parse_args()

    # --- разбор аргументов теми же функциями, что и в боте
    origin_place = geo.resolve(args.origin)
    origin = origin_place.code if origin_place and origin_place.kind == "city" \
        else args.origin.upper()

    dest = geo.resolve(args.dest)
    if not dest:
        print(f"Не понял направление {args.dest!r}. Попробуй «Испания», «Барселона» или «BCN».")
        return 1

    try:
        depart_from, depart_to = dateparse.parse_range(args.when)
    except dateparse.DateParseError as exc:
        print(f"Не понял даты: {exc}")
        return 1

    return_from = return_to = None
    if args.back:
        if args.back.startswith("+") and args.back[1:].strip().isdigit():
            days = int(args.back[1:].strip())
            return_from = depart_from + timedelta(days=days)
            return_to = depart_to + timedelta(days=days)
        else:
            try:
                return_from, return_to = dateparse.parse_range(args.back)
            except dateparse.DateParseError as exc:
                print(f"Не понял обратную дату: {exc}")
                return 1

    query = SearchQuery(
        origin=origin,
        dest_country=dest.code if dest.kind == "country" else None,
        dest_city=dest.code if dest.kind == "city" else None,
        depart_from=depart_from, depart_to=depart_to,
        return_from=return_from, return_to=return_to,
        currency=args.currency.upper(),
    )

    # --- что подключено
    line("═")
    print(f"  {origin} ({geo.city_name(origin)})  →  {dest.name}"
          f"  [{'страна' if dest.kind == 'country' else 'город'}: {dest.code}]")
    print(f"  вылет:   {dateparse.human(depart_from, depart_to)}")
    print(f"  обратно: {dateparse.human(return_from, return_to) if return_from else 'в одну сторону'}")
    line("═")

    client = build_client()
    providers = build_providers(client)
    print("\nИсточники:")
    for p in providers:
        print(f"  ✓ {p.name}")
    if not any(p.name == "Aviasales" for p in providers):
        print("  ✗ Aviasales — не задан AVIASALES_TOKEN, работает только Ryanair")

    # --- каждый источник по отдельности, чтобы видеть, кто что дал
    print("\nОпрашиваю по отдельности:")
    per_source: dict[str, list[Offer]] = {}
    for p in providers:
        started = time.monotonic()
        try:
            got = await p.search(query)
        except Exception as exc:
            print(f"  {p.name:<12} УПАЛ: {type(exc).__name__}: {exc}")
            per_source[p.name] = []
            continue
        elapsed = time.monotonic() - started
        per_source[p.name] = got
        if got:
            cheapest = min(g.price for g in got)
            cities = len({g.destination for g in got})
            print(f"  {p.name:<12} {len(got):>4} предложений, {cities} городов, "
                  f"от {money(cheapest, query.currency)}, за {elapsed:.1f} с")
        else:
            print(f"  {p.name:<12} пусто, за {elapsed:.1f} с")

    all_offers = search.dedupe([o for lst in per_source.values() for o in lst])
    raw_total = sum(len(v) for v in per_source.values())
    print(f"\nПосле склейки дублей: {len(all_offers)} из {raw_total}")

    if not all_offers:
        print("\nНичего не нашлось. Что проверить:")
        print("  • интернет и отсутствие корпоративного прокси/VPN, режущего запросы")
        print("  • даты — если окно слишком узкое, рейсов может не быть")
        print("  • город вылета — из BTS у Ryanair небогатая сеть, попробуй VIE")
        print("  • AVIASALES_TOKEN — без него источник всего один")
        await client.aclose()
        return 1

    # --- таблица в консоль
    print()
    line()
    print(f"{'цена':>10}  {'маршрут':<14} {'вылет':<17} {'перес.':<7} источник")
    line()
    rows = (search.cheapest_per_destination(all_offers, limit=15)
            if dest.kind == "country" else all_offers[:15])
    for o in rows:
        when = f"{o.depart_at:%d.%m %H:%M}"
        if o.return_at:
            when += f"→{o.return_at:%d.%m}"
        stops = "прямой" if (o.transfers + o.return_transfers) == 0 else \
            f"{o.transfers + o.return_transfers}"
        print(f"{money(o.price, o.currency):>10}  "
              f"{o.origin}→{o.destination} {o.destination_name[:7]:<7} "
              f"{when:<17} {stops:<7} {o.source}")
    line()

    best = rows[0]
    print(f"\nЛучшее: {money(best.price, best.currency)} — {best.origin}→{best.destination} "
          f"({best.destination_name}), {best.depart_at:%d.%m %H:%M}, "
          f"{best.airline or best.source}")
    if best.link:
        print(f"Ссылка: {best.link}")

    # --- календарь
    calendar_data: dict[date, float] = {}
    if query.dest_city:
        print("\nКалендарь цен по дням…")
        calendar_data = await search.gather_calendar(providers, query)
        if calendar_data:
            cheap_day = min(calendar_data, key=calendar_data.get)
            print(f"  дней с ценой: {len(calendar_data)}, "
                  f"минимум {cheap_day:%d.%m} — {money(calendar_data[cheap_day], query.currency)}")
            hint = forecast_mod.weekday_insight(calendar_data)
            if hint:
                print(f"  {hint}")
        else:
            print("  пусто (у источника нет кэша на эти дни)")
    else:
        print("\nКалендарь по дням строится только для конкретного города "
              "— для страны он пропускается, как и в боте.")

    # --- сырой ответ
    if args.json:
        print("\nСырые предложения:")
        print(json.dumps(
            [{"source": o.source, "dest": o.destination, "price": o.price,
              "depart": o.depart_at.isoformat(), "airline": o.airline,
              "transfers": o.transfers, "link": o.link[:80]} for o in all_offers[:20]],
            ensure_ascii=False, indent=2))

    # --- картинки
    if not args.no_charts:
        import charts
        OUT.mkdir(exist_ok=True)
        title = f"{origin} → {dest.name}, {dateparse.human(depart_from, depart_to)}"

        (OUT / "table.png").write_bytes(charts.price_table(rows, title, query.currency))
        print(f"\nКартинки в {OUT}:")
        print("  table.png")

        if calendar_data:
            (OUT / "calendar.png").write_bytes(
                charts.price_calendar(calendar_data, title, query.currency))
            print("  calendar.png")

        # для графика прогноза истории ещё нет — показываем на цене календаря,
        # чтобы было видно, как он будет выглядеть
        if len(calendar_data) >= 5:
            from datetime import datetime
            fake = [(datetime.combine(d, datetime.min.time()), p)
                    for d, p in sorted(calendar_data.items())][:40]
            fc = forecast_mod.build(fake, depart_from, now=fake[-1][0])
            (OUT / "forecast.png").write_bytes(
                charts.history_forecast(fake, fc, title + " (демо)", query.currency))
            print("  forecast.png  — демо: настоящий строится по истории замеров бота")

    await client.aclose()
    print("\nГотово.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except KeyboardInterrupt:
        print("\nПрервано.")
        sys.exit(130)
