from aiogram.fsm.state import State, StatesGroup


class DepositStates(StatesGroup):
    waiting_for_amount = State()


class CustomOrderStates(StatesGroup):
    waiting_for_category = State()
    waiting_for_custom_category = State()
    waiting_for_description = State()
    waiting_for_attachment = State()
    confirming_submission = State()


class ManualPaymentStates(StatesGroup):
    waiting_for_receipt = State()


class WithdrawStates(StatesGroup):
    waiting_for_amount = State()
    waiting_for_requisites = State()
    confirming_request = State()