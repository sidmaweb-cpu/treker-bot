"""Регистрация всех роутеров в диспетчере.

Порядок важен: сначала общие обработчики (меню, /start), затем
специализированные — они получают событие, если общие его не взяли.
"""

from __future__ import annotations

from aiogram import Dispatcher

from . import common, freetext, habits, stats, tasks


def register(dp: Dispatcher) -> None:
    """Подключает все роутеры бота."""
    dp.include_router(common.router)
    dp.include_router(tasks.router)
    dp.include_router(habits.router)
    dp.include_router(stats.router)
    # Свободный текст — строго последним (FR-9): он перехватывает всё,
    # до чего не дошли остальные, и не должен съедать их сообщения.
    dp.include_router(freetext.router)
