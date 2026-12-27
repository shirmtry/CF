"""FastAPI package (lazy ``app`` attribute so imports stay side-effect free)."""

from __future__ import annotations

from typing import Any

from store_assistant.api.app import create_app, handle_telegram_text


def __getattr__(name: str) -> Any:
    if name == "app":
        return create_app()
    raise AttributeError(name)


__all__ = ["app", "create_app", "handle_telegram_text"]
