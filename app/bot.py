import asyncio, logging
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message, WebAppInfo, ReplyKeyboardMarkup, KeyboardButton, MenuButtonWebApp
from app.core.config import settings

async def main():
    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN must be configured")
    bot=Bot(settings.telegram_bot_token)
    # Persistent Mini App launcher in the Telegram chat menu.
    await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="NexoRun", web_app=WebAppInfo(url=settings.webapp_url)))
    dp=Dispatcher()
    @dp.message(CommandStart())
    async def start(message:Message):
        kb=ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="🚀 Open NexoRun",web_app=WebAppInfo(url=settings.webapp_url))]],resize_keyboard=True)
        await message.answer("Welcome to NexoRun. Open the Mini App to manage your cloud projects, GitHub deployments and Linux terminals.",reply_markup=kb)
    @dp.message(F.text=="/help")
    async def help_message(message:Message):
        await message.answer(f"NexoRun support: {settings.support_username}")
    try: await dp.start_polling(bot)
    finally: await bot.session.close()

if __name__=="__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
