from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from config import settings
from database import crud
from database.crud import InsufficientBalanceError, InvalidStatusError
from keyboards.user_kb import (
    BalanceCallback,
    CustomOrderListCallback,
    PurchaseListCallback,
    custom_order_download_keyboard,
    custom_order_payment_keyboard,
    insufficient_balance_keyboard,
)
from keyboards.user_kb import CustomOrderCallback


router = Router(name="my_purchases")


def _money(value) -> str:
    return f"{value:.2f} {settings.CURRENCY_MODE}"


def _purchases_keyboard(
    purchase_rows: list[tuple[object, object]],
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []

    if not purchase_rows:
        rows.append(
            [
                InlineKeyboardButton(
                    text="🛠 Мои заказы по ТЗ",
                    callback_data=CustomOrderListCallback(
                        action="list"
                    ).pack(),
                )
            ]
        )
    else:
        for purchase, product in purchase_rows:
            title = product.title if product else f"Товар #{purchase.product_id}"
            rows.append(
                [
                    InlineKeyboardButton(
                        text=f"{title} — {_money(purchase.price_paid)}",
                        callback_data=PurchaseListCallback(
                            action="open",
                            purchase_id=purchase.id,
                        ).pack(),
                    )
                ]
            )
        rows.append(
            [
                InlineKeyboardButton(
                    text="🛠 Мои заказы по ТЗ",
                    callback_data=CustomOrderListCallback(
                        action="list"
                    ).pack(),
                )
            ]
        )

    return InlineKeyboardMarkup(inline_keyboard=rows)


def _orders_keyboard(orders: list[object]) -> InlineKeyboardMarkup:
    status_labels = {
        "pending_review": "⏳ На оценке",
        "in_progress": "🔨 В работе",
        "awaiting_payment": "💳 Ожидает оплаты",
        "paid_and_delivered": "✅ Выполнен и выдан",
        "rejected": "❌ Отклонён",
    }
    rows: list[list[InlineKeyboardButton]] = []

    for order in orders:
        label = status_labels.get(order.status, order.status)
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"Заказ #{order.id} — {label}",
                    callback_data=CustomOrderListCallback(
                        action="open",
                        order_id=order.id,
                    ).pack(),
                )
            ]
        )

    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ К купленным товарам",
                callback_data=PurchaseListCallback(action="list").pack(),
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _show_purchases(message: Message, user_id: int) -> None:
    purchases = await crud.list_user_purchases(user_id)
    if not purchases:
        text = "🛒 Купленных товаров пока нет."
    else:
        text = "🛒 Ваши покупки. Выберите товар, чтобы открыть карточку."
    await message.answer(
        text,
        reply_markup=_purchases_keyboard(purchases),
    )


async def _show_orders(message: Message, user_id: int) -> None:
    orders = await crud.list_custom_orders(user_id=user_id)
    if not orders:
        text = "🛠 Индивидуальных заказов пока нет."
    else:
        text = "🛠 Ваши заказы по ТЗ:"
    await message.answer(
        text,
        reply_markup=_orders_keyboard(orders),
    )


@router.message(F.text == "📦 Мои покупки и заказы")
async def open_my_purchases(message: Message, db_user) -> None:
    await _show_purchases(message, db_user.id)


@router.callback_query(PurchaseListCallback.filter())
async def purchases_callback(
    callback: CallbackQuery,
    callback_data: PurchaseListCallback,
    db_user,
    bot: Bot,
) -> None:
    await callback.answer()
    purchase_rows = await crud.list_user_purchases(db_user.id)

    if callback_data.action in {"list", "page"}:
        if callback.message:
            text = (
                "🛒 Купленных товаров. Выберите товар:"
                if purchase_rows
                else "🛒 Купленных товаров пока нет."
            )
            await callback.message.edit_text(
                text,
                reply_markup=_purchases_keyboard(purchase_rows),
            )
        return

    selected = next(
        (
            (purchase, product)
            for purchase, product in purchase_rows
            if purchase.id == callback_data.purchase_id
        ),
        None,
    )
    if selected is None:
        await callback.answer("Покупка не найдена.", show_alert=True)
        return

    purchase, product = selected

    if callback_data.action == "open":
        if product is None:
            await callback.answer(
                "Файл товара больше недоступен. Обратитесь в поддержку.",
                show_alert=True,
            )
            return

        text = (
            f"📦 {product.title}\n"
            f"📄 Файл: {product.file_name}\n"
            f"💰 Куплено за: {_money(purchase.price_paid)}"
        )
        if callback.message:
            await callback.message.edit_text(
                text,
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[
                        [
                            InlineKeyboardButton(
                                text="📥 Скачать файл заново",
                                callback_data=PurchaseListCallback(
                                    action="download",
                                    purchase_id=purchase.id,
                                ).pack(),
                            )
                        ],
                        [
                            InlineKeyboardButton(
                                text="⬅️ Назад к покупкам",
                                callback_data=PurchaseListCallback(
                                    action="list"
                                ).pack(),
                            )
                        ],
                    ]
                ),
            )
        return

    if callback_data.action == "download":
        if product is None:
            await callback.answer(
                "Файл товара больше недоступен. Обратитесь в поддержку.",
                show_alert=True,
            )
            return
        try:
            await bot.send_document(
                chat_id=callback.from_user.id,
                document=product.file_id,
                caption=f"📥 Повторная загрузка: {product.title}",
                protect_content=settings.PROTECT_CONTENT,
            )
        except TelegramAPIError:
            await callback.answer(
                "Не удалось отправить файл. Попробуйте позже.",
                show_alert=True,
            )
            return
        await callback.answer("Файл отправлен.")


@router.callback_query(CustomOrderListCallback.filter())
async def custom_orders_callback(
    callback: CallbackQuery,
    callback_data: CustomOrderListCallback,
    db_user,
    bot: Bot,
) -> None:
    await callback.answer()

    if callback_data.action == "list":
        orders = await crud.list_custom_orders(user_id=db_user.id)
        if callback.message:
            await callback.message.edit_text(
                (
                    "🛠 Ваши заказы по ТЗ:"
                    if orders
                    else "🛠 Индивидуальных заказов пока нет."
                ),
                reply_markup=_orders_keyboard(orders),
            )
        return

    order = await crud.get_custom_order(callback_data.order_id)
    if order is None or order.user_id != db_user.id:
        await callback.answer("Заказ не найден.", show_alert=True)
        return

    if callback_data.action == "open":
        status_labels = {
            "pending_review": "⏳ На оценке",
            "in_progress": "🔨 В работе",
            "awaiting_payment": "💳 Ожидает оплаты",
            "paid_and_delivered": "✅ Выполнен и выдан",
            "rejected": "❌ Отклонён",
        }
        text = (
            f"🛠 Заказ #{order.id}\n"
            f"Категория: {order.category_name}\n"
            f"Статус: {status_labels.get(order.status, order.status)}"
        )
        if order.price is not None:
            text += f"\nСтоимость: {_money(order.price)}"
        if order.admin_comment:
            text += f"\nКомментарий: {order.admin_comment}"

        if callback.message:
            if order.status == "awaiting_payment" and order.price is not None:
                keyboard = custom_order_payment_keyboard(
                    order.id,
                    _money(order.price),
                )
            elif order.status == "paid_and_delivered":
                keyboard = custom_order_download_keyboard(order.id)
            else:
                keyboard = _orders_keyboard(
                    await crud.list_custom_orders(user_id=db_user.id)
                )

            await callback.message.edit_text(
                text,
                reply_markup=keyboard,
            )
        return

    if callback_data.action == "pay":
        try:
            paid_order = await crud.pay_custom_order(order.id)
        except InsufficientBalanceError as exc:
            if callback.message:
                await callback.message.answer(
                    f"Недостаточно средств. Не хватает {_money(exc.missing)}.",
                    reply_markup=insufficient_balance_keyboard(),
                )
            return
        except InvalidStatusError as exc:
            await callback.answer(str(exc), show_alert=True)
            return

        if not paid_order.result_file_id:
            await callback.answer(
                "Файл заказа временно недоступен. Обратитесь в поддержку.",
                show_alert=True,
            )
            return

        try:
            await bot.send_document(
                chat_id=callback.from_user.id,
                document=paid_order.result_file_id,
                caption=(
                    f"✅ Спасибо за оплату заказа #{paid_order.id}! "
                    f"Ваш файл: {paid_order.result_file_name or 'готовый скрипт'}"
                ),
                protect_content=settings.PROTECT_CONTENT,
            )
        except TelegramAPIError:
            if callback.message:
                await callback.message.answer(
                    "Оплата прошла, но не удалось отправить файл. "
                    "Вы можете скачать его повторно в разделе заказов "
                    "или обратиться в поддержку."
                )
            return

        for admin_id in settings.ADMIN_IDS:
            try:
                await bot.send_message(
                    admin_id,
                    (
                        f"✅ Индивидуальный заказ #{paid_order.id} оплачен.\n"
                        f"Покупатель: {db_user.full_name} "
                        f"(ID: {db_user.telegram_id})\n"
                        f"Сумма: {_money(paid_order.price)}"
                    ),
                )
            except TelegramAPIError:
                pass

        await callback.answer("Оплата прошла, файл отправлен.")
        return

    if callback_data.action == "download":
        if order.status != "paid_and_delivered":
            await callback.answer(
                "Скачать файл можно после оплаты заказа.",
                show_alert=True,
            )
            return
        if not order.result_file_id:
            await callback.answer(
                "Файл заказа временно недоступен.",
                show_alert=True,
            )
            return

        try:
            await bot.send_document(
                chat_id=callback.from_user.id,
                document=order.result_file_id,
                caption=(
                    f"📥 Повторная загрузка готового файла "
                    f"по заказу #{order.id}"
                ),
                protect_content=settings.PROTECT_CONTENT,
            )
        except TelegramAPIError:
            await callback.answer(
                "Не удалось отправить файл. Попробуйте позже.",
                show_alert=True,
            )
            return
        await callback.answer("Файл отправлен.")