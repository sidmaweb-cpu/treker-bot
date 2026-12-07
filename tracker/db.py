"""Слой хранения: схема SQLite и все запросы приложения.

Здесь нет ничего, что связано с Telegram, — слой ниже handlers и ai.
Все запросы параметризованные, соединение одно и защищено блокировкой.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    user_id    INTEGER PRIMARY KEY,
    username   TEXT,
    full_name  TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL,
    title        TEXT NOT NULL,
    note         TEXT,
    status       TEXT NOT NULL DEFAULT 'new'
                 CHECK (status IN ('new', 'in_progress', 'done')),
    priority     INTEGER NOT NULL DEFAULT 2
                 CHECK (priority IN (1, 2, 3)),
    due_at       TEXT,
    created_at   TEXT NOT NULL,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_user_status ON tasks (user_id, status);

CREATE TABLE IF NOT EXISTS habits (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    title      TEXT NOT NULL,
    emoji      TEXT NOT NULL DEFAULT '🌱',
    is_active  INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_habits_user ON habits (user_id, is_active);

CREATE TABLE IF NOT EXISTS checkins (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    habit_id INTEGER NOT NULL REFERENCES habits(id) ON DELETE CASCADE,
    user_id  INTEGER NOT NULL,
    date     TEXT NOT NULL,
    UNIQUE (habit_id, date)
);
CREATE INDEX IF NOT EXISTS idx_checkins_habit_date ON checkins (habit_id, date);

CREATE TABLE IF NOT EXISTS reminders (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    task_id    INTEGER REFERENCES tasks(id) ON DELETE CASCADE,
    remind_at  TEXT NOT NULL,
    text       TEXT NOT NULL,
    is_sent    INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reminders_due ON reminders (is_sent, remind_at);
"""

STATUSES = ("new", "in_progress", "done")
PRIORITIES = (1, 2, 3)


def now_iso() -> str:
    """Текущие локальные время в формате 'YYYY-MM-DDTHH:MM'."""
    return datetime.now().isoformat(timespec="minutes")


def today_iso() -> str:
    """Сегодняшняя дата 'YYYY-MM-DD'."""
    return date.today().isoformat()


@dataclass(frozen=True)
class Task:
    """Задача."""

    id: int
    user_id: int
    title: str
    note: str | None
    status: str
    priority: int
    due_at: str | None
    created_at: str
    completed_at: str | None

    @property
    def is_overdue(self) -> bool:
        """Просрочена ли задача (срок прошёл, но она не сделана)."""
        if self.status == "done" or not self.due_at:
            return False
        try:
            return datetime.fromisoformat(self.due_at) < datetime.now()
        except ValueError:
            return False


@dataclass(frozen=True)
class Habit:
    """Привычка."""

    id: int
    user_id: int
    title: str
    emoji: str
    is_active: bool
    created_at: str


@dataclass(frozen=True)
class Reminder:
    """Напоминание."""

    id: int
    user_id: int
    task_id: int | None
    remind_at: str
    text: str


def streaks(dates: Iterable[str]) -> tuple[int, int]:
    """Считает серии по датам вида 'YYYY-MM-DD'.

    Returns:
        (текущая серия, лучшая серия). Текущая серия считается от сегодня
        или от вчера (если сегодня ещё не отмечались) — серия не «рвётся»
        из-за того, что чек-ин за сегодня ещё не сделан.
    """
    unique = {d for d in dates if d}
    if not unique:
        return 0, 0

    ordered = sorted(unique)
    best = run = 1
    prev = date.fromisoformat(ordered[0])
    for raw in ordered[1:]:
        current = date.fromisoformat(raw)
        run = run + 1 if (current - prev).days == 1 else 1
        best = max(best, run)
        prev = current

    today = date.today()
    cursor = today if today.isoformat() in unique else today - timedelta(days=1)
    current_streak = 0
    while cursor.isoformat() in unique:
        current_streak += 1
        cursor -= timedelta(days=1)

    return current_streak, best


class Database:
    """Обёртка над SQLite со всеми запросами приложения."""

    def __init__(self, path: str = "tracker.db") -> None:
        self._path = path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(SCHEMA)

    @property
    def path(self) -> str:
        return self._path

    def close(self) -> None:
        """Закрывает соединение."""
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------------
    # Пользователи
    # ------------------------------------------------------------------
    def ensure_user(self, user_id: int, username: str | None, full_name: str | None) -> None:
        """Создаёт или обновляет запись о пользователе."""
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO users (user_id, username, full_name, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    username  = excluded.username,
                    full_name = excluded.full_name
                """,
                (user_id, username, full_name, now_iso()),
            )

    # ------------------------------------------------------------------
    # Задачи
    # ------------------------------------------------------------------
    def create_task(
        self,
        user_id: int,
        title: str,
        *,
        due_at: str | None = None,
        priority: int = 2,
        note: str | None = None,
    ) -> int:
        """Создаёт задачу и при необходимости планирует напоминание. Возвращает id."""
        title = (title or "").strip()
        if not title:
            raise ValueError("Название задачи не может быть пустым")
        if priority not in PRIORITIES:
            priority = 2

        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO tasks (user_id, title, note, status, priority, due_at, created_at)
                VALUES (?, ?, ?, 'new', ?, ?, ?)
                """,
                (user_id, title, note, priority, due_at, now_iso()),
            )
            task_id = int(cur.lastrowid)

        if due_at:
            self._schedule_task_reminder(task_id, user_id, due_at, title)
        return task_id

    def get_task(self, task_id: int, user_id: int) -> Task | None:
        """Возвращает задачу, если она принадлежит пользователю."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM tasks WHERE id = ? AND user_id = ?",
                (task_id, user_id),
            ).fetchone()
        return _task_from_row(row) if row else None

    def list_tasks(
        self,
        user_id: int,
        status: str | None = None,
        *,
        limit: int = 30,
    ) -> list[Task]:
        """Список задач пользователя.

        Args:
            status: ``None`` — все задачи, ``'active'`` — не выполненные,
                либо конкретный статус.
        """
        query = "SELECT * FROM tasks WHERE user_id = ?"
        params: list[object] = [user_id]
        if status == "active":
            query += " AND status != 'done'"
        elif status is not None:
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY (status = 'done'), (due_at IS NULL), due_at, priority, id DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(query, params).fetchall()
        return [_task_from_row(r) for r in rows]

    def count_by_status(self, user_id: int) -> dict[str, int]:
        """Число задач по каждому статусу."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT status, COUNT(*) AS n FROM tasks WHERE user_id = ? GROUP BY status",
                (user_id,),
            ).fetchall()
        counts = {s: 0 for s in STATUSES}
        counts.update({r["status"]: r["n"] for r in rows})
        return counts

    def overdue_tasks(self, user_id: int, *, limit: int = 20) -> list[Task]:
        """Просроченные и невыполненные задачи."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM tasks
                WHERE user_id = ? AND status != 'done'
                  AND due_at IS NOT NULL AND due_at < ?
                ORDER BY due_at LIMIT ?
                """,
                (user_id, now_iso(), limit),
            ).fetchall()
        return [_task_from_row(r) for r in rows]

    def set_status(self, task_id: int, user_id: int, status: str) -> Task | None:
        """Меняет статус задачи. Для 'done' проставляет дату выполнения."""
        if status not in STATUSES:
            raise ValueError(f"Неизвестный статус: {status}")
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                UPDATE tasks
                   SET status = ?,
                       completed_at = CASE WHEN ? = 'done' THEN ? ELSE NULL END
                 WHERE id = ? AND user_id = ?
                """,
                (status, status, now_iso(), task_id, user_id),
            )
            if cur.rowcount == 0:
                return None
        return self.get_task(task_id, user_id)

    def set_due(self, task_id: int, user_id: int, due_at: str | None) -> Task | None:
        """Меняет срок задачи и перепланирует напоминание."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                "UPDATE tasks SET due_at = ? WHERE id = ? AND user_id = ?",
                (due_at, task_id, user_id),
            )
            if cur.rowcount == 0:
                return None
            self._conn.execute(
                "DELETE FROM reminders WHERE task_id = ? AND is_sent = 0",
                (task_id,),
            )
        task = self.get_task(task_id, user_id)
        if due_at and task:
            self._schedule_task_reminder(task_id, user_id, due_at, task.title)
        return task

    def set_priority(self, task_id: int, user_id: int, priority: int) -> Task | None:
        """Меняет приоритет задачи."""
        if priority not in PRIORITIES:
            raise ValueError(f"Неизвестный приоритет: {priority}")
        with self._lock, self._conn:
            cur = self._conn.execute(
                "UPDATE tasks SET priority = ? WHERE id = ? AND user_id = ?",
                (priority, task_id, user_id),
            )
            if cur.rowcount == 0:
                return None
        return self.get_task(task_id, user_id)

    def delete_task(self, task_id: int, user_id: int) -> bool:
        """Удаляет задачу вместе с её напоминаниями."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                "DELETE FROM tasks WHERE id = ? AND user_id = ?",
                (task_id, user_id),
            )
            return cur.rowcount > 0

    def _schedule_task_reminder(
        self, task_id: int, user_id: int, due_at: str, title: str
    ) -> None:
        """Ставит напоминание за час до срока (или в сам срок, если час уже прошёл)."""
        try:
            due = datetime.fromisoformat(due_at)
        except ValueError:
            return
        remind_at = due - timedelta(hours=1)
        if remind_at <= datetime.now():
            remind_at = due
        if remind_at <= datetime.now():
            return  # срок уже в прошлом — напоминать не о чем
        self.add_reminder(
            user_id,
            remind_at.isoformat(timespec="minutes"),
            f"⏰ Скоро срок задачи: {title}",
            task_id=task_id,
        )

    # ------------------------------------------------------------------
    # Привычки и чек-ины
    # ------------------------------------------------------------------
    def create_habit(self, user_id: int, title: str, emoji: str = "🌱") -> int:
        """Создаёт привычку. Возвращает id."""
        title = (title or "").strip()
        if not title:
            raise ValueError("Название привычки не может быть пустым")
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT INTO habits (user_id, title, emoji, created_at) VALUES (?, ?, ?, ?)",
                (user_id, title, emoji or "🌱", now_iso()),
            )
            return int(cur.lastrowid)

    def get_habit(self, habit_id: int, user_id: int) -> Habit | None:
        """Возвращает привычку, если она принадлежит пользователю."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM habits WHERE id = ? AND user_id = ?",
                (habit_id, user_id),
            ).fetchone()
        return _habit_from_row(row) if row else None

    def list_habits(self, user_id: int, *, active_only: bool = True) -> list[Habit]:
        """Список привычек пользователя."""
        query = "SELECT * FROM habits WHERE user_id = ?"
        if active_only:
            query += " AND is_active = 1"
        query += " ORDER BY id DESC"
        with self._lock:
            rows = self._conn.execute(query, (user_id,)).fetchall()
        return [_habit_from_row(r) for r in rows]

    def delete_habit(self, habit_id: int, user_id: int) -> bool:
        """Удаляет привычку и её чек-ины (каскад)."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                "DELETE FROM habits WHERE id = ? AND user_id = ?",
                (habit_id, user_id),
            )
            return cur.rowcount > 0

    def checkin(self, habit_id: int, user_id: int, day: str | None = None) -> str:
        """Делает чек-ин за указанный день (по умолчанию — сегодня).

        Returns:
            'created' — чек-ин записан, 'duplicate' — уже был отмечен.
        """
        day = day or today_iso()
        try:
            with self._lock, self._conn:
                self._conn.execute(
                    "INSERT INTO checkins (habit_id, user_id, date) VALUES (?, ?, ?)",
                    (habit_id, user_id, day),
                )
            return "created"
        except sqlite3.IntegrityError:
            return "duplicate"

    def habit_dates(self, habit_id: int, *, days: int = 7) -> list[str]:
        """Даты чек-инов за последние N дней (включая сегодня)."""
        since = (date.today() - timedelta(days=days - 1)).isoformat()
        with self._lock:
            rows = self._conn.execute(
                "SELECT date FROM checkins WHERE habit_id = ? AND date >= ? ORDER BY date",
                (habit_id, since),
            ).fetchall()
        return [r["date"] for r in rows]

    def habit_all_dates(self, habit_id: int) -> list[str]:
        """Все даты чек-инов привычки (нужны для расчёта лучшей серии)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT date FROM checkins WHERE habit_id = ? ORDER BY date",
                (habit_id,),
            ).fetchall()
        return [r["date"] for r in rows]

    def habit_streak(self, habit_id: int) -> tuple[int, int]:
        """(текущая серия, лучшая серия) привычки."""
        return streaks(self.habit_all_dates(habit_id))

    def today_checkins(self, user_id: int) -> int:
        """Сколько привычек отмечено сегодня."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT COUNT(*) AS n
                  FROM checkins c
                  JOIN habits h ON h.id = c.habit_id
                 WHERE c.user_id = ? AND c.date = ? AND h.is_active = 1
                """,
                (user_id, today_iso()),
            ).fetchone()
        return int(row["n"])

    def checked_today_ids(self, user_id: int) -> set[int]:
        """ID привычек, отмеченных сегодня (для кнопок и сводок)."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT c.habit_id AS habit_id
                  FROM checkins c
                  JOIN habits h ON h.id = c.habit_id
                 WHERE c.user_id = ? AND c.date = ? AND h.is_active = 1
                """,
                (user_id, today_iso()),
            ).fetchall()
        return {int(r["habit_id"]) for r in rows}

    # ------------------------------------------------------------------
    # Напоминания
    # ------------------------------------------------------------------
    def add_reminder(
        self,
        user_id: int,
        remind_at: str,
        text: str,
        *,
        task_id: int | None = None,
    ) -> int:
        """Добавляет напоминание. Возвращает id."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO reminders (user_id, task_id, remind_at, text, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, task_id, remind_at, text, now_iso()),
            )
            return int(cur.lastrowid)

    def due_reminders(self, *, now: str | None = None, limit: int = 50) -> list[Reminder]:
        """Напоминания, время которых наступило и которые ещё не отправлены."""
        now = now or now_iso()
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, user_id, task_id, remind_at, text
                  FROM reminders
                 WHERE is_sent = 0 AND remind_at <= ?
                 ORDER BY remind_at
                 LIMIT ?
                """,
                (now, limit),
            ).fetchall()
        return [
            Reminder(
                id=r["id"],
                user_id=r["user_id"],
                task_id=r["task_id"],
                remind_at=r["remind_at"],
                text=r["text"],
            )
            for r in rows
        ]

    def mark_reminder_sent(self, reminder_id: int) -> None:
        """Помечает напоминание отправленным (чтобы не отправить повторно)."""
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE reminders SET is_sent = 1 WHERE id = ?",
                (reminder_id,),
            )

    # ------------------------------------------------------------------
    # Статистика
    # ------------------------------------------------------------------
    def user_stats(self, user_id: int) -> dict[str, int]:
        """Сводная статистика пользователя для /stats и /summary."""
        counts = self.count_by_status(user_id)
        total = sum(counts.values())
        done = counts.get("done", 0)

        habits = self.list_habits(user_id)
        best_streak = 0
        current_streak = 0
        for habit in habits:
            current, best = self.habit_streak(habit.id)
            best_streak = max(best_streak, best)
            current_streak = max(current_streak, current)

        return {
            "total": total,
            "new": counts.get("new", 0),
            "in_progress": counts.get("in_progress", 0),
            "done": done,
            "done_percent": round(done * 100 / total) if total else 0,
            "overdue": len(self.overdue_tasks(user_id)),
            "habits_active": len(habits),
            "checkins_today": self.today_checkins(user_id),
            "streak_current": current_streak,
            "streak_best": best_streak,
        }


def _task_from_row(row: sqlite3.Row) -> Task:
    return Task(
        id=row["id"],
        user_id=row["user_id"],
        title=row["title"],
        note=row["note"],
        status=row["status"],
        priority=row["priority"],
        due_at=row["due_at"],
        created_at=row["created_at"],
        completed_at=row["completed_at"],
    )


def _habit_from_row(row: sqlite3.Row) -> Habit:
    return Habit(
        id=row["id"],
        user_id=row["user_id"],
        title=row["title"],
        emoji=row["emoji"],
        is_active=bool(row["is_active"]),
        created_at=row["created_at"],
    )
