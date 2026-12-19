import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, Message

from config import settings
from database import crud
from database.crud import InvalidStatusError, NotFoundError
from keyboards.admin_kb import admin_order_actions_keyboard
from keyboards.user_kb import (
    CatalogProductCallback,
    CustomOrderCallback,
    custom_order_categories_keyboard,
    custom_order_preview_keyboard,
    custom_order_skip_attachment_keyboard,
)
from states.user_states import CustomOrderStates


logger = logging.getLogger(__name__)
router = Router(name="custom_order")


def _get_attachment(message: Message) -> tuple[str | None, str | None]:
    if message.document:
        return (
            message.document.file_id,
            message.document.file_name or "attachment",
        )
    if message.photo:
        return message.photo[-1].file_id, "photo.jpg"
    if message.video:
        return (
            message.video.file_id,
            message.video.file_name or "video.mp4",
        )
    return None, None


async def _send_long_text(
    bot: Bot,
    chat_id: int,
    text: str,
    *,
    reply_markup=None,
) -> None:
    chunk_size = 3500
    chunks = [
        text[index : index + chunk_size]
        for index in range(0, len(text), chunk_size)
    ] or [""]
    for index, chunk in enumerate(chunks):
        await bot.send_message(
            chat_id,
            chunk,
            reply_markup=reply_markup if index == len(chunks) - 1 else None,
        )


async def _notify_admins(
    bot: Bot,
    order,
    db_user,
) -> None:
    username = f"@{db_user.username}" if db_user.username else "не указан"
    card = (
        f"🆕 Новый индивидуальный заказ #{order.id}\n"
        f"Покупатель: {db_user.full_name} "
        f"({username}, ID: {db_user.telegram_id})\n"
        f"Категория: {order.category_name}\n"
        + (f"Базовый скрипт: {order.base_product_id}\n" if order.base_product_id else "")
        + f"\nТехническое задание:\n{order.tz_text}"
    )

    for admin_id in settings.ADMIN_IDS:
        try:
            await _send_long_text(
                bot,
                admin_id,
                card,
                reply_markup=admin_order_actions_keyboard(
                    order.id,
                    status=order.status,
                ),
            )

            if order.tz_file_id:
                if order.tz_file_name and order.tz_file_name.lower().endswith(
                    (".jpg", ".jpeg", ".png", ".webp")
                ):
                    await bot.send_photo(
                        admin_id,
                        photo=order.tz_file_id,
                        caption=f"Вложение к заказу #{order.id}",
                    )
                elif order.tz_file_name and order.tz_file_name.lower().endswith(
                    (".mp4", ".mov", ".m4v")
                ):
                    await bot.send_video(
                        admin_id,
                        video=order.tz_file_id,
                        caption=f"Вложение к заказу #{order.id}",
                    )
                else:
                    await bot.send_document(
                        admin_id,
                        document=order.tz_file_id,
                        caption=f"Вложение к заказу #{order.id}",
                    )
        except TelegramAPIError:
            logger.exception(
                "Не удалось уведомить администратора %s о заказе #%s",
                admin_id,
                order.id,
            )


@router.message(F.text == "🛠 Заказать разработку")
async def start_custom_order(message: Message, state) -> None:
    categories = await crud.list_categories(active_only=True)
    await state.clear()
    await state.set_state(CustomOrderStates.waiting_for_category)
    await message.answer(
        (
            "🛠 Заказ индивидуальной разработки\n\n"
            "Выберите категорию задачи и опишите подробное ТЗ. "
            "После оценки и выполнения заказа разработчик загрузит файл, "
            "а бот пришлёт вам счёт на оплату с баланса."
        ),
        reply_markup=custom_order_categories_keyboard(categories),
    )


@router.callback_query(
    CustomOrderCallback.filter(F.action == "category"),
    CustomOrderStates.waiting_for_category,
)
async def choose_order_category(
    callback: CallbackQuery,
    callback_data: CustomOrderCallback,
    state,
) -> None:
    await callback.answer()
    category = await crud.get_category(callback_data.value)
    if category is None or not category.is_active:
        await callback.answer("Категория недоступна.", show_alert=True)
        return

    await state.update_data(category_name=category.name)
    await state.set_state(CustomOrderStates.waiting_for_description)
    if callback.message:
        data = await state.get_data()
        prefix = (
            f"ТЗ для доработки скрипта #{data['base_product_id']}. "
            if data.get("base_product_id") else ""
        )
        await callback.message.answer(
            prefix + "Опишите подробное ТЗ (не менее 25 символов): функционал, "
            "язык программирования, примеры и желаемые сроки."
        )


@router.callback_query(
    CustomOrderCallback.filter(F.action == "other"),
    CustomOrderStates.waiting_for_category,
)
async def choose_custom_order_category(
    callback: CallbackQuery,
    state,
) -> None:
    await callback.answer()
    await state.set_state(CustomOrderStates.waiting_for_custom_category)
    if callback.message:
        await callback.message.answer(
            "Напишите название своей категории задачи (до 64 символов)."
        )


@router.message(CustomOrderStates.waiting_for_custom_category, F.text)
async def receive_custom_category(message: Message, state) -> None:
    category_name = message.text.strip()
    if not category_name or len(category_name) > 64:
        await message.answer(
            "Название должно содержать от 1 до 64 символов. Попробуйте ещё раз."
        )
        return

    await state.update_data(category_name=category_name)
    await state.set_state(CustomOrderStates.waiting_for_description)
    data = await state.get_data()
    prefix = (
        f"ТЗ для доработки скрипта #{data['base_product_id']}. "
        if data.get("base_product_id") else ""
    )
    await message.answer(
        prefix + "Опишите подробное ТЗ (не менее 25 символов): функционал, "
        "язык программирования, примеры и желаемые сроки."
    )


@router.message(CustomOrderStates.waiting_for_description, F.text)
async def receive_order_description(message: Message, state) -> None:
    description = message.text.strip()
    if len(description) < 25:
        await message.answer(
            "ТЗ слишком короткое. Опишите задачу подробнее — минимум 25 символов."
        )
        return

    await state.update_data(tz_text=description)
    await state.set_state(CustomOrderStates.waiting_for_attachment)
    await message.answer(
        "Хотите прикрепить файл к ТЗ (документ, архив, фото или видео)? "
        "Отправьте его или нажмите «⏭ Пропустить».",
        reply_markup=custom_order_skip_attachment_keyboard(),
    )


@router.message(CustomOrderStates.waiting_for_attachment)
async def receive_order_attachment(message: Message, state) -> None:
    file_id, file_name = _get_attachment(message)
    if not file_id:
        await message.answer(
            "Отправьте документ, фото или видео либо нажмите "
            "«⏭ Пропустить»."
        )
        return

    await state.update_data(
        tz_file_id=file_id,
        tz_file_name=file_name,
    )
    await _show_order_preview(message, state)


@router.callback_query(
    CustomOrderCallback.filter(F.action == "skip_attachment"),
    CustomOrderStates.waiting_for_attachment,
)
async def skip_order_attachment(callback: CallbackQuery, state) -> None:
    await callback.answer()
    await state.update_data(tz_file_id=None, tz_file_name=None)
    if callback.message:
        await _show_order_preview(callback.message, state)


async def _show_order_preview(message: Message, state) -> None:
    data = await state.get_data()
    attachment_text = (
        data.get("tz_file_name")
        if data.get("tz_file_id")
        else "нет"
    )
    text = (
        "Проверьте заявку перед отправкой:\n\n"
        f"Категория: {data.get('category_name', 'не указана')}\n"
        + (f"Базовый скрипт: #{data['base_product_id']}\n" if data.get("base_product_id") else "")
        + f"ТЗ:\n{data.get('tz_text', '')}\n\n"
        f"Вложение: {attachment_text}"
    )

    await state.set_state(CustomOrderStates.confirming_submission)
    await message.answer(
        text[:4000],
        reply_markup=custom_order_preview_keyboard(),
    )


@router.callback_query(
    CustomOrderCallback.filter(F.action == "submit"),
    CustomOrderStates.confirming_submission,
)
async def submit_custom_order(
    callback: CallbackQuery,
    state,
    db_user,
    bot: Bot,
) -> None:
    await callback.answer()
    data = await state.get_data()

    try:
        order = await crud.create_custom_order(
            user_id=db_user.id,
            category_name=data.get("category_name", ""),
            tz_text=data.get("tz_text", ""),
            tz_file_id=data.get("tz_file_id"),
            tz_file_name=data.get("tz_file_name"),
            base_product_id=data.get("base_product_id"),
        )
    except (ValueError, NotFoundError) as exc:
        await state.clear()
        if callback.message:
            await callback.message.answer(
                f"Не удалось отправить заявку: {exc}"
            )
        return

    await state.clear()

    if callback.message:
        await callback.message.answer(
            f"✅ Заявка №{order.id} отправлена разработчику! "
            "Как только скрипт будет готов, бот пришлёт уведомление "
            "и счёт на оплату."
        )

    await _notify_admins(bot, order, db_user)


@router.callback_query(CustomOrderCallback.filter(F.action == "cancel"))
async def cancel_custom_order(callback: CallbackQuery, state) -> None:
    await callback.answer("Создание заявки отменено.")
    await state.clear()
    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)