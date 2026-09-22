"""Конфигурация бота. Всё читается из переменных окружения."""
from __future__ import annotations

import os
from pathlib import Path


def _load_dotenv(path: Path) -> None:
    """Подхватывает .env рядом с ботом — удобно при локальном запуске.

    Никаких зависимостей: формат простой, KEY=VALUE построчно.
    Уже заданные переменные окружения не перетираются, поэтому в облаке,
    где переменные приходят от платформы, файл ничего не ломает.
    """
    if not path.exists():
        return
    try:
        for raw in path.read_text("utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            # комментарий в конце строки
            if " #" in value:
                value = value.split(" #", 1)[0].strip()
            if key and key not in os.environ:
                os.environ[key] = value
    except Exception:
        pass


_load_dotenv(Path(__file__).parent / ".env")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_int(name: str, default: int) -> int:
    try:
        return int(_env(name) or default)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(_env(name) or default)
    except ValueError:
        return default


# --- Telegram -----------------------------------------------------------
BOT_TOKEN = _env("BOT_TOKEN") or _env("TELEGRAM_BOT_TOKEN")

# Если задан — бот отвечает только этим Telegram user id (через запятую).
# Пусто = отвечает всем.
ALLOWED_USERS = {
    int(x) for x in _env("ALLOWED_USERS").replace(" ", "").split(",") if x.isdigit()
}

# --- Источники цен ------------------------------------------------------
# Бесплатный токен Aviasales/Travelpayouts (необязательный, но сильно
# расширяет покрытие: 100+ агентств и обычные авиакомпании).
AVIASALES_TOKEN = _env("AVIASALES_TOKEN") or _env("TRAVELPAYOUTS_TOKEN")
# Партнёрская метка Travelpayouts (необязательно) — подставляется в ссылки.
AVIASALES_MARKER = _env("AVIASALES_MARKER")
# Рынок кэша Aviasales: ru / us / sk / cz ...
AVIASALES_MARKET = _env("AVIASALES_MARKET", "ru")

# --- Поведение ----------------------------------------------------------
DEFAULT_ORIGIN = _env("DEFAULT_ORIGIN", "BTS").upper()
DEFAULT_CURRENCY = _env("DEFAULT_CURRENCY", "EUR").upper()
# Как часто перепроверять цены, минут.
CHECK_INTERVAL_MIN = max(10, _env_int("CHECK_INTERVAL_MIN", 30))
# На сколько процентов цена должна упасть, чтобы прислать алерт.
ALERT_DROP_PCT = _env_float("ALERT_DROP_PCT", 5.0)
# Сколько направлений в стране опрашивать у Aviasales за один проход.
MAX_COUNTRY_CITIES = _env_int("MAX_COUNTRY_CITIES", 12)
# Сколько трекеров на пользователя.
MAX_TRACKERS_PER_USER = _env_int("MAX_TRACKERS_PER_USER", 20)
# Часовой пояс для отображения времени.
TIMEZONE = _env("TZ", "Europe/Bratislava")

# --- Хранилище ----------------------------------------------------------
# На Railway/Fly подключи volume и укажи DATA_DIR=/data, иначе история
# цен будет теряться при каждом редеплое.
DATA_DIR = Path(_env("DATA_DIR", "./data"))
DB_PATH = DATA_DIR / "beletiki.db"

HTTP_TIMEOUT = _env_float("HTTP_TIMEOUT", 20.0)
USER_AGENT = _env(
    "USER_AGENT",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0 Safari/537.36",
)


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
