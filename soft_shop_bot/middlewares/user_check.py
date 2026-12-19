from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from database.crud import register_or_update_user


class UserCheckMiddleware(BaseMiddleware):
    """Регистрирует пользователя и блокирует действия забаненных аккаунтов."""

    async def __call__(
        self,
        handler: Callable[
            [TelegramObject, dict[str, Any]],
            Awaitable[Any],
        ],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        telegram_user = getattr(event, "from_user", None)
        if telegram_user is None:
            return await handler(event, data)

        full_name = " ".join(
            part
            for part in (telegram_user.first_name, telegram_user.last_name)
            if part
        ).strip()
        if not full_name:
            full_name = telegram_user.username or str(telegram_user.id)

        user = await register_or_update_user(
            telegram_id=telegram_user.id,
            username=telegram_user.username,
            full_name=full_name,
        )
        data["db_user"] = user

        if user.is_banned:
            if isinstance(event, CallbackQuery):
                await event.answer(
                    "Доступ к боту ограничен.",
                    show_alert=True,
                )
            elif isinstance(event, Message):
                await event.answer("Доступ к боту ограничен.")
            return None

        return await handler(event, data)