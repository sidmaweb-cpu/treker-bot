"""Работа с датами: быстрые сроки и их отображение в сообщениях."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

#: Время по умолчанию, если указан только день.
DEFAULT_TIME = time(9, 0)

#: На сколько часов отодвигается срок «сегодня», если 9:00 уже прошло.
FALLBACK_SHIFT_HOURS = 2

_WEEK_LETTERS = ("П", "В", "С", "Ч", "П", "С", "В")


def quick_due(kind: str) -> str | None:
    """Срок по быстрому чипу.

    Args:
        kind: 'today', 'tomorrow' или 'clear'.

    Returns:
        ISO-строка 'YYYY-MM-DDTHH:MM' или None для 'clear'.

    Raises:
        ValueError: при неизвестном значении kind.
    """
    if kind == "clear":
        return None
    if kind == "today":
        now = datetime.now()
        candidate = datetime.combine(date.today(), DEFAULT_TIME)
        if candidate <= now:
            candidate = (now + timedelta(hours=FALLBACK_SHIFT_HOURS)).replace(
                second=0, microsecond=0
            )
        return candidate.isoformat(timespec="minutes")
    if kind == "tomorrow":
        target = datetime.combine(date.today() + timedelta(days=1), DEFAULT_TIME)
        return target.isoformat(timespec="minutes")
    raise ValueError(f"Неизвестный тип срока: {kind}")


def human_due(due_at: str | None) -> str:
    """Короткая подпись срока для карточек и списков."""
    if not due_at:
        return "без срока"
    try:
        moment = datetime.fromisoformat(due_at)
    except ValueError:
        return due_at

    today = date.today()
    day = moment.date()
    if day == today:
        label = "сегодня"
    elif day == today + timedelta(days=1):
        label = "завтра"
    elif day == today - timedelta(days=1):
        label = "вчера"
    else:
        label = day.strftime("%d.%m")

    return f"{label} в {moment.strftime('%H:%M')}"


def week_marks(dates: list[str]) -> str:
    """Лента последних 7 дней: ✅ если был чек-ин, иначе ⬜."""
    known = set(dates)
    today = date.today()
    return "".join(
        "✅" if (today - timedelta(days=i)).isoformat() in known else "⬜"
        for i in range(6, -1, -1)
    )


def week_letters() -> str:
    """Буквы дней недели, выровненные под :func:`week_marks`."""
    today = date.today()
    return " ".join(
        _WEEK_LETTERS[(today - timedelta(days=i)).weekday()] for i in range(6, -1, -1)
    )
