import logging
from decimal import Decimal, InvalidOperation

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, Message

from config import settings
from database import crud
from database.crud import InsufficientBalanceError, NotFoundError
from keyboards.admin_kb import admin_withdrawal_actions_keyboard
from keyboards.user_kb import (
    BalanceCallback,
    WithdrawCallback,
    balance_keyboard,
    deposit_invoice_keyboard,
    transaction_history_keyboard,
    withdraw_confirmation_keyboard,
)
from services.cryptopay import CryptoPayService
from states.user_states import DepositStates, WithdrawStates


logger = logging.getLogger(__name__)
router = Router(name="balance")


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


@router.message(F.text == "💰 Баланс")
async def show_balance(message: Message, db_user) -> None:
    await message.answer(
        (
            f"💰 Баланс\n\n"
            f"Доступно: {_money(db_user.balance)}\n"
            f"Заморожено на вывод: {_money(db_user.frozen_balance)}"
        ),
        reply_markup=balance_keyboard(),
    )


@router.callback_query(BalanceCallback.filter(F.action == "deposit"))
async def start_deposit(callback: CallbackQuery, state) -> None:
    await callback.answer()
    await state.clear()
    await state.set_state(DepositStates.waiting_for_amount)
    if callback.message:
        await callback.message.answer(
            f"Введите сумму пополнения в {settings.CURRENCY_MODE}. "
            f"Минимум: {_money(settings.MIN_DEPOSIT)}.\n"
            "Для отмены отправьте «❌ Отмена»."
        )


@router.message(DepositStates.waiting_for_amount, F.text)
async def receive_deposit_amount(
    message: Message,
    state,
    db_user,
    cryptopay: CryptoPayService,
) -> None:
    amount = _parse_positive_amount(message.text)
    if amount is None:
        await message.answer("Введите положительную сумму числом.")
        return

    if amount < settings.MIN_DEPOSIT:
        await message.answer(
            f"Минимальная сумма пополнения — {_money(settings.MIN_DEPOSIT)}."
        )
        return

    try:
        invoice = await cryptopay.create_deposit_invoice(
            user_id=db_user.id,
            amount=amount,
        )
    except Exception:
        logger.exception(
            "Не удалось создать Crypto Pay инвойс для пользователя %s",
            db_user.telegram_id,
        )
        await message.answer(
            "Не удалось создать счёт. Попробуйте позже или обратитесь в поддержку."
        )
        return

    await state.clear()
    await message.answer(
        (
            f"Счёт на пополнение создан.\n"
            f"Сумма: {_money(invoice.amount)}\n"
            f"ID счёта: {invoice.invoice_id}\n\n"
            "После оплаты нажмите «🔄 Проверить оплату». "
            "Также бот проверяет счета автоматически."
        ),
        reply_markup=deposit_invoice_keyboard(
            invoice.invoice_id,
            invoice.pay_url,
        ),
    )


@router.callback_query(BalanceCallback.filter(F.action == "check"))
async def check_deposit(
    callback: CallbackQuery,
    callback_data: BalanceCallback,
    db_user,
    cryptopay: CryptoPayService,
) -> None:
    invoice = await crud.get_crypto_invoice(callback_data.invoice_id)
    if invoice is None or invoice.user_id != db_user.id:
        await callback.answer("Счёт не найден.", show_alert=True)
        return

    try:
        credited = await cryptopay.check_invoice(callback_data.invoice_id)
    except Exception:
        logger.exception(
            "Ошибка проверки Crypto Pay инвойса #%s",
            callback_data.invoice_id,
        )
        await callback.answer(
            "Не удалось проверить оплату. Попробуйте чуть позже.",
            show_alert=True,
        )
        return

    if credited:
        await callback.answer("Оплата найдена, баланс пополнен.")
        if callback.message:
            await callback.message.edit_text(
                f"✅ Оплата счёта #{callback_data.invoice_id} подтверждена."
            )
        return

    refreshed = await crud.get_crypto_invoice(callback_data.invoice_id)
    if refreshed and refreshed.status == "paid":
        await callback.answer("Этот счёт уже оплачен.")
    elif refreshed and refreshed.status == "expired":
        await callback.answer("Срок действия счёта истёк.", show_alert=True)
    else:
        await callback.answer(
            "Оплата пока не найдена. После оплаты проверьте ещё раз."
        )


@router.callback_query(
    BalanceCallback.filter(F.action == "cancel_invoice")
)
async def dismiss_deposit_invoice(
    callback: CallbackQuery,
    callback_data: BalanceCallback,
    db_user,
) -> None:
    invoice = await crud.get_crypto_invoice(callback_data.invoice_id)
    if invoice is None or invoice.user_id != db_user.id:
        await callback.answer("Счёт не найден.", show_alert=True)
        return

    await callback.answer("Ссылка на счёт скрыта.")
    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)


@router.callback_query(BalanceCallback.filter(F.action == "history"))
async def show_transaction_history(
    callback: CallbackQuery,
    db_user,
) -> None:
    await callback.answer()
    transactions = await crud.get_transaction_history(
        db_user.id,
        limit=10,
    )

    if not transactions:
        text = "📜 История операций пока пуста."
    else:
        lines = ["📜 Последние операции:"]
        for tx in transactions:
            sign = "+" if tx.amount > 0 else ""
            created_at = tx.created_at.strftime("%d.%m.%Y %H:%M")
            lines.append(
                f"• {created_at} — {sign}{_money(tx.amount)}\n"
                f"  {tx.description}"
            )
        text = "\n".join(lines)

    if callback.message:
        await callback.message.edit_text(
            text[:4000],
            reply_markup=transaction_history_keyboard(),
        )


@router.callback_query(BalanceCallback.filter(F.action == "back"))
async def back_to_balance(
    callback: CallbackQuery,
    db_user,
) -> None:
    await callback.answer()
    refreshed_user = await crud.get_user_by_id(db_user.id)
    if refreshed_user is None:
        await callback.answer("Пользователь не найден.", show_alert=True)
        return

    if callback.message:
        await callback.message.edit_text(
            (
                f"💰 Баланс\n\n"
                f"Доступно: {_money(refreshed_user.balance)}\n"
                f"Заморожено на вывод: {_money(refreshed_user.frozen_balance)}"
            ),
            reply_markup=balance_keyboard(),
        )


@router.callback_query(WithdrawCallback.filter(F.action == "start"))
async def start_withdraw(
    callback: CallbackQuery,
    state,
    db_user,
) -> None:
    await callback.answer()
    await state.clear()

    if db_user.balance < settings.MIN_WITHDRAW:
        await callback.answer(
            f"Минимальная сумма возврата — {_money(settings.MIN_WITHDRAW)}.",
            show_alert=True,
        )
        return

    await state.set_state(WithdrawStates.waiting_for_amount)
    if callback.message:
        await callback.message.answer(
            (
                f"Введите сумму возврата. Минимум: "
                f"{_money(settings.MIN_WITHDRAW)}, доступно: "
                f"{_money(db_user.balance)}.\n"
                "Для отмены отправьте «❌ Отмена»."
            )
        )


@router.message(WithdrawStates.waiting_for_amount, F.text)
async def receive_withdraw_amount(
    message: Message,
    state,
    db_user,
) -> None:
    amount = _parse_positive_amount(message.text)
    if amount is None:
        await message.answer("Введите положительную сумму числом.")
        return

    refreshed_user = await crud.get_user_by_id(db_user.id)
    if refreshed_user is None:
        await state.clear()
        await message.answer("Пользователь не найден.")
        return

    if amount < settings.MIN_WITHDRAW:
        await message.answer(
            f"Минимальная сумма возврата — {_money(settings.MIN_WITHDRAW)}."
        )
        return

    if amount > refreshed_user.balance:
        await message.answer(
            f"Сумма превышает доступный баланс "
            f"{_money(refreshed_user.balance)}."
        )
        return

    await state.update_data(withdraw_amount=str(amount))
    await state.set_state(WithdrawStates.waiting_for_requisites)
    await message.answer(
        "Отправьте реквизиты для возврата средств: адрес кошелька, "
        "@username или Telegram ID."
    )


@router.message(WithdrawStates.waiting_for_requisites, F.text)
async def receive_withdraw_requisites(
    message: Message,
    state,
) -> None:
    requisites = message.text.strip()
    if not requisites:
        await message.answer("Реквизиты не должны быть пустыми.")
        return
    if len(requisites) > 2000:
        await message.answer("Реквизиты слишком длинные. Сократите сообщение.")
        return

    await state.update_data(withdraw_requisites=requisites)
    data = await state.get_data()
    await state.set_state(WithdrawStates.confirming_request)
    await message.answer(
        (
            "Подтвердите заявку на возврат:\n\n"
            f"Сумма: {_money(data['withdraw_amount'])}\n"
            f"Реквизиты: {requisites}"
        ),
        reply_markup=withdraw_confirmation_keyboard(),
    )


@router.callback_query(
    WithdrawCallback.filter(F.action == "confirm"),
    WithdrawStates.confirming_request,
)
async def confirm_withdraw(
    callback: CallbackQuery,
    state,
    db_user,
    bot: Bot,
) -> None:
    await callback.answer()
    data = await state.get_data()
    try:
        request = await crud.create_withdraw_request(
            user_id=db_user.id,
            amount=data["withdraw_amount"],
            requisites=data["withdraw_requisites"],
        )
    except (ValueError, NotFoundError, InsufficientBalanceError) as exc:
        await state.clear()
        if callback.message:
            await callback.message.answer(
                f"Не удалось создать заявку: {exc}"
            )
        return

    await state.clear()
    if callback.message:
        await callback.message.answer(
            f"✅ Заявка на возврат №{request.id} создана. "
            "Средства заморожены до решения администратора."
        )

    for admin_id in settings.ADMIN_IDS:
        try:
            await bot.send_message(
                admin_id,
                (
                    f"💸 Новая заявка на возврат #{request.id}\n"
                    f"Пользователь: {db_user.full_name} "
                    f"(ID: {db_user.telegram_id})\n"
                    f"Сумма: {_money(request.amount)}\n"
                    f"Реквизиты: {request.requisites}"
                ),
                reply_markup=admin_withdrawal_actions_keyboard(request.id),
            )
        except TelegramAPIError:
            logger.exception(
                "Не удалось отправить администратору %s заявку #%s",
                admin_id,
                request.id,
            )


@router.callback_query(WithdrawCallback.filter(F.action == "cancel"))
async def cancel_withdraw(callback: CallbackQuery, state) -> None:
    await callback.answer("Заявка отменена.")
    await state.clear()
    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)