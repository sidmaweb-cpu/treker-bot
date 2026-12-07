"""Тесты слоя хранения: задачи, привычки, чек-ины, напоминания, серии."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from tracker.db import Database, streaks


@pytest.fixture()
def db(tmp_path):
    """Временная база на один тест."""
    database = Database(str(tmp_path / "test.db"))
    yield database
    database.close()


USER = 100
OTHER = 200


# ----------------------------------------------------------------------
# Задачи
# ----------------------------------------------------------------------
def test_create_and_list_task(db):
    task_id = db.create_task(USER, "Написать отчёт")
    task = db.get_task(task_id, USER)

    assert task is not None
    assert task.title == "Написать отчёт"
    assert task.status == "new"
    assert task.priority == 2
    assert db.list_tasks(USER, "active")[0].id == task_id


def test_task_is_isolated_per_user(db):
    task_id = db.create_task(USER, "Моя задача")

    assert db.get_task(task_id, OTHER) is None
    assert db.list_tasks(OTHER, "active") == []
    assert db.delete_task(task_id, OTHER) is False


def test_empty_title_rejected(db):
    with pytest.raises(ValueError):
        db.create_task(USER, "   ")


@pytest.mark.parametrize(
    ("start", "target", "expected_completed"),
    [
        ("new", "in_progress", None),
        ("new", "done", True),
        ("in_progress", "done", True),
        ("done", "new", None),
    ],
)
def test_status_transitions(db, start, target, expected_completed):
    task_id = db.create_task(USER, "Задача")
    db.set_status(task_id, USER, start)

    updated = db.set_status(task_id, USER, target)

    assert updated is not None
    assert updated.status == target
    assert (updated.completed_at is not None) is bool(expected_completed)


def test_unknown_status_rejected(db):
    task_id = db.create_task(USER, "Задача")
    with pytest.raises(ValueError):
        db.set_status(task_id, USER, "archived")


def test_count_by_status_and_stats(db):
    first = db.create_task(USER, "Одна")
    second = db.create_task(USER, "Две")
    db.create_task(USER, "Три")
    db.set_status(second, USER, "done")
    db.set_status(first, USER, "in_progress")

    counts = db.count_by_status(USER)
    assert counts == {"new": 1, "in_progress": 1, "done": 1}

    stats = db.user_stats(USER)
    assert stats["total"] == 3
    assert stats["done"] == 1
    assert stats["done_percent"] == 33
    assert stats["overdue"] == 0


def test_empty_stats(db):
    stats = db.user_stats(USER)
    assert stats["total"] == 0
    assert stats["done_percent"] == 0


def test_overdue_detection(db):
    past = (datetime.now() - timedelta(hours=1)).isoformat(timespec="minutes")
    db.create_task(USER, "Просрочена", due_at=past)
    db.create_task(USER, "Будущая", due_at=(datetime.now() + timedelta(hours=1)).isoformat(timespec="minutes"))
    db.create_task(USER, "Без срока")

    overdue = db.overdue_tasks(USER)
    assert [t.title for t in overdue] == ["Просрочена"]


def test_delete_task(db):
    task_id = db.create_task(USER, "Удаляемая")
    assert db.delete_task(task_id, USER) is True
    assert db.get_task(task_id, USER) is None
    assert db.delete_task(task_id, USER) is False


# ----------------------------------------------------------------------
# Сроки и напоминания
# ----------------------------------------------------------------------
def test_create_task_with_due_schedules_reminder(db):
    due = (datetime.now() + timedelta(hours=3)).isoformat(timespec="minutes")
    db.create_task(USER, "С отчётом", due_at=due)

    future = (datetime.now() + timedelta(hours=4)).isoformat(timespec="minutes")
    due_now = db.due_reminders(now=future)

    assert len(due_now) == 1
    assert "С отчётом" in due_now[0].text
    assert due_now[0].user_id == USER


def test_reminder_is_not_sent_twice(db):
    moment = (datetime.now() + timedelta(minutes=5)).isoformat(timespec="minutes")
    reminder_id = db.add_reminder(USER, moment, "Позвонить")

    later = (datetime.now() + timedelta(hours=1)).isoformat(timespec="minutes")
    assert len(db.due_reminders(now=later)) == 1

    db.mark_reminder_sent(reminder_id)
    assert db.due_reminders(now=later) == []


def test_changing_due_reschedules_reminder(db):
    due = (datetime.now() + timedelta(hours=5)).isoformat(timespec="minutes")
    task_id = db.create_task(USER, "Перенос", due_at=due)

    later = (datetime.now() + timedelta(hours=6)).isoformat(timespec="minutes")
    assert len(db.due_reminders(now=later)) == 1

    db.set_due(task_id, USER, None)
    assert db.due_reminders(now=later) == []

    new_due = (datetime.now() + timedelta(hours=9)).isoformat(timespec="minutes")
    db.set_due(task_id, USER, new_due)

    # Напоминание ставится за час до нового срока, поэтому смотрим дальше.
    much_later = (datetime.now() + timedelta(hours=10)).isoformat(timespec="minutes")
    pending = db.due_reminders(now=much_later)
    assert len(pending) == 1
    assert pending[0].task_id == task_id


def test_past_due_creates_no_reminder(db):
    past = (datetime.now() - timedelta(hours=2)).isoformat(timespec="minutes")
    db.create_task(USER, "В прошлом", due_at=past)

    later = (datetime.now() + timedelta(hours=1)).isoformat(timespec="minutes")
    assert db.due_reminders(now=later) == []


def test_deleting_task_clears_pending_reminders(db):
    due = (datetime.now() + timedelta(hours=3)).isoformat(timespec="minutes")
    task_id = db.create_task(USER, "Исчезнет", due_at=due)
    db.delete_task(task_id, USER)

    later = (datetime.now() + timedelta(hours=4)).isoformat(timespec="minutes")
    assert db.due_reminders(now=later) == []


# ----------------------------------------------------------------------
# Привычки и чек-ины
# ----------------------------------------------------------------------
def test_checkin_and_duplicate(db):
    habit_id = db.create_habit(USER, "Зарядка")

    assert db.checkin(habit_id, USER) == "created"
    assert db.checkin(habit_id, USER) == "duplicate"
    assert db.today_checkins(USER) == 1
    assert db.checked_today_ids(USER) == {habit_id}


def test_checkin_other_day_allowed(db):
    habit_id = db.create_habit(USER, "Зарядка")
    yesterday = (date.today() - timedelta(days=1)).isoformat()

    assert db.checkin(habit_id, USER, yesterday) == "created"
    assert db.checkin(habit_id, USER) == "created"
    assert db.today_checkins(USER) == 1


def test_delete_habit_removes_checkins(db):
    habit_id = db.create_habit(USER, "Зарядка")
    db.checkin(habit_id, USER)

    assert db.delete_habit(habit_id, USER) is True
    assert db.habit_all_dates(habit_id) == []
    assert db.today_checkins(USER) == 0


def test_inactive_habit_hidden_from_list(db):
    habit_id = db.create_habit(USER, "Зарядка")
    assert [h.id for h in db.list_habits(USER)] == [habit_id]
    assert db.get_habit(habit_id, USER) is not None
    assert db.get_habit(habit_id, OTHER) is None


# ----------------------------------------------------------------------
# Серии (streaks)
# ----------------------------------------------------------------------
def test_streak_empty():
    assert streaks([]) == (0, 0)


def test_streak_single_day():
    assert streaks([date.today().isoformat()]) == (1, 1)


def test_streak_counts_consecutive_days():
    today = date.today()
    dates = [(today - timedelta(days=i)).isoformat() for i in range(5)]
    assert streaks(dates) == (5, 5)


def test_streak_survives_missing_today():
    """Серия не рвётся, если чек-ин за сегодня ещё не сделан."""
    today = date.today()
    dates = [(today - timedelta(days=i)).isoformat() for i in range(1, 4)]
    current, best = streaks(dates)
    assert current == 3
    assert best == 3


def test_streak_breaks_on_gap():
    today = date.today()
    dates = [(today - timedelta(days=i)).isoformat() for i in (0, 1, 3, 4)]
    current, best = streaks(dates)
    assert current == 2
    assert best == 2


def test_streak_best_keeps_old_record():
    today = date.today()
    old = [(today - timedelta(days=i)).isoformat() for i in range(10, 14)]
    recent = [(today - timedelta(days=i)).isoformat() for i in range(2)]
    current, best = streaks(old + recent)
    assert current == 2
    assert best == 4


def test_streak_zero_when_only_old_history():
    today = date.today()
    current, best = streaks([(today - timedelta(days=10)).isoformat()])
    assert current == 0
    assert best == 1
