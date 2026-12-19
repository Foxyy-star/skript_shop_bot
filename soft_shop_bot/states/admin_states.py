from aiogram.fsm.state import State, StatesGroup


class AddCategoryStates(StatesGroup):
    waiting_for_name = State()


class AddProductStates(StatesGroup):
    waiting_for_category = State()
    waiting_for_title = State()
    waiting_for_description = State()
    waiting_for_price = State()
    waiting_for_preview = State()
    waiting_for_file = State()
    confirming_publication = State()


class ManageProductStates(StatesGroup):
    waiting_for_new_price = State()
    waiting_for_new_file = State()


class CustomOrderAdminStates(StatesGroup):
    waiting_for_price = State()
    waiting_for_result_file = State()
    confirming_result = State()
    waiting_for_rejection_reason = State()
    waiting_for_customer_message = State()


class WithdrawAdminStates(StatesGroup):
    waiting_for_rejection_reason = State()


class UserAdminStates(StatesGroup):
    waiting_for_search_query = State()
    waiting_for_adjustment_amount = State()


class BroadcastStates(StatesGroup):
    waiting_for_message = State()
    confirming_broadcast = State()