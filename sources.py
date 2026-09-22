"""Источники цен: общий интерфейс, модели данных и реестр."""
from __future__ import annotations

import abc
from dataclasses import dataclass, field
from datetime import date, datetime

import httpx

import config


@dataclass(slots=True)
class SearchQuery:
    """Что ищем."""
    origin: str                    # IATA города/аэропорта вылета
    dest_country: str | None       # ISO-2 страны назначения (поиск по стране)
    dest_city: str | None          # IATA города назначения (точечный поиск)
    depart_from: date              # начало окна вылета
    depart_to: date                # конец окна вылета
    return_from: date | None       # начало окна обратного (None = в одну сторону)
    return_to: date | None
    currency: str = "EUR"
    direct_only: bool = False
    max_stops: int | None = None

    @property
    def one_way(self) -> bool:
        return self.return_from is None


@dataclass(slots=True)
class Offer:
    """Одно предложение по перелёту, приведённое к общему виду."""
    source: str                    # "Ryanair", "Aviasales" ...
    origin: str
    destination: str
    destination_name: str
    depart_at: datetime
    return_at: datetime | None
    price: float
    currency: str
    airline: str = ""
    flight_number: str = ""
    transfers: int = 0
    return_transfers: int = 0
    duration_min: int | None = None
    link: str = ""
    found_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def key(self) -> str:
        """Ключ для дедупликации одинаковых перелётов из разных источников."""
        ret = self.return_at.strftime("%Y-%m-%dT%H:%M") if self.return_at else "-"
        return (
            f"{self.origin}-{self.destination}-"
            f"{self.depart_at.strftime('%Y-%m-%dT%H:%M')}-{ret}-"
            f"{self.flight_number or self.airline}"
        )

    @property
    def route_key(self) -> str:
        """Ключ маршрута без времени — для истории цен по направлению."""
        return f"{self.origin}-{self.destination}"


class Provider(abc.ABC):
    """Источник цен. Добавить новый сайт = добавить наследника."""

    name: str = "provider"
    enabled: bool = True

    @abc.abstractmethod
    async def search(self, query: SearchQuery) -> list[Offer]:
        """Вернуть предложения. Ошибки сети не выбрасывать — вернуть []."""

    async def calendar(self, query: SearchQuery) -> dict[date, float]:
        """Минимальная цена по дням вылета. Необязательный метод."""
        return {}


# ---------------------------------------------------------------------------
# Реестр
# ---------------------------------------------------------------------------
def build_providers(client: httpx.AsyncClient) -> list[Provider]:
    """Все источники, которые сейчас доступны.

    Чтобы добавить новый сайт — наследуй Provider и допиши его сюда.
    """
    from source_aviasales import AviasalesProvider
    from source_ryanair import RyanairProvider

    providers: list[Provider] = [RyanairProvider(client)]

    aviasales = AviasalesProvider(client, config.AVIASALES_TOKEN)
    if aviasales.enabled:
        providers.append(aviasales)

    return providers


def build_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=config.HTTP_TIMEOUT,
        follow_redirects=True,
        headers={
            "User-Agent": config.USER_AGENT,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-GB,en;q=0.9",
        },
    )
