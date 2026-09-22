"""Ryanair Fare Finder — работает без ключей.

Единственный источник, который умеет искать сразу по всей стране
(arrivalCountryCode) и отдаёт цену на каждый день месяца (cheapestPerDay).
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta

import httpx

import config
from sources import Offer, Provider, SearchQuery

log = logging.getLogger(__name__)

BASE = "https://services-api.ryanair.com/farfnd/v4"
BOOK_URL = (
    "https://www.ryanair.com/gb/en/trip/flights/select"
    "?adults=1&dateOut={date_out}&originIata={origin}&destinationIata={dest}"
)


class RyanairProvider(Provider):
    name = "Ryanair"

    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client

    # ------------------------------------------------------------------
    async def _get(self, path: str, params: dict) -> dict | None:
        url = f"{BASE}{path}"
        try:
            resp = await self.client.get(url, params=params)
            if resp.status_code == 429:
                await asyncio.sleep(3)
                resp = await self.client.get(url, params=params)
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:  # сеть/лимиты/смена схемы — не роняем проход
            log.warning("Ryanair %s: %s", path, exc)
            return None

    # ------------------------------------------------------------------
    async def search(self, query: SearchQuery) -> list[Offer]:
        params: dict[str, object] = {
            "departureAirportIataCode": query.origin,
            "outboundDepartureDateFrom": query.depart_from.isoformat(),
            "outboundDepartureDateTo": query.depart_to.isoformat(),
            "currency": query.currency,
            "limit": 200,
            "offset": 0,
        }
        if query.dest_city:
            params["arrivalAirportIataCode"] = query.dest_city
        elif query.dest_country:
            params["arrivalCountryCode"] = query.dest_country.lower()

        if query.one_way:
            path = "/oneWayFares"
        else:
            path = "/roundTripFares"
            params["inboundDepartureDateFrom"] = query.return_from.isoformat()
            params["inboundDepartureDateTo"] = query.return_to.isoformat()

        data = await self._get(path, params)
        if not data:
            return []

        offers: list[Offer] = []
        for fare in data.get("fares") or []:
            offer = self._parse_fare(fare, query)
            if offer:
                offers.append(offer)
        return offers

    # ------------------------------------------------------------------
    def _parse_fare(self, fare: dict, query: SearchQuery) -> Offer | None:
        try:
            out = fare.get("outbound") or {}
            inb = fare.get("inbound")
            summary = fare.get("summary") or {}

            dep_air = (out.get("departureAirport") or {}).get("iataCode", query.origin)
            arr = out.get("arrivalAirport") or {}
            arr_iata = arr.get("iataCode")
            if not arr_iata:
                return None

            price_block = (summary.get("price") or out.get("price") or {})
            price = price_block.get("value")
            if price is None:
                return None

            depart_at = datetime.fromisoformat(out["departureDate"])
            return_at = (
                datetime.fromisoformat(inb["departureDate"])
                if inb and inb.get("departureDate")
                else None
            )

            duration = None
            if out.get("arrivalDate"):
                delta = datetime.fromisoformat(out["arrivalDate"]) - depart_at
                duration = int(delta.total_seconds() // 60)

            return Offer(
                source=self.name,
                origin=dep_air,
                destination=arr_iata,
                destination_name=arr.get("name") or arr_iata,
                depart_at=depart_at,
                return_at=return_at,
                price=float(price),
                currency=price_block.get("currencyCode", query.currency),
                airline="Ryanair (FR)",
                flight_number=out.get("flightNumber", ""),
                transfers=0,
                return_transfers=0,
                duration_min=duration,
                link=BOOK_URL.format(
                    date_out=depart_at.date().isoformat(),
                    origin=dep_air,
                    dest=arr_iata,
                ),
            )
        except Exception as exc:
            log.debug("Ryanair: не разобрал предложение: %s", exc)
            return None

    # ------------------------------------------------------------------
    async def calendar(self, query: SearchQuery) -> dict[date, float]:
        """Цена по каждому дню — только для конкретного города назначения."""
        if not query.dest_city:
            return {}

        months: list[date] = []
        cursor = query.depart_from.replace(day=1)
        last = query.depart_to.replace(day=1)
        while cursor <= last and len(months) < 4:
            months.append(cursor)
            cursor = (cursor + timedelta(days=32)).replace(day=1)

        result: dict[date, float] = {}
        for month in months:
            data = await self._get(
                f"/oneWayFares/{query.origin}/{query.dest_city}/cheapestPerDay",
                {"outboundMonthOfDate": month.isoformat(), "currency": query.currency},
            )
            if not data:
                continue
            for fare in (data.get("outbound") or {}).get("fares") or []:
                if fare.get("soldOut") or fare.get("unavailable"):
                    continue
                price = (fare.get("price") or {}).get("value")
                day_raw = fare.get("day")
                if price is None or not day_raw:
                    continue
                day = date.fromisoformat(day_raw)
                if query.depart_from <= day <= query.depart_to:
                    result[day] = float(price)
        return result
