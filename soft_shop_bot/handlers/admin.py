import asyncio
import logging
from decimal import Decimal, InvalidOperation

from aiogram import Bot, F, Router
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from config import settings
from database import crud
from database.crud import (
    DatabaseOperationError,
    InsufficientBalanceError,
    InvalidStatusError,
    NotFoundError,
)
from keyboards.admin_kb import (
    AdminBroadcastCallback,
    AdminCategoryCallback,
    AdminMenuCallback,
    AdminManualPaymentCallback,
    AdminOrderCallback,
    AdminProductCallback,
    AdminUserCallback,
    AdminWithdrawCallback,
    admin_back_to_home_keyboard,
    admin_broadcast_confirmation_keyboard,
    admin_broadcast_keyboard,
    admin_categories_keyboard,
    admin_category_actions_keyboard,
    admin_main_keyboard,
    admin_manual_payment_keyboard,
    admin_order_actions_keyboard,
    admin_order_filters_keyboard,
    admin_orders_list_keyboard,
    admin_product_actions_keyboard,
    admin_products_keyboard,
    admin_user_actions_keyboard,
    admin_user_search_keyboard,
    admin_withdrawal_actions_keyboard,
    admin_withdrawals_list_keyboard,
)
from states.admin_states import (
    AddCategoryStates,
    AddProductStates,
    BroadcastStates,
    CustomOrderAdminStates,
    ManageProductStates,
    UserAdminStates,
    WithdrawAdminStates,
)


logger = logging.getLogger(__name__)
router = Router(name="admin")


def _is_admin(telegram_id: int) -> bool:
    return telegram_id in settings.ADMIN_IDS


def _money(value: Decimal | int | str) -> str:
    return f"{Decimal(str(value)):.2f} {settings.CURRENCY_MODE}"


def _parse_positive_amount(value: str) -> Decimal | None:
    try:
        amount = Decimal(value.strip().replace(",", "."))
    except (InvalidOperation, ValueError):
        return None

    if not amount.is_finite() or amount <= 0:
        return None

    return amount.quantize(Decimal("0.01"))


async def _show_admin_home(message: Message, *, edit: bool = False) -> None:
    active_orders = await crud.count_custom_orders(
        ["pending_review", "in_progress", "awaiting_payment"]
    )
    pending_withdrawals = await crud.count_pending_withdraw_requests()
    text = "⚙️ Панель администратора"

    if edit:
        try:
            await message.edit_text(
                text,
                reply_markup=admin_main_keyboard(
                    active_orders=active_orders,
                    pending_withdrawals=pending_withdrawals,
                ),
            )
            return
        except TelegramAPIError:
            logger.debug("Не удалось изменить сообщение админ-панели")

    await message.answer(
        text,
        reply_markup=admin_main_keyboard(
            active_orders=active_orders,
            pending_withdrawals=pending_withdrawals,
        ),
    )


async def _show_user_profile(
    message: Message,
    user,
    *,
    edit: bool = False,
) -> None:
    purchase_count = await crud.count_user_purchases(user.id)
    username = f"@{user.username}" if user.username else "не указан"
    text = (
        f"👤 Пользователь\n"
        f"Имя: {user.full_name}\n"
        f"Username: {username}\n"
        f"Telegram ID: {user.telegram_id}\n"
        f"Доступный баланс: {_money(user.balance)}\n"
        f"Заморожено: {_money(user.frozen_balance)}\n"
        f"Покупок: {purchase_count}\n"
        f"Статус: {'🚫 Забанен' if user.is_banned else '✅ Активен'}"
    )
    keyboard = admin_user_actions_keyboard(
        user.id,
        is_banned=user.is_banned,
    )

    if edit:
        try:
            await message.edit_text(text, reply_markup=keyboard)
            return
        except TelegramAPIError:
            logger.debug("Не удалось изменить сообщение профиля пользователя")

    await message.answer(text, reply_markup=keyboard)


async def _get_user_for_callback(
    callback: CallbackQuery,
    user_id: int,
):
    user = await crud.get_user_by_id(user_id)
    if user is None:
        await callback.answer("Пользователь не найден.", show_alert=True)
        return None
    return user


async def _notify_user(
    bot: Bot,
    telegram_id: int,
    text: str,
) -> bool:
    try:
        await bot.send_message(telegram_id, text)
        return True
    except TelegramAPIError:
        logger.exception(
            "Не удалось отправить сообщение пользователю %s",
            telegram_id,
        )
        return False


async def _show_order_list(
    callback: CallbackQuery,
    *,
    status_filter: str,
    page: int = 0,
) -> None:
    status_map = {
        "pending_review": ["pending_review"],
        "in_progress": ["in_progress"],
        "awaiting_payment": ["awaiting_payment"],
        "completed": ["paid_and_delivered", "rejected"],
    }
    statuses = status_map.get(status_filter)
    orders = await crud.list_custom_orders(statuses=statuses)

    if callback.message:
        text = "📝 Заказы"
        if not orders:
            text = "Заказов в этой категории пока нет."
        await callback.message.edit_text(
            text,
            reply_markup=admin_orders_list_keyboard(
                orders,
                status_filter=status_filter,
                page=page,
            ),
        )


async def _show_product_categories(
    callback: CallbackQuery,
    *,
    action: str,
) -> None:
    categories = await crud.list_categories(active_only=False)
    if callback.message:
        text = (
            "Выберите категорию:"
            if categories
            else "Категорий пока нет. Сначала добавьте категорию."
        )
        await callback.message.edit_text(
            text,
            reply_markup=admin_categories_keyboard(
                categories,
                action=action,
            ),
        )


def _admin_order_result_confirmation_keyboard(
    order_id: int,
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Выставить счёт клиенту",
                    callback_data=AdminOrderCallback(
                        action="confirm_result",
                        order_id=order_id,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data=AdminOrderCallback(
                        action="cancel_result",
                        order_id=order_id,
                    ).pack(),
                )
            ],
        ]
    )


def _admin_broadcast_preview_keyboard() -> InlineKeyboardMarkup:
    return admin_broadcast_confirmation_keyboard()


@router.message(Command("admin"))
@router.message(F.text == "⚙️ Админ-панель")
async def open_admin_panel(message: Message) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("У вас нет доступа к панели администратора.")
        return
    await _show_admin_home(message)


@router.callback_query(AdminManualPaymentCallback.filter())
async def resolve_manual_payment_request(
    callback: CallbackQuery,
    callback_data: AdminManualPaymentCallback,
    bot: Bot,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return
    if callback_data.action not in {"approve", "reject"}:
        await callback.answer("Неизвестное действие.", show_alert=True)
        return

    try:
        purchase = await crud.resolve_manual_purchase(
            callback_data.purchase_id,
            approve=callback_data.action == "approve",
        )
    except (NotFoundError, InvalidStatusError) as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    details = await crud.get_product_purchase_details(purchase.id)
    if details is None:
        await callback.answer("Данные покупки не найдены.", show_alert=True)
        return
    purchase, product, buyer = details
    if callback_data.action == "approve":
        try:
            await bot.send_document(
                chat_id=buyer.telegram_id,
                document=product.file_id,
                caption=(
                    f"✅ Оплата подтверждена! Спасибо за покупку «{product.title}». "
                    f"Файл во вложении. Покупка #{purchase.id}."
                ),
                protect_content=settings.PROTECT_CONTENT,
            )
            result_text = f"✅ Оплата #{purchase.id} подтверждена, файл отправлен."
        except TelegramAPIError:
            logger.exception("Не удалось выдать товар #%s покупателю %s", product.id, buyer.telegram_id)
            result_text = (
                f"✅ Оплата #{purchase.id} подтверждена, но файл отправить не удалось. "
                "Покупатель сможет скачать его в разделе «Мои покупки» или обратиться в поддержку."
            )
    else:
        try:
            await bot.send_message(
                buyer.telegram_id,
                f"❌ Оплата покупки «{product.title}» (заявка #{purchase.id}) отклонена. "
                f"Свяжитесь с менеджером {settings.SUPPORT_USERNAME} при необходимости.",
            )
        except TelegramAPIError:
            logger.exception("Не удалось уведомить об отклонении покупателя %s", buyer.telegram_id)
        result_text = f"❌ Заявка #{purchase.id} отклонена."

    await callback.answer("Готово.")
    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer(result_text)


@router.callback_query(AdminMenuCallback.filter(F.action == "home"))
async def admin_home_callback(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return
    await callback.answer()
    if callback.message:
        await _show_admin_home(callback.message, edit=True)


@router.callback_query(AdminMenuCallback.filter(F.action == "catalog"))
async def admin_catalog_menu(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return
    await callback.answer()
    if callback.message:
        from keyboards.admin_kb import admin_catalog_keyboard

        await callback.message.edit_text(
            "📁 Управление каталогом",
            reply_markup=admin_catalog_keyboard(),
        )


@router.callback_query(AdminMenuCallback.filter(F.action == "orders"))
async def admin_orders_menu(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    active_orders = await crud.count_custom_orders(
        ["pending_review", "in_progress", "awaiting_payment"]
    )
    if callback.message:
        await callback.message.edit_text(
            "📝 Выберите статус заказов:",
            reply_markup=admin_order_filters_keyboard(
                active_orders=active_orders,
            ),
        )


@router.callback_query(AdminMenuCallback.filter(F.action == "withdrawals"))
async def admin_withdrawals_menu(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    requests = await crud.list_withdraw_requests(status="pending")
    if callback.message:
        await callback.message.edit_text(
            (
                "💸 Ожидающие заявки на возврат:"
                if requests
                else "Ожидающих заявок на возврат нет."
            ),
            reply_markup=admin_withdrawals_list_keyboard(requests),
        )


@router.callback_query(AdminMenuCallback.filter(F.action == "users"))
async def admin_users_menu(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    stats = await crud.get_admin_statistics()
    text = (
        "📊 Статистика\n\n"
        f"Пользователей: {stats['total_users']}\n"
        f"Пополнения: {_money(stats['total_deposits'])}\n"
        f"Выручка с каталога: {_money(stats['catalog_revenue'])}\n"
        f"Выручка с заказов: {_money(stats['custom_order_revenue'])}\n"
        f"Баланс пользователей: {_money(stats['total_balance'])}\n"
        f"Заморожено: {_money(stats['frozen_balance'])}"
    )
    if callback.message:
        await callback.message.edit_text(
            text,
            reply_markup=admin_user_search_keyboard(),
        )


@router.callback_query(AdminMenuCallback.filter(F.action == "broadcast"))
async def admin_broadcast_menu(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    if callback.message:
        await callback.message.edit_text(
            "📢 Рассылка",
            reply_markup=admin_broadcast_keyboard(),
        )


@router.callback_query(
    AdminCategoryCallback.filter(F.action == "add")
)
async def start_add_category(
    callback: CallbackQuery,
    state,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    await state.clear()
    await state.set_state(AddCategoryStates.waiting_for_name)
    if callback.message:
        await callback.message.answer(
            "Введите название новой категории (до 64 символов). "
            "Для отмены отправьте «❌ Отмена»."
        )


@router.message(AddCategoryStates.waiting_for_name, F.text)
async def receive_category_name(message: Message, state) -> None:
    if not _is_admin(message.from_user.id):
        return

    name = message.text.strip()
    if not name or len(name) > 64:
        await message.answer(
            "Название должно содержать от 1 до 64 символов. Попробуйте ещё раз."
        )
        return

    try:
        await crud.create_category(name)
    except Exception:
        logger.exception("Не удалось создать категорию %r", name)
        await message.answer(
            "Не удалось создать категорию. Возможно, такое название уже есть."
        )
        return

    await state.clear()
    await message.answer(
        f"✅ Категория «{name}» создана.",
        reply_markup=admin_back_to_home_keyboard(),
    )


@router.callback_query(
    AdminCategoryCallback.filter(F.action == "list_toggle")
)
async def list_categories_for_toggle(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    categories = await crud.list_categories(active_only=False)
    if callback.message:
        await callback.message.edit_text(
            "Выберите категорию, чтобы изменить её видимость:",
            reply_markup=admin_categories_keyboard(
                categories,
                action="toggle",
            ),
        )


@router.callback_query(
    AdminCategoryCallback.filter(F.action == "toggle")
)
async def toggle_category(callback: CallbackQuery, callback_data) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    try:
        category = await crud.toggle_category(callback_data.category_id)
    except NotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    await callback.answer(
        "Категория показана." if category.is_active else "Категория скрыта."
    )
    categories = await crud.list_categories(active_only=False)
    if callback.message:
        await callback.message.edit_text(
            "Выберите категорию, чтобы изменить её видимость:",
            reply_markup=admin_categories_keyboard(
                categories,
                action="toggle",
            ),
        )


@router.callback_query(
    AdminCategoryCallback.filter(F.action == "delete")
)
async def delete_category(callback: CallbackQuery, callback_data) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    try:
        await crud.delete_category(callback_data.category_id)
    except NotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    except Exception:
        logger.exception(
            "Не удалось удалить категорию #%s",
            callback_data.category_id,
        )
        await callback.answer(
            "Категорию нельзя удалить, пока с ней связаны товары. "
            "Скройте её вместо удаления.",
            show_alert=True,
        )
        return

    await callback.answer("Категория удалена.")
    categories = await crud.list_categories(active_only=False)
    if callback.message:
        await callback.message.edit_text(
            "Выберите категорию, чтобы изменить её видимость:",
            reply_markup=admin_categories_keyboard(
                categories,
                action="toggle",
            ),
        )


@router.callback_query(
    AdminProductCallback.filter(F.action == "add")
)
async def start_add_product(
    callback: CallbackQuery,
    state,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    categories = await crud.list_categories(active_only=False)
    if not categories:
        if callback.message:
            await callback.message.answer(
                "Сначала добавьте хотя бы одну категорию."
            )
        return

    await state.clear()
    if callback.message:
        await callback.message.answer(
            "Выберите категорию для нового товара:",
            reply_markup=admin_categories_keyboard(
                categories,
                action="add_select",
            ),
        )


@router.callback_query(
    AdminCategoryCallback.filter(F.action == "add_select")
)
async def select_product_category(
    callback: CallbackQuery,
    callback_data,
    state,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    category = await crud.get_category(callback_data.category_id)
    if category is None:
        await callback.answer("Категория не найдена.", show_alert=True)
        return

    await callback.answer()
    await state.update_data(product_category_id=category.id)
    await state.set_state(AddProductStates.waiting_for_title)
    if callback.message:
        await callback.message.answer(
            "Введите название товара (до 128 символов). "
            "Для отмены отправьте «❌ Отмена»."
        )


@router.message(AddProductStates.waiting_for_title, F.text)
async def receive_product_title(message: Message, state) -> None:
    if not _is_admin(message.from_user.id):
        return

    title = message.text.strip()
    if not title or len(title) > 128:
        await message.answer(
            "Название должно содержать от 1 до 128 символов."
        )
        return

    await state.update_data(product_title=title)
    await state.set_state(AddProductStates.waiting_for_description)
    await message.answer("Введите описание товара.")


@router.message(AddProductStates.waiting_for_description, F.text)
async def receive_product_description(message: Message, state) -> None:
    if not _is_admin(message.from_user.id):
        return

    description = message.text.strip()
    if not description:
        await message.answer("Описание не должно быть пустым.")
        return

    await state.update_data(product_description=description)
    await state.set_state(AddProductStates.waiting_for_price)
    await message.answer(
        f"Введите цену в {settings.CURRENCY_MODE} числом больше нуля."
    )


@router.message(AddProductStates.waiting_for_price, F.text)
async def receive_product_price(message: Message, state) -> None:
    if not _is_admin(message.from_user.id):
        return

    price = _parse_positive_amount(message.text)
    if price is None:
        await message.answer("Введите положительную цену числом.")
        return

    await state.update_data(product_price=str(price))
    await state.set_state(AddProductStates.waiting_for_preview)
    skip_keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="⏭ Без превью",
                    callback_data=AdminProductCallback(
                        action="skip_preview"
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data=AdminProductCallback(
                        action="cancel_wizard"
                    ).pack(),
                )
            ],
        ]
    )
    await message.answer(
        "Отправьте фото или видео для превью либо нажмите «⏭ Без превью».",
        reply_markup=skip_keyboard,
    )


@router.callback_query(
    AdminProductCallback.filter(F.action == "skip_preview"),
    AddProductStates.waiting_for_preview,
)
async def skip_product_preview(callback: CallbackQuery, state) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    await state.update_data(
        preview_file_id=None,
        preview_type=None,
    )
    await state.set_state(AddProductStates.waiting_for_file)
    if callback.message:
        await callback.message.answer(
            "Теперь отправьте файл товара документом или архивом."
        )


@router.message(AddProductStates.waiting_for_preview)
async def receive_product_preview(message: Message, state) -> None:
    if not _is_admin(message.from_user.id):
        return

    if message.photo:
        await state.update_data(
            preview_file_id=message.photo[-1].file_id,
            preview_type="photo",
        )
    elif message.video:
        await state.update_data(
            preview_file_id=message.video.file_id,
            preview_type="video",
        )
    else:
        await message.answer("Отправьте фото или видео либо нажмите «Без превью».")
        return

    await state.set_state(AddProductStates.waiting_for_file)
    await message.answer("Превью сохранено. Теперь отправьте файл товара.")


@router.message(AddProductStates.waiting_for_file, F.document)
async def receive_product_file(message: Message, state) -> None:
    if not _is_admin(message.from_user.id):
        return

    document = message.document
    if document is None:
        await message.answer("Отправьте файл как документ.")
        return

    await state.update_data(
        product_file_id=document.file_id,
        product_file_name=document.file_name or "product_file",
    )
    data = await state.get_data()
    await state.set_state(AddProductStates.confirming_publication)

    category = await crud.get_category(data["product_category_id"])
    category_name = category.name if category else "Категория удалена"
    preview_text = (
        "есть"
        if data.get("preview_file_id")
        else "нет"
    )
    await message.answer(
        (
            "Проверьте карточку товара:\n\n"
            f"Название: {data['product_title']}\n"
            f"Категория: {category_name}\n"
            f"Описание: {data['product_description']}\n"
            f"Цена: {_money(data['product_price'])}\n"
            f"Файл: {data['product_file_name']}\n"
            f"Превью: {preview_text}"
        ),
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="✅ Опубликовать товар",
                        callback_data=AdminProductCallback(
                            action="publish"
                        ).pack(),
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="❌ Отмена",
                        callback_data=AdminProductCallback(
                            action="cancel_wizard"
                        ).pack(),
                    )
                ],
            ]
        ),
    )


@router.callback_query(
    AdminProductCallback.filter(F.action == "publish"),
    AddProductStates.confirming_publication,
)
async def publish_product(
    callback: CallbackQuery,
    state,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    data = await state.get_data()
    try:
        product = await crud.create_product(
            category_id=data["product_category_id"],
            title=data["product_title"],
            description=data["product_description"],
            price=data["product_price"],
            file_id=data["product_file_id"],
            file_name=data["product_file_name"],
            preview_file_id=data.get("preview_file_id"),
            preview_type=data.get("preview_type"),
        )
    except (ValueError, NotFoundError) as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    except Exception:
        logger.exception("Не удалось опубликовать товар")
        await callback.answer("Не удалось опубликовать товар.", show_alert=True)
        return

    await state.clear()
    await callback.answer("Товар опубликован.")
    if callback.message:
        await callback.message.edit_text(
            f"✅ Товар «{product.title}» опубликован.",
            reply_markup=admin_back_to_home_keyboard(),
        )


@router.callback_query(
    AdminProductCallback.filter(F.action == "cancel_wizard")
)
async def cancel_product_wizard(
    callback: CallbackQuery,
    state,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await state.clear()
    await callback.answer("Добавление товара отменено.")
    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)


@router.callback_query(
    AdminProductCallback.filter(F.action == "manage")
)
async def manage_products_start(callback: CallbackQuery) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    await _show_product_categories(
        callback,
        action="manage_products",
    )


@router.callback_query(
    AdminCategoryCallback.filter(F.action == "manage_products")
)
async def select_category_to_manage_products(
    callback: CallbackQuery,
    callback_data,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    if callback_data.category_id == 0:
        await _show_product_categories(
            callback,
            action="manage_products",
        )
        return

    category = await crud.get_category(callback_data.category_id)
    if category is None:
        await callback.answer("Категория не найдена.", show_alert=True)
        return

    products = await crud.list_products(
        category_id=category.id,
        active_only=False,
    )
    if callback.message:
        await callback.message.edit_text(
            (
                f"Товары категории «{category.name}»:"
                if products
                else f"В категории «{category.name}» товаров пока нет."
            ),
            reply_markup=admin_products_keyboard(
                products,
                category_id=category.id,
            ),
        )


@router.callback_query(
    AdminProductCallback.filter(F.action.in_({"list", "page"}))
)
async def admin_products_list_callback(
    callback: CallbackQuery,
    callback_data,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    category_id = callback_data.category_id
    if category_id == 0:
        await _show_product_categories(
            callback,
            action="manage_products",
        )
        return

    category = await crud.get_category(category_id)
    products = await crud.list_products(
        category_id=category_id,
        active_only=False,
    )
    if callback.message:
        await callback.message.edit_text(
            (
                f"Товары категории «{category.name}»:"
                if category and products
                else "В этой категории товаров пока нет."
            ),
            reply_markup=admin_products_keyboard(
                products,
                category_id=category_id,
                page=callback_data.page,
            ),
        )


@router.callback_query(
    AdminProductCallback.filter(F.action == "open")
)
async def open_admin_product(
    callback: CallbackQuery,
    callback_data,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    product = await crud.get_product(callback_data.product_id)
    if product is None:
        await callback.answer("Товар не найден.", show_alert=True)
        return

    await callback.answer()
    category = await crud.get_category(product.category_id)
    text = (
        f"📦 {product.title}\n"
        f"Категория: {category.name if category else 'не найдена'}\n"
        f"Цена: {_money(product.price)}\n"
        f"Файл: {product.file_name}\n"
        f"Продаж: {product.sales_count}\n"
        f"Статус: {'показан' if product.is_active else 'скрыт'}\n\n"
        f"{product.description}"
    )
    if callback.message:
        await callback.message.edit_text(
            text[:4000],
            reply_markup=admin_product_actions_keyboard(
                product.id,
                product.category_id,
                is_active=product.is_active,
            ),
        )


@router.callback_query(
    AdminProductCallback.filter(F.action == "edit_price")
)
async def start_edit_product_price(
    callback: CallbackQuery,
    callback_data,
    state,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    await state.clear()
    await state.update_data(
        manage_product_id=callback_data.product_id,
        manage_category_id=callback_data.category_id,
    )
    await state.set_state(ManageProductStates.waiting_for_new_price)
    if callback.message:
        await callback.message.answer(
            "Введите новую цену числом больше нуля. "
            "Для отмены отправьте «❌ Отмена»."
        )


@router.message(ManageProductStates.waiting_for_new_price, F.text)
async def receive_new_product_price(message: Message, state) -> None:
    if not _is_admin(message.from_user.id):
        return

    price = _parse_positive_amount(message.text)
    if price is None:
        await message.answer("Введите положительную цену числом.")
        return

    data = await state.get_data()
    try:
        product = await crud.update_product(
            data["manage_product_id"],
            price=price,
        )
    except (NotFoundError, ValueError) as exc:
        await message.answer(str(exc))
        return

    await state.clear()
    await message.answer(
        f"✅ Цена товара «{product.title}» обновлена: {_money(product.price)}."
    )


@router.callback_query(
    AdminProductCallback.filter(F.action == "replace_file")
)
async def start_replace_product_file(
    callback: CallbackQuery,
    callback_data,
    state,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    await state.clear()
    await state.update_data(
        manage_product_id=callback_data.product_id,
        manage_category_id=callback_data.category_id,
    )
    await state.set_state(ManageProductStates.waiting_for_new_file)
    if callback.message:
        await callback.message.answer(
            "Отправьте новый файл товара документом. "
            "Для отмены отправьте «❌ Отмена»."
        )


@router.message(ManageProductStates.waiting_for_new_file, F.document)
async def receive_replacement_product_file(
    message: Message,
    state,
) -> None:
    if not _is_admin(message.from_user.id):
        return

    document = message.document
    if document is None:
        await message.answer("Отправьте файл документом.")
        return

    data = await state.get_data()
    try:
        product = await crud.update_product(
            data["manage_product_id"],
            file_id=document.file_id,
            file_name=document.file_name or "product_file",
        )
    except NotFoundError as exc:
        await message.answer(str(exc))
        await state.clear()
        return

    await state.clear()
    await message.answer(f"✅ Файл товара «{product.title}» заменён.")


@router.callback_query(
    AdminProductCallback.filter(F.action == "toggle")
)
async def toggle_product_visibility(
    callback: CallbackQuery,
    callback_data,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    try:
        product = await crud.toggle_product(callback_data.product_id)
    except NotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    await callback.answer(
        "Товар показан." if product.is_active else "Товар скрыт."
    )
    if callback.message:
        await callback.message.edit_text(
            (
                f"Товар «{product.title}» "
                f"{'показан' if product.is_active else 'скрыт'}."
            ),
            reply_markup=admin_product_actions_keyboard(
                product.id,
                product.category_id,
                is_active=product.is_active,
            ),
        )


@router.callback_query(
    AdminProductCallback.filter(F.action == "delete")
)
async def delete_product_callback(
    callback: CallbackQuery,
    callback_data,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    try:
        await crud.delete_product(callback_data.product_id)
    except (NotFoundError, DatabaseOperationError) as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    except Exception:
        logger.exception("Не удалось удалить товар #%s", callback_data.product_id)
        await callback.answer(
            "Не удалось удалить товар. Возможно, у него уже есть покупки.",
            show_alert=True,
        )
        return

    await callback.answer("Товар удалён.")
    products = await crud.list_products(
        category_id=callback_data.category_id,
        active_only=False,
    )
    if callback.message:
        await callback.message.edit_text(
            "Список товаров обновлён.",
            reply_markup=admin_products_keyboard(
                products,
                category_id=callback_data.category_id,
                page=callback_data.page,
            ),
        )


@router.callback_query(
    AdminOrderCallback.filter(
        F.action.in_(
            {
                "filter_pending_review",
                "filter_in_progress",
                "filter_awaiting_payment",
                "filter_completed",
            }
        )
    )
)
async def filter_admin_orders(
    callback: CallbackQuery,
    callback_data,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    status_filter = callback_data.action.removeprefix("filter_")
    await _show_order_list(
        callback,
        status_filter=status_filter,
        page=0,
    )


@router.callback_query(
    AdminOrderCallback.filter(F.action.startswith("page_"))
)
async def paginate_admin_orders(
    callback: CallbackQuery,
    callback_data,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    status_filter = callback_data.action.removeprefix("page_")
    await _show_order_list(
        callback,
        status_filter=status_filter,
        page=callback_data.page,
    )


@router.callback_query(
    AdminOrderCallback.filter(F.action == "open")
)
async def open_admin_order(
    callback: CallbackQuery,
    callback_data,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    order = await crud.get_custom_order(callback_data.order_id)
    if order is None:
        await callback.answer("Заказ не найден.", show_alert=True)
        return

    user = await crud.get_user_by_id(order.user_id)
    if user is None:
        await callback.answer("Пользователь заказа не найден.", show_alert=True)
        return

    await callback.answer()
    username = f"@{user.username}" if user.username else "не указан"
    text = (
        f"📝 Заказ #{order.id}\n"
        f"Покупатель: {user.full_name} ({username}, ID: {user.telegram_id})\n"
        f"Категория: {order.category_name}\n"
        f"Статус: {order.status}\n"
        f"Создан: {order.created_at:%d.%m.%Y %H:%M}\n"
    )
    if order.price is not None:
        text += f"Цена: {_money(order.price)}\n"
    if order.result_file_name:
        text += f"Итоговый файл: {order.result_file_name}\n"
    if order.admin_comment:
        text += f"Комментарий: {order.admin_comment}\n"
    text += f"\nТЗ:\n{order.tz_text}"

    if callback.message:
        await callback.message.edit_text(
            text[:4000],
            reply_markup=admin_order_actions_keyboard(
                order.id,
                status=order.status,
            ),
        )


@router.callback_query(
    AdminOrderCallback.filter(F.action == "accept")
)
async def accept_admin_order(
    callback: CallbackQuery,
    callback_data,
    bot: Bot,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    try:
        order = await crud.accept_custom_order(callback_data.order_id)
    except (NotFoundError, InvalidStatusError) as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    user = await crud.get_user_by_id(order.user_id)
    if user:
        await _notify_user(
            bot,
            user.telegram_id,
            f"👨‍💻 Разработчик взял ваш заказ №{order.id} в работу!",
        )

    await callback.answer("Заказ взят в работу.")
    if callback.message:
        await callback.message.edit_reply_markup(
            reply_markup=admin_order_actions_keyboard(
                order.id,
                status=order.status,
            )
        )


@router.callback_query(
    AdminOrderCallback.filter(F.action == "set_result")
)
async def start_set_order_result(
    callback: CallbackQuery,
    callback_data,
    state,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    await state.clear()
    await state.update_data(admin_order_id=callback_data.order_id)
    await state.set_state(CustomOrderAdminStates.waiting_for_price)
    if callback.message:
        await callback.message.answer(
            "Введите итоговую цену заказа числом больше нуля. "
            "Для отмены отправьте «❌ Отмена»."
        )


@router.message(CustomOrderAdminStates.waiting_for_price, F.text)
async def receive_custom_order_price(
    message: Message,
    state,
) -> None:
    if not _is_admin(message.from_user.id):
        return

    price = _parse_positive_amount(message.text)
    if price is None:
        await message.answer("Введите положительную цену числом.")
        return

    await state.update_data(admin_order_price=str(price))
    await state.set_state(CustomOrderAdminStates.waiting_for_result_file)
    await message.answer("Теперь отправьте готовый файл документом.")


@router.message(
    CustomOrderAdminStates.waiting_for_result_file,
    F.document,
)
async def receive_custom_order_result_file(
    message: Message,
    state,
) -> None:
    if not _is_admin(message.from_user.id):
        return

    document = message.document
    if document is None:
        await message.answer("Отправьте файл документом.")
        return

    await state.update_data(
        admin_result_file_id=document.file_id,
        admin_result_file_name=document.file_name or "result_file",
    )
    data = await state.get_data()
    await state.set_state(CustomOrderAdminStates.confirming_result)
    await message.answer(
        (
            "Проверьте счёт перед отправкой клиенту:\n\n"
            f"Заказ: #{data['admin_order_id']}\n"
            f"Цена: {_money(data['admin_order_price'])}\n"
            f"Файл: {data['admin_result_file_name']}"
        ),
        reply_markup=_admin_order_result_confirmation_keyboard(
            data["admin_order_id"]
        ),
    )


@router.callback_query(
    AdminOrderCallback.filter(F.action == "confirm_result"),
    CustomOrderAdminStates.confirming_result,
)
async def confirm_custom_order_result(
    callback: CallbackQuery,
    callback_data,
    state,
    bot: Bot,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    data = await state.get_data()
    if data.get("admin_order_id") != callback_data.order_id:
        await callback.answer(
            "Данные заказа не совпадают. Начните загрузку заново.",
            show_alert=True,
        )
        return

    try:
        order = await crud.set_custom_order_result(
            order_id=callback_data.order_id,
            price=data["admin_order_price"],
            result_file_id=data["admin_result_file_id"],
            result_file_name=data["admin_result_file_name"],
        )
    except (NotFoundError, InvalidStatusError, ValueError) as exc:
        await callback.answer(str(exc), show_alert=True)
        await state.clear()
        return

    user = await crud.get_user_by_id(order.user_id)
    await state.clear()

    if user:
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text=f"💳 Оплатить {_money(order.price)} и скачать",
                        callback_data=__import__(
                            "keyboards.user_kb",
                            fromlist=["CustomOrderListCallback"],
                        ).CustomOrderListCallback(
                            action="pay",
                            order_id=order.id,
                        ).pack(),
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="➕ Пополнить баланс",
                        callback_data=__import__(
                            "keyboards.user_kb",
                            fromlist=["BalanceCallback"],
                        ).BalanceCallback(action="deposit").pack(),
                    )
                ],
            ]
        )
        try:
            await bot.send_message(
                user.telegram_id,
                (
                    f"🎉 Ваш индивидуальный заказ №{order.id} выполнен "
                    "и загружен в бота!\n"
                    f"💰 Стоимость: {_money(order.price)}\n"
                    f"📄 Файл: {order.result_file_name}\n\n"
                    "Нажмите кнопку ниже, чтобы оплатить с баланса "
                    "и сразу получить файл:"
                ),
                reply_markup=keyboard,
            )
        except TelegramAPIError:
            logger.exception(
                "Не удалось уведомить клиента о готовности заказа #%s",
                order.id,
            )

    await callback.answer("Заказ выставлен на оплату.")
    if callback.message:
        await callback.message.edit_text(
            f"✅ Заказ #{order.id} выставлен на оплату.",
            reply_markup=admin_back_to_home_keyboard(),
        )


@router.callback_query(
    AdminOrderCallback.filter(F.action == "cancel_result")
)
async def cancel_custom_order_result(
    callback: CallbackQuery,
    state,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await state.clear()
    await callback.answer("Загрузка результата отменена.")
    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)


@router.callback_query(
    AdminOrderCallback.filter(F.action == "reject")
)
async def start_reject_custom_order(
    callback: CallbackQuery,
    callback_data,
    state,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    await state.clear()
    await state.update_data(admin_order_id=callback_data.order_id)
    await state.set_state(CustomOrderAdminStates.waiting_for_rejection_reason)
    if callback.message:
        await callback.message.answer(
            "Напишите причину отклонения заказа. "
            "Для отмены отправьте «❌ Отмена»."
        )


@router.message(
    CustomOrderAdminStates.waiting_for_rejection_reason,
    F.text,
)
async def receive_order_rejection_reason(
    message: Message,
    state,
    bot: Bot,
) -> None:
    if not _is_admin(message.from_user.id):
        return

    reason = message.text.strip()
    if not reason:
        await message.answer("Причина не должна быть пустой.")
        return

    data = await state.get_data()
    try:
        order = await crud.reject_custom_order(
            data["admin_order_id"],
            reason,
        )
    except (NotFoundError, InvalidStatusError, ValueError) as exc:
        await state.clear()
        await message.answer(f"Не удалось отклонить заказ: {exc}")
        return

    user = await crud.get_user_by_id(order.user_id)
    if user:
        await _notify_user(
            bot,
            user.telegram_id,
            (
                f"❌ Ваш заказ №{order.id} отклонён.\n"
                f"Причина: {reason}"
            ),
        )

    await state.clear()
    await message.answer(
        f"Заказ #{order.id} отклонён.",
        reply_markup=admin_back_to_home_keyboard(),
    )


@router.callback_query(
    AdminOrderCallback.filter(F.action == "message_customer")
)
async def start_message_custom_order_customer(
    callback: CallbackQuery,
    callback_data,
    state,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    order = await crud.get_custom_order(callback_data.order_id)
    if order is None:
        await callback.answer("Заказ не найден.", show_alert=True)
        return

    await callback.answer()
    await state.clear()
    await state.update_data(admin_order_id=order.id)
    await state.set_state(CustomOrderAdminStates.waiting_for_customer_message)
    if callback.message:
        await callback.message.answer(
            f"Введите сообщение для клиента по заказу #{order.id}. "
            "Для отмены отправьте «❌ Отмена»."
        )


@router.message(
    CustomOrderAdminStates.waiting_for_customer_message,
    F.text,
)
async def send_message_to_custom_order_customer(
    message: Message,
    state,
    bot: Bot,
) -> None:
    if not _is_admin(message.from_user.id):
        return

    data = await state.get_data()
    order = await crud.get_custom_order(data["admin_order_id"])
    if order is None:
        await state.clear()
        await message.answer("Заказ не найден.")
        return

    user = await crud.get_user_by_id(order.user_id)
    if user is None:
        await state.clear()
        await message.answer("Пользователь заказа не найден.")
        return

    support = settings.SUPPORT_USERNAME.strip()
    if support and not support.startswith("@") and "://" not in support:
        support = f"@{support}"

    text = (
        f"💬 Сообщение администрации по заказу #{order.id}:\n\n"
        f"{message.text}\n\n"
        f"Ответить можно через поддержку: {support}"
    )
    sent = await _notify_user(bot, user.telegram_id, text)
    await state.clear()
    await message.answer(
        "Сообщение отправлено клиенту."
        if sent
        else "Не удалось отправить сообщение клиенту.",
        reply_markup=admin_back_to_home_keyboard(),
    )


@router.callback_query(
    AdminWithdrawCallback.filter(F.action == "open")
)
async def open_withdrawal_request(
    callback: CallbackQuery,
    callback_data,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    request = await crud.get_withdraw_request(callback_data.request_id)
    if request is None:
        await callback.answer("Заявка не найдена.", show_alert=True)
        return

    user = await crud.get_user_by_id(request.user_id)
    if user is None:
        await callback.answer("Пользователь не найден.", show_alert=True)
        return

    await callback.answer()
    text = (
        f"💸 Заявка на возврат #{request.id}\n"
        f"Пользователь: {user.full_name} (ID: {user.telegram_id})\n"
        f"Сумма: {_money(request.amount)}\n"
        f"Реквизиты: {request.requisites}\n"
        f"Статус: {request.status}"
    )
    if callback.message:
        await callback.message.edit_text(
            text[:4000],
            reply_markup=admin_withdrawal_actions_keyboard(request.id),
        )


@router.callback_query(
    AdminWithdrawCallback.filter(F.action == "approve")
)
async def approve_withdrawal_request(
    callback: CallbackQuery,
    callback_data,
    bot: Bot,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    try:
        request = await crud.approve_withdraw_request(
            callback_data.request_id
        )
    except (NotFoundError, InvalidStatusError) as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    user = await crud.get_user_by_id(request.user_id)
    if user:
        await _notify_user(
            bot,
            user.telegram_id,
            f"✅ Ваша заявка на возврат {_money(request.amount)} выполнена!",
        )

    await callback.answer("Заявка отмечена как выплаченная.")
    if callback.message:
        await callback.message.edit_text(
            f"✅ Заявка #{request.id} выплачена.",
            reply_markup=admin_back_to_home_keyboard(),
        )


@router.callback_query(
    AdminWithdrawCallback.filter(F.action == "reject")
)
async def start_reject_withdrawal_request(
    callback: CallbackQuery,
    callback_data,
    state,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    await state.clear()
    await state.update_data(withdraw_request_id=callback_data.request_id)
    await state.set_state(WithdrawAdminStates.waiting_for_rejection_reason)
    if callback.message:
        await callback.message.answer(
            "Введите причину отклонения заявки. Средства будут возвращены "
            "на баланс. Для отмены отправьте «❌ Отмена»."
        )


@router.message(
    WithdrawAdminStates.waiting_for_rejection_reason,
    F.text,
)
async def receive_withdrawal_rejection_reason(
    message: Message,
    state,
    bot: Bot,
) -> None:
    if not _is_admin(message.from_user.id):
        return

    reason = message.text.strip()
    if not reason:
        await message.answer("Причина не должна быть пустой.")
        return

    data = await state.get_data()
    try:
        request = await crud.reject_withdraw_request(
            data["withdraw_request_id"],
            reason,
        )
    except (NotFoundError, InvalidStatusError, ValueError) as exc:
        await state.clear()
        await message.answer(f"Не удалось отклонить заявку: {exc}")
        return

    user = await crud.get_user_by_id(request.user_id)
    if user:
        await _notify_user(
            bot,
            user.telegram_id,
            (
                f"❌ Ваша заявка на возврат {_money(request.amount)} "
                "отклонена.\n"
                f"Средства возвращены на баланс.\nПричина: {reason}"
            ),
        )

    await state.clear()
    await message.answer(
        f"Заявка #{request.id} отклонена, средства возвращены.",
        reply_markup=admin_back_to_home_keyboard(),
    )


@router.callback_query(
    AdminUserCallback.filter(F.action == "search")
)
async def start_user_search(
    callback: CallbackQuery,
    state,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    await state.clear()
    await state.set_state(UserAdminStates.waiting_for_search_query)
    if callback.message:
        await callback.message.answer(
            "Введите Telegram ID или @username пользователя. "
            "Для отмены отправьте «❌ Отмена»."
        )


@router.message(UserAdminStates.waiting_for_search_query, F.text)
async def receive_user_search_query(
    message: Message,
    state,
) -> None:
    if not _is_admin(message.from_user.id):
        return

    user = await crud.find_user(message.text.strip())
    await state.clear()
    if user is None:
        await message.answer(
            "Пользователь не найден. Проверьте Telegram ID или @username.",
            reply_markup=admin_user_search_keyboard(),
        )
        return

    await _show_user_profile(message, user)


@router.callback_query(
    AdminUserCallback.filter(F.action == "open")
)
async def open_user_profile(
    callback: CallbackQuery,
    callback_data,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    user = await _get_user_for_callback(callback, callback_data.user_id)
    if user is None:
        return

    await callback.answer()
    if callback.message:
        await _show_user_profile(callback.message, user, edit=True)


@router.callback_query(
    AdminUserCallback.filter(F.action.in_({"credit", "debit"}))
)
async def start_balance_adjustment(
    callback: CallbackQuery,
    callback_data,
    state,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    user = await _get_user_for_callback(callback, callback_data.user_id)
    if user is None:
        return

    await callback.answer()
    await state.clear()
    await state.update_data(
        adjustment_user_id=user.id,
        adjustment_mode=callback_data.action,
    )
    await state.set_state(UserAdminStates.waiting_for_adjustment_amount)
    direction = (
        "начисления"
        if callback_data.action == "credit"
        else "списания"
    )
    if callback.message:
        await callback.message.answer(
            f"Введите сумму для {direction} баланса пользователя "
            f"{user.telegram_id}. Сумма должна быть больше нуля."
        )


@router.message(UserAdminStates.waiting_for_adjustment_amount, F.text)
async def receive_balance_adjustment(
    message: Message,
    state,
    bot: Bot,
) -> None:
    if not _is_admin(message.from_user.id):
        return

    amount = _parse_positive_amount(message.text)
    if amount is None:
        await message.answer("Введите положительную сумму числом.")
        return

    data = await state.get_data()
    user = await crud.get_user_by_id(data["adjustment_user_id"])
    if user is None:
        await state.clear()
        await message.answer("Пользователь не найден.")
        return

    is_add = data["adjustment_mode"] == "credit"
    try:
        new_balance = await crud.admin_adjust_balance(
            user_id=user.id,
            amount=amount,
            add=is_add,
            description=(
                "Администратор начислил средства"
                if is_add
                else "Администратор списал средства"
            ),
        )
    except (NotFoundError, InsufficientBalanceError, ValueError) as exc:
        await message.answer(str(exc))
        return

    await state.clear()
    refreshed_user = await crud.get_user_by_id(user.id)
    direction = "начислено" if is_add else "списано"
    await message.answer(
        f"✅ {direction.capitalize()} {_money(amount)}. "
        f"Новый баланс: {_money(new_balance)}."
    )

    if refreshed_user:
        await _notify_user(
            bot,
            refreshed_user.telegram_id,
            (
                f"ℹ️ Администратор изменил ваш баланс.\n"
                f"{direction.capitalize()}: {_money(amount)}\n"
                f"Текущий баланс: {_money(new_balance)}"
            ),
        )


@router.callback_query(
    AdminUserCallback.filter(F.action.in_({"ban", "unban"}))
)
async def change_user_ban_status(
    callback: CallbackQuery,
    callback_data,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    is_banned = callback_data.action == "ban"
    try:
        user = await crud.set_user_banned(
            callback_data.user_id,
            is_banned=is_banned,
        )
    except NotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    await callback.answer(
        "Пользователь забанен." if is_banned else "Пользователь разбанен."
    )
    if callback.message:
        await _show_user_profile(callback.message, user, edit=True)


@router.callback_query(
    AdminBroadcastCallback.filter(F.action == "start")
)
async def start_broadcast(
    callback: CallbackQuery,
    state,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await callback.answer()
    await state.clear()
    await state.set_state(BroadcastStates.waiting_for_message)
    if callback.message:
        await callback.message.answer(
            "Отправьте текст, фото с подписью или документ для рассылки. "
            "Для отмены отправьте «❌ Отмена»."
        )


@router.message(BroadcastStates.waiting_for_message)
async def receive_broadcast_message(
    message: Message,
    state,
) -> None:
    if not _is_admin(message.from_user.id):
        return

    if not (message.text or message.caption or message.photo or message.document):
        await message.answer(
            "Поддерживаются текст, фото с подписью и документ. "
            "Отправьте подходящее сообщение."
        )
        return

    await state.update_data(
        broadcast_chat_id=message.chat.id,
        broadcast_message_id=message.message_id,
    )
    await state.set_state(BroadcastStates.confirming_broadcast)

    try:
        await message.copy_to(
            chat_id=message.chat.id,
            reply_markup=_admin_broadcast_preview_keyboard(),
        )
    except TelegramAPIError:
        logger.exception("Не удалось отправить предпросмотр рассылки")
        await message.answer(
            "Не удалось создать предпросмотр. Попробуйте отправить сообщение ещё раз."
        )
        await state.set_state(BroadcastStates.waiting_for_message)


@router.callback_query(
    AdminBroadcastCallback.filter(F.action == "cancel")
)
async def cancel_broadcast(
    callback: CallbackQuery,
    state,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    await state.clear()
    await callback.answer("Рассылка отменена.")
    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)


@router.callback_query(
    AdminBroadcastCallback.filter(F.action == "confirm"),
    BroadcastStates.confirming_broadcast,
)
async def confirm_broadcast(
    callback: CallbackQuery,
    state,
    bot: Bot,
) -> None:
    if not _is_admin(callback.from_user.id):
        await callback.answer("Недостаточно прав.", show_alert=True)
        return

    data = await state.get_data()
    source_chat_id = data.get("broadcast_chat_id")
    source_message_id = data.get("broadcast_message_id")
    if source_chat_id is None or source_message_id is None:
        await state.clear()
        await callback.answer(
            "Не найдено сообщение для рассылки. Начните заново.",
            show_alert=True,
        )
        return

    await state.clear()
    await callback.answer("Рассылка запущена.")
    if callback.message:
        await callback.message.edit_text("📢 Рассылка выполняется…")

    users = await crud.list_users_for_broadcast()
    sent_count = 0
    blocked_count = 0
    failed_count = 0

    for user in users:
        try:
            await bot.copy_message(
                chat_id=user.telegram_id,
                from_chat_id=source_chat_id,
                message_id=source_message_id,
            )
            sent_count += 1
        except TelegramForbiddenError:
            blocked_count += 1
        except TelegramRetryAfter as exc:
            await asyncio.sleep(float(exc.retry_after) + 0.25)
            try:
                await bot.copy_message(
                    chat_id=user.telegram_id,
                    from_chat_id=source_chat_id,
                    message_id=source_message_id,
                )
                sent_count += 1
            except TelegramForbiddenError:
                blocked_count += 1
            except TelegramAPIError:
                failed_count += 1
                logger.exception(
                    "Повторная отправка рассылки не удалась пользователю %s",
                    user.telegram_id,
                )
        except TelegramAPIError:
            failed_count += 1
            logger.exception(
                "Не удалось отправить рассылку пользователю %s",
                user.telegram_id,
            )

        await asyncio.sleep(0.05)

    report = (
        "✅ Рассылка завершена.\n\n"
        f"Получателей: {len(users)}\n"
        f"Успешно: {sent_count}\n"
        f"Заблокировали бота: {blocked_count}\n"
        f"Другие ошибки: {failed_count}"
    )
    if callback.message:
        await callback.message.answer(
            report,
            reply_markup=admin_back_to_home_keyboard(),
        )


@router.message(F.text == "❌ Отмена")
async def cancel_admin_fsm(message: Message, state) -> None:
    if not _is_admin(message.from_user.id):
        return

    current_state = await state.get_state()
    if current_state is None:
        return

    await state.clear()
    await message.answer(
        "Действие отменено.",
        reply_markup=admin_back_to_home_keyboard(),
    )