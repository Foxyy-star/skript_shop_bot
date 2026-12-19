from collections.abc import Sequence

from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)


class CatalogCategoryCallback(CallbackData, prefix="uc"):
    action: str
    category_id: int
    page: int


class CatalogProductCallback(CallbackData, prefix="up"):
    action: str
    product_id: int
    category_id: int
    page: int


class PurchaseCallback(CallbackData, prefix="buy"):
    action: str
    product_id: int


class ManualPaymentCallback(CallbackData, prefix="mpay"):
    action: str
    product_id: int = 0
    purchase_id: int = 0


class CustomOrderCallback(CallbackData, prefix="uco"):
    action: str
    value: int = 0


class BalanceCallback(CallbackData, prefix="ub"):
    action: str
    invoice_id: int = 0


class WithdrawCallback(CallbackData, prefix="uw"):
    action: str
    request_id: int = 0


class PurchaseListCallback(CallbackData, prefix="ump"):
    action: str
    purchase_id: int = 0
    page: int = 0


class CustomOrderListCallback(CallbackData, prefix="umo"):
    action: str
    order_id: int = 0
    page: int = 0


def main_menu_keyboard(is_admin: bool = False) -> ReplyKeyboardMarkup:
    rows = [
        [
            KeyboardButton(text="🛒 Каталог ПО"),
            KeyboardButton(text="🛠 Заказать разработку"),
        ],
        [
            KeyboardButton(text="📦 Мои покупки и заказы"),
            KeyboardButton(text="💰 Баланс"),
        ],
        [KeyboardButton(text="🆘 Поддержка / Правила")],
    ]
    if is_admin:
        rows.append([KeyboardButton(text="⚙️ Админ-панель")])

    return ReplyKeyboardMarkup(
        keyboard=rows,
        resize_keyboard=True,
        is_persistent=True,
    )


def cancel_reply_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="❌ Отмена")]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def _pagination_row(
    *,
    action: str,
    category_id: int,
    current_page: int,
    total_pages: int,
    callback_factory: type[CatalogCategoryCallback]
    | type[CatalogProductCallback],
    product_id: int = 0,
) -> list[InlineKeyboardButton]:
    buttons: list[InlineKeyboardButton] = []

    if current_page > 0:
        if callback_factory is CatalogCategoryCallback:
            callback_data = CatalogCategoryCallback(
                action="page",
                category_id=category_id,
                page=current_page - 1,
            ).pack()
        else:
            callback_data = CatalogProductCallback(
                action="page",
                product_id=product_id,
                category_id=category_id,
                page=current_page - 1,
            ).pack()

        buttons.append(
            InlineKeyboardButton(
                text="⬅️",
                callback_data=callback_data,
            )
        )

    buttons.append(
        InlineKeyboardButton(
            text=f"{current_page + 1}/{max(total_pages, 1)}",
            callback_data="noop",
        )
    )

    if current_page + 1 < total_pages:
        if callback_factory is CatalogCategoryCallback:
            callback_data = CatalogCategoryCallback(
                action="page",
                category_id=category_id,
                page=current_page + 1,
            ).pack()
        else:
            callback_data = CatalogProductCallback(
                action="page",
                product_id=product_id,
                category_id=category_id,
                page=current_page + 1,
            ).pack()

        buttons.append(
            InlineKeyboardButton(
                text="➡️",
                callback_data=callback_data,
            )
        )

    return buttons


def categories_keyboard(
    categories: Sequence[object],
    *,
    page: int = 0,
    page_size: int = 8,
) -> InlineKeyboardMarkup:
    safe_page_size = max(1, page_size)
    total_pages = max(1, (len(categories) + safe_page_size - 1) // safe_page_size)
    current_page = max(0, min(page, total_pages - 1))
    start = current_page * safe_page_size
    visible_categories = categories[start : start + safe_page_size]

    rows: list[list[InlineKeyboardButton]] = []
    for category in visible_categories:
        rows.append(
            [
                InlineKeyboardButton(
                    text=str(getattr(category, "name", "Категория")),
                    callback_data=CatalogCategoryCallback(
                        action="open",
                        category_id=int(getattr(category, "id")),
                        page=current_page,
                    ).pack(),
                )
            ]
        )

    if total_pages > 1:
        rows.append(
            _pagination_row(
                action="page",
                category_id=0,
                current_page=current_page,
                total_pages=total_pages,
                callback_factory=CatalogCategoryCallback,
            )
        )

    return InlineKeyboardMarkup(inline_keyboard=rows)


def products_keyboard(
    products: Sequence[object],
    *,
    category_id: int,
    page: int = 0,
    page_size: int = 8,
) -> InlineKeyboardMarkup:
    safe_page_size = max(1, page_size)
    total_pages = max(1, (len(products) + safe_page_size - 1) // safe_page_size)
    current_page = max(0, min(page, total_pages - 1))
    start = current_page * safe_page_size
    visible_products = products[start : start + safe_page_size]

    rows: list[list[InlineKeyboardButton]] = []
    for product in visible_products:
        title = str(getattr(product, "title", "Товар"))
        price = getattr(product, "price", "")
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{title} — {price}",
                    callback_data=CatalogProductCallback(
                        action="open",
                        product_id=int(getattr(product, "id")),
                        category_id=category_id,
                        page=current_page,
                    ).pack(),
                )
            ]
        )

    if total_pages > 1:
        rows.append(
            _pagination_row(
                action="page",
                category_id=category_id,
                current_page=current_page,
                total_pages=total_pages,
                callback_factory=CatalogProductCallback,
            )
        )

    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ Назад к категориям",
                callback_data=CatalogCategoryCallback(
                    action="back",
                    category_id=0,
                    page=0,
                ).pack(),
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def product_card_keyboard(
    product_id: int,
    category_id: int,
    *,
    price_label: str,
    page: int = 0,
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"💳 Купить за {price_label} (баланс)",
                    callback_data=PurchaseCallback(
                        action="start",
                        product_id=product_id,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="🪙 Оплатить Crypto Bot",
                    callback_data=PurchaseCallback(
                        action="crypto",
                        product_id=product_id,
                    ).pack(),
                ),
                InlineKeyboardButton(
                    text="💳 Оплатить картой РФ / СБП",
                    callback_data=PurchaseCallback(
                        action="manual",
                        product_id=product_id,
                    ).pack(),
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🛠 Доработать под мои задачи (оставить ТЗ)",
                    callback_data=CatalogProductCallback(
                        action="customize",
                        product_id=product_id,
                        category_id=category_id,
                        page=page,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ Назад в категорию",
                    callback_data=CatalogProductCallback(
                        action="back",
                        product_id=0,
                        category_id=category_id,
                        page=page,
                    ).pack(),
                )
            ],
        ]
    )


def manual_payment_instruction_keyboard(
    product_id: int,
    manager_url: str | None = None,
    purchase_id: int = 0,
) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                text="✅ Я оплатил / Связаться с менеджером",
                callback_data=ManualPaymentCallback(
                    action="paid",
                    product_id=product_id,
                    purchase_id=purchase_id,
                ).pack(),
            )
        ]
    ]
    if manager_url:
        rows.append(
            [InlineKeyboardButton(text="💬 Написать менеджеру", url=manager_url)]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def manual_payment_receipt_keyboard(purchase_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="⏭ Пропустить скриншот",
                    callback_data=ManualPaymentCallback(
                        action="receipt_skip", purchase_id=purchase_id
                    ).pack(),
                )
            ]
        ]
    )


def purchase_confirmation_keyboard(
    product_id: int,
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Подтвердить покупку",
                    callback_data=PurchaseCallback(
                        action="confirm",
                        product_id=product_id,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data=PurchaseCallback(
                        action="cancel",
                        product_id=product_id,
                    ).pack(),
                )
            ],
        ]
    )


def insufficient_balance_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="➕ Пополнить баланс",
                    callback_data=BalanceCallback(action="deposit").pack(),
                )
            ]
        ]
    )


def custom_order_categories_keyboard(
    categories: Sequence[object],
) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                text=str(getattr(category, "name", "Категория")),
                callback_data=CustomOrderCallback(
                    action="category",
                    value=int(getattr(category, "id")),
                ).pack(),
            )
        ]
        for category in categories
    ]
    rows.append(
        [
            InlineKeyboardButton(
                text="Другое / Своя категория",
                callback_data=CustomOrderCallback(
                    action="other",
                    value=0,
                ).pack(),
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="❌ Отмена",
                callback_data=CustomOrderCallback(
                    action="cancel",
                    value=0,
                ).pack(),
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def custom_order_skip_attachment_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="⏭ Пропустить",
                    callback_data=CustomOrderCallback(
                        action="skip_attachment",
                        value=0,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data=CustomOrderCallback(
                        action="cancel",
                        value=0,
                    ).pack(),
                )
            ],
        ]
    )


def custom_order_preview_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🚀 Отправить заявку админу",
                    callback_data=CustomOrderCallback(
                        action="submit",
                        value=0,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data=CustomOrderCallback(
                        action="cancel",
                        value=0,
                    ).pack(),
                )
            ],
        ]
    )


def balance_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="➕ Пополнить через CryptoBot",
                    callback_data=BalanceCallback(action="deposit").pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="↩️ Вернуть средства с баланса",
                    callback_data=WithdrawCallback(action="start").pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="📜 История операций",
                    callback_data=BalanceCallback(action="history").pack(),
                )
            ],
        ]
    )


def deposit_invoice_keyboard(
    invoice_id: int,
    pay_url: str,
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔗 Перейти к оплате в CryptoBot",
                    url=pay_url,
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔄 Проверить оплату",
                    callback_data=BalanceCallback(
                        action="check",
                        invoice_id=invoice_id,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data=BalanceCallback(
                        action="cancel_invoice",
                        invoice_id=invoice_id,
                    ).pack(),
                )
            ],
        ]
    )


def withdraw_confirmation_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Подтвердить заявку",
                    callback_data=WithdrawCallback(
                        action="confirm",
                        request_id=0,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data=WithdrawCallback(
                        action="cancel",
                        request_id=0,
                    ).pack(),
                )
            ],
        ]
    )


def transaction_history_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="⬅️ Назад к балансу",
                    callback_data=BalanceCallback(action="back").pack(),
                )
            ]
        ]
    )


def my_purchases_keyboard(
    purchases: Sequence[object],
    *,
    page: int = 0,
    page_size: int = 8,
) -> InlineKeyboardMarkup:
    safe_page_size = max(1, page_size)
    total_pages = max(1, (len(purchases) + safe_page_size - 1) // safe_page_size)
    current_page = max(0, min(page, total_pages - 1))
    start = current_page * safe_page_size
    visible_purchases = purchases[start : start + safe_page_size]

    rows: list[list[InlineKeyboardButton]] = []
    for purchase in visible_purchases:
        product = getattr(purchase, "product", None)
        title = getattr(product, "title", None) or (
            f"Товар #{getattr(purchase, 'product_id', '?')}"
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=str(title),
                    callback_data=PurchaseListCallback(
                        action="open",
                        purchase_id=int(getattr(purchase, "id")),
                        page=current_page,
                    ).pack(),
                )
            ]
        )

    if total_pages > 1:
        pagination: list[InlineKeyboardButton] = []
        if current_page > 0:
            pagination.append(
                InlineKeyboardButton(
                    text="⬅️",
                    callback_data=PurchaseListCallback(
                        action="page",
                        purchase_id=0,
                        page=current_page - 1,
                    ).pack(),
                )
            )
        pagination.append(
            InlineKeyboardButton(
                text=f"{current_page + 1}/{total_pages}",
                callback_data="noop",
            )
        )
        if current_page + 1 < total_pages:
            pagination.append(
                InlineKeyboardButton(
                    text="➡️",
                    callback_data=PurchaseListCallback(
                        action="page",
                        purchase_id=0,
                        page=current_page + 1,
                    ).pack(),
                )
            )
        rows.append(pagination)

    rows.append(
        [
            InlineKeyboardButton(
                text="🛠 Мои заказы по ТЗ",
                callback_data=CustomOrderListCallback(action="list").pack(),
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def purchased_product_keyboard(purchase_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📥 Скачать файл заново",
                    callback_data=PurchaseListCallback(
                        action="download",
                        purchase_id=purchase_id,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ Назад к покупкам",
                    callback_data=PurchaseListCallback(action="list").pack(),
                )
            ],
        ]
    )


def my_custom_orders_keyboard(
    orders: Sequence[object],
    *,
    page: int = 0,
    page_size: int = 8,
) -> InlineKeyboardMarkup:
    safe_page_size = max(1, page_size)
    total_pages = max(1, (len(orders) + safe_page_size - 1) // safe_page_size)
    current_page = max(0, min(page, total_pages - 1))
    start = current_page * safe_page_size
    visible_orders = orders[start : start + safe_page_size]

    status_labels = {
        "pending_review": "⏳ На оценке",
        "in_progress": "🔨 В работе",
        "awaiting_payment": "💳 Ожидает оплаты",
        "paid_and_delivered": "✅ Выполнен и выдан",
        "rejected": "❌ Отклонён",
    }

    rows: list[list[InlineKeyboardButton]] = []
    for order in visible_orders:
        order_id = int(getattr(order, "id"))
        status = str(getattr(order, "status", ""))
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"Заказ #{order_id} — {status_labels.get(status, status)}",
                    callback_data=CustomOrderListCallback(
                        action="open",
                        order_id=order_id,
                        page=current_page,
                    ).pack(),
                )
            ]
        )

    if total_pages > 1:
        pagination: list[InlineKeyboardButton] = []
        if current_page > 0:
            pagination.append(
                InlineKeyboardButton(
                    text="⬅️",
                    callback_data=CustomOrderListCallback(
                        action="page",
                        order_id=0,
                        page=current_page - 1,
                    ).pack(),
                )
            )
        pagination.append(
            InlineKeyboardButton(
                text=f"{current_page + 1}/{total_pages}",
                callback_data="noop",
            )
        )
        if current_page + 1 < total_pages:
            pagination.append(
                InlineKeyboardButton(
                    text="➡️",
                    callback_data=CustomOrderListCallback(
                        action="page",
                        order_id=0,
                        page=current_page + 1,
                    ).pack(),
                )
            )
        rows.append(pagination)

    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ К моим покупкам",
                callback_data=PurchaseListCallback(action="list").pack(),
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def custom_order_payment_keyboard(
    order_id: int,
    price_label: str,
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"💳 Оплатить {price_label} и скачать",
                    callback_data=CustomOrderListCallback(
                        action="pay",
                        order_id=order_id,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="➕ Пополнить баланс",
                    callback_data=BalanceCallback(action="deposit").pack(),
                )
            ],
        ]
    )


def custom_order_download_keyboard(
    order_id: int,
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📥 Скачать готовый скрипт",
                    callback_data=CustomOrderListCallback(
                        action="download",
                        order_id=order_id,
                    ).pack(),
                )
            ]
        ]
    )