"""Общие обработчики: доступ, старт, справка и главное меню."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import F, Router
from aiogram.dispatcher.middlewares.base import BaseMiddleware
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardMarkup,
    Message,
    TelegramObject,
)

from .. import keyboards as K
from .. import texts as T
from ..db import Database

logger = logging.getLogger(__name__)

router = Router(name="common")


# ----------------------------------------------------------------------
# Режим «только я»
# ----------------------------------------------------------------------
class OwnerOnlyMiddleware(BaseMiddleware):
    """Пускает только пользователей из белого списка.

    Пустой список означает «бот открыт для всех».
    """

    def __init__(self, allowed: frozenset[int]) -> None:
        super().__init__()
        self._allowed = allowed

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if not self._allowed:
            return await handler(event, data)

        user = getattr(event, "from_user", None)
        if user is None or user.id not in self._allowed:
            await _refuse(event)
            return None
        return await handler(event, data)


async def _refuse(event: TelegramObject) -> None:
    """Отвечает постороннему. Ошибки здесь не должны ни на что влиять."""
    try:
        if isinstance(event, Message):
            await event.answer(T.LOCKED)
        elif isinstance(event, CallbackQuery):
            await event.answer(T.LOCKED, show_alert=True)
    except Exception:
        logger.debug("Не удалось ответить постороннему пользователю", exc_info=True)


# ----------------------------------------------------------------------
# Хелперы для callback-кнопок
# ----------------------------------------------------------------------
async def send_from_cb(
    cb: CallbackQuery,
    text: str,
    kb: InlineKeyboardMarkup | None = None,
) -> None:
    """Шлёт новое сообщение в ответ на нажатие кнопки."""
    message = cb.message
    if isinstance(message, Message):
        await message.answer(text, reply_markup=kb)
    else:
        # Недоступное сообщение (слишком старое) — остаётся только тост.
        await cb.answer(text[:200], show_alert=True)


async def edit_or_send(
    cb: CallbackQuery,
    text: str,
    kb: InlineKeyboardMarkup | None = None,
) -> None:
    """Перерисовывает сообщение с кнопками; при неудаче шлёт новое."""
    message = cb.message
    if not isinstance(message, Message):
        await cb.answer(text[:200], show_alert=True)
        return
    try:
        await message.edit_text(text, reply_markup=kb)
    except Exception:
        logger.debug("edit_text не прошёл, шлём новое сообщение", exc_info=True)
        await message.answer(text, reply_markup=kb)


# ----------------------------------------------------------------------
# Обработчики
# ----------------------------------------------------------------------
@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, db: Database) -> None:
    """/start — приветствие и выход из любого режима ввода."""
    await state.clear()
    user = message.from_user
    if user is not None:
        db.ensure_user(user.id, user.username, user.full_name)
    await message.answer(T.WELCOME, reply_markup=K.main_menu())


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    """/help — список команд."""
    await message.answer(T.HELP, reply_markup=K.main_menu())


@router.callback_query(F.data == K.CB_MENU)
async def cb_home(cb: CallbackQuery, state: FSMContext) -> None:
    """🏠 Меню — возвращает к главному экрану и сбрасывает ввод."""
    await state.clear()
    await cb.answer()
    await send_from_cb(cb, T.WELCOME, K.main_menu())
