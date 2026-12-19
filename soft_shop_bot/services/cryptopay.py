import asyncio
import logging
from decimal import Decimal
from typing import Any

from aiocryptopay import AioCryptoPay, Networks
from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from config import settings
from database import crud
from database.models import CryptoInvoice


logger = logging.getLogger(__name__)


def _get_field(value: Any, field: str, default: Any = None) -> Any:
    """Читает поле из объекта ответа Crypto Pay или из словаря."""
    if isinstance(value, dict):
        return value.get(field, default)
    return getattr(value, field, default)


class CryptoPayService:
    """Создание Crypto Pay инвойсов и проверка их оплаты."""

    def __init__(
        self,
        bot: Bot,
        *,
        check_interval: float = 10.0,
    ) -> None:
        if check_interval <= 0:
            raise ValueError("Интервал проверки инвойсов должен быть больше нуля")

        self.bot = bot
        self.check_interval = check_interval
        self.client = AioCryptoPay(
            token=settings.CRYPTO_PAY_TOKEN,
            network=(
                Networks.TEST_NET
                if settings.CRYPTO_TESTNET
                else Networks.MAIN_NET
            ),
        )
        self._worker_task: asyncio.Task[None] | None = None
        self._stopping = asyncio.Event()

    async def create_deposit_invoice(
        self,
        user_id: int,
        amount: Decimal,
        purchase_id: int | None = None,
    ) -> CryptoInvoice:
        """
        Создаёт Crypto Pay инвойс и сохраняет его в БД.

        user_id — внутренний database.users.id, не Telegram ID.
        """
        if not amount.is_finite() or amount <= 0:
            raise ValueError("Сумма инвойса должна быть положительной")

        amount_text = format(amount, ".2f")

        if settings.CURRENCY_MODE == "RUB":
            invoice_response = await self.client.create_invoice(
                currency_type="fiat",
                fiat="RUB",
                amount=amount_text,
            )
        else:
            invoice_response = await self.client.create_invoice(
                currency_type="crypto",
                asset="USDT",
                amount=amount_text,
            )

        invoice_id = _get_field(invoice_response, "invoice_id")
        pay_url = (
            _get_field(invoice_response, "bot_invoice_url")
            or _get_field(invoice_response, "pay_url")
            or _get_field(invoice_response, "web_app_invoice_url")
            or _get_field(invoice_response, "mini_app_invoice_url")
        )

        if invoice_id is None:
            raise RuntimeError("Crypto Pay вернул инвойс без invoice_id")
        if not pay_url:
            raise RuntimeError("Crypto Pay вернул инвойс без ссылки на оплату")

        return await crud.create_crypto_invoice(
            user_id=user_id,
            invoice_id=int(invoice_id),
            amount=amount,
            pay_url=str(pay_url),
            purchase_id=purchase_id,
        )

    async def _fetch_remote_invoice(self, invoice_id: int) -> Any | None:
        response = await self.client.get_invoices(invoice_ids=[invoice_id])

        if response is None:
            return None

        if isinstance(response, (list, tuple)):
            invoices = response
        else:
            invoices = getattr(response, "items", None)
            if invoices is None and isinstance(response, dict):
                invoices = response.get("items")
            if invoices is None:
                invoices = [response]

        for invoice in invoices:
            remote_id = _get_field(invoice, "invoice_id")
            if remote_id is not None and int(remote_id) == invoice_id:
                return invoice

        return None

    async def check_invoice(self, invoice_id: int) -> bool:
        """
        Проверяет один инвойс и атомарно зачисляет оплату, если она получена.

        Возвращает True только в том вызове, который впервые зачислил средства.
        """
        local_invoice = await crud.get_crypto_invoice(invoice_id)
        if local_invoice is None or local_invoice.status != "active":
            return False

        remote_invoice = await self._fetch_remote_invoice(invoice_id)
        if remote_invoice is None:
            logger.warning("Crypto Pay не вернул инвойс #%s", invoice_id)
            return False

        remote_status = str(_get_field(remote_invoice, "status", "")).lower()

        if remote_status == "paid":
            credited, amount, new_balance = await crud.settle_crypto_invoice(
                invoice_id
            )
            if not credited:
                return False

            user = await crud.get_user_by_id(local_invoice.user_id)
            if user is None:
                logger.error(
                    "Пользователь #%s для оплаченного инвойса #%s не найден",
                    local_invoice.user_id,
                    invoice_id,
                )
                return True

            try:
                if local_invoice.purchase_id is not None:
                    details = await crud.get_product_purchase_details(
                        local_invoice.purchase_id
                    )
                    if details is None:
                        await self.bot.send_message(
                            chat_id=user.telegram_id,
                            text=(
                                f"✅ Оплата покупки по счёту #{invoice_id} прошла, "
                                "но товар не найден. Пожалуйста, обратитесь в поддержку."
                            ),
                        )
                    else:
                        purchase, product_item, _buyer = details
                        await self.bot.send_document(
                            chat_id=user.telegram_id,
                            document=product_item.file_id,
                            caption=(
                                f"✅ Спасибо за оплату! Файл «{product_item.title}» "
                                f"по покупке #{purchase.id} во вложении. "
                                "Сохраните его у себя."
                            ),
                            protect_content=settings.PROTECT_CONTENT,
                        )
                else:
                    await self.bot.send_message(
                        chat_id=user.telegram_id,
                        text=(
                            f"✅ Баланс пополнен на {amount} "
                            f"{settings.CURRENCY_MODE}!\n"
                            f"Текущий баланс: {new_balance} "
                            f"{settings.CURRENCY_MODE}."
                        ),
                    )
            except TelegramAPIError:
                logger.exception(
                    "Не удалось отправить результат оплаты пользователю %s "
                    "по инвойсу #%s",
                    user.telegram_id,
                    invoice_id,
                )

            return True

        if remote_status in {"expired", "canceled", "cancelled"}:
            await crud.expire_crypto_invoice(invoice_id)

        return False

    async def check_active_invoices_once(self) -> None:
        """Проверяет все локальные инвойсы со статусом active."""
        invoices = await crud.list_active_crypto_invoices()

        for invoice in invoices:
            if self._stopping.is_set():
                return

            try:
                await self.check_invoice(invoice.invoice_id)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "Ошибка проверки Crypto Pay инвойса #%s",
                    invoice.invoice_id,
                )

    async def run_invoice_worker(self) -> None:
        """Фоновая проверка активных инвойсов с заданным интервалом."""
        logger.info(
            "Запущен воркер проверки Crypto Pay инвойсов, интервал: %s сек.",
            self.check_interval,
        )

        while not self._stopping.is_set():
            try:
                await self.check_active_invoices_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Ошибка фонового воркера Crypto Pay")

            try:
                await asyncio.wait_for(
                    self._stopping.wait(),
                    timeout=self.check_interval,
                )
            except asyncio.TimeoutError:
                pass

        logger.info("Воркер проверки Crypto Pay инвойсов остановлен")

    def start_worker(self) -> asyncio.Task[None]:
        """Запускает фоновый воркер, если он ещё не запущен."""
        if self._worker_task is not None and not self._worker_task.done():
            return self._worker_task

        self._stopping.clear()
        self._worker_task = asyncio.create_task(
            self.run_invoice_worker(),
            name="cryptopay-invoice-worker",
        )
        return self._worker_task

    async def close(self) -> None:
        """Останавливает воркер и закрывает клиент Crypto Pay."""
        self._stopping.set()

        if self._worker_task is not None:
            self._worker_task.cancel()
            try:
                await self._worker_task
            except asyncio.CancelledError:
                pass
            finally:
                self._worker_task = None

        close_method = getattr(self.client, "close", None)
        if close_method is not None:
            result = close_method()
            if asyncio.iscoroutine(result):
                await result