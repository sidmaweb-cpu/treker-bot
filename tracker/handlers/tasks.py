"""Обработчики задач: создание, список, статусы, сроки, приоритеты."""

from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.filters.state import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from .. import ai
from .. import keyboards as K
from .. import texts as T
from ..config import Config
from ..dates import quick_due
from ..db import STATUSES, Database
from .common import edit_or_send

logger = logging.getLogger(__name__)

router = Router(name="tasks")

MAX_TITLE_LENGTH = 500
LIST_LIMIT = 15


class TaskForm(StatesGroup):
    """Состояние ввода текста новой задачи."""

    title = State()


def _flag_of(data: str | None) -> str:
    """Достаёт фильтр списка из callback_data вида 't:flt:a'."""
    parts = (data or "").split(":")
    return parts[2] if len(parts) > 2 and parts[2] in ("a", "d") else "a"


async def _send_list(target: Message, db: Database, user_id: int, flag: str) -> None:
    status = "active" if flag == "a" else "done"
    tasks = db.list_tasks(user_id, status, limit=LIST_LIMIT)
    await target.answer(
        T.render_task_list(tasks, flag=flag),
        reply_markup=K.task_list(tasks, flag=flag),
    )


async def _edit_list(cb: CallbackQuery, db: Database, flag: str) -> None:
    status = "active" if flag == "a" else "done"
    tasks = db.list_tasks(cb.from_user.id, status, limit=LIST_LIMIT)
    await edit_or_send(
        cb, T.render_task_list(tasks, flag=flag), K.task_list(tasks, flag=flag)
    )


async def _edit_card(cb: CallbackQuery, db: Database, task_id: int) -> bool:
    """Перерисовывает карточку задачи. False — задача не найдена."""
    task = db.get_task(task_id, cb.from_user.id)
    if task is None:
        await cb.answer(T.ERR_NOT_FOUND, show_alert=True)
        return False
    await edit_or_send(cb, T.render_task_card(task), K.task_card(task))
    return True


# ----------------------------------------------------------------------
# Вызов создания задачи
# ----------------------------------------------------------------------
async def _ask_title(target: Message, state: FSMContext) -> None:
    await state.set_state(TaskForm.title)
    await target.answer(T.PROMPT_TASK_TITLE)


@router.message(Command("tasks"))
async def cmd_tasks(message: Message, db: Database) -> None:
    """/tasks — список активных задач."""
    await _send_list(message, db, message.from_user.id, "a")


@router.message(F.text == T.MENU_TASKS, StateFilter(None))
async def menu_tasks(message: Message, db: Database) -> None:
    """Кнопка «📋 Задачи»."""
    await _send_list(message, db, message.from_user.id, "a")


@router.message(F.text == T.MENU_NEW_TASK, StateFilter(None))
async def menu_new_task(message: Message, state: FSMContext) -> None:
    """Кнопка «➕ Сделать задачу»."""
    await _ask_title(message, state)


@router.callback_query(F.data == K.CB_TASK_NEW)
async def cb_new_task(cb: CallbackQuery, state: FSMContext) -> None:
    """«➕ Сделать задачу» из inline-клавиатуры."""
    await state.set_state(TaskForm.title)
    if isinstance(cb.message, Message):
        await cb.answer()
        await cb.message.answer(T.PROMPT_TASK_TITLE)
    else:
        await cb.answer(T.PROMPT_TASK_TITLE, show_alert=True)


async def create_task_from_text(
    message: Message,
    state: FSMContext,
    db: Database,
    cfg: Config,
    raw: str,
) -> None:
    """Разбирает текст, создаёт задачу и отвечает карточкой (FR-3).

    Общая точка входа для FSM-ввода по кнопке (FR-2) и для свободного
    текста (FR-9): оба пути обязаны вести в одну и ту же логику.
    """
    if len(raw) < 2:
        await message.answer(T.ERR_EMPTY)
        return
    if len(raw) > MAX_TITLE_LENGTH:
        await message.answer(T.ERR_TOO_LONG)
        raw = raw[:MAX_TITLE_LENGTH]

    data, source = await ai.parse_task(
        raw, api_key=cfg.openai_api_key, model=cfg.openai_model
    )
    title = str(data.get("title") or raw)
    user_id = message.from_user.id

    db.ensure_user(user_id, message.from_user.username, message.from_user.full_name)
    try:
        task_id = db.create_task(
            user_id,
            title,
            due_at=data.get("due"),
            priority=int(data.get("priority", 2)),
        )
    except ValueError:
        await message.answer(T.ERR_EMPTY)
        return

    await state.clear()
    task = db.get_task(task_id, user_id)
    if task is None:  # pragma: no cover — защита от гонки удаления
        await message.answer(T.ERR_GENERIC, reply_markup=K.main_menu())
        return

    await message.answer(
        f"{T.OK_CREATED_TASK}\n\n"
        f"{T.render_task_card(task)}\n\n"
        f"<i>{T.SOURCE_NOTE[source]}</i>",
        reply_markup=K.task_created(),
    )


@router.message(TaskForm.title, F.text)
async def on_task_title(
    message: Message,
    state: FSMContext,
    db: Database,
    cfg: Config,
) -> None:
    """Принимает текст задачи из FSM-состояния (FR-2)."""
    raw = " ".join((message.text or "").split())
    await create_task_from_text(message, state, db, cfg, raw)


# ----------------------------------------------------------------------
# Просмотр и фильтры
# ----------------------------------------------------------------------
@router.callback_query(F.data.startswith("t:flt:"))
async def cb_filter(cb: CallbackQuery, db: Database) -> None:
    """Фильтр списка: активные / сделанные."""
    await cb.answer()
    await _edit_list(cb, db, _flag_of(cb.data))


@router.callback_query(F.data.startswith("t:open:"))
async def cb_open(cb: CallbackQuery, db: Database) -> None:
    """Открыть карточку задачи."""
    parts = (cb.data or "").split(":")
    try:
        task_id = int(parts[2])
    except (IndexError, ValueError):
        await cb.answer(T.ERR_NOT_FOUND, show_alert=True)
        return
    await cb.answer()
    await _edit_card(cb, db, task_id)


# ----------------------------------------------------------------------
# Статусы
# ----------------------------------------------------------------------
@router.callback_query(F.data.startswith("t:st:"))
async def cb_status(cb: CallbackQuery, db: Database) -> None:
    """Смена статуса. Формат: t:st:{id}:{status}:{l|c}."""
    parts = (cb.data or "").split(":")
    try:
        task_id = int(parts[2])
        status = parts[3]
        where = parts[4] if len(parts) > 4 else "l"
    except (IndexError, ValueError):
        await cb.answer(T.ERR_GENERIC, show_alert=True)
        return

    if status not in STATUSES:
        await cb.answer(T.ERR_GENERIC, show_alert=True)
        return
    if db.get_task(task_id, cb.from_user.id) is None:
        await cb.answer(T.ERR_NOT_FOUND, show_alert=True)
        return

    db.set_status(task_id, cb.from_user.id, status)
    await cb.answer(f"Статус: {T.STATUS_LABELS[status]}")

    if where == "c":
        await _edit_card(cb, db, task_id)
    else:
        await _edit_list(cb, db, "a")


# ----------------------------------------------------------------------
# Срок и приоритет
# ----------------------------------------------------------------------
@router.callback_query(F.data.startswith("t:due:"))
async def cb_due(cb: CallbackQuery, db: Database) -> None:
    """Быстрый срок: сегодня / завтра / без срока."""
    parts = (cb.data or "").split(":")
    try:
        task_id = int(parts[2])
        kind = parts[3]
        due_at = quick_due(kind)
    except (IndexError, ValueError):
        await cb.answer(T.ERR_GENERIC, show_alert=True)
        return

    if db.set_due(task_id, cb.from_user.id, due_at) is None:
        await cb.answer(T.ERR_NOT_FOUND, show_alert=True)
        return

    await cb.answer("Срок обновлён" if due_at else "Срок снят")
    await _edit_card(cb, db, task_id)


@router.callback_query(F.data.startswith("t:pri:"))
async def cb_priority(cb: CallbackQuery, db: Database) -> None:
    """Смена приоритета: 1 — высокий, 2 — средний, 3 — низкий."""
    parts = (cb.data or "").split(":")
    try:
        task_id = int(parts[2])
        priority = int(parts[3])
    except (IndexError, ValueError):
        await cb.answer(T.ERR_GENERIC, show_alert=True)
        return

    if db.set_priority(task_id, cb.from_user.id, priority) is None:
        await cb.answer(T.ERR_NOT_FOUND, show_alert=True)
        return

    await cb.answer(T.PRIORITY_LABELS[priority])
    await _edit_card(cb, db, task_id)


# ----------------------------------------------------------------------
# Удаление
# ----------------------------------------------------------------------
@router.callback_query(F.data.startswith("t:del:"))
async def cb_delete(cb: CallbackQuery, db: Database) -> None:
    """Запрашивает подтверждение удаления."""
    parts = (cb.data or "").split(":")
    try:
        task_id = int(parts[2])
    except (IndexError, ValueError):
        await cb.answer(T.ERR_NOT_FOUND, show_alert=True)
        return

    task = db.get_task(task_id, cb.from_user.id)
    if task is None:
        await cb.answer(T.ERR_NOT_FOUND, show_alert=True)
        return

    await cb.answer()
    await edit_or_send(
        cb,
        f"❓ Удалить задачу?\n\n<b>{T.render_task_card(task)}</b>",
        K.confirm_task_delete(task),
    )


@router.callback_query(F.data.startswith("t:delc:"))
async def cb_delete_confirm(cb: CallbackQuery, db: Database) -> None:
    """Подтверждает удаление и возвращает в список."""
    parts = (cb.data or "").split(":")
    try:
        task_id = int(parts[2])
    except (IndexError, ValueError):
        await cb.answer(T.ERR_NOT_FOUND, show_alert=True)
        return

    removed = db.delete_task(task_id, cb.from_user.id)
    await cb.answer(T.OK_DELETED if removed else T.ERR_NOT_FOUND, show_alert=not removed)
    await _edit_list(cb, db, "a")
