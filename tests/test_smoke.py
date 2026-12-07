"""Смоук-тесты: сборка проекта без сети и без токена."""

from __future__ import annotations

import os

import pytest
from aiogram import Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage

from tracker import handlers
from tracker import keyboards as K
from tracker import texts as T
from tracker.config import Config, ConfigError, load_config
from tracker.db import Database, Task
from tracker.handlers.common import OwnerOnlyMiddleware


@pytest.fixture()
def clean_env():
    """Сохраняет и восстанавливает окружение вокруг тестов конфигурации."""
    saved = os.environ.copy()
    yield
    os.environ.clear()
    os.environ.update(saved)


def _write_env(tmp_path, content: str):
    path = tmp_path / ".env"
    path.write_text(content, encoding="utf-8")
    return path


# ----------------------------------------------------------------------
# Конфигурация
# ----------------------------------------------------------------------
def test_config_without_token_fails(clean_env, tmp_path):
    os.environ.pop("TELEGRAM_BOT_TOKEN", None)
    with pytest.raises(ConfigError, match="TELEGRAM_BOT_TOKEN"):
        load_config(_write_env(tmp_path, "DB_PATH=x.db\n"))


def test_config_rejects_malformed_token(clean_env, tmp_path):
    with pytest.raises(ConfigError, match="неверно"):
        load_config(_write_env(tmp_path, "TELEGRAM_BOT_TOKEN=no_colon_here\n"))


def test_config_parses_owner_list(clean_env, tmp_path):
    path = _write_env(
        tmp_path,
        "TELEGRAM_BOT_TOKEN=123456:AAFsecret\n"
        "ALLOWED_USER_IDS=111, 222\n"
        "OPENAI_API_KEY=\n"
        "REMINDER_POLL_SECONDS=10\n",
    )
    cfg = load_config(path)

    assert cfg.allowed_user_ids == frozenset({111, 222})
    assert cfg.owner_only is True
    assert cfg.ai_enabled is False
    assert cfg.reminder_poll_seconds == 10


def test_config_rejects_non_numeric_id(clean_env, tmp_path):
    path = _write_env(
        tmp_path, "TELEGRAM_BOT_TOKEN=123456:AAF\nALLOWED_USER_IDS=abc\n"
    )
    with pytest.raises(ConfigError, match="не число"):
        load_config(path)


def test_config_defaults(clean_env, tmp_path):
    cfg = load_config(_write_env(tmp_path, "TELEGRAM_BOT_TOKEN=123456:AAF\n"))

    assert cfg.owner_only is False
    assert cfg.ai_enabled is False
    assert cfg.openai_model == "gpt-4o-mini"
    assert cfg.db_path == "tracker.db"
    assert cfg.reminder_poll_seconds == 30


def test_config_poll_interval_minimum(clean_env, tmp_path):
    cfg = load_config(
        _write_env(tmp_path, "TELEGRAM_BOT_TOKEN=123456:AAF\nREMINDER_POLL_SECONDS=1\n")
    )
    assert cfg.reminder_poll_seconds == 5


def test_config_proxy_parsed(clean_env, tmp_path):
    cfg = load_config(
        _write_env(
            tmp_path,
            "TELEGRAM_BOT_TOKEN=123456:AAF\nTG_PROXY=socks5://127.0.0.1:1080\n",
        )
    )
    assert cfg.tg_proxy == "socks5://127.0.0.1:1080"
    assert cfg.proxy_enabled is True


def test_config_proxy_empty_means_direct(clean_env, tmp_path):
    cfg = load_config(_write_env(tmp_path, "TELEGRAM_BOT_TOKEN=123456:AAF\nTG_PROXY=\n"))
    assert cfg.tg_proxy is None
    assert cfg.proxy_enabled is False


def test_config_proxy_requires_scheme(clean_env, tmp_path):
    path = _write_env(tmp_path, "TELEGRAM_BOT_TOKEN=123456:AAF\nTG_PROXY=127.0.0.1:1080\n")
    with pytest.raises(ConfigError, match="TG_PROXY"):
        load_config(path)


# ----------------------------------------------------------------------
# Сборка диспетчера
# ----------------------------------------------------------------------
def test_dispatcher_registers_all_routers(tmp_path):
    cfg = Config(
        bot_token="123456:AAFsecret",
        allowed_user_ids=frozenset(),
        openai_api_key=None,
        openai_model="gpt-4o-mini",
        db_path=str(tmp_path / "smoke.db"),
        reminder_poll_seconds=30,
    )
    db = Database(cfg.db_path)
    dp = Dispatcher(storage=MemoryStorage(), db=db, cfg=cfg)
    dp.update.outer_middleware(OwnerOnlyMiddleware(cfg.allowed_user_ids))
    handlers.register(dp)

    assert len(dp.sub_routers) == 4
    for router in dp.sub_routers:
        assert router.message.handlers or router.callback_query.handlers
    db.close()


def test_owner_only_middleware_starts_empty():
    assert OwnerOnlyMiddleware(frozenset())._allowed == frozenset()


def test_proxy_session_can_be_created():
    """Проверяет, что aiohttp-socks установлен и прокси-сессия собирается."""
    from aiogram.client.session.aiohttp import AiohttpSession

    session = AiohttpSession(proxy="socks5://127.0.0.1:1080")
    assert session.proxy == "socks5://127.0.0.1:1080"


# ----------------------------------------------------------------------
# Ограничения Telegram
# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    "callback_data",
    [
        K.CB_MENU,
        K.CB_TASK_NEW,
        K.CB_TASK_FILTER.format(flag="a"),
        K.CB_TASK_OPEN.format(id=9876543210987),
        K.CB_TASK_STATUS_LIST.format(id=9876543210987, status="in_progress"),
        K.CB_TASK_STATUS_CARD.format(id=9876543210987, status="in_progress"),
        K.CB_TASK_DUE.format(id=9876543210987, kind="tomorrow"),
        K.CB_TASK_PRIORITY.format(id=9876543210987, p=1),
        K.CB_TASK_DELETE.format(id=9876543210987),
        K.CB_TASK_DELETE_CONFIRM.format(id=9876543210987),
        K.CB_HABIT_NEW,
        K.CB_HABIT_FILTER.format(flag="a"),
        K.CB_HABIT_CHECKIN.format(id=9876543210987),
        K.CB_HABIT_NOOP,
        K.CB_HABIT_DELETE.format(id=9876543210987),
        K.CB_HABIT_DELETE_CONFIRM.format(id=9876543210987),
        K.CB_STATS_REFRESH,
        K.CB_STATS_SUMMARY,
    ],
)
def test_callback_data_fits_telegram_limit(callback_data):
    """callback_data ограничен 64 байтами."""
    assert len(callback_data.encode("utf-8")) <= 64, callback_data


# ----------------------------------------------------------------------
# Рендер сообщений
# ----------------------------------------------------------------------
def _sample_task(**overrides) -> Task:
    payload = {
        "id": 1,
        "user_id": 42,
        "title": "Написать отчёт",
        "note": None,
        "status": "new",
        "priority": 2,
        "due_at": None,
        "created_at": "2026-12-07T10:00",
        "completed_at": None,
    }
    payload.update(overrides)
    return Task(**payload)


def test_render_escapes_html_in_title():
    task = _sample_task(title="<script>alert(1)</script>")
    rendered = T.render_task_list([task], flag="a")

    assert "&lt;script&gt;" in rendered
    assert "<script>" not in rendered


def test_render_card_escapes_html():
    rendered = T.render_task_card(_sample_task(title="<b>x</b>", note="<i>y</i>"))
    assert "&lt;b&gt;x&lt;/b&gt;" in rendered
    assert "&lt;i&gt;y&lt;/i&gt;" in rendered


def test_render_empty_list():
    assert "пусто" in T.render_task_list([], flag="a")


def test_render_stats_contains_sections():
    stats = {
        "total": 3, "new": 1, "in_progress": 1, "done": 1, "done_percent": 33,
        "overdue": 0, "habits_active": 2, "checkins_today": 1,
        "streak_current": 4, "streak_best": 10,
    }
    rendered = T.render_stats(stats)
    assert "Статистика" in rendered
    assert "Выполнено — 33%" in rendered
    assert "Текущая серия — 4 дн." in rendered
