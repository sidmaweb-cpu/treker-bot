"""Тесты демо-парсера: правила разбора текста задачи без сети."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from tracker.ai import daily_summary, demo_parse_task, demo_summary


def _due_date(result):
    """Достаёт дату из результата парсера."""
    assert result["due"] is not None
    return datetime.fromisoformat(result["due"])


# ----------------------------------------------------------------------
# Сроки
# ----------------------------------------------------------------------
def test_tomorrow_with_time_and_urgency():
    result = demo_parse_task("завтра созвон с клиентом в 15:00, срочно")

    moment = _due_date(result)
    assert moment.date() == date.today() + timedelta(days=1)
    assert (moment.hour, moment.minute) == (15, 0)
    assert result["priority"] == 1
    assert result["title"] == "созвон с клиентом"


def test_plain_text_has_no_due():
    result = demo_parse_task("купить хлеб")

    assert result["due"] is None
    assert result["priority"] == 2
    assert result["title"] == "купить хлеб"


def test_relative_days():
    result = demo_parse_task("через 2 дня отправить отчёт")

    assert _due_date(result).date() == date.today() + timedelta(days=2)
    assert result["title"] == "отправить отчёт"


def test_relative_week():
    result = demo_parse_task("через неделю подготовить презентацию")

    assert _due_date(result).date() == date.today() + timedelta(days=7)


def test_weekday_is_next_occurrence():
    result = demo_parse_task("в пятницу сдать макет")

    moment = _due_date(result)
    assert moment.weekday() == 4
    assert moment.date() > date.today()
    assert result["title"] == "сдать макет"


def test_explicit_day_and_month():
    result = demo_parse_task("отчёт 15.12")

    moment = _due_date(result)
    assert (moment.month, moment.day) == (12, 15)
    assert result["title"] == "отчёт"


def test_month_name_date():
    result = demo_parse_task("оплатить налог 5 марта")

    moment = _due_date(result)
    assert (moment.month, moment.day) == (3, 5)


def test_only_time_means_nearest_future():
    result = demo_parse_task("позвонить в 10:00")

    moment = _due_date(result)
    assert (moment.hour, moment.minute) == (10, 0)
    assert moment > datetime.now() - timedelta(minutes=1)
    assert result["title"] == "позвонить"


def test_default_time_when_only_day_given():
    result = demo_parse_task("завтра отправить счёт")

    assert _due_date(result).hour == 9


def test_invalid_time_ignored():
    result = demo_parse_task("встреча в 99:99 завтра")

    assert _due_date(result).date() == date.today() + timedelta(days=1)


# ----------------------------------------------------------------------
# Приоритет
# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("срочно ответить на письмо", 1),
        ("важно подготовить договор", 1),
        ("отчёт !!!", 1),
        ("обычная задача", 2),
        ("не срочно разобрать почту", 3),
        ("когда-нибудь выучить испанский", 3),
    ],
)
def test_priority_detection(text, expected):
    assert demo_parse_task(text)["priority"] == expected


def test_urgency_marker_removed_from_title():
    result = demo_parse_task("срочно ответить на письмо")
    assert result["title"] == "ответить на письмо"


def test_low_priority_phrase_removed_from_title():
    result = demo_parse_task("не срочно разобрать почту")
    assert result["title"] == "разобрать почту"


# ----------------------------------------------------------------------
# Заголовок
# ----------------------------------------------------------------------
def test_dangling_preposition_removed():
    result = demo_parse_task("в 15:00 обсудить бюджет")
    assert result["title"] == "обсудить бюджет"


def test_empty_input():
    result = demo_parse_task("   ")
    assert result["title"] == ""
    assert result["due"] is None
    assert result["priority"] == 2


def test_long_input_is_truncated():
    result = demo_parse_task("а" * 500)
    assert len(result["title"]) <= 200


def test_title_is_not_polluted_by_datetime():
    result = demo_parse_task("завтра в 09:30 созвон")
    assert "завтра" not in result["title"]
    assert "09:30" not in result["title"]
    assert result["title"] == "созвон"


# ----------------------------------------------------------------------
# Сводка дня
# ----------------------------------------------------------------------
def test_demo_summary_empty_state():
    stats = {
        "total": 0, "done": 0, "new": 0, "in_progress": 0, "done_percent": 0,
        "overdue": 0, "overdue_titles": [], "pending_titles": [],
        "habits_active": 0, "checkins_today": 0,
        "streak_current": 0, "streak_best": 0, "habits": [],
    }
    text = demo_summary(stats)
    assert "Задач пока нет" in text


def test_demo_summary_with_data():
    stats = {
        "total": 4, "done": 2, "new": 1, "in_progress": 1, "done_percent": 50,
        "overdue": 1, "overdue_titles": ["Счёт"],
        "pending_titles": ["Отчёт", "Звонок"],
        "habits_active": 2, "checkins_today": 1,
        "streak_current": 3, "streak_best": 9, "habits": [],
    }
    text = demo_summary(stats)
    assert "выполнено 2" in text
    assert "Счёт" in text
    assert "Отчёт" in text
    assert "1 из 2" in text


@pytest.mark.asyncio
async def test_daily_summary_without_key_uses_demo():
    stats = {"total": 0, "done": 0, "done_percent": 0, "overdue": 0,
             "overdue_titles": [], "pending_titles": [],
             "habits_active": 0, "checkins_today": 0,
             "streak_current": 0, "streak_best": 0, "habits": []}
    text, source = await daily_summary(stats, api_key=None)
    assert source == "demo"
    assert text


@pytest.mark.asyncio
async def test_parse_task_without_key_uses_demo():
    from tracker.ai import parse_task

    data, source = await parse_task("завтра отчёт", api_key=None)
    assert source == "demo"
    assert data["title"] == "отчёт"
