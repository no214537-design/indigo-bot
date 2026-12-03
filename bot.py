import os
import asyncio
import logging
import requests
from aiohttp import web
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder

# ================= КОНФИГУРАЦИЯ =================
BOT_TOKEN = "9040170477:AAE_LroAlicxHWxFiG7lJ2FKExYxZnmk8kI"
INDIGO_LOGIN = "+375 (29) 627-42-65"
INDIGO_PASSWORD = "691154"
# ================================================

logging.basicConfig(level=logging.INFO)

class IndigoClient:
    BASE_URL = "https://indigominsk.online/api"

    def __init__(self, login: str, password: str):
        self.login = login
        self.password = password
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "application/json, text/plain, */*",
            "x-kl-ajax-request": "Ajax_Request",
            "Referer": "https://indigominsk.online/",
        })

    def auth(self) -> bool:
        url = f"{self.BASE_URL}/auth/login"
        payload = {"role": "student", "login": self.login, "password": self.password}
        try:
            res = self.session.post(url, json=payload, timeout=10)
            return res.status_code == 200
        except Exception as e:
            logging.error(f"Auth error: {e}")
            return False

    def get_state(self):
        url = f"{self.BASE_URL}/state"
        try:
            res = self.session.get(url, timeout=10)
            if res.status_code == 200:
                return res.json()
        except Exception as e:
            logging.error(f"Get state error: {e}")
        return None

    def book(self, lesson_id: str):
        url = f"{self.BASE_URL}/bookings"
        try:
            res = self.session.post(url, json={"lessonId": lesson_id}, timeout=10)
            return res.status_code in [200, 201]
        except Exception as e:
            logging.error(f"Booking error: {e}")
            return False

client = IndigoClient(INDIGO_LOGIN, INDIGO_PASSWORD)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    await message.answer(
        f"🎨 Бот работает на бесплатном сервере 24/7!\n\n"
        f"Напиши /schedule чтобы увидеть расписание и записаться."
    )

@dp.message(Command("schedule"))
async def cmd_schedule(message: types.Message):
    await message.answer("🔄 Загружаю расписание с сайта...")
    if not client.auth():
        await message.answer("❌ Ошибка авторизации на сайте.")
        return

    data = client.get_state()
    if not data:
        await message.answer("❌ Не удалось получить расписание.")
        return

    lessons = data.get("schedule") or data.get("lessons") or []
    if not lessons and isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, list) and len(v) > 0:
                lessons = v
                break

    if not lessons:
        await message.answer("📋 Занятий в расписании пока нет.")
        return

    builder = InlineKeyboardBuilder()
    text = "📅 **Доступные уроки:**\n\n"

    for lesson in lessons[:10]:
        lesson_id = lesson.get("id") or lesson.get("_id") or lesson.get("lessonId")
        name = lesson.get("title") or lesson.get("name") or "Урок"
        date = lesson.get("date") or lesson.get("start") or ""

        if lesson_id:
            text += f"🔹 {name} ({date})\n"
            builder.button(text=f"Записаться: {date[:10]}", callback_data=f"book:{lesson_id}")

    builder.adjust(1)
    await message.answer(text, reply_markup=builder.as_markup())

@dp.callback_query(F.data.startswith("book:"))
async def process_booking(callback: types.CallbackQuery):
    lesson_id = callback.data.split(":")[1]
    await callback.answer("Записываю...")
    client.auth()
    if client.book(lesson_id):
        await callback.message.answer(f"🎉 **Успех!** Записаны на `{lesson_id}`!")
    else:
        await callback.message.answer(f"⚠️ Не удалось записаться на `{lesson_id}`.")

# Пустышка-сервер, чтобы Render дал бесплатный тариф
async def handle_ping(request):
    return web.Response(text="Bot is running!")

async def start_web_server():
    app = web.Application()
    app.router.add_get("/", handle_ping)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 8080))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()

async def main():
    await start_web_server()
    print("🤖 Бот запущен!")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
