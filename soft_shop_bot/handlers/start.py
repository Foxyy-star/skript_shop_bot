from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.types import Message

from config import settings
from keyboards.user_kb import main_menu_keyboard


router = Router(name="start")


def _is_admin(telegram_id: int) -> bool:
    return telegram_id in settings.ADMIN_IDS


@router.message(CommandStart())
async def start_command(message: Message, db_user) -> None:
    await message.answer(
        (
            f"Здравствуйте, {db_user.full_name}!\n\n"
            "Здесь можно купить готовое ПО, заказать индивидуальную "
            "разработку и управлять балансом."
        ),
        reply_markup=main_menu_keyboard(_is_admin(message.from_user.id)),
    )


@router.message(F.text == "🆘 Поддержка / Правила")
async def support_and_rules(message: Message) -> None:
    support = settings.SUPPORT_USERNAME.strip()
    if support and not support.startswith("@") and "://" not in support:
        support = f"@{support}"

    await message.answer(
        (
            "🆘 Поддержка и правила\n\n"
            f"По вопросам заказов и оплаты обращайтесь: {support}\n\n"
            "Правила:\n"
            "• Перед покупкой проверьте описание и имя файла товара.\n"
            "• Индивидуальные заказы оцениваются разработчиком отдельно.\n"
            "• Файл индивидуального заказа выдаётся после оплаты с баланса.\n"
            "• Указывайте корректные реквизиты при подаче заявки на возврат."
        ),
        reply_markup=main_menu_keyboard(
            _is_admin(message.from_user.id)
        ),
    )


@router.message(F.text == "❌ Отмена")
async def cancel_current_action(message: Message, state) -> None:
    await state.clear()
    await message.answer(
        "Действие отменено. Вы вернулись в главное меню.",
        reply_markup=main_menu_keyboard(
            _is_admin(message.from_user.id)
        ),
    )