"""Конфигурация приложения: чтение .env и валидация значений.

Все секреты живут только здесь и в .env. В код и в git они не попадают.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


class ConfigError(RuntimeError):
    """Отсутствующая или некорректная конфигурация. Сообщение — человекочитаемое."""


@dataclass(frozen=True)
class Config:
    """Неизменяемый снимок настроек приложения."""

    bot_token: str
    allowed_user_ids: frozenset[int]
    openai_api_key: str | None
    openai_model: str
    db_path: str
    reminder_poll_seconds: int
    tg_proxy: str | None = None

    @property
    def ai_enabled(self) -> bool:
        """Включён ли режим OpenAI (иначе — демо-режим)."""
        return self.openai_api_key is not None

    @property
    def owner_only(self) -> bool:
        """Режим «только я»: есть ли белый список пользователей."""
        return bool(self.allowed_user_ids)

    @property
    def proxy_enabled(self) -> bool:
        """Используется ли прокси для доступа к Telegram."""
        return self.tg_proxy is not None


def _parse_ids(raw: str) -> frozenset[int]:
    """Разбирает '1, 2, 3' во множество Telegram ID."""
    ids: set[int] = set()
    for chunk in raw.replace(";", ",").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if not chunk.lstrip("-").isdigit():
            raise ConfigError(
                f"ALLOWED_USER_IDS: значение '{chunk}' — не число. "
                "Перечисляйте ID через запятую, например 123456789,987654321"
            )
        ids.add(int(chunk))
    return frozenset(ids)


def load_config(env_file: str | Path | None = None) -> Config:
    """Загружает конфигурацию из .env (или указанного файла) и проверяет её.

    Raises:
        ConfigError: если не задан токен бота или он явно неверный.
    """
    if env_file is not None:
        load_dotenv(env_file, override=True)
    else:
        load_dotenv()

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise ConfigError(
            "Не задан TELEGRAM_BOT_TOKEN.\n"
            "1) Откройте Telegram → найдите @BotFather → команда /newbot\n"
            "2) Получите токен и вставьте его в файл .env\n"
            "3) Запустите бота снова:  py run.py"
        )
    if ":" not in token:
        raise ConfigError(
            "TELEGRAM_BOT_TOKEN выглядит неверно: в настоящем токене "
            "обязательно есть символ ':'. Проверьте, что скопирован токен целиком."
        )

    poll_raw = os.getenv("REMINDER_POLL_SECONDS", "30").strip() or "30"
    try:
        poll = int(poll_raw)
    except ValueError as exc:
        raise ConfigError(f"REMINDER_POLL_SECONDS должен быть числом, получено '{poll_raw}'") from exc
    poll = max(poll, 5)

    model = os.getenv("OPENAI_MODEL", "").strip() or "gpt-4o-mini"
    db_path = os.getenv("DB_PATH", "").strip() or "tracker.db"

    proxy = os.getenv("TG_PROXY", "").strip() or None
    if proxy is not None and "://" not in proxy:
        raise ConfigError(
            f"TG_PROXY: '{proxy}' — похоже на ошибку. "
            "Укажите полный адрес со схемой, например socks5://127.0.0.1:1080"
        )

    return Config(
        bot_token=token,
        allowed_user_ids=_parse_ids(os.getenv("ALLOWED_USER_IDS", "")),
        openai_api_key=os.getenv("OPENAI_API_KEY", "").strip() or None,
        openai_model=model,
        db_path=db_path,
        reminder_poll_seconds=poll,
        tg_proxy=proxy,
    )
