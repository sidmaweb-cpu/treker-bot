"""Обработчики статистики, AI-сводки дня и ручных напоминаний."""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, time, timedelta

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.filters.state import StateFilter
from aiogram.types import CallbackQuery, Message

from .. import ai
from .. import keyboards as K
from .. import texts as T
from ..config import Config
from ..dates import human_due
from ..db import Database
from .common import edit_or_send

logger = logging.getLogger(__name__)

router = Router(name="stats")

_DATE_OFFSETS = {"сегодня": 0, "завтра": 1, "послезавтра": 2}
_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")

REMIND_USAGE = (
    "Формат напоминания:\n"
    "<code>/remind 15:00 позвонить клиенту</code>\n"
    "<code>/remind завтра 09:00 сдать отчёт</code>"
)


# ----------------------------------------------------------------------
# Статистика
# ----------------------------------------------------------------------
async def _stats_text(db: Database, user_id: int) -> str:
    return T.render_stats(db.user_stats(user_id))


@router.message(Command("stats"))
async def cmd_stats(message: Message, db: Database) -> None:
    """/stats — сводная статистика."""
    await message.answer(
        await _stats_text(db, message.from_user.id),
        reply_markup=K.stats_menu(),
    )


@router.message(F.text == T.MENU_STATS, StateFilter(None))
async def menu_stats(message: Message, db: Database) -> None:
    """Кнопка «📊 Статистика»."""
    await message.answer(
        await _stats_text(db, message.from_user.id),
        reply_markup=K.stats_menu(),
    )


@router.callback_query(F.data == K.CB_STATS_REFRESH)
async def cb_refresh(cb: CallbackQuery, db: Database) -> None:
    """🔄 Обновить — пересчитать статистику."""
    await cb.answer()
    await edit_or_send(
        cb,
        await _stats_text(db, cb.from_user.id),
        K.stats_menu(),
    )


# ----------------------------------------------------------------------
# Сводка дня
# ----------------------------------------------------------------------
def _summary_payload(db: Database, user_id: int) -> dict:
    """Готовит агрегированные данные для AI или демо-шаблона."""
    stats = db.user_stats(user_id)
    checked = db.checked_today_ids(user_id)

    habits = []
    for habit in db.list_habits(user_id):
        current, best = db.habit_streak(habit.id)
        habits.append(
            {
                "title": habit.title,
                "streak": current,
                "best": best,
                "checked_today": habit.id in checked,
            }
        )

    return {
        **stats,
        "overdue_titles": [t.title for t in db.overdue_tasks(user_id, limit=10)],
        "pending_titles": [t.title for t in db.list_tasks(user_id, "active", limit=5)],
        "habits": habits,
    }


async def _summary_text(db: Database, cfg: Config, user_id: int) -> str:
    payload = _summary_payload(db, user_id)
    text, source = await ai.daily_summary(
        payload, api_key=cfg.openai_api_key, model=cfg.openai_model
    )
    return f"{text}\n\n<i>{T.SOURCE_NOTE[source]}</i>"


@router.message(Command("summary"))
async def cmd_summary(message: Message, db: Database, cfg: Config) -> None:
    """/summary — сводка дня."""
    await message.answer(
        await _summary_text(db, cfg, message.from_user.id),
        reply_markup=K.stats_menu(),
    )


@router.callback_query(F.data == K.CB_STATS_SUMMARY)
async def cb_summary(cb: CallbackQuery, db: Database, cfg: Config) -> None:
    """🤖 Сводка дня из экрана статистики."""
    await cb.answer()
    await edit_or_send(
        cb,
        await _summary_text(db, cfg, cb.from_user.id),
        K.stats_menu(),
    )


# ----------------------------------------------------------------------
# Ручные напоминания
# ----------------------------------------------------------------------
@router.message(Command("remind"))
async def cmd_remind(message: Message, db: Database) -> None:
    """/remind [дата] HH:MM текст — поставить напоминание."""
    args = (message.text or "").split()
    if len(args) < 3:
        await message.answer(REMIND_USAGE, reply_markup=K.stats_menu())
        return

    index = 1
    day_offset = 0
    if args[index].lower() in _DATE_OFFSETS:
        day_offset = _DATE_OFFSETS[args[index].lower()]
        index += 1

    if index >= len(args):
        await message.answer(REMIND_USAGE, reply_markup=K.stats_menu())
        return

    match = _TIME_RE.match(args[index])
    if not match:
        await message.answer(REMIND_USAGE, reply_markup=K.stats_menu())
        return

    hour, minute = int(match.group(1)), int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        await message.answer(REMIND_USAGE, reply_markup=K.stats_menu())
        return

    body = " ".join(args[index + 1 :]).strip()
    if not body:
        await message.answer(REMIND_USAGE, reply_markup=K.stats_menu())
        return

    moment = datetime.combine(date.today() + timedelta(days=day_offset), time(hour, minute))
    if moment <= datetime.now():
        await message.answer(
            "⏰ Это время уже прошло. Укажите время позже текущего.",
            reply_markup=K.stats_menu(),
        )
        return

    user_id = message.from_user.id
    db.ensure_user(user_id, message.from_user.username, message.from_user.full_name)
    db.add_reminder(user_id, moment.isoformat(timespec="minutes"), f"🔔 {body}")

    await message.answer(
        f"⏰ Напомню {human_due(moment.isoformat(timespec='minutes'))}:\n<b>{T.esc(body)}</b>",
        reply_markup=K.stats_menu(),
    )
