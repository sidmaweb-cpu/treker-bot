"""Фоновый планировщик напоминаний.

Каждые N секунд опрашивает БД и отправляет наступившие напоминания.
Ошибки доставки не роняют цикл: постоянные сбои помечают напоминание
отправленным (иначе планировщик навсегда застрянет на одном элементе),
временные оставляют его на следующий проход.
"""

from __future__ import annotations

import asyncio
import html
import logging
from datetime import datetime, timedelta

from aiogram import Bot
from aiogram.exceptions import (
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
)

from .db import Database, Reminder

logger = logging.getLogger(__name__)

#: Через сколько минут считать доставку безусловно провальной.
STALE_AFTER_MINUTES = 10

#: Ошибки, при которых имеет смысл повторить отправку позже.
_TRANSIENT = (TelegramNetworkError, TelegramRetryAfter, TelegramServerError)


def _is_stale(reminder: Reminder) -> bool:
    """Просрочено ли напоминание настолько, что повтор уже бессмыслен."""
    try:
        moment = datetime.fromisoformat(reminder.remind_at)
    except ValueError:
        return True
    return datetime.now() - moment > timedelta(minutes=STALE_AFTER_MINUTES)


async def _deliver(bot: Bot, db: Database, reminder: Reminder) -> None:
    """Отправляет одно напоминание и корректно помечает его статус."""
    # Текст храним обычный, а экранируем на границе с Telegram,
    # потому что по умолчанию включён HTML-режим.
    text = html.escape(reminder.text)
    try:
        await bot.send_message(reminder.user_id, text)
    except _TRANSIENT as exc:
        logger.warning("Напоминание %s отложено (временная ошибка): %r", reminder.id, exc)
        if _is_stale(reminder):
            db.mark_reminder_sent(reminder.id)
    except Exception as exc:  # noqa: BLE001 — бот заблокирован, чат удалён и т.п.
        logger.warning("Напоминание %s не доставлено: %r", reminder.id, exc)
        db.mark_reminder_sent(reminder.id)
    else:
        db.mark_reminder_sent(reminder.id)


async def reminders_loop(bot: Bot, db: Database, *, poll_seconds: int = 30) -> None:
    """Бесконечный цикл проверки напоминаний. Останавливается через CancelledError."""
    logger.info("Планировщик напоминаний запущен (каждые %s с)", poll_seconds)
    while True:
        try:
            for reminder in db.due_reminders():
                await _deliver(bot, db, reminder)
        except asyncio.CancelledError:
            logger.info("Планировщик напоминаний остановлен")
            raise
        except Exception:
            logger.exception("Ошибка цикла напоминаний")
        await asyncio.sleep(poll_seconds)
