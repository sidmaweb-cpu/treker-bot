"""Общие фикстуры тестов.

Роутеры aiogram — синглтоны: их можно прикрепить только к одному
диспетчеру, поэтому на весь прогон создаётся один общий диспетчер
``app``. Изоляция между тестами — за счёт разных user_id и свежего
FSM-storage (см. ``_fresh_state`` в test_freetext.py).
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import AnswerCallbackQuery, SendMessage
from aiogram.types import Chat, Message

from tracker import handlers
from tracker.config import Config
from tracker.db import Database
from tracker.handlers.common import OwnerOnlyMiddleware

BOT_TOKEN = "123456:TESTTOKENFORUNITTESTS000000000000000"


class CaptureSession(BaseSession):
    """Сессия без сети: запоминает исходящие методы Telegram."""

    def __init__(self) -> None:
        super().__init__()
        self.sent: list[SendMessage] = []
        self.answered: list[AnswerCallbackQuery] = []

    async def close(self) -> None:
        pass

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, SendMessage):
            self.sent.append(method)
            return Message(
                message_id=len(self.sent),
                date=datetime.now(UTC),
                chat=Chat(id=int(method.chat_id), type="private"),
                text=method.text,
            )
        if isinstance(method, AnswerCallbackQuery):
            self.answered.append(method)
            return True
        raise AssertionError(f"Неожиданный метод Telegram: {type(method).__name__}")

    async def stream_content(self, *args, **kwargs):
        raise AssertionError("Потоковая загрузка не используется в тестах")


@pytest.fixture(scope="session")
def app(tmp_path_factory):
    """Один диспетчер, один бот-«заглушка» и одна база на весь прогон."""
    cfg = Config(
        bot_token=BOT_TOKEN,
        allowed_user_ids=frozenset(),
        openai_api_key=None,
        openai_model="gpt-4o-mini",
        db_path=str(tmp_path_factory.mktemp("app") / "feed.db"),
        reminder_poll_seconds=30,
    )
    db = Database(cfg.db_path)
    dp = Dispatcher(storage=MemoryStorage(), db=db, cfg=cfg)
    dp.update.outer_middleware(OwnerOnlyMiddleware(cfg.allowed_user_ids))
    handlers.register(dp)

    session = CaptureSession()
    bot = Bot(
        token=BOT_TOKEN,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    yield dp, bot, session, db
    db.close()
