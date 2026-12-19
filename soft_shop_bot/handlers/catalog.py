import logging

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
from database.crud import (
    InsufficientBalanceError,
    InvalidStatusError,
    NotFoundError,
)
from keyboards.user_kb import (
    BalanceCallback,
    CatalogCategoryCallback,
    CatalogProductCallback,
    ManualPaymentCallback,
    PurchaseCallback,
    categories_keyboard,
    insufficient_balance_keyboard,
    manual_payment_instruction_keyboard,
    product_card_keyboard,
    products_keyboard,
    purchase_confirmation_keyboard,
)
from keyboards.user_kb import manual_payment_receipt_keyboard
from states.user_states import CustomOrderStates, ManualPaymentStates
from services.cryptopay import CryptoPayService


logger = logging.getLogger(__name__)
router = Router(name="catalog")


def _money(value) -> str:
    return f"{value:.2f} {settings.CURRENCY_MODE}"


async def _show_categories(
    callback: CallbackQuery,
    *,
    page: int = 0,
) -> None:
    categories = await crud.list_categories(active_only=True)
    if not categories:
        text = "Каталог пока наполняется. Загляните позже."
        if callback.message:
            await callback.message.edit_text(text, reply_markup=None)
        return

    if callback.message:
        await callback.message.edit_text(
            "🛒 Выберите категорию:",
            reply_markup=categories_keyboard(categories, page=page),
        )


async def _show_products(
    callback: CallbackQuery,
    category_id: int,
    *,
    page: int = 0,
) -> None:
    category = await crud.get_category(category_id)
    if category is None or not category.is_active:
        await callback.answer("Категория недоступна.", show_alert=True)
        return

    products = await crud.list_products(
        category_id=category_id,
        active_only=True,
    )
    if not products:
        if callback.message:
            await callback.message.edit_text(
                f"В категории «{category.name}» пока нет товаров.",
                reply_markup=products_keyboard(
                    [],
                    category_id=category_id,
                    page=0,
                ),
            )
        return

    if callback.message:
        await callback.message.edit_text(
            f"📁 Категория: {category.name}\nВыберите товар:",
            reply_markup=products_keyboard(
                products,
                category_id=category_id,
                page=page,
            ),
        )


async def _show_product_card(
    callback: CallbackQuery,
    product_id: int,
    category_id: int,
    page: int,
    db_user,
    bot: Bot,
) -> None:
    product = await crud.get_product(product_id, active_only=True)
    if product is None:
        await callback.answer("Товар больше недоступен.", show_alert=True)
        return

    category = await crud.get_category(product.category_id)
    category_name = category.name if category else "Без категории"
    text = (
        f"📦 {product.title}\n"
        f"📁 Категория: {category_name}\n\n"
        f"{product.description}\n\n"
        f"📄 Файл: {product.file_name}\n"
        f"💰 Цена: {_money(product.price)}\n"
        f"👛 Ваш баланс: {_money(db_user.balance)}"
    )
    keyboard = product_card_keyboard(
        product.id,
        product.category_id,
        price_label=_money(product.price),
        page=page,
    )

    if callback.message is None:
        return

    if product.preview_file_id and product.preview_type == "photo":
        try:
            await bot.send_photo(
                chat_id=callback.from_user.id,
                photo=product.preview_file_id,
                caption=text[:1024],
                reply_markup=keyboard,
                protect_content=settings.PROTECT_CONTENT,
            )
        except TelegramAPIError:
            logger.exception("Не удалось отправить фото превью товара #%s", product.id)
            await callback.message.answer(text, reply_markup=keyboard)
    elif product.preview_file_id and product.preview_type == "video":
        try:
            await bot.send_video(
                chat_id=callback.from_user.id,
                video=product.preview_file_id,
                caption=text[:1024],
                reply_markup=keyboard,
                protect_content=settings.PROTECT_CONTENT,
            )
        except TelegramAPIError:
            logger.exception("Не удалось отправить видео превью товара #%s", product.id)
            await callback.message.answer(text, reply_markup=keyboard)
    else:
        await callback.message.edit_text(text, reply_markup=keyboard)


@router.message(F.text == "🛒 Каталог ПО")
async def open_catalog(message: Message) -> None:
    categories = await crud.list_categories(active_only=True)
    if not categories:
        await message.answer("Каталог пока наполняется. Загляните позже.")
        return

    await message.answer(
        "🛒 Выберите категорию:",
        reply_markup=categories_keyboard(categories),
    )


@router.callback_query(CatalogCategoryCallback.filter())
async def category_callback(
    callback: CallbackQuery,
    callback_data: CatalogCategoryCallback,
) -> None:
    await callback.answer()

    if callback_data.action == "open":
        await _show_products(
            callback,
            callback_data.category_id,
            page=0,
        )
    elif callback_data.action == "page":
        await _show_categories(callback, page=callback_data.page)
    elif callback_data.action == "back":
        await _show_categories(callback, page=0)


@router.callback_query(CatalogProductCallback.filter())
async def product_callback(
    callback: CallbackQuery,
    callback_data: CatalogProductCallback,
    db_user,
    bot: Bot,
    state,
) -> None:
    await callback.answer()

    if callback_data.action == "open":
        await _show_product_card(
            callback,
            callback_data.product_id,
            callback_data.category_id,
            callback_data.page,
            db_user,
            bot,
        )
    elif callback_data.action == "page":
        await _show_products(
            callback,
            callback_data.category_id,
            page=callback_data.page,
        )
    elif callback_data.action == "back":
        await _show_products(
            callback,
            callback_data.category_id,
            page=callback_data.page,
        )
    elif callback_data.action == "customize":
        product = await crud.get_product(callback_data.product_id, active_only=True)
        if product is None:
            await callback.answer("Товар больше недоступен.", show_alert=True)
            return
        category = await crud.get_category(product.category_id)
        await state.clear()
        await state.update_data(
            category_name=category.name if category else "Без категории",
            base_product_id=product.id,
        )
        await state.set_state(CustomOrderStates.waiting_for_description)
        if callback.message:
            await callback.message.answer(
                f"🛠 ТЗ на доработку скрипта «{product.title}» (#{product.id}).\n"
                "Опишите, что изменить или добавить (не менее 25 символов). "
                "Заказ будет связан с этим готовым решением."
            )


@router.callback_query(PurchaseCallback.filter(F.action == "crypto"))
async def start_crypto_product_purchase(
    callback: CallbackQuery,
    callback_data: PurchaseCallback,
    db_user,
    cryptopay: CryptoPayService,
) -> None:
    await callback.answer()
    try:
        purchase = await crud.create_product_purchase_request(
            user_id=db_user.id,
            product_id=callback_data.product_id,
            payment_method="crypto",
        )
        invoice = await crud.get_active_crypto_invoice_for_purchase(purchase.id)
        if invoice is None:
            invoice = await cryptopay.create_deposit_invoice(
                user_id=db_user.id,
                amount=purchase.price_paid,
                purchase_id=purchase.id,
            )
    except Exception as exc:
        logger.exception("Не удалось создать оплату товара #%s", callback_data.product_id)
        if callback.message:
            await callback.message.answer(f"Не удалось создать счёт: {exc}")
        return

    if callback.message:
        await callback.message.answer(
            f"Оплатите покупку #{purchase.id} на сумму {_money(purchase.price_paid)}. "
            "После подтверждения Crypto Bot автоматически пришлёт файл.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="🪙 Перейти к оплате", url=invoice.pay_url)],
                    [InlineKeyboardButton(
                        text="🔄 Проверить оплату",
                        callback_data=PurchaseCallback(
                            action="check_crypto", product_id=purchase.id
                        ).pack(),
                    )],
                ]
            ),
        )


@router.callback_query(PurchaseCallback.filter(F.action == "check_crypto"))
async def check_product_crypto_payment(
    callback: CallbackQuery,
    callback_data: PurchaseCallback,
    db_user,
    cryptopay: CryptoPayService,
) -> None:
    purchase = await crud.get_purchase(callback_data.product_id)
    if purchase is None or purchase.user_id != db_user.id:
        await callback.answer("Покупка не найдена.", show_alert=True)
        return
    if purchase.status == "paid":
        await callback.answer("Оплата подтверждена, файл отправлен.")
        return
    invoice = await crud.get_active_crypto_invoice_for_purchase(purchase.id)
    if invoice is None:
        await callback.answer("Активный счёт не найден.", show_alert=True)
        return
    try:
        paid = await cryptopay.check_invoice(invoice.invoice_id)
    except Exception:
        logger.exception("Ошибка проверки оплаты товара #%s", purchase.product_id)
        await callback.answer("Не удалось проверить платёж.", show_alert=True)
        return
    await callback.answer(
        "Оплата найдена! Файл отправлен." if paid else "Оплата пока не найдена."
    )


@router.callback_query(PurchaseCallback.filter(F.action == "manual"))
async def start_manual_product_payment(
    callback: CallbackQuery,
    callback_data: PurchaseCallback,
    db_user,
) -> None:
    await callback.answer()
    product = await crud.get_product(callback_data.product_id, active_only=True)
    if product is None:
        await callback.answer("Товар больше недоступен.", show_alert=True)
        return

    details = settings.MANUAL_PAYMENT_DETAILS.strip()
    instructions = settings.MANUAL_PAYMENT_INSTRUCTIONS.strip()
    text = (
        f"Оплата скрипта «{product.title}» — {_money(product.price)}.\n\n"
        f"{details + chr(10) + chr(10) if details else ''}{instructions}"
    )
    manager = settings.SUPPORT_USERNAME.strip()
    manager_url = (
        manager if manager.startswith("https://") else
        f"https://t.me/{manager.lstrip('@')}" if manager else None
    )
    try:
        purchase = await crud.create_product_purchase_request(
            db_user.id, product.id, "manual"
        )
    except (NotFoundError, ValueError) as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    if callback.message:
        await callback.message.answer(
            text,
            reply_markup=manual_payment_instruction_keyboard(
                product.id, manager_url, purchase.id
            ),
        )


@router.callback_query(ManualPaymentCallback.filter(F.action == "paid"))
async def create_manual_payment_request(
    callback: CallbackQuery,
    callback_data: ManualPaymentCallback,
    db_user,
    bot: Bot,
    state,
) -> None:
    await callback.answer()
    product = await crud.get_product(callback_data.product_id, active_only=True)
    if product is None:
        await callback.answer("Товар больше недоступен.", show_alert=True)
        return
    purchase = await crud.get_purchase(callback_data.purchase_id)
    if (
        purchase is None
        or purchase.user_id != db_user.id
        or purchase.product_id != product.id
        or purchase.payment_method != "manual"
        or purchase.status != "pending_manual"
    ):
        await callback.answer("Заявка на оплату не найдена или уже обработана.", show_alert=True)
        return

    username = f"@{db_user.username}" if db_user.username else "не указан"
    admin_text = (
        f"🧾 Новая заявка на ручную оплату #{purchase.id}\n"
        f"Покупатель: <a href=\"tg://user?id={db_user.telegram_id}\">"
        f"{db_user.full_name}</a> ({username}, ID: {db_user.telegram_id})\n"
        f"Товар: {product.title} (#{product.id})\n"
        f"Сумма: {_money(purchase.price_paid)}"
    )
    from keyboards.admin_kb import admin_manual_payment_keyboard
    for admin_id in settings.ADMIN_IDS:
        try:
            await bot.send_message(
                admin_id, admin_text,
                reply_markup=admin_manual_payment_keyboard(purchase.id),
            )
        except TelegramAPIError:
            logger.exception("Не удалось уведомить администратора %s об оплате #%s", admin_id, purchase.id)

    await state.clear()
    await state.update_data(manual_purchase_id=purchase.id)
    await state.set_state(ManualPaymentStates.waiting_for_receipt)
    if callback.message:
        await callback.message.answer(
            f"✅ Заявка на оплату #{purchase.id} отправлена менеджеру на проверку. "
            "Если есть, прикрепите скриншот/файл чека. Оплата будет подтверждена вручную.",
            reply_markup=manual_payment_receipt_keyboard(purchase.id),
        )


@router.message(ManualPaymentStates.waiting_for_receipt)
async def receive_manual_payment_receipt(message: Message, state, bot: Bot, db_user) -> None:
    purchase_id = (await state.get_data()).get("manual_purchase_id")
    if not purchase_id:
        await state.clear()
        return
    if message.document:
        file_id, file_name = message.document.file_id, message.document.file_name or "receipt"
    elif message.photo:
        file_id, file_name = message.photo[-1].file_id, "receipt.jpg"
    else:
        await message.answer("Прикрепите скриншот/файл чека или нажмите «Пропустить скриншот».")
        return
    saved = await crud.attach_manual_purchase_receipt(
        purchase_id, db_user.id, file_id, file_name
    )
    if not saved:
        await state.clear()
        await message.answer("Заявка уже обработана или не найдена.")
        return
    from keyboards.admin_kb import admin_manual_payment_keyboard
    details = await crud.get_product_purchase_details(purchase_id)
    if details:
        purchase, product, buyer = details
        for admin_id in settings.ADMIN_IDS:
            try:
                await bot.send_document(
                    admin_id, document=file_id,
                    caption=(f"🧾 Чек к заявке #{purchase.id}: {product.title} "
                             f"({buyer.telegram_id}), {_money(purchase.price_paid)}"),
                    reply_markup=admin_manual_payment_keyboard(purchase.id),
                )
            except TelegramAPIError:
                logger.exception("Не удалось переслать чек администратору %s", admin_id)
    await state.clear()
    await message.answer("Чек прикреплён к заявке. Менеджер проверит оплату и отправит файл.")


@router.callback_query(ManualPaymentCallback.filter(F.action == "receipt_skip"))
async def skip_manual_receipt(callback: CallbackQuery, callback_data: ManualPaymentCallback, state) -> None:
    data = await state.get_data()
    if data.get("manual_purchase_id") != callback_data.purchase_id:
        await callback.answer("Заявка не найдена.", show_alert=True)
        return
    await state.clear()
    await callback.answer("Заявка отправлена на проверку.")
    if callback.message:
        await callback.message.answer("Заявка ожидает проверки менеджером. После подтверждения бот пришлёт файл.")


@router.callback_query(PurchaseCallback.filter(F.action == "start"))
async def start_purchase(
    callback: CallbackQuery,
    callback_data: PurchaseCallback,
) -> None:
    await callback.answer()
    product = await crud.get_product(
        callback_data.product_id,
        active_only=True,
    )
    if product is None:
        await callback.answer("Товар больше недоступен.", show_alert=True)
        return

    if callback.message:
        await callback.message.answer(
            (
                f"Подтвердите покупку «{product.title}» за "
                f"{_money(product.price)}.\n"
                f"С баланса будет списано {_money(product.price)}."
            ),
            reply_markup=purchase_confirmation_keyboard(product.id),
        )


@router.callback_query(PurchaseCallback.filter(F.action == "cancel"))
async def cancel_purchase(callback: CallbackQuery) -> None:
    await callback.answer("Покупка отменена.")
    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)


@router.callback_query(PurchaseCallback.filter(F.action == "confirm"))
async def confirm_purchase(
    callback: CallbackQuery,
    callback_data: PurchaseCallback,
    db_user,
    bot: Bot,
) -> None:
    await callback.answer()

    try:
        purchase = await crud.buy_product(
            user_id=db_user.id,
            product_id=callback_data.product_id,
        )
    except InsufficientBalanceError as exc:
        if callback.message:
            await callback.message.answer(
                (
                    f"Недостаточно средств на балансе. "
                    f"Не хватает {_money(exc.missing)}."
                ),
                reply_markup=insufficient_balance_keyboard(),
            )
        return
    except (NotFoundError, InvalidStatusError) as exc:
        if callback.message:
            await callback.message.answer(str(exc))
        return

    product = await crud.get_product(callback_data.product_id)
    if product is None:
        logger.error(
            "Покупка #%s создана, но товар #%s не найден для выдачи",
            purchase.id,
            callback_data.product_id,
        )
        if callback.message:
            await callback.message.answer(
                "Оплата прошла, но файл сейчас недоступен. "
                "Пожалуйста, обратитесь в поддержку."
            )
        return

    try:
        await bot.send_document(
            chat_id=callback.from_user.id,
            document=product.file_id,
            caption=f"✅ Спасибо за покупку! Ваш файл: {product.title}",
            protect_content=settings.PROTECT_CONTENT,
        )
    except TelegramAPIError:
        logger.exception(
            "Покупка товара #%s списана, но файл не отправлен пользователю %s",
            product.id,
            callback.from_user.id,
        )
        if callback.message:
            await callback.message.answer(
                "Оплата прошла, но не удалось отправить файл. "
                "Вы сможете скачать его повторно в разделе "
                "«Мои покупки и заказы» или обратиться в поддержку."
            )

    for admin_id in settings.ADMIN_IDS:
        try:
            await bot.send_message(
                admin_id,
                (
                    f"🛒 Новая продажа\n"
                    f"Покупатель: {db_user.full_name} "
                    f"(ID: {db_user.telegram_id})\n"
                    f"Товар: {product.title} (#{product.id})\n"
                    f"Сумма: {_money(purchase.price_paid)}"
                ),
            )
        except TelegramAPIError:
            logger.exception(
                "Не удалось уведомить администратора %s о продаже",
                admin_id,
            )   