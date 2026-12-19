from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from database.engine import async_session_maker
from database.models import (
    Category,
    CryptoInvoice,
    CustomOrder,
    Product,
    Purchase,
    Transaction,
    User,
    WithdrawRequest,
)


class DatabaseOperationError(Exception):
    """Базовая ошибка бизнес-операции с базой данных."""


class NotFoundError(DatabaseOperationError):
    """Запрошенная запись не найдена."""


class InsufficientBalanceError(DatabaseOperationError):
    def __init__(self, required: Decimal, available: Decimal) -> None:
        self.required = required
        self.available = available
        self.missing = required - available
        super().__init__(
            f"Недостаточно средств: требуется {required}, доступно {available}"
        )


class InvalidStatusError(DatabaseOperationError):
    """Запись не находится в состоянии, допустимом для операции."""


def as_money(value: Decimal | int | str) -> Decimal:
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("Сумма должна быть корректным числом") from exc

    if not amount.is_finite():
        raise ValueError("Сумма должна быть конечным числом")

    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _require_positive(amount: Decimal) -> None:
    if amount <= 0:
        raise ValueError("Сумма должна быть больше нуля")


async def register_or_update_user(
    telegram_id: int,
    username: str | None,
    full_name: str,
) -> User:
    async with async_session_maker() as session, session.begin():
        user = await session.scalar(
            select(User).where(User.telegram_id == telegram_id)
        )
        if user is None:
            user = User(
                telegram_id=telegram_id,
                username=username,
                full_name=full_name[:128],
            )
            session.add(user)
            try:
                await session.flush()
            except IntegrityError:
                # Повторная регистрация могла произойти одновременно.
                await session.rollback()
                async with async_session_maker() as retry_session:
                    user = await retry_session.scalar(
                        select(User).where(User.telegram_id == telegram_id)
                    )
                    if user is None:
                        raise
                    return user
        else:
            user.username = username
            user.full_name = full_name[:128]

        await session.flush()
        return user


async def get_user_by_telegram_id(telegram_id: int) -> User | None:
    async with async_session_maker() as session:
        return await session.scalar(
            select(User).where(User.telegram_id == telegram_id)
        )


async def get_user_by_id(user_id: int) -> User | None:
    async with async_session_maker() as session:
        return await session.get(User, user_id)


async def find_user(query: str) -> User | None:
    value = query.strip()
    async with async_session_maker() as session:
        if value.startswith("@"):
            username = value[1:].casefold()
            return await session.scalar(
                select(User).where(func.lower(User.username) == username)
            )

        try:
            telegram_id = int(value)
        except ValueError:
            return None

        return await session.scalar(
            select(User).where(User.telegram_id == telegram_id)
        )


async def list_users_for_broadcast() -> list[User]:
    async with async_session_maker() as session:
        result = await session.scalars(
            select(User).where(User.is_banned.is_(False)).order_by(User.id)
        )
        return list(result.all())


async def create_category(name: str) -> Category:
    clean_name = name.strip()
    if not clean_name or len(clean_name) > 64:
        raise ValueError("Название категории должно содержать от 1 до 64 символов")

    async with async_session_maker() as session, session.begin():
        category = Category(name=clean_name, is_active=True)
        session.add(category)
        await session.flush()
        return category


async def get_category(category_id: int) -> Category | None:
    async with async_session_maker() as session:
        return await session.get(Category, category_id)


async def list_categories(active_only: bool = True) -> list[Category]:
    async with async_session_maker() as session:
        query = select(Category).order_by(Category.name)
        if active_only:
            query = query.where(Category.is_active.is_(True))
        result = await session.scalars(query)
        return list(result.all())


async def toggle_category(category_id: int) -> Category:
    async with async_session_maker() as session, session.begin():
        category = await session.get(Category, category_id)
        if category is None:
            raise NotFoundError("Категория не найдена")
        category.is_active = not category.is_active
        await session.flush()
        return category


async def delete_category(category_id: int) -> None:
    async with async_session_maker() as session, session.begin():
        category = await session.get(Category, category_id)
        if category is None:
            raise NotFoundError("Категория не найдена")
        await session.delete(category)


async def create_product(
    category_id: int,
    title: str,
    description: str,
    price: Decimal | int | str,
    file_id: str,
    file_name: str,
    preview_file_id: str | None = None,
    preview_type: str | None = None,
) -> Product:
    amount = as_money(price)
    _require_positive(amount)

    if preview_type not in (None, "photo", "video"):
        raise ValueError("Тип превью должен быть photo или video")
    if not title.strip() or len(title.strip()) > 128:
        raise ValueError("Название товара должно содержать от 1 до 128 символов")
    if not file_id.strip() or not file_name.strip():
        raise ValueError("Для товара необходим файл")

    async with async_session_maker() as session, session.begin():
        category = await session.get(Category, category_id)
        if category is None:
            raise NotFoundError("Категория не найдена")

        product = Product(
            category_id=category_id,
            title=title.strip(),
            description=description.strip(),
            price=amount,
            file_id=file_id,
            file_name=file_name[:256],
            preview_file_id=preview_file_id,
            preview_type=preview_type,
            is_active=True,
        )
        session.add(product)
        await session.flush()
        return product


async def get_product(product_id: int, active_only: bool = False) -> Product | None:
    async with async_session_maker() as session:
        query = select(Product).where(Product.id == product_id)
        if active_only:
            query = query.where(Product.is_active.is_(True))
        return await session.scalar(query)


async def list_products(
    category_id: int | None = None,
    active_only: bool = True,
) -> list[Product]:
    async with async_session_maker() as session:
        query = select(Product).order_by(Product.id)
        if category_id is not None:
            query = query.where(Product.category_id == category_id)
        if active_only:
            query = query.where(Product.is_active.is_(True))
        result = await session.scalars(query)
        return list(result.all())


async def update_product(product_id: int, **fields: Any) -> Product:
    allowed_fields = {
        "title",
        "description",
        "price",
        "file_id",
        "file_name",
        "preview_file_id",
        "preview_type",
        "is_active",
    }
    if not fields or set(fields) - allowed_fields:
        raise ValueError("Переданы недопустимые поля товара")

    if "price" in fields:
        fields["price"] = as_money(fields["price"])
        _require_positive(fields["price"])
    if "preview_type" in fields and fields["preview_type"] not in (
        None,
        "photo",
        "video",
    ):
        raise ValueError("Тип превью должен быть photo или video")
    if "title" in fields:
        fields["title"] = str(fields["title"]).strip()
        if not fields["title"] or len(fields["title"]) > 128:
            raise ValueError("Некорректное название товара")
    if "file_name" in fields and fields["file_name"] is not None:
        fields["file_name"] = str(fields["file_name"])[:256]

    async with async_session_maker() as session, session.begin():
        product = await session.get(Product, product_id)
        if product is None:
            raise NotFoundError("Товар не найден")
        for key, value in fields.items():
            setattr(product, key, value)
        await session.flush()
        return product


async def toggle_product(product_id: int) -> Product:
    async with async_session_maker() as session, session.begin():
        product = await session.get(Product, product_id)
        if product is None:
            raise NotFoundError("Товар не найден")
        product.is_active = not product.is_active
        await session.flush()
        return product


async def delete_product(product_id: int) -> None:
    async with async_session_maker() as session, session.begin():
        product = await session.get(Product, product_id)
        if product is None:
            raise NotFoundError("Товар не найден")
        await session.delete(product)


async def buy_product(user_id: int, product_id: int) -> Purchase:
    async with async_session_maker() as session, session.begin():
        product = await session.scalar(
            select(Product).where(
                Product.id == product_id,
                Product.is_active.is_(True),
            )
        )
        if product is None:
            raise NotFoundError("Товар не найден или больше не продаётся")

        amount = as_money(product.price)
        debit = await session.execute(
            update(User)
            .where(User.id == user_id, User.balance >= amount)
            .values(balance=User.balance - amount)
        )
        if debit.rowcount != 1:
            user = await session.get(User, user_id)
            if user is None:
                raise NotFoundError("Пользователь не найден")
            raise InsufficientBalanceError(amount, as_money(user.balance))

        purchase = Purchase(
            user_id=user_id,
            product_id=product_id,
            price_paid=amount,
            status="paid",
            payment_method="balance",
        )
        session.add(purchase)

        sales_update = await session.execute(
            update(Product)
            .where(Product.id == product_id, Product.is_active.is_(True))
            .values(sales_count=Product.sales_count + 1)
        )
        if sales_update.rowcount != 1:
            raise InvalidStatusError("Товар перестал быть активным")

        session.add(
            Transaction(
                user_id=user_id,
                tx_type="product_buy",
                amount=-amount,
                description=f"Покупка товара #{product_id}",
            )
        )
        await session.flush()
        return purchase


async def create_product_purchase_request(
    user_id: int,
    product_id: int,
    payment_method: str,
    receipt_file_id: str | None = None,
    receipt_file_name: str | None = None,
) -> Purchase:
    if payment_method not in {"crypto", "manual"}:
        raise ValueError("Неизвестный способ оплаты")

    pending_status = "pending_crypto" if payment_method == "crypto" else "pending_manual"
    async with async_session_maker() as session, session.begin():
        product = await session.scalar(
            select(Product).where(
                Product.id == product_id,
                Product.is_active.is_(True),
            )
        )
        if product is None:
            raise NotFoundError("Товар не найден или больше не продаётся")

        existing = await session.scalar(
            select(Purchase)
            .where(
                Purchase.user_id == user_id,
                Purchase.product_id == product_id,
                Purchase.payment_method == payment_method,
                Purchase.status == pending_status,
            )
            .order_by(Purchase.id.desc())
        )
        if existing is not None:
            return existing

        purchase = Purchase(
            user_id=user_id,
            product_id=product_id,
            price_paid=as_money(product.price),
            status=pending_status,
            payment_method=payment_method,
            receipt_file_id=receipt_file_id,
            receipt_file_name=receipt_file_name[:256] if receipt_file_name else None,
        )
        session.add(purchase)
        await session.flush()
        return purchase


async def cancel_pending_product_purchase(purchase_id: int) -> bool:
    async with async_session_maker() as session, session.begin():
        result = await session.execute(
            update(Purchase)
            .where(
                Purchase.id == purchase_id,
                Purchase.status.in_(["pending_crypto", "pending_manual"]),
            )
            .values(status="cancelled")
        )
        return result.rowcount == 1


async def get_purchase(purchase_id: int) -> Purchase | None:
    async with async_session_maker() as session:
        return await session.get(Purchase, purchase_id)


async def attach_manual_purchase_receipt(
    purchase_id: int,
    user_id: int,
    file_id: str,
    file_name: str,
) -> bool:
    async with async_session_maker() as session, session.begin():
        result = await session.execute(
            update(Purchase)
            .where(
                Purchase.id == purchase_id,
                Purchase.user_id == user_id,
                Purchase.payment_method == "manual",
                Purchase.status == "pending_manual",
            )
            .values(
                receipt_file_id=file_id,
                receipt_file_name=file_name[:256],
            )
        )
        return result.rowcount == 1


async def get_product_purchase_details(
    purchase_id: int,
) -> tuple[Purchase, Product, User] | None:
    async with async_session_maker() as session:
        result = await session.execute(
            select(Purchase, Product, User)
            .join(Product, Purchase.product_id == Product.id)
            .join(User, Purchase.user_id == User.id)
            .where(Purchase.id == purchase_id)
        )
        return result.one_or_none()


async def resolve_manual_purchase(purchase_id: int, *, approve: bool) -> Purchase:
    """Однократно подтверждает или отклоняет ручную оплату товара."""
    async with async_session_maker() as session, session.begin():
        purchase = await session.get(Purchase, purchase_id)
        if purchase is None:
            raise NotFoundError("Заявка на оплату не найдена")
        if purchase.payment_method != "manual" or purchase.status != "pending_manual":
            raise InvalidStatusError("Заявка уже обработана или не является ручной оплатой")

        target_status = "paid" if approve else "rejected"
        changed = await session.execute(
            update(Purchase)
            .where(
                Purchase.id == purchase_id,
                Purchase.payment_method == "manual",
                Purchase.status == "pending_manual",
            )
            .values(status=target_status)
        )
        if changed.rowcount != 1:
            raise InvalidStatusError("Заявка уже обработана")

        if approve:
            product_update = await session.execute(
                update(Product)
                .where(Product.id == purchase.product_id)
                .values(sales_count=Product.sales_count + 1)
            )
            if product_update.rowcount != 1:
                raise NotFoundError("Товар заявки не найден")
            session.add(
                Transaction(
                    user_id=purchase.user_id,
                    tx_type="product_buy",
                    amount=-as_money(purchase.price_paid),
                    description=f"Покупка товара #{purchase.product_id} (ручная оплата)",
                )
            )

        await session.flush()
        return purchase


async def create_custom_order(
    user_id: int,
    category_name: str,
    tz_text: str,
    tz_file_id: str | None = None,
    tz_file_name: str | None = None,
    base_product_id: int | None = None,
) -> CustomOrder:
    if not category_name.strip() or len(category_name.strip()) > 64:
        raise ValueError("Некорректное название категории")
    if len(tz_text.strip()) < 25:
        raise ValueError("Техническое задание должно содержать не менее 25 символов")

    async with async_session_maker() as session, session.begin():
        user = await session.get(User, user_id)
        if user is None:
            raise NotFoundError("Пользователь не найден")

        if base_product_id is not None:
            base_product = await session.get(Product, base_product_id)
            if base_product is None:
                raise NotFoundError("Базовый товар не найден")

        order = CustomOrder(
            user_id=user_id,
            category_name=category_name.strip(),
            tz_text=tz_text.strip(),
            tz_file_id=tz_file_id,
            tz_file_name=tz_file_name[:256] if tz_file_name else None,
            base_product_id=base_product_id,
            status="pending_review",
        )
        session.add(order)
        await session.flush()
        return order


async def get_custom_order(order_id: int) -> CustomOrder | None:
    async with async_session_maker() as session:
        return await session.get(CustomOrder, order_id)


async def list_custom_orders(
    user_id: int | None = None,
    statuses: list[str] | None = None,
) -> list[CustomOrder]:
    async with async_session_maker() as session:
        query = select(CustomOrder).order_by(CustomOrder.created_at.desc())
        if user_id is not None:
            query = query.where(CustomOrder.user_id == user_id)
        if statuses:
            query = query.where(CustomOrder.status.in_(statuses))
        result = await session.scalars(query)
        return list(result.all())


async def accept_custom_order(order_id: int) -> CustomOrder:
    async with async_session_maker() as session, session.begin():
        result = await session.execute(
            update(CustomOrder)
            .where(
                CustomOrder.id == order_id,
                CustomOrder.status == "pending_review",
            )
            .values(status="in_progress")
        )
        if result.rowcount != 1:
            order = await session.get(CustomOrder, order_id)
            if order is None:
                raise NotFoundError("Заказ не найден")
            raise InvalidStatusError("Заказ уже обработан или не ожидает оценки")
        return await session.get(CustomOrder, order_id)


async def reject_custom_order(
    order_id: int,
    reason: str,
) -> CustomOrder:
    clean_reason = reason.strip()
    if not clean_reason:
        raise ValueError("Укажите причину отклонения")

    async with async_session_maker() as session, session.begin():
        result = await session.execute(
            update(CustomOrder)
            .where(
                CustomOrder.id == order_id,
                CustomOrder.status.in_(["pending_review", "in_progress"]),
            )
            .values(status="rejected", admin_comment=clean_reason)
        )
        if result.rowcount != 1:
            order = await session.get(CustomOrder, order_id)
            if order is None:
                raise NotFoundError("Заказ не найден")
            raise InvalidStatusError("Этот заказ нельзя отклонить в текущем статусе")
        return await session.get(CustomOrder, order_id)


async def set_custom_order_result(
    order_id: int,
    price: Decimal | int | str,
    result_file_id: str,
    result_file_name: str,
    admin_comment: str | None = None,
) -> CustomOrder:
    amount = as_money(price)
    _require_positive(amount)
    if not result_file_id.strip():
        raise ValueError("Не указан файл результата")

    async with async_session_maker() as session, session.begin():
        result = await session.execute(
            update(CustomOrder)
            .where(
                CustomOrder.id == order_id,
                CustomOrder.status.in_(["pending_review", "in_progress"]),
            )
            .values(
                status="awaiting_payment",
                price=amount,
                result_file_id=result_file_id,
                result_file_name=result_file_name[:256],
                admin_comment=admin_comment,
                updated_at=func.now(),
            )
        )
        if result.rowcount != 1:
            order = await session.get(CustomOrder, order_id)
            if order is None:
                raise NotFoundError("Заказ не найден")
            raise InvalidStatusError("Заказ нельзя выставить на оплату в текущем статусе")
        return await session.get(CustomOrder, order_id)


async def pay_custom_order(order_id: int) -> CustomOrder:
    async with async_session_maker() as session, session.begin():
        order = await session.scalar(
            select(CustomOrder).where(
                CustomOrder.id == order_id,
                CustomOrder.status == "awaiting_payment",
            )
        )
        if order is None or order.price is None:
            raise InvalidStatusError("Заказ не ожидает оплаты")

        amount = as_money(order.price)
        debit = await session.execute(
            update(User)
            .where(User.id == order.user_id, User.balance >= amount)
            .values(balance=User.balance - amount)
        )
        if debit.rowcount != 1:
            user = await session.get(User, order.user_id)
            if user is None:
                raise NotFoundError("Пользователь не найден")
            raise InsufficientBalanceError(amount, as_money(user.balance))

        paid = await session.execute(
            update(CustomOrder)
            .where(
                CustomOrder.id == order_id,
                CustomOrder.status == "awaiting_payment",
            )
            .values(status="paid_and_delivered", updated_at=func.now())
        )
        if paid.rowcount != 1:
            raise InvalidStatusError("Заказ уже был оплачен")

        session.add(
            Transaction(
                user_id=order.user_id,
                tx_type="custom_order_buy",
                amount=-amount,
                description=f"Оплата индивидуального заказа #{order_id}",
            )
        )
        await session.flush()
        return await session.get(CustomOrder, order_id)


async def create_crypto_invoice(
    user_id: int,
    invoice_id: int,
    amount: Decimal | int | str,
    pay_url: str,
    purchase_id: int | None = None,
) -> CryptoInvoice:
    money_amount = as_money(amount)
    _require_positive(money_amount)
    if not pay_url.strip():
        raise ValueError("Не указана ссылка на оплату")

    async with async_session_maker() as session, session.begin():
        user = await session.get(User, user_id)
        if user is None:
            raise NotFoundError("Пользователь не найден")

        if purchase_id is not None:
            purchase = await session.get(Purchase, purchase_id)
            if (
                purchase is None
                or purchase.user_id != user_id
                or purchase.payment_method != "crypto"
                or purchase.status != "pending_crypto"
            ):
                raise InvalidStatusError("Заявка на покупку неактивна")

        invoice = CryptoInvoice(
            user_id=user_id,
            invoice_id=invoice_id,
            amount=money_amount,
            pay_url=pay_url[:512],
            purchase_id=purchase_id,
            status="active",
        )
        session.add(invoice)
        await session.flush()
        return invoice


async def get_crypto_invoice(invoice_id: int) -> CryptoInvoice | None:
    async with async_session_maker() as session:
        return await session.scalar(
            select(CryptoInvoice).where(
                CryptoInvoice.invoice_id == invoice_id
            )
        )


async def get_active_crypto_invoice_for_purchase(
    purchase_id: int,
) -> CryptoInvoice | None:
    async with async_session_maker() as session:
        return await session.scalar(
            select(CryptoInvoice)
            .where(
                CryptoInvoice.purchase_id == purchase_id,
                CryptoInvoice.status == "active",
            )
            .order_by(CryptoInvoice.id.desc())
        )


async def list_active_crypto_invoices() -> list[CryptoInvoice]:
    async with async_session_maker() as session:
        result = await session.scalars(
            select(CryptoInvoice)
            .where(CryptoInvoice.status == "active")
            .order_by(CryptoInvoice.created_at)
        )
        return list(result.all())


async def settle_crypto_invoice(invoice_id: int) -> tuple[bool, Decimal | None, Decimal | None]:
    """Зачисляет счёт ровно один раз. Возвращает (успех, сумма, новый баланс)."""
    async with async_session_maker() as session, session.begin():
        invoice = await session.scalar(
            select(CryptoInvoice).where(
                CryptoInvoice.invoice_id == invoice_id
            )
        )
        if invoice is None:
            raise NotFoundError("Инвойс не найден")

        amount = as_money(invoice.amount)
        changed = await session.execute(
            update(CryptoInvoice)
            .where(
                CryptoInvoice.id == invoice.id,
                CryptoInvoice.status == "active",
            )
            .values(status="paid", paid_at=func.now())
        )
        if changed.rowcount != 1:
            return False, None, None

        if invoice.purchase_id is not None:
            purchase = await session.get(Purchase, invoice.purchase_id)
            if (
                purchase is None
                or purchase.user_id != invoice.user_id
                or purchase.payment_method != "crypto"
                or purchase.status != "pending_crypto"
            ):
                raise InvalidStatusError("Заявка на покупку неактивна")

            paid = await session.execute(
                update(Purchase)
                .where(
                    Purchase.id == purchase.id,
                    Purchase.status == "pending_crypto",
                )
                .values(status="paid")
            )
            if paid.rowcount != 1:
                raise InvalidStatusError("Покупка уже обработана")
            sales_update = await session.execute(
                update(Product)
                .where(Product.id == purchase.product_id)
                .values(sales_count=Product.sales_count + 1)
            )
            if sales_update.rowcount != 1:
                raise NotFoundError("Товар покупки не найден")
            session.add(
                Transaction(
                    user_id=invoice.user_id,
                    tx_type="product_buy",
                    amount=-amount,
                    description=f"Покупка товара #{purchase.product_id} через Crypto Pay",
                )
            )
            await session.flush()
            return True, amount, None

        credited = await session.execute(
            update(User)
            .where(User.id == invoice.user_id)
            .values(balance=User.balance + amount)
        )
        if credited.rowcount != 1:
            raise NotFoundError("Пользователь инвойса не найден")

        session.add(
            Transaction(
                user_id=invoice.user_id,
                tx_type="deposit",
                amount=amount,
                description=f"Пополнение через Crypto Pay, счёт #{invoice_id}",
            )
        )
        user = await session.get(User, invoice.user_id)
        await session.flush()
        return True, amount, as_money(user.balance)


async def expire_crypto_invoice(invoice_id: int) -> bool:
    async with async_session_maker() as session, session.begin():
        result = await session.execute(
            update(CryptoInvoice)
            .where(
                CryptoInvoice.invoice_id == invoice_id,
                CryptoInvoice.status == "active",
            )
            .values(status="expired")
        )
        return result.rowcount == 1


async def create_withdraw_request(
    user_id: int,
    amount: Decimal | int | str,
    requisites: str,
) -> WithdrawRequest:
    money_amount = as_money(amount)
    _require_positive(money_amount)
    clean_requisites = requisites.strip()
    if not clean_requisites:
        raise ValueError("Не указаны реквизиты для возврата")

    async with async_session_maker() as session, session.begin():
        frozen = await session.execute(
            update(User)
            .where(User.id == user_id, User.balance >= money_amount)
            .values(
                balance=User.balance - money_amount,
                frozen_balance=User.frozen_balance + money_amount,
            )
        )
        if frozen.rowcount != 1:
            user = await session.get(User, user_id)
            if user is None:
                raise NotFoundError("Пользователь не найден")
            raise InsufficientBalanceError(
                money_amount,
                as_money(user.balance),
            )

        request = WithdrawRequest(
            user_id=user_id,
            amount=money_amount,
            requisites=clean_requisites,
            status="pending",
        )
        session.add(request)
        session.add(
            Transaction(
                user_id=user_id,
                tx_type="withdraw_freeze",
                amount=-money_amount,
                description="Средства заморожены по заявке на возврат",
            )
        )
        await session.flush()
        return request


async def list_withdraw_requests(
    status: str | None = "pending",
) -> list[WithdrawRequest]:
    async with async_session_maker() as session:
        query = select(WithdrawRequest).order_by(
            WithdrawRequest.created_at.desc()
        )
        if status is not None:
            query = query.where(WithdrawRequest.status == status)
        result = await session.scalars(query)
        return list(result.all())


async def get_withdraw_request(request_id: int) -> WithdrawRequest | None:
    async with async_session_maker() as session:
        return await session.get(WithdrawRequest, request_id)


async def approve_withdraw_request(request_id: int) -> WithdrawRequest:
    async with async_session_maker() as session, session.begin():
        request = await session.scalar(
            select(WithdrawRequest).where(
                WithdrawRequest.id == request_id,
                WithdrawRequest.status == "pending",
            )
        )
        if request is None:
            existing = await session.get(WithdrawRequest, request_id)
            if existing is None:
                raise NotFoundError("Заявка на возврат не найдена")
            raise InvalidStatusError("Заявка уже обработана")

        amount = as_money(request.amount)
        debited = await session.execute(
            update(User)
            .where(
                User.id == request.user_id,
                User.frozen_balance >= amount,
            )
            .values(frozen_balance=User.frozen_balance - amount)
        )
        if debited.rowcount != 1:
            raise InvalidStatusError("Не удалось списать замороженные средства")

        changed = await session.execute(
            update(WithdrawRequest)
            .where(
                WithdrawRequest.id == request_id,
                WithdrawRequest.status == "pending",
            )
            .values(status="approved")
        )
        if changed.rowcount != 1:
            raise InvalidStatusError("Заявка уже обработана")

        session.add(
            Transaction(
                user_id=request.user_id,
                tx_type="withdraw_approved",
                amount=Decimal("0.00"),
                description=f"Заявка на возврат #{request_id} выплачена",
            )
        )
        await session.flush()
        return await session.get(WithdrawRequest, request_id)


async def reject_withdraw_request(
    request_id: int,
    reason: str,
) -> WithdrawRequest:
    clean_reason = reason.strip()
    if not clean_reason:
        raise ValueError("Укажите причину отклонения")

    async with async_session_maker() as session, session.begin():
        request = await session.scalar(
            select(WithdrawRequest).where(
                WithdrawRequest.id == request_id,
                WithdrawRequest.status == "pending",
            )
        )
        if request is None:
            existing = await session.get(WithdrawRequest, request_id)
            if existing is None:
                raise NotFoundError("Заявка на возврат не найдена")
            raise InvalidStatusError("Заявка уже обработана")

        amount = as_money(request.amount)
        unfrozen = await session.execute(
            update(User)
            .where(
                User.id == request.user_id,
                User.frozen_balance >= amount,
            )
            .values(
                frozen_balance=User.frozen_balance - amount,
                balance=User.balance + amount,
            )
        )
        if unfrozen.rowcount != 1:
            raise InvalidStatusError("Не удалось вернуть замороженные средства")

        changed = await session.execute(
            update(WithdrawRequest)
            .where(
                WithdrawRequest.id == request_id,
                WithdrawRequest.status == "pending",
            )
            .values(status="rejected", admin_comment=clean_reason)
        )
        if changed.rowcount != 1:
            raise InvalidStatusError("Заявка уже обработана")

        session.add(
            Transaction(
                user_id=request.user_id,
                tx_type="withdraw_rejected",
                amount=amount,
                description=f"Возврат средств по отклонённой заявке #{request_id}",
            )
        )
        await session.flush()
        return await session.get(WithdrawRequest, request_id)


async def get_transaction_history(
    user_id: int,
    limit: int = 10,
) -> list[Transaction]:
    safe_limit = max(1, min(limit, 100))
    async with async_session_maker() as session:
        result = await session.scalars(
            select(Transaction)
            .where(Transaction.user_id == user_id)
            .order_by(Transaction.created_at.desc(), Transaction.id.desc())
            .limit(safe_limit)
        )
        return list(result.all())


async def admin_adjust_balance(
    user_id: int,
    amount: Decimal | int | str,
    *,
    add: bool,
    description: str,
) -> Decimal:
    money_amount = as_money(amount)
    _require_positive(money_amount)

    async with async_session_maker() as session, session.begin():
        if add:
            result = await session.execute(
                update(User)
                .where(User.id == user_id)
                .values(balance=User.balance + money_amount)
            )
            transaction_amount = money_amount
        else:
            result = await session.execute(
                update(User)
                .where(
                    User.id == user_id,
                    User.balance >= money_amount,
                )
                .values(balance=User.balance - money_amount)
            )
            transaction_amount = -money_amount

        if result.rowcount != 1:
            user = await session.get(User, user_id)
            if user is None:
                raise NotFoundError("Пользователь не найден")
            raise InsufficientBalanceError(
                money_amount,
                as_money(user.balance),
            )

        user = await session.get(User, user_id)
        session.add(
            Transaction(
                user_id=user_id,
                tx_type="admin_edit",
                amount=transaction_amount,
                description=description[:256],
            )
        )
        await session.flush()
        return as_money(user.balance)


async def set_user_banned(user_id: int, is_banned: bool) -> User:
    async with async_session_maker() as session, session.begin():
        user = await session.get(User, user_id)
        if user is None:
            raise NotFoundError("Пользователь не найден")
        user.is_banned = is_banned
        await session.flush()
        return user


async def get_admin_statistics() -> dict[str, Decimal | int]:
    async with async_session_maker() as session:
        total_users = await session.scalar(
            select(func.count(User.id))
        )
        total_deposits = await session.scalar(
            select(func.coalesce(func.sum(Transaction.amount), 0)).where(
                Transaction.tx_type == "deposit"
            )
        )
        catalog_revenue = await session.scalar(
            select(func.coalesce(func.sum(Transaction.amount * -1), 0)).where(
                Transaction.tx_type == "product_buy"
            )
        )
        custom_order_revenue = await session.scalar(
            select(func.coalesce(func.sum(Transaction.amount * -1), 0)).where(
                Transaction.tx_type == "custom_order_buy"
            )
        )
        total_balance = await session.scalar(
            select(func.coalesce(func.sum(User.balance), 0))
        )
        frozen_balance = await session.scalar(
            select(func.coalesce(func.sum(User.frozen_balance), 0))
        )

        return {
            "total_users": int(total_users or 0),
            "total_deposits": as_money(total_deposits or 0),
            "catalog_revenue": as_money(catalog_revenue or 0),
            "custom_order_revenue": as_money(custom_order_revenue or 0),
            "total_balance": as_money(total_balance or 0),
            "frozen_balance": as_money(frozen_balance or 0),
        }


async def count_custom_orders(statuses: list[str] | None = None) -> int:
    async with async_session_maker() as session:
        query = select(func.count(CustomOrder.id))
        if statuses:
            query = query.where(CustomOrder.status.in_(statuses))
        return int(await session.scalar(query) or 0)


async def count_pending_withdraw_requests() -> int:
    async with async_session_maker() as session:
        return int(
            await session.scalar(
                select(func.count(WithdrawRequest.id)).where(
                    WithdrawRequest.status == "pending"
                )
            )
            or 0
        )


async def count_user_purchases(user_id: int) -> int:
    async with async_session_maker() as session:
        return int(
            await session.scalar(
                select(func.count(Purchase.id)).where(
                    Purchase.user_id == user_id,
                    Purchase.status == "paid",
                )
            )
            or 0
        )


async def list_user_purchases(user_id: int) -> list[tuple[Purchase, Product]]:
    async with async_session_maker() as session:
        result = await session.execute(
            select(Purchase, Product)
            .join(Product, Purchase.product_id == Product.id)
            .where(
                Purchase.user_id == user_id,
                Purchase.status == "paid",
            )
            .order_by(Purchase.purchased_at.desc(), Purchase.id.desc())
        )
        return list(result.all())