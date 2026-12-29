import asyncio
import os

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand
from dotenv import load_dotenv

from bot.handlers import router


async def main():
    load_dotenv()
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("Укажи BOT_TOKEN в .env или в окружении процесса.")
    async with Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML)) as bot:
        await bot.get_me()
        if (await bot.get_webhook_info()).url:
            raise SystemExit("Для бота уже настроен webhook. Polling не запущен.")
        await bot.set_my_commands([
            BotCommand(command="start", description="Открыть меню"),
            BotCommand(command="help", description="Как отправить ссылку"),
        ])
        dp = Dispatcher()
        dp.include_router(router)
        await dp.start_polling(bot, close_bot_session=False)


if __name__ == "__main__":
    asyncio.run(main())
