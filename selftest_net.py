"""Проверка сетевого слоя на поддельном транспорте: какие URL и параметры
уходят в источники, и что бот переживает их отказы."""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).parent))

import httpx

import logging
logging.disable(logging.WARNING)

import config
import search
from source_aviasales import AviasalesProvider
from source_ryanair import RyanairProvider
from sources import SearchQuery

ok = fail = 0
seen: list[httpx.Request] = []


def check(name: str, cond: bool, note: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  ok   {name}")
    else:
        fail += 1
        print(f"  FAIL {name} {note}")


def params_of(req: httpx.Request) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlparse(str(req.url)).query).items()}


RY_FARE = {
    "outbound": {
        "departureAirport": {"iataCode": "BTS", "name": "Bratislava"},
        "arrivalAirport": {"iataCode": "BCN", "name": "Barcelona"},
        "departureDate": "2026-10-17T22:45:00",
        "arrivalDate": "2026-10-18T01:20:00",
        "price": {"value": 14.99, "currencyCode": "EUR"},
        "flightNumber": "FR5719",
    },
    "summary": {"price": {"value": 14.99, "currencyCode": "EUR"}},
}

AV_ITEM = {
    "origin": "BTS", "destination": "MAD", "price": 96, "airline": "W6",
    "flight_number": "2284", "departure_at": "2026-10-15T07:00:00+02:00",
    "transfers": 1, "link": "/search/x",
}


def handler(request: httpx.Request) -> httpx.Response:
    seen.append(request)
    path = urlparse(str(request.url)).path

    if "/farfnd/" in path and "cheapestPerDay" in path:
        return httpx.Response(200, json={"outbound": {"fares": [
            {"day": "2026-10-12", "departureDate": "2026-10-12T06:00:00",
             "arrivalDate": "2026-10-12T08:00:00",
             "price": {"value": 19.99, "currencyCode": "EUR"},
             "soldOut": False, "unavailable": False},
            {"day": "2026-10-13", "price": {"value": 9.99}, "soldOut": True,
             "unavailable": False},
            {"day": "2026-11-20", "departureDate": "2026-11-20T06:00:00",
             "price": {"value": 5.0}, "soldOut": False, "unavailable": False},
        ]}})
    if "/farfnd/" in path:
        return httpx.Response(200, json={"fares": [RY_FARE], "size": 1})
    if "city-directions" in path:
        return httpx.Response(200, json={"success": True,
                                         "data": {"MAD": {}, "BCN": {}, "PRG": {}}})
    if "prices_for_dates" in path:
        return httpx.Response(200, json={"success": True, "data": [AV_ITEM]})
    if "grouped_prices" in path:
        return httpx.Response(200, json={"success": True,
                                         "data": {"2026-10-12": {"price": 88}}})
    return httpx.Response(404, json={})


def make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="")


async def main() -> None:
    config.AVIASALES_TOKEN = "TESTTOKEN"
    config.MAX_COUNTRY_CITIES = 5

    async with make_client() as client:
        ry = RyanairProvider(client)
        av = AviasalesProvider(client, "TESTTOKEN")

        # --- 1. Ryanair: поиск по стране, в одну сторону
        print("\n[1] Ryanair: страна, в одну сторону")
        seen.clear()
        q = SearchQuery("BTS", "ES", None, date(2026, 10, 10), date(2026, 10, 25),
                        None, None, "EUR")
        offers = await ry.search(q)
        p = params_of(seen[0])
        check("путь oneWayFares", "/farfnd/v4/oneWayFares" in str(seen[0].url), str(seen[0].url))
        check("код страны в нижнем регистре", p.get("arrivalCountryCode") == "es", p)
        check("окно вылета передано",
              p.get("outboundDepartureDateFrom") == "2026-10-10"
              and p.get("outboundDepartureDateTo") == "2026-10-25", p)
        check("нет параметров обратного рейса", "inboundDepartureDateFrom" not in p, p)
        check("предложение разобрано", len(offers) == 1 and offers[0].price == 14.99)

        # --- 2. Ryanair: конкретный город, туда-обратно
        print("\n[2] Ryanair: город, туда-обратно")
        seen.clear()
        q2 = SearchQuery("BTS", None, "BCN", date(2026, 10, 10), date(2026, 10, 14),
                         date(2026, 10, 20), date(2026, 10, 24), "EUR")
        await ry.search(q2)
        p = params_of(seen[0])
        check("путь roundTripFares", "/farfnd/v4/roundTripFares" in str(seen[0].url))
        check("код аэропорта прилёта", p.get("arrivalAirportIataCode") == "BCN", p)
        check("окно обратного рейса передано",
              p.get("inboundDepartureDateFrom") == "2026-10-20"
              and p.get("inboundDepartureDateTo") == "2026-10-24", p)
        check("страна не передаётся вместе с городом", "arrivalCountryCode" not in p, p)

        # --- 3. Ryanair: календарь по месяцам
        print("\n[3] Ryanair: календарь")
        seen.clear()
        cal = await ry.calendar(q2)
        check("URL календаря правильный",
              "/farfnd/v4/oneWayFares/BTS/BCN/cheapestPerDay" in str(seen[0].url),
              str(seen[0].url))
        check("месяц передан первым числом",
              params_of(seen[0]).get("outboundMonthOfDate") == "2026-10-01")
        check("проданные дни отброшены", date(2026, 10, 13) not in cal, cal)
        check("дни вне окна отброшены", date(2026, 11, 20) not in cal, cal)
        check("нужный день на месте", cal.get(date(2026, 10, 12)) == 19.99, cal)

        # --- 4. Aviasales: страна -> перебор городов
        print("\n[4] Aviasales: страна разворачивается в города")
        seen.clear()
        offers = await av.search(q)
        paths = [urlparse(str(r.url)).path for r in seen]
        check("сначала спрашивает популярные направления",
              "city-directions" in paths[0], paths[:1])
        dest_calls = [params_of(r) for r in seen if "prices_for_dates" in str(r.url)]
        destinations = {d["destination"] for d in dest_calls}
        check("опрошены города Испании, но не Прага",
              "MAD" in destinations and "BCN" in destinations and "PRG" not in destinations,
              destinations)
        check("токен уходит в запросе", dest_calls[0].get("token") == "TESTTOKEN")
        check("месяц вылета, а не диапазон", dest_calls[0].get("departure_at") == "2026-10",
              dest_calls[0])
        check("one_way=true для рейса в одну сторону",
              dest_calls[0].get("one_way") == "true", dest_calls[0])
        check("есть предложения", len(offers) >= 1)

        # --- 5. Aviasales выключается, когда токена нет нигде
        print("\n[5] Aviasales без токена")
        saved = config.AVIASALES_TOKEN
        config.AVIASALES_TOKEN = ""
        av_off = AviasalesProvider(client, "")
        check("провайдер выключен", av_off.enabled is False)
        check("поиск возвращает пусто", await av_off.search(q) == [])
        check("календарь возвращает пусто", await av_off.calendar(q) == {})
        config.AVIASALES_TOKEN = saved
        check("токен из конфига подхватывается",
              AviasalesProvider(client, "").enabled is True)

    # --- 6. Устойчивость: один источник падает, второй работает
    print("\n[6] Падение источника не ломает проход")

    def broken(request: httpx.Request) -> httpx.Response:
        if "travelpayouts" in str(request.url):
            raise httpx.ConnectError("сеть недоступна")
        return handler(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(broken)) as client:
        ry = RyanairProvider(client)
        av = AviasalesProvider(client, "TESTTOKEN")
        q = SearchQuery("BTS", "ES", None, date(2026, 10, 10), date(2026, 10, 25),
                        None, None, "EUR")
        offers = await search.gather_offers([ry, av], q)
        check("Ryanair отдал результат, несмотря на падение Aviasales",
              len(offers) == 1 and offers[0].source == "Ryanair", offers)

    # --- 7. Сервер отвечает мусором
    print("\n[7] Мусор от сервера")

    def garbage(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>503 Service Unavailable</html>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(garbage)) as client:
        ry = RyanairProvider(client)
        check("не-JSON не роняет", await ry.search(q) == [])

    def server_error(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(server_error)) as client:
        ry = RyanairProvider(client)
        av = AviasalesProvider(client, "T")
        check("500 не роняет Ryanair", await ry.search(q) == [])
        check("500 не роняет Aviasales", await av.search(q) == [])

    # --- 8. Повтор при 429
    print("\n[8] Лимит запросов (429)")
    calls = {"n": 0}

    def limited(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, json={})
        return httpx.Response(200, json={"fares": [RY_FARE], "size": 1})

    async with httpx.AsyncClient(transport=httpx.MockTransport(limited)) as client:
        ry = RyanairProvider(client)
        offers = await ry.search(q)
        check("после 429 запрос повторяется", calls["n"] == 2, calls)
        check("со второй попытки результат есть", len(offers) == 1)

    print(f"\n{'='*58}\nИтого: {ok} ок, {fail} провалов")
    sys.exit(1 if fail else 0)


asyncio.run(main())
