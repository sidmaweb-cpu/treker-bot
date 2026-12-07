"""Обработчики привычек: создание, ежедневные чек-ины, серии."""

from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.filters.state import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from .. import keyboards as K
from .. import texts as T
from ..db import Database
from .common import edit_or_send

logger = logging.getLogger(__name__)

router = Router(name="habits")

MAX_TITLE_LENGTH = 120
LIST_LIMIT = 10


class HabitForm(StatesGroup):
    """Состояние ввода названия новой привычки."""

    title = State()


def _flag_of(data: str | None) -> str:
    parts = (data or "").split(":")
    return parts[2] if len(parts) > 2 and parts[2] in ("a", "d") else "a"


def _view(db: Database, user_id: int, flag: str) -> tuple[str, InlineKeyboardMarkup]:
    """Собирает текст и клавиатуру списка привычек."""
    active = flag == "a"
    habits = db.list_habits(user_id, active_only=active)
    checked = db.checked_today_ids(user_id) if active else set()

    streaks = {habit.id: db.habit_streak(habit.id) for habit in habits}
    dates = {habit.id: db.habit_dates(habit.id, days=7) for habit in habits}

    text = T.render_habit_list(habits, streaks, dates)
    keyboard = K.habit_list(habits, checked, flag=flag)
    return text, keyboard


async def _send_list(target: Message, db: Database, user_id: int, flag: str) -> None:
    text, keyboard = _view(db, user_id, flag)
    await target.answer(text, reply_markup=keyboard)


async def _edit_list(cb: CallbackQuery, db: Database, flag: str) -> None:
    text, keyboard = _view(db, cb.from_user.id, flag)
    await edit_or_send(cb, text, keyboard)


async def _ask_title(target: Message, state: FSMContext) -> None:
    await state.set_state(HabitForm.title)
    await target.answer(T.PROMPT_HABIT_TITLE)


# ----------------------------------------------------------------------
# Список и создание
# ----------------------------------------------------------------------
@router.message(Command("habits"))
async def cmd_habits(message: Message, db: Database) -> None:
    """/habits — список привычек."""
    await _send_list(message, db, message.from_user.id, "a")


@router.message(F.text == T.MENU_HABITS, StateFilter(None))
async def menu_habits(message: Message, db: Database) -> None:
    """Кнопка «🌱 Привычки»."""
    await _send_list(message, db, message.from_user.id, "a")


@router.callback_query(F.data == K.CB_HABIT_NEW)
async def cb_new_habit(cb: CallbackQuery, state: FSMContext) -> None:
    """«➕ Новая привычка»."""
    await state.set_state(HabitForm.title)
    if isinstance(cb.message, Message):
        await cb.answer()
        await cb.message.answer(T.PROMPT_HABIT_TITLE)
    else:
        await cb.answer(T.PROMPT_HABIT_TITLE, show_alert=True)


@router.message(HabitForm.title, F.text)
async def on_habit_title(message: Message, state: FSMContext, db: Database) -> None:
    """Принимает название привычки и сохраняет её."""
    raw = " ".join((message.text or "").split())
    if len(raw) < 2:
        await message.answer(T.ERR_EMPTY)
        return
    if len(raw) > MAX_TITLE_LENGTH:
        await message.answer(T.ERR_TOO_LONG)
        raw = raw[:MAX_TITLE_LENGTH]

    user_id = message.from_user.id
    db.ensure_user(user_id, message.from_user.username, message.from_user.full_name)
    try:
        db.create_habit(user_id, raw)
    except ValueError:
        await message.answer(T.ERR_EMPTY)
        return

    await state.clear()
    await message.answer(
        f"{T.OK_CREATED_HABIT}\n\n{raw}\n\n"
        "Отмечайте её каждый день кнопкой в списке — так растёт серия.",
        reply_markup=K.habit_created(),
    )


# ----------------------------------------------------------------------
# Фильтры, чек-ин, удаление
# ----------------------------------------------------------------------
@router.callback_query(F.data.startswith("h:flt:"))
async def cb_filter(cb: CallbackQuery, db: Database) -> None:
    """Фильтр списка: активные / удалённые (заглушка для единообразия)."""
    await cb.answer()
    await _edit_list(cb, db, _flag_of(cb.data))


@router.callback_query(F.data == K.CB_HABIT_NOOP)
async def cb_noop(cb: CallbackQuery) -> None:
    """Привычка уже отмечена сегодня — просто подтверждаем."""
    await cb.answer(T.ALREADY_CHECKED, show_alert=True)


@router.callback_query(F.data.startswith("h:in:"))
async def cb_checkin(cb: CallbackQuery, db: Database) -> None:
    """Чек-ин за сегодня."""
    parts = (cb.data or "").split(":")
    try:
        habit_id = int(parts[2])
    except (IndexError, ValueError):
        await cb.answer(T.ERR_NOT_FOUND, show_alert=True)
        return

    habit = db.get_habit(habit_id, cb.from_user.id)
    if habit is None or not habit.is_active:
        await cb.answer(T.ERR_NOT_FOUND, show_alert=True)
        return

    result = db.checkin(habit_id, cb.from_user.id)
    if result == "duplicate":
        await cb.answer(T.ALREADY_CHECKED, show_alert=True)
    else:
        await cb.answer(T.CHECKED_NOW)
    await _edit_list(cb, db, "a")


@router.callback_query(F.data.startswith("h:del:"))
async def cb_delete(cb: CallbackQuery, db: Database) -> None:
    """Запрашивает подтверждение удаления привычки."""
    parts = (cb.data or "").split(":")
    try:
        habit_id = int(parts[2])
    except (IndexError, ValueError):
        await cb.answer(T.ERR_NOT_FOUND, show_alert=True)
        return

    habit = db.get_habit(habit_id, cb.from_user.id)
    if habit is None:
        await cb.answer(T.ERR_NOT_FOUND, show_alert=True)
        return

    await cb.answer()
    await edit_or_send(
        cb,
        f"❓ Удалить привычку и всю её историю?\n\n"
        f"{habit.emoji} <b>{T.esc(habit.title)}</b>",
        K.confirm_habit_delete(habit),
    )


@router.callback_query(F.data.startswith("h:delc:"))
async def cb_delete_confirm(cb: CallbackQuery, db: Database) -> None:
    """Подтверждает удаление привычки."""
    parts = (cb.data or "").split(":")
    try:
        habit_id = int(parts[2])
    except (IndexError, ValueError):
        await cb.answer(T.ERR_NOT_FOUND, show_alert=True)
        return

    removed = db.delete_habit(habit_id, cb.from_user.id)
    await cb.answer(T.OK_DELETED if removed else T.ERR_NOT_FOUND, show_alert=not removed)
    await _edit_list(cb, db, "a")
