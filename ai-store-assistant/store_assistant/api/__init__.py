"""FastAPI package."""

from store_assistant.api.app import app, create_app, handle_telegram_text

__all__ = ["app", "create_app", "handle_telegram_text"]
