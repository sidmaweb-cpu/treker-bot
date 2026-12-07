"""Все статические пользовательские строки бота (русский язык).

Динамические сообщения (карточки задач, статистика) собираются в handlers,
а сюда вынесено только то, что не зависит от данных.
"""

from __future__ import annotations

from html import escape as esc

from .dates import human_due, week_letters, week_marks
from .db import Habit, Task

# --- Главное меню (reply-клавиатура) --------------------------------
MENU_NEW_TASK = "➕ Сделать задачу"
MENU_TASKS = "📋 Задачи"
MENU_HABITS = "🌱 Привычки"
MENU_STATS = "📊 Статистика"

MENU_LABELS = (MENU_NEW_TASK, MENU_TASKS, MENU_HABITS, MENU_STATS)

BTN_HOME = "🏠 Меню"
BTN_LIST = "📋 К списку"
BTN_AGAIN = "➕ Ещё задача"
BTN_AGAIN_HABIT = "➕ Ещё привычка"
BTN_HABIT_LIST = "📋 К привычкам"
BTN_NEW_HABIT = "➕ Новая привычка"
BTN_REFRESH = "🔄 Обновить"
BTN_SUMMARY = "🤖 Сводка дня"

BTN_FILTER_ACTIVE = "🟢 Активные"
BTN_FILTER_DONE = "✅ Сделанные"
BTN_TODAY = "📅 Сегодня"
BTN_TOMORROW = "📅 Завтра"
BTN_NO_DUE = "⏭ Без срока"
BTN_DELETE = "🗑 Удалить"
BTN_BACK_TO_LIST = "⬅️ К списку"
BTN_CHECKIN = "✅ Отметиться"
BTN_CHECKED = "☑️ Уже отмечено"

# --- Приветствие и справка ------------------------------------------
WELCOME = (
    "👋 <b>Трекер</b> — задачи, привычки и напоминания без CRM.\n\n"
    "Что умеет:\n"
    "• <b>➕ Сделать задачу</b> — создать задачу, срок и приоритет\n"
    "• <b>🌱 Привычки</b> — ежедневные чек-ины и серии\n"
    "• Напоминания о дедлайнах — приходят сами\n"
    "• <b>📊 Статистика</b> — прогресс и сводка дня\n\n"
    "Просто напишите задачу текстом — бот сам разберёт срок и срочность."
)

HELP = (
    "📖 <b>Команды</b>\n"
    "/start — главное меню\n"
    "/tasks — список задач\n"
    "/habits — список привычек\n"
    "/stats — статистика\n"
    "/summary — AI-сводка дня\n"
    "/remind 15:00 позвонить клиенту — напоминание\n"
    "/help — эта справка\n\n"
    "<b>Как это работает</b>\n"
    "Задачи проходят три статуса: 🆕 Новая → ▶️ В работе → ✅ Сделана.\n"
    "Привычки отмечаются раз в день — так считается серия."
)

# --- Подсказки ввода ------------------------------------------------
PROMPT_TASK_TITLE = (
    "✏️ Пришлите текст задачи одним сообщением.\n"
    "Можно сразу со сроком: <i>«завтра созвон в 15:00, срочно»</i>\n\n"
    "<i>Отмена — /start</i>"
)
PROMPT_HABIT_TITLE = (
    "✏️ Какую привычку будем отмечать?\n"
    "Например: <i>«Зарядка»</i>, <i>«Читать 20 минут»</i>\n\n"
    "<i>Отмена — /start</i>"
)

# --- Ошибки и ограничения -------------------------------------------
ERR_EMPTY = "🤔 Текст пуст. Напишите задачу хотя бы из 2 символов."
ERR_TOO_LONG = "✂️ Слишком длинно — оставил первые 500 символов."
ERR_NOT_FOUND = "❓ Не нашёл. Возможно, элемент уже удалён. Обновите список."
ERR_GENERIC = "⚠️ Что-то пошло не так. Попробуйте ещё раз."
LOCKED = "🔒 Бот в режиме только для владельца."
CANCELLED = "👌 Отменено."

# --- Уведомления -----------------------------------------------------
OK_CREATED_TASK = "✅ Задача создана"
OK_CREATED_HABIT = "✅ Привычка создана"
OK_DELETED = "🗑 Удалено"
ALREADY_CHECKED = "☑️ Сегодня уже отмечено — серия не прерывается!"
CHECKED_NOW = "✅ Отмечено! Отличная серия!"

# --- Статусы и приоритеты --------------------------------------------
STATUS_LABELS: dict[str, str] = {
    "new": "🆕 Новая",
    "in_progress": "▶️ В работе",
    "done": "✅ Сделана",
}

STATUS_ACTION_LABELS: dict[str, str] = {
    "new": "▶️ В работу",
    "in_progress": "✅ Сделать",
    "done": "↩️ Вернуть",
}

PRIORITY_LABELS: dict[int, str] = {
    1: "🔴 Высокий",
    2: "🟡 Средний",
    3: "🟢 Низкий",
}

SOURCE_NOTE: dict[str, str] = {
    "openai": "🤖 разобрано с помощью AI",
    "demo": "⚙️ разобрано по правилам (демо-режим)",
}

# ----------------------------------------------------------------------
# Сборка сообщений: данные → HTML
# ----------------------------------------------------------------------
def _stamp(value: str | None) -> str:
    """ISO-метка времени в читаемый вид."""
    return value.replace("T", " ") if value else "—"


def render_task_list(tasks: list[Task], *, flag: str) -> str:
    """Список задач для отправки в чат."""
    header = "✅ Сделанные" if flag == "d" else "🟢 Активные"
    if not tasks:
        return (
            f"<b>{header}</b> — пусто.\n\n"
            "Нажмите «Сделать задачу» или просто напишите задачу текстом."
        )

    lines = [f"<b>{header}</b> · {len(tasks)}", ""]
    for index, task in enumerate(tasks, 1):
        mark = PRIORITY_LABELS[task.priority][0]
        if task.due_at:
            due = human_due(task.due_at)
            due = f"⏰ <b>{due}</b>" if task.is_overdue else due
        else:
            due = "—"
        lines.append(
            f"{index}. {mark} <b>{esc(task.title)}</b>\n"
            f"    {STATUS_LABELS[task.status]} · {due}"
        )
    return "\n".join(lines)


def render_task_card(task: Task) -> str:
    """Карточека одной задачи."""
    lines = [f"<b>{esc(task.title)}</b>", ""]
    lines.append(f"Статус: {STATUS_LABELS[task.status]}")
    lines.append(f"Приоритет: {PRIORITY_LABELS[task.priority]}")
    if task.due_at:
        suffix = " ⏰ <b>просрочено</b>" if task.is_overdue else ""
        lines.append(f"Срок: {human_due(task.due_at)}{suffix}")
    else:
        lines.append("Срок: без срока")
    lines.append(f"Создано: {_stamp(task.created_at)}")
    if task.completed_at:
        lines.append(f"Выполнено: {_stamp(task.completed_at)}")
    if task.note:
        lines.append(f"\n📝 {esc(task.note)}")
    return "\n".join(lines)


def render_habit_list(
    habits: list[Habit],
    streaks: dict[int, tuple[int, int]],
    dates: dict[int, list[str]],
) -> str:
    """Список привычек с сериями и недельной лентой."""
    if not habits:
        return (
            "🌱 Привычек пока нет.\n\n"
            "Нажмите «Новая привычка» — например «Зарядка» или «Читать 20 минут»."
        )

    blocks: list[str] = []
    for habit in habits:
        current, best = streaks.get(habit.id, (0, 0))
        blocks.append(
            f"{habit.emoji} <b>{esc(habit.title)}</b> — 🔥 {current} дн. · 🏆 {best} дн.\n"
            f"<code>{week_letters()}</code>\n"
            f"<code>{week_marks(dates.get(habit.id, []))}</code>"
        )
    return "\n\n".join(blocks)


def render_stats(stats: dict[str, int]) -> str:
    """Экран статистики."""
    lines = [
        "<b>📊 Статистика</b>",
        "",
        "<b>Задачи</b>",
        f"🆕 Новая — {stats['new']}",
        f"▶️ В работе — {stats['in_progress']}",
        f"✅ Сделана — {stats['done']}",
        f"📈 Выполнено — {stats['done_percent']}%",
    ]
    if stats["overdue"]:
        lines.append(f"⏰ Просрочено — <b>{stats['overdue']}</b>")
    lines += [
        "",
        "<b>Привычки</b>",
        f"🌱 Активных — {stats['habits_active']}",
        f"✅ Отмечено сегодня — {stats['checkins_today']}",
        f"🔥 Текущая серия — {stats['streak_current']} дн.",
        f"🏆 Лучшая серия — {stats['streak_best']} дн.",
    ]
    return "\n".join(lines)
