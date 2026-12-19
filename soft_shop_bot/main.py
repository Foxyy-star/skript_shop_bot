import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from config import settings
from database.engine import close_db, init_db
from handlers import admin, balance, catalog, custom_order, my_purchases, start
from middlewares.user_check import UserCheckMiddleware
from services.cryptopay import CryptoPayService


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


async def main() -> None:
    await init_db()

    bot = Bot(
        token=settings.BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dispatcher = Dispatcher(storage=MemoryStorage())

    user_check_middleware = UserCheckMiddleware()
    dispatcher.message.outer_middleware(user_check_middleware)
    dispatcher.callback_query.outer_middleware(user_check_middleware)

    dispatcher.include_routers(
        start.router,
        catalog.router,
        custom_order.router,
        balance.router,
        my_purchases.router,
        admin.router,
    )

    cryptopay = CryptoPayService(bot=bot, check_interval=10.0)
    dispatcher["cryptopay"] = cryptopay
    cryptopay.start_worker()

    try:
        await dispatcher.start_polling(
            bot,
            allowed_updates=dispatcher.resolve_used_update_types(),
        )
    finally:
        await cryptopay.close()
        await bot.session.close()
        await close_db()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Бот остановлен")