"""Свободный текст (FR-9): сообщение вне FSM превращается в задачу.

Роутер подключается ПОСЛЕДНИМ (см. handlers/__init__.py) — иначе его
обработчик перехватил бы кнопки меню и ввод названия привычки.
"""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters.state import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from ..config import Config
from ..db import Database
from .tasks import create_task_from_text

router = Router(name="freetext")


@router.message(StateFilter(None), F.text)
async def on_free_text(
    message: Message,
    state: FSMContext,
    db: Database,
    cfg: Config,
) -> None:
    """«завтра в 10:00 отчёт, срочно» → задача со сроком и приоритетом."""
    raw = " ".join((message.text or "").split())
    if not raw or raw.startswith("/"):
        return  # неизвестная команда — не превращаем её в задачу
    await create_task_from_text(message, state, db, cfg, raw)
