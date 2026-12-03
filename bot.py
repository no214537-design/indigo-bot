import asyncio
import logging
import requests
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder
from apscheduler.schedulers.asyncio import AsyncIOScheduler

# ================= КОНФИГУРАЦИЯ =================
BOT_TOKEN = "9040170477:AAE_LroAlicxHWxFiG7lJ2FKExYxZnmk8kI"
INDIGO_LOGIN = "+375 (29) 627-42-65"
INDIGO_PASSWORD = "691154"
TARGET_CHAT_ID = None 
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
scheduler = AsyncIOScheduler()

@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    user_id = message.from_user.id
    logging.info(f"Ваш CHAT_ID: {user_id}")
    await message.answer(
        f"🎨 Привет! Я бот для записи в школу Indigo.\n"
        f"Твой Chat ID: `{user_id}`\n\n"
        f"Команды:\n"
        f"/schedule — посмотреть доступные уроки и записаться"
    )

@dp.message(Command("schedule"))
async def cmd_schedule(message: types.Message):
    await message.answer("🔄 Загружаю расписание с сайта...")
    
    if not client.auth():
        await message.answer("❌ Ошибка авторизации на сайте. Проверьте пароль.")
        return

    data = client.get_state()
    if not data:
        await message.answer("❌ Не удалось получить данные расписания.")
        return

    lessons = data.get("schedule") or data.get("lessons") or []
    if not lessons and isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, list) and len(v) > 0:
                lessons = v
                break

    if not lessons:
        await message.answer("📋 На данный момент занятий в расписании не найдено.")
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
    await callback.answer("Отправляю запрос на запись...")

    client.auth()
    success = client.book(lesson_id)

    if success:
        await callback.message.answer(f"🎉 **Успех!** Вы успешно записаны на занятие `{lesson_id}`!")
    else:
        await callback.message.answer(f"⚠️ Не удалось записаться на `{lesson_id}`. Возможно, закончились места.")

async def main():
    print("🤖 Бот запущен! Нажмите Ctrl+C для остановки.")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())