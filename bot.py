"""@beletiki_bot — постоянный мониторинг цен на авиабилеты.

Запуск: python bot.py  (нужен BOT_TOKEN в окружении)
"""
from __future__ import annotations

import asyncio
import html
import logging
from datetime import date, datetime, timedelta

import httpx
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    Update,
)
from telegram.constants import ChatAction, ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

import charts
import config
import dates as dateparse
import forecast as forecast_mod
import geo
import search
import storage
from sources import Offer, Provider, build_client, build_providers

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s | %(message)s", level=logging.INFO
)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("beletiki")

ASK_ORIGIN, ASK_DEST, ASK_DEPART, ASK_RETURN = range(4)

MENU = ReplyKeyboardMarkup(
    [["➕ Новое отслеживание", "📋 Мои отслеживания"], ["⚙️ Настройки", "❓ Помощь"]],
    resize_keyboard=True,
)

HELP_TEXT = """<b>Как это работает</b>

Ты говоришь, <b>куда</b> и <b>когда</b> — бот сам опрашивает источники
по кругу, круглосуточно, и пишет, как только цена падает.

<b>Куда</b> — страна или город, в любом падеже:
<code>Испания</code>, <code>в Испанию</code>, <code>Барселона</code>, <code>BCN</code>

<b>Когда</b> — как удобно:
<code>15.10</code> — конкретный день
<code>10.10-25.10</code> — окно дат
<code>октябрь</code> — весь месяц
<code>+60</code> — ближайшие 60 дней

<b>Команды</b>
/new — новое отслеживание
/list — список и карточки
/settings — город вылета и валюта
/check — проверить всё прямо сейчас

<b>Что показывает карточка</b>
📊 таблица — все найденные варианты со столбиками цен
🗓 календарь — цена по каждому дню месяца
📈 прогноз — история цены, коридор прогноза и вердикт «брать / ждать»"""


# ---------------------------------------------------------------------------
# вспомогательное
# ---------------------------------------------------------------------------
def allowed(update: Update) -> bool:
    if not config.ALLOWED_USERS:
        return True
    user = update.effective_user
    return bool(user and user.id in config.ALLOWED_USERS)


def providers_of(context: ContextTypes.DEFAULT_TYPE) -> list[Provider]:
    return context.application.bot_data["providers"]


def fmt_money(value: float, currency: str) -> str:
    return charts._fmt_money(value, currency)


def offer_line(offer: Offer, currency: str) -> str:
    stops = "прямой" if (offer.transfers + offer.return_transfers) == 0 else (
        f"{offer.transfers + offer.return_transfers} перес."
    )
    when = f"{offer.depart_at:%d.%m %H:%M}"
    if offer.return_at:
        when += f" → {offer.return_at:%d.%m}"
    name = html.escape(offer.destination_name)
    text = (
        f"<b>{fmt_money(offer.price, currency)}</b> · {offer.origin}→{offer.destination} "
        f"{name}\n{when} · {html.escape(offer.airline or offer.source)} · {stops}"
    )
    if offer.link:
        text += f"\n<a href=\"{html.escape(offer.link, quote=True)}\">открыть билет</a>"
    return text


def tracker_keyboard(tracker: storage.Tracker) -> InlineKeyboardMarkup:
    tid = tracker.id
    pause = ("▶️ Включить", f"resume:{tid}") if not tracker.active else ("⏸ Пауза", f"pause:{tid}")
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🔄 Проверить", callback_data=f"check:{tid}"),
                InlineKeyboardButton("📊 Таблица", callback_data=f"table:{tid}"),
            ],
            [
                InlineKeyboardButton("🗓 Календарь", callback_data=f"cal:{tid}"),
                InlineKeyboardButton("📈 Прогноз", callback_data=f"fc:{tid}"),
            ],
            [
                InlineKeyboardButton(pause[0], callback_data=pause[1]),
                InlineKeyboardButton("🗑 Удалить", callback_data=f"del:{tid}"),
            ],
        ]
    )


def tracker_card(tracker: storage.Tracker) -> str:
    status = "активно" if tracker.active else "на паузе"
    lines = [f"<b>#{tracker.id} · {html.escape(tracker.title)}</b>", f"Статус: {status}"]
    if tracker.best_price is not None:
        lines.append(f"Лучшая цена: <b>{fmt_money(tracker.best_price, tracker.currency)}</b>")
        if tracker.best_offer:
            offer = storage.offer_from_dict(tracker.best_offer)
            lines.append(
                f"{offer.origin}→{offer.destination} {html.escape(offer.destination_name)}, "
                f"{offer.depart_at:%d.%m %H:%M} · {html.escape(offer.airline or offer.source)}"
            )
            if offer.link:
                lines.append(f"<a href=\"{html.escape(offer.link, quote=True)}\">открыть билет</a>")
    else:
        lines.append("Цена ещё не найдена — первая проверка идёт.")
    if tracker.last_checked:
        lines.append(f"<i>Проверено: {tracker.last_checked:%d.%m %H:%M} UTC</i>")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# базовые команды
# ---------------------------------------------------------------------------
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not allowed(update):
        return
    origin, currency = storage.get_settings(update.effective_user.id)
    await update.message.reply_text(
        f"Привет! Слежу за ценами на билеты круглосуточно.\n\n"
        f"Сейчас вылет из <b>{origin}</b>, валюта <b>{currency}</b> — "
        f"поменять можно в настройках.\n\n"
        f"Жми «➕ Новое отслеживание» или пришли /new.",
        parse_mode=ParseMode.HTML,
        reply_markup=MENU,
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not allowed(update):
        return
    await update.message.reply_text(HELP_TEXT, parse_mode=ParseMode.HTML,
                                    reply_markup=MENU, disable_web_page_preview=True)


# ---------------------------------------------------------------------------
# создание отслеживания
# ---------------------------------------------------------------------------
async def new_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not allowed(update):
        return ConversationHandler.END

    user_id = update.effective_user.id
    if storage.count_trackers(user_id) >= config.MAX_TRACKERS_PER_USER:
        await update.message.reply_text(
            f"Достигнут лимит в {config.MAX_TRACKERS_PER_USER} активных отслеживаний. "
            "Удали или поставь на паузу лишние: /list"
        )
        return ConversationHandler.END

    origin, currency = storage.get_settings(user_id)
    context.user_data.clear()
    context.user_data["currency"] = currency

    keyboard = ReplyKeyboardMarkup(
        [[origin, "VIE", "BUD"], ["PRG", "KRK", "BTS"]], resize_keyboard=True,
        one_time_keyboard=True,
    )
    await update.message.reply_text(
        f"Откуда летим? Код аэропорта или город.\nПо умолчанию — <b>{origin}</b>.",
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
    )
    return ASK_ORIGIN


async def got_origin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    place = geo.resolve(text)
    if place and place.kind == "city":
        origin = place.code
    elif len(text) == 3 and text.isalpha():
        origin = text.upper()
    else:
        await update.message.reply_text(
            "Не узнал такой город. Пришли код аэропорта (например, BTS) или название."
        )
        return ASK_ORIGIN

    context.user_data["origin"] = origin
    await update.message.reply_text(
        f"Вылет из <b>{origin}</b> ({geo.city_name(origin)}).\n\n"
        "Куда летим? Страна или город — как угодно:\n"
        "<code>Испания</code> · <code>в Италию</code> · <code>Барселона</code> · <code>BCN</code>",
        parse_mode=ParseMode.HTML,
        reply_markup=ReplyKeyboardRemove(),
    )
    return ASK_DEST


async def got_dest(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    place = geo.resolve(update.message.text)
    if not place:
        await update.message.reply_text(
            "Не понял направление. Попробуй иначе: <code>Испания</code>, "
            "<code>Барселона</code> или код <code>BCN</code>.",
            parse_mode=ParseMode.HTML,
        )
        return ASK_DEST

    context.user_data["dest_kind"] = place.kind
    context.user_data["dest_code"] = place.code
    context.user_data["dest_name"] = place.name

    what = "по всей стране" if place.kind == "country" else "в город"
    keyboard = ReplyKeyboardMarkup(
        [["+30", "+60", "+90"], ["октябрь", "ноябрь", "декабрь"]],
        resize_keyboard=True, one_time_keyboard=True,
    )
    await update.message.reply_text(
        f"Ищем {what}: <b>{html.escape(place.name)}</b>.\n\n"
        "Когда вылет?\n"
        "<code>15.10</code> — день · <code>10.10-25.10</code> — окно · "
        "<code>октябрь</code> — месяц · <code>+60</code> — ближайшие 60 дней",
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
    )
    return ASK_DEPART


async def got_depart(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    try:
        start, end = dateparse.parse_range(update.message.text)
    except dateparse.DateParseError:
        await update.message.reply_text(
            "Не разобрал дату. Примеры: <code>15.10</code>, <code>10.10-25.10</code>, "
            "<code>ноябрь</code>, <code>+45</code>.",
            parse_mode=ParseMode.HTML,
        )
        return ASK_DEPART

    if end < date.today():
        await update.message.reply_text("Эти даты уже прошли. Пришли будущие.")
        return ASK_DEPART

    start = max(start, date.today())
    context.user_data["depart"] = (start, end)

    keyboard = ReplyKeyboardMarkup(
        [["в одну сторону"], ["+7 дней", "+14 дней"]], resize_keyboard=True,
        one_time_keyboard=True,
    )
    await update.message.reply_text(
        f"Вылет: <b>{dateparse.human(start, end)}</b>.\n\n"
        "Когда обратно? Дата, окно дат, «+7 дней» (через неделю после вылета) "
        "или «в одну сторону».",
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
    )
    return ASK_RETURN


async def got_return(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip().lower()
    depart_from, depart_to = context.user_data["depart"]
    return_from = return_to = None

    if text not in {"в одну сторону", "одну сторону", "нет", "-", "one way"}:
        import re as _re

        rel = _re.fullmatch(r"\+\s*(\d{1,3})\s*(?:дн\w*|д)?", text)
        if rel:
            days = int(rel.group(1))
            return_from = depart_from + timedelta(days=days)
            return_to = depart_to + timedelta(days=days)
        else:
            try:
                return_from, return_to = dateparse.parse_range(text)
            except dateparse.DateParseError:
                await update.message.reply_text(
                    "Не разобрал. Пришли дату (<code>25.10</code>), окно "
                    "(<code>25.10-30.10</code>), «+7 дней» или «в одну сторону».",
                    parse_mode=ParseMode.HTML,
                )
                return ASK_RETURN

        if return_to < depart_from:
            await update.message.reply_text("Обратный раньше вылета. Попробуй ещё раз.")
            return ASK_RETURN

    tracker_id = storage.add_tracker(
        user_id=update.effective_user.id,
        chat_id=update.effective_chat.id,
        origin=context.user_data["origin"],
        dest_kind=context.user_data["dest_kind"],
        dest_code=context.user_data["dest_code"],
        dest_name=context.user_data["dest_name"],
        depart_from=depart_from,
        depart_to=depart_to,
        return_from=return_from,
        return_to=return_to,
        currency=context.user_data.get("currency", config.DEFAULT_CURRENCY),
    )

    tracker = storage.get_tracker(tracker_id)
    await update.message.reply_text(
        f"Готово. Отслеживание <b>#{tracker_id}</b> запущено:\n"
        f"{html.escape(tracker.title)}\n\n"
        f"Проверяю каждые {config.CHECK_INTERVAL_MIN} минут и пишу, "
        f"когда цена упадёт на {config.ALERT_DROP_PCT:.0f}% и больше.\n\n"
        "Ищу первый раз, это займёт полминуты…",
        parse_mode=ParseMode.HTML,
        reply_markup=MENU,
    )
    context.user_data.clear()

    context.application.create_task(
        run_check(context.application, tracker, announce_chat=update.effective_chat.id)
    )
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.clear()
    await update.message.reply_text("Отменил.", reply_markup=MENU)
    return ConversationHandler.END


# ---------------------------------------------------------------------------
# список и карточки
# ---------------------------------------------------------------------------
async def cmd_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not allowed(update):
        return
    trackers = storage.list_trackers(update.effective_user.id, only_active=False)
    if not trackers:
        await update.message.reply_text(
            "Пока пусто. Создай первое: /new", reply_markup=MENU
        )
        return

    for tracker in trackers:
        await update.message.reply_text(
            tracker_card(tracker),
            parse_mode=ParseMode.HTML,
            reply_markup=tracker_keyboard(tracker),
            disable_web_page_preview=True,
        )


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    action, _, raw_id = query.data.partition(":")
    tracker = storage.get_tracker(int(raw_id))
    if not tracker:
        await query.edit_message_text("Это отслеживание уже удалено.")
        return

    chat_id = query.message.chat_id

    if action == "del":
        storage.delete_tracker(tracker.id)
        await query.edit_message_text(f"Удалил #{tracker.id}.")
        return

    if action in {"pause", "resume"}:
        storage.set_active(tracker.id, action == "resume")
        tracker = storage.get_tracker(tracker.id)
        await query.edit_message_text(
            tracker_card(tracker), parse_mode=ParseMode.HTML,
            reply_markup=tracker_keyboard(tracker), disable_web_page_preview=True,
        )
        return

    if action == "check":
        await context.bot.send_chat_action(chat_id, ChatAction.TYPING)
        await run_check(context.application, tracker, announce_chat=chat_id, force_report=True)
        return

    if action == "table":
        await send_table(context.application, tracker, chat_id)
        return

    if action == "cal":
        await send_calendar(context.application, tracker, chat_id)
        return

    if action == "fc":
        await send_forecast(context.application, tracker, chat_id)
        return


# ---------------------------------------------------------------------------
# отчёты
# ---------------------------------------------------------------------------
async def send_table(app: Application, tracker: storage.Tracker, chat_id: int) -> None:
    offers, _ = storage.load_snapshot(tracker.id)
    if not offers:
        await app.bot.send_message(chat_id, "Ещё нет результатов — нажми «🔄 Проверить».")
        return

    rows = (
        search.cheapest_per_destination(offers, limit=12)
        if tracker.dest_kind == "country"
        else sorted(offers, key=lambda o: o.price)[:12]
    )
    try:
        png = await asyncio.to_thread(
            charts.price_table, rows, tracker.title, tracker.currency
        )
    except Exception as exc:
        log.exception("таблица не собралась")
        await app.bot.send_message(chat_id, f"Не смог построить таблицу: {exc}")
        return

    best = rows[0]
    await app.bot.send_photo(
        chat_id, png,
        caption=f"<b>Лучшее сейчас</b>\n{offer_line(best, tracker.currency)}",
        parse_mode=ParseMode.HTML,
    )


async def send_calendar(app: Application, tracker: storage.Tracker, chat_id: int) -> None:
    _, cal = storage.load_snapshot(tracker.id)
    if not cal:
        query = tracker.to_query()
        if not query.dest_city:
            await app.bot.send_message(
                chat_id,
                "Календарь по дням строится для конкретного города. "
                "Создай отслеживание на город — например, «Барселона».",
            )
            return
        cal = await search.gather_calendar(app.bot_data["providers"], query)
        if cal:
            offers, _ = storage.load_snapshot(tracker.id)
            storage.save_snapshot(tracker.id, offers, cal)

    if not cal:
        await app.bot.send_message(chat_id, "Календарь цен пока пуст — попробуй позже.")
        return

    try:
        png = await asyncio.to_thread(
            charts.price_calendar, cal, tracker.title, tracker.currency
        )
    except Exception as exc:
        log.exception("календарь не собрался")
        await app.bot.send_message(chat_id, f"Не смог построить календарь: {exc}")
        return

    caption = "Цена по дням вылета."
    insight = forecast_mod.weekday_insight(cal)
    if insight:
        caption += f"\n{insight}"
    await app.bot.send_photo(chat_id, png, caption=caption)


async def send_forecast(app: Application, tracker: storage.Tracker, chat_id: int) -> None:
    history = storage.price_history(tracker.id)
    if len(history) < 2:
        await app.bot.send_message(
            chat_id,
            "Истории пока мало — нужно хотя бы две проверки. "
            f"Бот проверяет каждые {config.CHECK_INTERVAL_MIN} мин, "
            "вернись через час.",
        )
        return

    fc = forecast_mod.build(history, tracker.depart_from)
    try:
        png = await asyncio.to_thread(
            charts.history_forecast, history, fc, tracker.title, tracker.currency
        )
    except Exception as exc:
        log.exception("прогноз не собрался")
        await app.bot.send_message(chat_id, f"Не смог построить график: {exc}")
        return

    icon = {"buy": "🟢", "wait": "🟠"}.get(fc.verdict, "⚪️")
    text = [f"{icon} <b>{html.escape(fc.headline)}</b>", html.escape(fc.detail)]
    text.append(
        f"\nСейчас: <b>{fmt_money(fc.current, tracker.currency)}</b> · "
        f"мин. за наблюдение: {fmt_money(fc.observed_min, tracker.currency)} · "
        f"до вылета {fc.days_to_departure} дн."
    )
    await app.bot.send_photo(
        chat_id, png, caption="\n".join(text), parse_mode=ParseMode.HTML
    )


# ---------------------------------------------------------------------------
# проверка цен
# ---------------------------------------------------------------------------
async def run_check(
    app: Application,
    tracker: storage.Tracker,
    announce_chat: int | None = None,
    force_report: bool = False,
) -> None:
    providers = app.bot_data["providers"]
    query = tracker.to_query()

    try:
        offers = await search.gather_offers(providers, query)
    except Exception:
        log.exception("проверка #%s упала", tracker.id)
        if announce_chat:
            await app.bot.send_message(announce_chat, "Источники не ответили, попробую позже.")
        return

    calendar_data: dict[date, float] = {}
    if query.dest_city:
        try:
            calendar_data = await search.gather_calendar(providers, query)
        except Exception:
            log.warning("календарь #%s не собрался", tracker.id)

    if not offers:
        storage.update_after_check(tracker.id, tracker.best_price, None)
        if announce_chat:
            await app.bot.send_message(
                announce_chat,
                "Ничего не нашлось на эти даты. Попробуй шире окно дат "
                "или другой город вылета.",
            )
        return

    best = search.cheapest(offers)
    previous = tracker.best_price

    storage.save_snapshot(tracker.id, offers, calendar_data)
    storage.add_price_point(tracker.id, best.price, best.destination, best.source)
    storage.update_after_check(tracker.id, best.price, best)

    should_alert = False
    prefix = ""
    if previous is not None and best.price < previous:
        drop = (previous - best.price) / previous * 100
        if drop >= config.ALERT_DROP_PCT:
            should_alert = True
            prefix = (
                f"📉 <b>Цена упала на {drop:.0f}%</b> "
                f"({fmt_money(previous, tracker.currency)} → "
                f"{fmt_money(best.price, tracker.currency)})\n\n"
            )
    if tracker.max_price and best.price <= tracker.max_price:
        should_alert = True
        prefix = prefix or f"🎯 <b>Цена в пределах твоего лимита</b>\n\n"

    chat_id = announce_chat or tracker.chat_id
    if should_alert or force_report:
        if should_alert:
            storage.mark_alert(tracker.id)
        text = (
            f"{prefix}<b>#{tracker.id} · {html.escape(tracker.title)}</b>\n\n"
            f"{offer_line(best, tracker.currency)}"
        )
        await app.bot.send_message(
            chat_id, text, parse_mode=ParseMode.HTML, disable_web_page_preview=True
        )
        fresh = storage.get_tracker(tracker.id)
        await send_table(app, fresh, chat_id)


async def check_all(context: ContextTypes.DEFAULT_TYPE) -> None:
    trackers = storage.list_trackers(only_active=True)
    if not trackers:
        return
    log.info("проверяю %s отслеживаний", len(trackers))

    for tracker in trackers:
        # трекер с прошедшими датами гасим сам
        if tracker.depart_to < date.today():
            storage.set_active(tracker.id, False)
            try:
                await context.bot.send_message(
                    tracker.chat_id,
                    f"Отслеживание #{tracker.id} ({html.escape(tracker.title)}) "
                    "завершено — даты прошли.",
                    parse_mode=ParseMode.HTML,
                )
            except Exception:
                pass
            continue
        try:
            await run_check(context.application, tracker)
        except Exception:
            log.exception("проверка #%s не прошла", tracker.id)
        await asyncio.sleep(2)


async def cmd_check_now(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not allowed(update):
        return
    trackers = storage.list_trackers(update.effective_user.id, only_active=True)
    if not trackers:
        await update.message.reply_text("Нечего проверять. Создай отслеживание: /new")
        return
    await update.message.reply_text(f"Проверяю {len(trackers)} шт…")
    for tracker in trackers:
        await run_check(context.application, tracker,
                        announce_chat=update.effective_chat.id, force_report=True)


# ---------------------------------------------------------------------------
# настройки
# ---------------------------------------------------------------------------
async def cmd_settings(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not allowed(update):
        return
    user_id = update.effective_user.id
    args = context.args if hasattr(context, "args") else []

    if args:
        for arg in args:
            token = arg.strip().upper()
            if len(token) == 3 and token.isalpha():
                if token in {"EUR", "USD", "RUB", "GBP", "CZK", "PLN"}:
                    storage.save_settings(user_id, currency=token)
                else:
                    storage.save_settings(user_id, origin=token)
        origin, currency = storage.get_settings(user_id)
        await update.message.reply_text(
            f"Сохранил: вылет из <b>{origin}</b>, валюта <b>{currency}</b>.",
            parse_mode=ParseMode.HTML, reply_markup=MENU,
        )
        return

    origin, currency = storage.get_settings(user_id)
    sources = ", ".join(p.name for p in providers_of(context))
    extra = ""
    if not config.AVIASALES_TOKEN:
        extra = (
            "\n\n<b>Подключено только Ryanair.</b> Чтобы бот видел все остальные "
            "авиакомпании и агентства, добавь бесплатный токен Aviasales "
            "в переменную <code>AVIASALES_TOKEN</code> "
            "(регистрация на travelpayouts.com, токен выдают сразу)."
        )
    await update.message.reply_text(
        f"<b>Настройки</b>\nВылет из: <b>{origin}</b>\nВалюта: <b>{currency}</b>\n"
        f"Проверка каждые: <b>{config.CHECK_INTERVAL_MIN} мин</b>\n"
        f"Порог алерта: <b>−{config.ALERT_DROP_PCT:.0f}%</b>\n"
        f"Источники: <b>{sources}</b>{extra}\n\n"
        "Поменять: <code>/settings VIE</code> или <code>/settings VIE USD</code>",
        parse_mode=ParseMode.HTML, reply_markup=MENU, disable_web_page_preview=True,
    )


# ---------------------------------------------------------------------------
# запуск
# ---------------------------------------------------------------------------
async def on_startup(app: Application) -> None:
    client = build_client()
    app.bot_data["client"] = client
    app.bot_data["providers"] = build_providers(client)
    await asyncio.to_thread(geo.load_extra_data)
    names = ", ".join(p.name for p in app.bot_data["providers"])
    log.info("источники: %s", names)


async def on_shutdown(app: Application) -> None:
    client: httpx.AsyncClient | None = app.bot_data.get("client")
    if client:
        await client.aclose()


def main() -> None:
    if not config.BOT_TOKEN:
        raise SystemExit("Не задан BOT_TOKEN. Добавь переменную окружения и запусти снова.")

    storage.init_db()

    app = (
        Application.builder()
        .token(config.BOT_TOKEN)
        .post_init(on_startup)
        .post_shutdown(on_shutdown)
        .build()
    )

    conversation = ConversationHandler(
        entry_points=[
            CommandHandler("new", new_start),
            MessageHandler(filters.Regex(r"^➕ Новое отслеживание$"), new_start),
        ],
        states={
            ASK_ORIGIN: [MessageHandler(filters.TEXT & ~filters.COMMAND, got_origin)],
            ASK_DEST: [MessageHandler(filters.TEXT & ~filters.COMMAND, got_dest)],
            ASK_DEPART: [MessageHandler(filters.TEXT & ~filters.COMMAND, got_depart)],
            ASK_RETURN: [MessageHandler(filters.TEXT & ~filters.COMMAND, got_return)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        allow_reentry=True,
    )

    app.add_handler(conversation)
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("list", cmd_list))
    app.add_handler(CommandHandler("check", cmd_check_now))
    app.add_handler(CommandHandler("settings", cmd_settings))
    app.add_handler(MessageHandler(filters.Regex(r"^📋 Мои отслеживания$"), cmd_list))
    app.add_handler(MessageHandler(filters.Regex(r"^⚙️ Настройки$"), cmd_settings))
    app.add_handler(MessageHandler(filters.Regex(r"^❓ Помощь$"), cmd_help))
    app.add_handler(CallbackQueryHandler(on_button))

    app.job_queue.run_repeating(
        check_all,
        interval=timedelta(minutes=config.CHECK_INTERVAL_MIN),
        first=timedelta(seconds=45),
        name="check_all",
    )

    log.info("бот запущен, проверка каждые %s мин", config.CHECK_INTERVAL_MIN)
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
