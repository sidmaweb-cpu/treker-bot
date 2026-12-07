"""AI-подсистема: OpenAI с гарантированным демо-режимом.

Два взаимозаменяемых режима:
  * **openai** — используется, если задан ``OPENAI_API_KEY`` и запрос прошёл;
  * **demo**   — правила и шаблоны, работающие без сети.

Любая ошибка OpenAI (таймаут, лимит, неверный ключ, мусор в ответе)
приводит к тихому переходу в демо-режим: бот не падает никогда.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, time, timedelta
from typing import Any

from .dates import DEFAULT_TIME

logger = logging.getLogger(__name__)

try:  # openai может быть не установлен — тогда всегда демо-режим
    from openai import AsyncOpenAI
except ImportError:  # pragma: no cover
    AsyncOpenAI = None  # type: ignore[assignment]

MAX_TITLE = 200

# ----------------------------------------------------------------------
# Демо-разбор текста в задачу
# ----------------------------------------------------------------------
_TIME_RE = re.compile(r"(?<![\d:.])(\d{1,2}):(\d{2})(?![\d:])")

_EXPLICIT_DATE_RE = re.compile(
    r"(?<![\d.])(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?(?![\d.])"
)

_MONTH_DATE_RE = re.compile(
    r"\b(\d{1,2})\s+(января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)\b",
    re.IGNORECASE,
)

_MONTHS = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6,
    "июля": 7, "августа": 8, "сентября": 9, "октября": 10, "ноября": 11,
    "декабря": 12,
}

_RELATIVE_RE = re.compile(
    r"\bчерез\s+(?:(\d{1,3})\s*)?(дн\w*|недел\w*|нед\w*)", re.IGNORECASE
)

_DATE_WORD_RE = re.compile(r"\b(сегодня|завтра|послезавтра)\b", re.IGNORECASE)
_DATE_OFFSETS = {"сегодня": 0, "завтра": 1, "послезавтра": 2}

_WEEKDAY_RE = re.compile(
    r"\b(?:в\s+)?(понедельник|вторник|сред[ау]|четверг|пятниц\w*|суббот\w*|воскресенье)\b",
    re.IGNORECASE,
)
_WEEKDAYS = {
    "понедельник": 0, "вторник": 1, "среда": 2, "среду": 2, "четверг": 3,
    "пятница": 4, "пятницу": 4, "суббота": 5, "субботу": 5,
    "воскресенье": 6,
}

# Срочность: отрицательное lookbehind не даёт слову «срочно» сработать
# внутри «не срочно».
_HIGH_RE = re.compile(
    r"(?<!не )\b(срочн\w*|важн\w*|горит|критичн\w*|немедленн\w*|asap|urgent|critical)\b",
    re.IGNORECASE,
)
_LOW_RE = re.compile(
    r"\b(не\s+срочн\w*|несрочн\w*|когда-нибудь|когда\s+нибудь"
    r"|низк\w*\s+приоритет\w*|не\s+спеша|в\s+свободное\s+время)\b",
    re.IGNORECASE,
)

#: Маркеры срочности, вычищаемые из заголовка. Порядок альтернатив важен:
#: «не срочно» должно срабатывать раньше, чем «срочно».
_CLEANUP_RE = re.compile(
    r"\b(не\s+срочн\w*|срочн\w*|важн\w*|горит|критичн\w*|немедленн\w*"
    r"|asap|urgent|critical|несрочн\w*|когда-нибудь|когда\s+нибудь"
    r"|низк\w*\s+приоритет\w*|не\s+спеша|в\s+свободное\s+время)\b",
    re.IGNORECASE,
)

#: Висячие предлоги, которые остаются после вырезания даты/времени.
_STOPWORDS = {
    "в", "на", "до", "к", "с", "о", "об", "по", "за", "для", "и", "а",
    "но", "про", "из", "у", "при", "перед", "без", "от", "чем", "бы",
}


def _collapse(text: str) -> str:
    return " ".join(text.split())


def _trim_edges(text: str) -> str:
    """Убирает висячие предлоги в начале и конце заголовка."""
    words = text.split()
    while words and words[0].lower().strip(".,!?") in _STOPWORDS:
        words.pop(0)
    while words and words[-1].lower().strip(".,!?") in _STOPWORDS:
        words.pop()
    return " ".join(words)


def demo_parse_task(raw: str) -> dict[str, Any]:
    """Разбирает текст задачи по правилам (демо-режим, без сети).

    Понимает: «сегодня/завтра/послезавтра», «через 2 дня», «в пятницу»,
    «15.12», «15 декабря», время «15:00», маркеры срочности.

    Returns:
        ``{"title": str, "due": str | None, "priority": int}``,
        где due — 'YYYY-MM-DDTHH:MM' или None.
    """
    text = _collapse(raw or "")
    if not text:
        return {"title": "", "due": None, "priority": 2}

    # --- приоритет считаем по исходному тексту ---
    if _HIGH_RE.search(text) or "!!!" in text:
        priority = 1
    elif _LOW_RE.search(text):
        priority = 3
    else:
        priority = 2

    # --- вырезаем дату и время, запоминая значения ---
    spans: list[tuple[int, int]] = []
    hour = minute = None
    explicit: tuple[int, int, int | None] | None = None
    month_date: tuple[int, int] | None = None
    relative_days: int | None = None
    date_word: str | None = None
    weekday: int | None = None

    match = _TIME_RE.search(text)
    if match:
        h, m = int(match.group(1)), int(match.group(2))
        if 0 <= h <= 23 and 0 <= m <= 59:
            hour, minute = h, m
            spans.append(match.span())

    match = _EXPLICIT_DATE_RE.search(text)
    if match:
        day, month = int(match.group(1)), int(match.group(2))
        year = int(match.group(3)) if match.group(3) else None
        if year is not None and year < 100:
            year += 2000
        if 1 <= day <= 31 and 1 <= month <= 12:
            explicit = (day, month, year)
            spans.append(match.span())

    if explicit is None:
        match = _MONTH_DATE_RE.search(text)
        if match:
            day, month_name = int(match.group(1)), match.group(2).lower()
            month = _MONTHS.get(month_name)
            if month and 1 <= day <= 31:
                month_date = (day, month)
                spans.append(match.span())

    match = _RELATIVE_RE.search(text)
    if match:
        amount = int(match.group(1)) if match.group(1) else 1
        unit = match.group(2).lower()
        relative_days = amount * (7 if unit.startswith("нед") else 1)
        spans.append(match.span())

    match = _DATE_WORD_RE.search(text)
    if match:
        date_word = match.group(1).lower()
        spans.append(match.span())

    match = _WEEKDAY_RE.search(text)
    if match and date_word is None and relative_days is None and explicit is None and month_date is None:
        weekday = _WEEKDAYS.get(match.group(1).lower())
        if weekday is not None:
            spans.append(match.span())

    cleaned = text
    for start, end in sorted(set(spans), reverse=True):
        cleaned = cleaned[:start] + " " + cleaned[end:]

    cleaned = _CLEANUP_RE.sub(" ", cleaned).replace("!!!", " ")
    cleaned = _collapse(cleaned).strip(" ,.-:;!?")
    cleaned = _trim_edges(cleaned).strip(" ,.-:;!?")

    if len(cleaned) < 2:
        fallback = _CLEANUP_RE.sub(" ", text).replace("!!!", " ")
        cleaned = _trim_edges(_collapse(fallback)).strip(" ,.-:;!?")
    if len(cleaned) < 2:
        cleaned = text[:MAX_TITLE]
    cleaned = cleaned[:MAX_TITLE]

    # --- дата ---
    today = date.today()
    target: date | None = None
    if explicit is not None:
        day, month, year = explicit
        year = year or today.year
        try:
            target = date(year, month, day)
        except ValueError:
            target = None
        if target is not None and target < today:
            try:
                target = date(year + 1, month, day)
            except ValueError:
                target = None
    elif month_date is not None:
        day, month = month_date
        try:
            target = date(today.year, month, day)
        except ValueError:
            target = None
        if target is not None and target < today:
            try:
                target = date(today.year + 1, month, day)
            except ValueError:
                target = None
    elif relative_days is not None:
        target = today + timedelta(days=relative_days)
    elif date_word is not None:
        target = today + timedelta(days=_DATE_OFFSETS[date_word])
    elif weekday is not None:
        delta = (weekday - today.weekday()) % 7 or 7
        target = today + timedelta(days=delta)

    due: str | None = None
    if target is not None:
        clock = time(hour, minute) if hour is not None else DEFAULT_TIME
        due = datetime.combine(target, clock).isoformat(timespec="minutes")
    elif hour is not None:
        # Указано только время: трактуем как ближайшее будущее.
        moment = datetime.combine(today, time(hour, minute))
        if moment <= datetime.now():
            moment += timedelta(days=1)
        due = moment.isoformat(timespec="minutes")

    return {"title": cleaned, "due": due, "priority": priority}


# ----------------------------------------------------------------------
# Валидация ответа OpenAI
# ----------------------------------------------------------------------
_SYSTEM_PARSE = (
    "Ты — парсер задач для Telegram-бота-трекера. "
    "По входному тексту на русском верни СТРОГО JSON вида "
    '{"title": "...", "due": "YYYY-MM-DDTHH:MM" или null, "priority": 1|2|3}. '
    "priority: 1 — срочно/важно, 2 — обычное, 3 — не срочно. "
    "due — локальное время пользователя; если срок не указан — null. "
    "title — короткая формулировка без даты, времени и слов-маркеров срочности, "
    "до 120 символов. Верни только JSON, без пояснений."
)


def _normalize_due(value: Any) -> str | None:
    """Приводит срок из ответа модели к 'YYYY-MM-DDTHH:MM'."""
    if value in (None, "", "null"):
        return None
    if not isinstance(value, str):
        return None
    raw = value.strip().replace(" ", "T")
    try:
        moment = datetime.fromisoformat(raw)
    except ValueError:
        try:
            parsed_date = date.fromisoformat(raw)
        except ValueError:
            return None
        moment = datetime.combine(parsed_date, DEFAULT_TIME)
    return moment.isoformat(timespec="minutes")


def _validate(payload: Any) -> dict[str, Any]:
    """Проверяет и нормализует JSON от модели. Бросает ValueError при мусоре."""
    if not isinstance(payload, dict):
        raise TypeError("ответ не объект")

    title = _collapse(str(payload.get("title") or ""))
    if len(title) < 2:
        raise ValueError("пустой title")

    try:
        priority = int(payload.get("priority", 2))
    except (TypeError, ValueError) as exc:
        raise ValueError("некорректный priority") from exc
    if priority not in (1, 2, 3):
        priority = 2

    due = _normalize_due(payload.get("due"))
    return {"title": title[:MAX_TITLE], "due": due, "priority": priority}


# ----------------------------------------------------------------------
# Публичные асинхронные API
# ----------------------------------------------------------------------
_client: AsyncOpenAI | None = None
_client_key: str | None = None


def _get_client(api_key: str) -> AsyncOpenAI | None:
    """Лениво создаёт и кэширует клиента OpenAI."""
    global _client, _client_key
    if AsyncOpenAI is None:  # pragma: no cover
        return None
    if _client is None or _client_key != api_key:
        _client = AsyncOpenAI(api_key=api_key, timeout=15.0, max_retries=1)
        _client_key = api_key
    return _client


async def parse_task(
    text: str,
    *,
    api_key: str | None = None,
    model: str = "gpt-4o-mini",
) -> tuple[dict[str, Any], str]:
    """Разбирает текст задачи в структуру.

    Returns:
        (данные, источник) — источник 'openai' либо 'demo'.
    """
    if api_key:
        client = _get_client(api_key)
        if client is not None:
            try:
                response = await client.chat.completions.create(
                    model=model,
                    messages=[
                        {"role": "system", "content": _SYSTEM_PARSE},
                        {"role": "user", "content": text},
                    ],
                    temperature=0,
                    response_format={"type": "json_object"},
                )
                content = response.choices[0].message.content or ""
                return _validate(json.loads(content)), "openai"
            except Exception as exc:  # noqa: BLE001 — любой сбой = демо-режим
                logger.warning("AI-разбор недоступен, включаю демо-режим: %r", exc)
    return demo_parse_task(text), "demo"


# ----------------------------------------------------------------------
# Сводка дня
# ----------------------------------------------------------------------
_SYSTEM_SUMMARY = (
    "Ты — ассистент Telegram-бота-трекера для фрилансера. "
    "По статистике за день напиши короткую сводку на русском: 3–5 предложений, "
    "что сделано, что в очереди, что просрочено и на какие привычки стоит обратить "
    "внимание. Без заголовков, без маркеров Markdown, максимум 500 символов. "
    "Дружелюбно и по делу."
)


def demo_summary(stats: dict[str, Any]) -> str:
    """Сводка дня по шаблону (демо-режим, без сети)."""
    overdue_titles = stats.get("overdue_titles") or []
    pending_titles = stats.get("pending_titles") or []

    lines: list[str] = []
    done = stats.get("done", 0)
    total = stats.get("total", 0)

    if total == 0:
        lines.append("📭 Задач пока нет — самое время создать первую кнопкой «Сделать задачу».")
    else:
        lines.append(f"📋 Сегодня в работе {total - done} из {total} задач, выполнено {done}.")
        if done:
            lines.append(f"✅ Хороший темп: {stats.get('done_percent', 0)}% задач закрыто.")

    if overdue_titles:
        shown = ", ".join(f"«{t}»" for t in overdue_titles[:3])
        more = f" и ещё {len(overdue_titles) - 3}" if len(overdue_titles) > 3 else ""
        lines.append(f"⚠️ Просрочено: {shown}{more}.")

    if pending_titles:
        shown = ", ".join(f"«{t}»" for t in pending_titles[:3])
        lines.append(f"👉 Ближайшие: {shown}.")

    checked = stats.get("checkins_today", 0)
    active = stats.get("habits_active", 0)
    if active:
        if checked == active:
            lines.append(f"🌱 Все {active} привычек отмечены — серия держится!")
        elif checked:
            lines.append(f"🌱 Отмечено {checked} из {active} привычек.")
        else:
            lines.append("🌱 Сегодня ни одна привычка пока не отмечена.")
        best = stats.get("streak_best", 0)
        if best:
            lines.append(f"🔥 Лучшая серия — {best} дн.")

    if not lines:
        lines.append("📊 Пока данных нет — добавьте задачу или привычку.")
    return "\n".join(lines)


async def daily_summary(
    stats: dict[str, Any],
    *,
    api_key: str | None = None,
    model: str = "gpt-4o-mini",
) -> tuple[str, str]:
    """Сводка дня. Возвращает (текст, источник) — 'openai' или 'demo'."""
    if api_key:
        client = _get_client(api_key)
        if client is not None:
            try:
                response = await client.chat.completions.create(
                    model=model,
                    messages=[
                        {"role": "system", "content": _SYSTEM_SUMMARY},
                        {"role": "user", "content": json.dumps(stats, ensure_ascii=False)},
                    ],
                    temperature=0.4,
                )
                content = _collapse(response.choices[0].message.content or "")
                if len(content) >= 20:
                    return content[:1000], "openai"
                raise ValueError("слишком короткая сводка")
            except Exception as exc:  # noqa: BLE001
                logger.warning("AI-сводка недоступна, включаю демо-режим: %r", exc)
    return demo_summary(stats), "demo"
