"""Клавиатуры бота: постоянное главное меню и inline-кнопки действий."""

from __future__ import annotations

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from . import texts as T
from .db import Habit, Task

# --- Форматы callback_data (длина должна быть ≤ 64 байт) --------------
CB_MENU = "m:menu"
CB_TASK_NEW = "t:new"
CB_TASK_OPEN = "t:open:{id}"
CB_TASK_STATUS_LIST = "t:st:{id}:{status}:l"
CB_TASK_STATUS_CARD = "t:st:{id}:{status}:c"
CB_TASK_DUE = "t:due:{id}:{kind}"
CB_TASK_PRIORITY = "t:pri:{id}:{p}"
CB_TASK_DELETE = "t:del:{id}"
CB_TASK_DELETE_CONFIRM = "t:delc:{id}"
CB_TASK_FILTER = "t:flt:{flag}"

CB_HABIT_NEW = "h:new"
CB_HABIT_OPEN = "h:open:{id}"
CB_HABIT_FILTER = "h:flt:{flag}"
CB_HABIT_CHECKIN = "h:in:{id}"
CB_HABIT_NOOP = "h:noop"
CB_HABIT_DELETE = "h:del:{id}"
CB_HABIT_DELETE_CONFIRM = "h:delc:{id}"

CB_STATS_REFRESH = "s:refresh"
CB_STATS_SUMMARY = "s:summary"

#: Какой статус включает кнопка-действие в списке.
NEXT_STATUS = {"new": "in_progress", "in_progress": "done", "done": "new"}

_STATUS_EMOJI = {"new": "🆕", "in_progress": "▶️", "done": "✅"}


def _short(text: str, limit: int = 38) -> str:
    """Обрезает подпись кнопки, чтобы не рвать разметку Telegram."""
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


# ----------------------------------------------------------------------
# Постоянное главное меню
# ----------------------------------------------------------------------
def main_menu() -> ReplyKeyboardMarkup:
    """Reply-клавиатура главного меню — всегда на экране."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=T.MENU_NEW_TASK), KeyboardButton(text=T.MENU_TASKS)],
            [KeyboardButton(text=T.MENU_HABITS), KeyboardButton(text=T.MENU_STATS)],
        ],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Задача текстом или /help",
    )


def home_button() -> InlineKeyboardMarkup:
    """Кнопка «в меню» для сообщений без собственной навигации."""
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=T.BTN_HOME, callback_data=CB_MENU)]]
    )


# ----------------------------------------------------------------------
# Задачи
# ----------------------------------------------------------------------
def task_list(tasks: list[Task], *, flag: str) -> InlineKeyboardMarkup:
    """Список задач: строка заголовка (открывает карточку) + строка действий."""
    rows: list[list[InlineKeyboardButton]] = []
    for task in tasks:
        title = f"{_STATUS_EMOJI[task.status]} {_short(task.title)}"
        rows.append(
            [InlineKeyboardButton(text=title, callback_data=CB_TASK_OPEN.format(id=task.id))]
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=T.STATUS_ACTION_LABELS[task.status],
                    callback_data=CB_TASK_STATUS_LIST.format(
                        id=task.id, status=NEXT_STATUS[task.status]
                    ),
                ),
                InlineKeyboardButton(text="🗑", callback_data=CB_TASK_DELETE.format(id=task.id)),
            ]
        )

    rows.append(
        [
            InlineKeyboardButton(
                text=T.BTN_FILTER_ACTIVE,
                callback_data=CB_TASK_FILTER.format(flag="a"),
            ),
            InlineKeyboardButton(
                text=T.BTN_FILTER_DONE,
                callback_data=CB_TASK_FILTER.format(flag="d"),
            ),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(text=T.MENU_NEW_TASK, callback_data=CB_TASK_NEW),
            InlineKeyboardButton(text=T.BTN_HOME, callback_data=CB_MENU),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def task_card(task: Task) -> InlineKeyboardMarkup:
    """Карточка задачи: срок, приоритет, все статусы, удаление."""
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text=T.BTN_TODAY, callback_data=CB_TASK_DUE.format(id=task.id, kind="today")
            ),
            InlineKeyboardButton(
                text=T.BTN_TOMORROW,
                callback_data=CB_TASK_DUE.format(id=task.id, kind="tomorrow"),
            ),
            InlineKeyboardButton(
                text=T.BTN_NO_DUE, callback_data=CB_TASK_DUE.format(id=task.id, kind="clear")
            ),
        ],
        [
            InlineKeyboardButton(
                text=T.PRIORITY_LABELS[1],
                callback_data=CB_TASK_PRIORITY.format(id=task.id, p=1),
            ),
            InlineKeyboardButton(
                text=T.PRIORITY_LABELS[2],
                callback_data=CB_TASK_PRIORITY.format(id=task.id, p=2),
            ),
            InlineKeyboardButton(
                text=T.PRIORITY_LABELS[3],
                callback_data=CB_TASK_PRIORITY.format(id=task.id, p=3),
            ),
        ],
    ]

    status_row = [
        InlineKeyboardButton(
            text=T.STATUS_LABELS[status],
            callback_data=CB_TASK_STATUS_CARD.format(id=task.id, status=status),
        )
        for status in ("new", "in_progress", "done")
        if status != task.status
    ]
    if status_row:
        rows.append(status_row)

    rows.append(
        [InlineKeyboardButton(text=T.BTN_DELETE, callback_data=CB_TASK_DELETE.format(id=task.id))]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=T.BTN_BACK_TO_LIST, callback_data=CB_TASK_FILTER.format(flag="a")
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def task_created() -> InlineKeyboardMarkup:
    """Подтверждение создания задачи."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=T.BTN_AGAIN, callback_data=CB_TASK_NEW),
                InlineKeyboardButton(text=T.BTN_LIST, callback_data=CB_TASK_FILTER.format(flag="a")),
            ],
            [InlineKeyboardButton(text=T.BTN_HOME, callback_data=CB_MENU)],
        ]
    )


def confirm_task_delete(task: Task) -> InlineKeyboardMarkup:
    """Подтверждение удаления задачи."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🗑 Да, удалить",
                    callback_data=CB_TASK_DELETE_CONFIRM.format(id=task.id),
                ),
                InlineKeyboardButton(
                    text="⬅️ Отмена", callback_data=CB_TASK_OPEN.format(id=task.id)
                ),
            ]
        ]
    )


# ----------------------------------------------------------------------
# Привычки
# ----------------------------------------------------------------------
def habit_list(habits: list[Habit], checked_ids: set[int], *, flag: str) -> InlineKeyboardMarkup:
    """Список привычек с кнопкой чек-ина и удаления."""
    rows: list[list[InlineKeyboardButton]] = []
    for habit in habits:
        done = habit.id in checked_ids
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{'☑️' if done else '✅'} {_short(habit.title, 30)}",
                    callback_data=CB_HABIT_NOOP if done else CB_HABIT_CHECKIN.format(id=habit.id),
                ),
                InlineKeyboardButton(
                    text="🗑", callback_data=CB_HABIT_DELETE.format(id=habit.id)
                ),
            ]
        )

    rows.append(
        [
            InlineKeyboardButton(
                text="🟢 Активные", callback_data=CB_HABIT_FILTER.format(flag="a")
            ),
            InlineKeyboardButton(
                text="🗑 Удалённые", callback_data=CB_HABIT_FILTER.format(flag="d")
            ),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(text=T.BTN_NEW_HABIT, callback_data=CB_HABIT_NEW),
            InlineKeyboardButton(text=T.BTN_HOME, callback_data=CB_MENU),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def habit_created() -> InlineKeyboardMarkup:
    """Подтверждение создания привычки."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=T.BTN_AGAIN_HABIT, callback_data=CB_HABIT_NEW),
                InlineKeyboardButton(
                    text=T.BTN_HABIT_LIST, callback_data=CB_HABIT_FILTER.format(flag="a")
                ),
            ],
            [InlineKeyboardButton(text=T.BTN_HOME, callback_data=CB_MENU)],
        ]
    )


def confirm_habit_delete(habit: Habit) -> InlineKeyboardMarkup:
    """Подтверждение удаления привычки."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🗑 Да, удалить",
                    callback_data=CB_HABIT_DELETE_CONFIRM.format(id=habit.id),
                ),
                InlineKeyboardButton(
                    text="⬅️ Отмена", callback_data=CB_HABIT_FILTER.format(flag="a")
                ),
            ]
        ]
    )


# ----------------------------------------------------------------------
# Статистика
# ----------------------------------------------------------------------
def stats_menu() -> InlineKeyboardMarkup:
    """Кнопки экрана статистики."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=T.BTN_REFRESH, callback_data=CB_STATS_REFRESH),
                InlineKeyboardButton(text=T.BTN_SUMMARY, callback_data=CB_STATS_SUMMARY),
            ],
            [InlineKeyboardButton(text=T.BTN_HOME, callback_data=CB_MENU)],
        ]
    )
