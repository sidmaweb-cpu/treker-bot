"""Точка входа: запуск бота и фонового планировщика напоминаний.

Запуск:
    py run.py
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramNetworkError, TelegramUnauthorizedError
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand

from tracker import handlers
from tracker.config import ConfigError, load_config
from tracker.db import Database
from tracker.handlers.common import OwnerOnlyMiddleware
from tracker.reminders import reminders_loop

logger = logging.getLogger(__name__)

COMMANDS = [
    BotCommand(command="start", description="Главное меню"),
    BotCommand(command="help", description="Справка"),
    BotCommand(command="tasks", description="Список задач"),
    BotCommand(command="habits", description="Список привычек"),
    BotCommand(command="stats", description="Статистика"),
    BotCommand(command="summary", description="Сводка дня"),
    BotCommand(command="remind", description="Напоминание: /remind 15:00 текст"),
]


async def _publish_commands(bot: Bot) -> None:
    """Публикует меню команд в интерфейсе Telegram."""
    try:
        await bot.set_my_commands(COMMANDS)
    except Exception as exc:  # noqa: BLE001 — отсутствие меню не мешает работе
        logger.warning("Меню команд не обновлено: %s", exc.__class__.__name__)


async def run() -> None:
    """Собирает и запускает бота."""
    cfg = load_config()
    db = Database(cfg.db_path)

    # Прокси подключается на уровне сессии: так Telegram остаётся
    # доступным там, где api.telegram.org заблокирован провайдером.
    session = AiohttpSession(proxy=cfg.tg_proxy) if cfg.tg_proxy else None
    bot = Bot(
        token=cfg.bot_token,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage(), db=db, cfg=cfg)
    dp.update.outer_middleware(OwnerOnlyMiddleware(cfg.allowed_user_ids))
    handlers.register(dp)

    await _publish_commands(bot)

    mode = "OpenAI" if cfg.ai_enabled else "демо-режим (без ключа OpenAI)"
    access = (
        f"только для {len(cfg.allowed_user_ids)} пользователей"
        if cfg.owner_only
        else "открыт всем"
    )
    logger.info(
        "Бот запущен · AI: %s · доступ: %s · прокси: %s · БД: %s",
        mode,
        access,
        "включён" if cfg.proxy_enabled else "выключен",
        cfg.db_path,
    )

    reminder_task = asyncio.create_task(
        reminders_loop(bot, db, poll_seconds=cfg.reminder_poll_seconds),
        name="reminders",
    )
    try:
        await dp.start_polling(bot)
    finally:
        reminder_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await reminder_task
        db.close()
        with contextlib.suppress(Exception):
            await bot.session.close()


def main() -> None:
    """Настройка логов и запуск."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("aiogram").setLevel(logging.WARNING)

    try:
        asyncio.run(run())
    except ConfigError as exc:
        print(f"\n❌ {exc}\n", file=sys.stderr)
        raise SystemExit(1) from exc
    except TelegramUnauthorizedError:
        print(
            "\n❌ Неверный токен бота. Проверьте TELEGRAM_BOT_TOKEN в файле .env\n",
            file=sys.stderr,
        )
        raise SystemExit(1) from None
    except TelegramNetworkError:
        print(
            "\n❌ Нет связи с api.telegram.org.\n"
            "   Проверьте подключение к интернету, VPN или настройки прокси.\n"
            "   Бот не запущен, данные в БД сохранены.\n",
            file=sys.stderr,
        )
        raise SystemExit(1) from None
    except KeyboardInterrupt:
        print("\n👋 Бот остановлен.")


if __name__ == "__main__":
    main()
