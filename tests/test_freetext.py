"""Сквозные тесты обработчиков: свободный текст (FR-9) и порядок роутеров.

Обновы скармливаются диспетчеру напрямую (feed_update), сессия бота —
заглушка из conftest.py. У каждого теста свой user_id: база общая.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from aiogram.types import CallbackQuery, Chat, Message, Update, User

from tracker import keyboards as K
from tracker import texts as T


@pytest.fixture(autouse=True)
def _fresh(app):
    """Сбрасывает общую сессию и FSM-состояние перед каждым тестом."""
    dp, _bot, session, _db = app
    session.sent.clear()
    session.answered.clear()
    dp.storage.storage.clear()  # MemoryStorage: состояния и данные FSM
    yield


def _text_update(text: str, user_id: int) -> Update:
    return Update(
        update_id=1,
        message=Message(
            message_id=1,
            date=datetime.now(UTC),
            chat=Chat(id=user_id, type="private"),
            from_user=User(id=user_id, is_bot=False, first_name="Denis"),
            text=text,
        ),
    )


def _callback_update(data: str, user_id: int) -> Update:
    return Update(
        update_id=2,
        callback_query=CallbackQuery(
            id="1",
            from_user=User(id=user_id, is_bot=False, first_name="Denis"),
            chat_instance="test",
            data=data,
            message=Message(
                message_id=5,
                date=datetime.now(UTC),
                chat=Chat(id=user_id, type="private"),
                from_user=User(id=9008816661, is_bot=True, first_name="Treker"),
                text="меню",
            ),
        ),
    )


# ----------------------------------------------------------------------
# FR-9: свободный текст создаёт задачу
# ----------------------------------------------------------------------
async def test_free_text_creates_task_with_due_and_priority(app):
    """AC-6: «завтра в 10:00 отчёт, срочно» → срок и приоритет 🔴."""
    dp, bot, session, db = app
    uid = 1001

    await dp.feed_update(bot, _text_update("завтра в 10:00 отчёт, срочно", uid))

    tasks = db.list_tasks(uid)
    assert len(tasks) == 1
    task = tasks[0]

    tomorrow = (datetime.now() + timedelta(days=1)).date().isoformat()
    assert task.due_at is not None
    assert task.due_at.startswith(tomorrow)
    assert task.due_at.endswith("T10:00")
    assert task.priority == 1
    assert "отчёт" in task.title.lower()

    assert len(session.sent) == 1
    assert T.OK_CREATED_TASK in session.sent[0].text


async def test_unknown_command_is_not_a_task(app):
    """/что_угодно не должно превращаться в задачу."""
    dp, bot, session, db = app
    uid = 1002

    await dp.feed_update(bot, _text_update("/definitely_unknown_command", uid))

    assert db.list_tasks(uid) == []
    assert session.sent == []


# ----------------------------------------------------------------------
# Порядок роутеров: перехват ничего не ломает
# ----------------------------------------------------------------------
async def test_menu_button_not_hijacked_by_free_text(app):
    """Кнопка «🌱 Привычки» уходит в свой обработчик, а не в задачи."""
    dp, bot, session, db = app
    uid = 1003

    await dp.feed_update(bot, _text_update("🌱 Привычки", uid))

    assert db.list_tasks(uid) == []
    assert len(session.sent) == 1
    assert "Привычек пока нет" in session.sent[0].text


async def test_button_and_fsm_flow_still_works(app):
    """AC-1/FR-2: кнопка «➕ Сделать задачу» → ввод → задача."""
    dp, bot, session, db = app
    uid = 1004

    await dp.feed_update(bot, _text_update("➕ Сделать задачу", uid))
    assert len(session.sent) == 1
    assert T.PROMPT_TASK_TITLE in session.sent[0].text

    await dp.feed_update(bot, _text_update("позвонить клиенту завтра в 15:00", uid))
    tasks = db.list_tasks(uid)
    assert len(tasks) == 1
    assert tasks[0].due_at is not None
    assert tasks[0].due_at.endswith("T15:00")


async def test_habit_fsm_input_not_hijacked(app):
    """FSM-ввод привычки не перехватывается свободным текстом."""
    dp, bot, session, db = app
    uid = 1005

    await dp.feed_update(bot, _callback_update(K.CB_HABIT_NEW, uid))
    assert len(session.sent) == 1
    assert T.PROMPT_HABIT_TITLE in session.sent[0].text

    await dp.feed_update(bot, _text_update("читать 20 минут", uid))
    assert len(db.list_habits(uid)) == 1
    assert db.list_tasks(uid) == []
