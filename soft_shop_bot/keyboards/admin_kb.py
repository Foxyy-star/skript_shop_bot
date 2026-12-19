from collections.abc import Sequence

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


class AdminMenuCallback(CallbackData, prefix="am"):
    action: str


class AdminCategoryCallback(CallbackData, prefix="ac"):
    action: str
    category_id: int = 0
    page: int = 0


class AdminProductCallback(CallbackData, prefix="ap"):
    action: str
    product_id: int = 0
    category_id: int = 0
    page: int = 0


class AdminOrderCallback(CallbackData, prefix="ao"):
    action: str
    order_id: int = 0
    page: int = 0


class AdminWithdrawCallback(CallbackData, prefix="aw"):
    action: str
    request_id: int = 0


class AdminUserCallback(CallbackData, prefix="au"):
    action: str
    user_id: int = 0


class AdminBroadcastCallback(CallbackData, prefix="ab"):
    action: str


class AdminManualPaymentCallback(CallbackData, prefix="amp"):
    action: str
    purchase_id: int


def admin_manual_payment_keyboard(purchase_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Подтвердить оплату и выдать файл",
                    callback_data=AdminManualPaymentCallback(
                        action="approve", purchase_id=purchase_id
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ Отклонить",
                    callback_data=AdminManualPaymentCallback(
                        action="reject", purchase_id=purchase_id
                    ).pack(),
                )
            ],
        ]
    )


def admin_main_keyboard(
    *,
    active_orders: int = 0,
    pending_withdrawals: int = 0,
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📁 Каталог",
                    callback_data=AdminMenuCallback(
                        action="catalog"
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"📝 Индивидуальные заказы ({active_orders})",
                    callback_data=AdminMenuCallback(
                        action="orders"
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"💸 Заявки на возврат ({pending_withdrawals})",
                    callback_data=AdminMenuCallback(
                        action="withdrawals"
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="📊 Статистика и пользователи",
                    callback_data=AdminMenuCallback(
                        action="users"
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="📢 Рассылка",
                    callback_data=AdminMenuCallback(
                        action="broadcast"
                    ).pack(),
                )
            ],
        ]
    )


def admin_catalog_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="➕ Добавить категорию",
                    callback_data=AdminCategoryCallback(
                        action="add"
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="🗑 Скрыть / показать категорию",
                    callback_data=AdminCategoryCallback(
                        action="list_toggle"
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="➕ Добавить товар",
                    callback_data=AdminProductCallback(
                        action="add"
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="✏️ Управление товарами",
                    callback_data=AdminProductCallback(
                        action="manage"
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ В админ-панель",
                    callback_data=AdminMenuCallback(
                        action="home"
                    ).pack(),
                )
            ],
        ]
    )


def admin_categories_keyboard(
    categories: Sequence[object],
    *,
    action: str,
    include_back: bool = True,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []

    for category in categories:
        category_id = int(getattr(category, "id"))
        name = str(getattr(category, "name", "Категория"))
        is_active = bool(getattr(category, "is_active", True))
        label = f"{'🟢' if is_active else '⚪'} {name}"

        rows.append(
            [
                InlineKeyboardButton(
                    text=label,
                    callback_data=AdminCategoryCallback(
                        action=action,
                        category_id=category_id,
                    ).pack(),
                )
            ]
        )

    if include_back:
        rows.append(
            [
                InlineKeyboardButton(
                    text="⬅️ Назад",
                    callback_data=AdminMenuCallback(
                        action="catalog"
                    ).pack(),
                )
            ]
        )

    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_category_actions_keyboard(
    category_id: int,
    *,
    is_active: bool,
) -> InlineKeyboardMarkup:
    toggle_label = "🙈 Скрыть" if is_active else "👁 Показать"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=toggle_label,
                    callback_data=AdminCategoryCallback(
                        action="toggle",
                        category_id=category_id,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="🗑 Удалить",
                    callback_data=AdminCategoryCallback(
                        action="delete",
                        category_id=category_id,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ К категориям",
                    callback_data=AdminCategoryCallback(
                        action="list_toggle"
                    ).pack(),
                )
            ],
        ]
    )


def admin_products_keyboard(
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
        product_id = int(getattr(product, "id"))
        title = str(getattr(product, "title", "Товар"))
        price = getattr(product, "price", "")
        is_active = bool(getattr(product, "is_active", True))
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{'🟢' if is_active else '⚪'} {title} — {price}",
                    callback_data=AdminProductCallback(
                        action="open",
                        product_id=product_id,
                        category_id=category_id,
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
                    callback_data=AdminProductCallback(
                        action="page",
                        category_id=category_id,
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
                    callback_data=AdminProductCallback(
                        action="page",
                        category_id=category_id,
                        page=current_page + 1,
                    ).pack(),
                )
            )

        rows.append(pagination)

    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ К категориям",
                callback_data=AdminCategoryCallback(
                    action="manage_products"
                ).pack(),
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_product_actions_keyboard(
    product_id: int,
    category_id: int,
    *,
    is_active: bool,
) -> InlineKeyboardMarkup:
    visibility_label = "🙈 Скрыть" if is_active else "👁 Показать"

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="💰 Изменить цену",
                    callback_data=AdminProductCallback(
                        action="edit_price",
                        product_id=product_id,
                        category_id=category_id,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="📤 Заменить файл",
                    callback_data=AdminProductCallback(
                        action="replace_file",
                        product_id=product_id,
                        category_id=category_id,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text=visibility_label,
                    callback_data=AdminProductCallback(
                        action="toggle",
                        product_id=product_id,
                        category_id=category_id,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="🗑 Удалить товар",
                    callback_data=AdminProductCallback(
                        action="delete",
                        product_id=product_id,
                        category_id=category_id,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ К товарам",
                    callback_data=AdminProductCallback(
                        action="list",
                        category_id=category_id,
                    ).pack(),
                )
            ],
        ]
    )


def admin_order_filters_keyboard(
    *,
    active_orders: int = 0,
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🆕 Новые",
                    callback_data=AdminOrderCallback(
                        action="filter_pending_review"
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔨 В работе",
                    callback_data=AdminOrderCallback(
                        action="filter_in_progress"
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="⏳ Ждут оплаты",
                    callback_data=AdminOrderCallback(
                        action="filter_awaiting_payment"
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="✅ Завершённые",
                    callback_data=AdminOrderCallback(
                        action="filter_completed"
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"Всего активных: {active_orders}",
                    callback_data="noop",
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ В админ-панель",
                    callback_data=AdminMenuCallback(
                        action="home"
                    ).pack(),
                )
            ],
        ]
    )


def admin_orders_list_keyboard(
    orders: Sequence[object],
    *,
    status_filter: str,
    page: int = 0,
    page_size: int = 8,
) -> InlineKeyboardMarkup:
    safe_page_size = max(1, page_size)
    total_pages = max(1, (len(orders) + safe_page_size - 1) // safe_page_size)
    current_page = max(0, min(page, total_pages - 1))
    start = current_page * safe_page_size
    visible_orders = orders[start : start + safe_page_size]

    rows: list[list[InlineKeyboardButton]] = []
    for order in visible_orders:
        order_id = int(getattr(order, "id"))
        category = str(getattr(order, "category_name", "Заказ"))
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"#{order_id} — {category}",
                    callback_data=AdminOrderCallback(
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
                    callback_data=AdminOrderCallback(
                        action=f"page_{status_filter}",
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
                    callback_data=AdminOrderCallback(
                        action=f"page_{status_filter}",
                        page=current_page + 1,
                    ).pack(),
                )
            )

        rows.append(pagination)

    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ К фильтрам",
                callback_data=AdminMenuCallback(
                    action="orders"
                ).pack(),
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_order_actions_keyboard(
    order_id: int,
    *,
    status: str,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []

    if status == "pending_review":
        rows.append(
            [
                InlineKeyboardButton(
                    text="🛠 Взять в работу",
                    callback_data=AdminOrderCallback(
                        action="accept",
                        order_id=order_id,
                    ).pack(),
                )
            ]
        )

    if status in {"pending_review", "in_progress"}:
        rows.append(
            [
                InlineKeyboardButton(
                    text="📤 Загрузить готовый файл и выставить цену",
                    callback_data=AdminOrderCallback(
                        action="set_result",
                        order_id=order_id,
                    ).pack(),
                )
            ]
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text="❌ Отклонить заказ",
                    callback_data=AdminOrderCallback(
                        action="reject",
                        order_id=order_id,
                    ).pack(),
                )
            ]
        )

    rows.append(
        [
            InlineKeyboardButton(
                text="💬 Написать клиенту",
                callback_data=AdminOrderCallback(
                    action="message_customer",
                    order_id=order_id,
                ).pack(),
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ К списку заказов",
                callback_data=AdminMenuCallback(
                    action="orders"
                ).pack(),
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_withdrawals_list_keyboard(
    requests: Sequence[object],
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []

    for request in requests:
        request_id = int(getattr(request, "id"))
        amount = getattr(request, "amount", "")
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"Заявка #{request_id} — {amount}",
                    callback_data=AdminWithdrawCallback(
                        action="open",
                        request_id=request_id,
                    ).pack(),
                )
            ]
        )

    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ В админ-панель",
                callback_data=AdminMenuCallback(
                    action="home"
                ).pack(),
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_withdrawal_actions_keyboard(
    request_id: int,
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Выплачено",
                    callback_data=AdminWithdrawCallback(
                        action="approve",
                        request_id=request_id,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ Отклонить и вернуть на баланс",
                    callback_data=AdminWithdrawCallback(
                        action="reject",
                        request_id=request_id,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ К заявкам",
                    callback_data=AdminMenuCallback(
                        action="withdrawals"
                    ).pack(),
                )
            ],
        ]
    )


def admin_user_search_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔍 Найти пользователя",
                    callback_data=AdminUserCallback(
                        action="search"
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ В админ-панель",
                    callback_data=AdminMenuCallback(
                        action="home"
                    ).pack(),
                )
            ],
        ]
    )


def admin_user_actions_keyboard(
    user_id: int,
    *,
    is_banned: bool,
) -> InlineKeyboardMarkup:
    ban_action = "unban" if is_banned else "ban"
    ban_label = "✅ Разбанить" if is_banned else "🚫 Забанить"

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="➕ Начислить баланс",
                    callback_data=AdminUserCallback(
                        action="credit",
                        user_id=user_id,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="➖ Списать баланс",
                    callback_data=AdminUserCallback(
                        action="debit",
                        user_id=user_id,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text=ban_label,
                    callback_data=AdminUserCallback(
                        action=ban_action,
                        user_id=user_id,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔍 Найти другого пользователя",
                    callback_data=AdminUserCallback(
                        action="search"
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ В админ-панель",
                    callback_data=AdminMenuCallback(
                        action="home"
                    ).pack(),
                )
            ],
        ]
    )


def admin_balance_adjustment_keyboard(
    user_id: int,
    *,
    add: bool,
) -> InlineKeyboardMarkup:
    action = "credit" if add else "debit"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data=AdminUserCallback(
                        action="open",
                        user_id=user_id,
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ К списку пользователей",
                    callback_data=AdminUserCallback(
                        action="search"
                    ).pack(),
                )
            ],
        ]
    )


def admin_broadcast_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📢 Создать рассылку",
                    callback_data=AdminBroadcastCallback(
                        action="start"
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ В админ-панель",
                    callback_data=AdminMenuCallback(
                        action="home"
                    ).pack(),
                )
            ],
        ]
    )


def admin_broadcast_confirmation_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Начать рассылку",
                    callback_data=AdminBroadcastCallback(
                        action="confirm"
                    ).pack(),
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data=AdminBroadcastCallback(
                        action="cancel"
                    ).pack(),
                )
            ],
        ]
    )


def admin_back_to_home_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="⬅️ В админ-панель",
                    callback_data=AdminMenuCallback(
                        action="home"
                    ).pack(),
                )
            ]
        ]
    )