import os
import json
import copy
import asyncio
import logging
import requests
from datetime import datetime, timedelta
from aiohttp import web
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder

# ================= КОНФИГУРАЦИЯ =================
BOT_TOKEN = "9040170477:AAE_LroAlicxHWxFiG7lJ2FKExYxZnmk8kI"
INDIGO_LOGIN = "+375 (29) 627-42-65"
INDIGO_PASSWORD = "691154"  # Вставьте ваш пароль от indigominsk.online
SETTINGS_FILE = "user_settings.json"
# ================================================

logging.basicConfig(level=logging.INFO)

AVAILABLE_TOPICS = [
    "Масло", "Акварель", "Графика", "Акрил", 
    "Свободная тема", "Скетчинг", "Пастель", 
    "Анатомия", "Портрет", "Колористика", "Барельеф"
]

WEEKDAYS_FULL = [
    "ПОНЕДЕЛЬНИК", "ВТОРНИК", "СРЕДА", 
    "ЧЕТВЕРГ", "ПЯТНИЦА", "СУББОТА", "ВОСКРЕСЕНЬЕ"
]

def load_settings():
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"auto_book": True, "favorites": ["Масло", "Акварель", "Барельеф"], "chat_id": None}

def save_settings(settings):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logging.error(f"Save settings error: {e}")

user_settings = load_settings()
# Буфер для временного хранения настроек во время редактирования
edit_drafts = {}

class IndigoClient:
    BASE_URL = "https://indigominsk.online/api"

    def __init__(self, login: str, password: str):
        self.login = login
        self.password = password
        self.session = requests.Session()
        self.student_id = None
        self.last_error = ""
        self.is_authenticated = False
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "application/json, text/plain, */*",
            "x-kl-ajax-request": "Ajax_Request",
            "Referer": "https://indigominsk.online/",
        })

    def auth(self, force=False) -> bool:
        if self.is_authenticated and not force:
            return True

        url = f"{self.BASE_URL}/auth/login"
        payload = {"role": "student", "login": self.login, "password": self.password}
        try:
            res = self.session.post(url, json=payload, timeout=10)
            if res.status_code == 200:
                self.last_error = ""
                self.is_authenticated = True
                return True
            self.is_authenticated = False
            self.last_error = f"Код {res.status_code}: {res.text}"
            return False
        except Exception as e:
            self.is_authenticated = False
            self.last_error = f"Ошибка сети: {e}"
            return False

    def get_state(self):
        url = f"{self.BASE_URL}/state"
        try:
            res = self.session.get(url, timeout=10)
            if res.status_code == 200:
                data = res.json()
                students = data.get("state", {}).get("students", [])
                if students:
                    self.student_id = students[0].get("id")
                return data
            if res.status_code == 401:
                self.is_authenticated = False
            self.last_error = f"Ошибка state ({res.status_code}): {res.text}"
        except Exception as e:
            self.last_error = f"Ошибка сети state: {e}"
        return None

    def book(self, lesson_id: str):
        url = f"{self.BASE_URL}/bookings"
        try:
            res = self.session.post(url, json={"lessonId": lesson_id}, timeout=10)
            if res.status_code == 401:
                self.is_authenticated = False
            return res.status_code in [200, 201]
        except Exception as e:
            logging.error(f"Booking error: {e}")
            return False

    def cancel(self, lesson_id: str):
        url = f"{self.BASE_URL}/bookings?lessonId={lesson_id}"
        try:
            res = self.session.delete(url, timeout=10)
            if res.status_code == 401:
                self.is_authenticated = False
            return res.status_code in [200, 204]
        except Exception as e:
            logging.error(f"Cancel error: {e}")
            return False

client = IndigoClient(INDIGO_LOGIN, INDIGO_PASSWORD)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# --- КЛАВИАТУРА И КОМАНДЫ ---

@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    user_settings["chat_id"] = message.chat.id
    save_settings(user_settings)
    
    keyboard = types.ReplyKeyboardMarkup(
        keyboard=[
            [types.KeyboardButton(text="📅 Сегодня"), types.KeyboardButton(text="🌅 Завтра")],
            [types.KeyboardButton(text="🗓 На неделю"), types.KeyboardButton(text="🎨 Мои записи")],
            [types.KeyboardButton(text="⚙️ Настройки автозаписи")]
        ],
        resize_keyboard=True
    )
    await message.answer(
        "👋 **Бот Indigo готов к работе!**\n\n"
        "Выберите нужное действие на кнопках внизу:\n"
        "• **📅 Сегодня** / **🌅 Завтра** — расписание на конкретный день\n"
        "• **🗓 На неделю** — общее расписание по дням\n"
        "• **🎨 Мои записи** — активные бронирования\n"
        "• **⚙️ Настройки автозаписи** — выбор приоритетных уроков",
        reply_markup=keyboard,
        parse_mode="Markdown"
    )

@dp.message(F.text == "📅 Сегодня")
@dp.message(Command("today"))
async def cmd_today(message: types.Message):
    await show_unified_schedule(message, offset_days=0, days_count=1, title="Расписание на сегодня")

@dp.message(F.text == "🌅 Завтра")
@dp.message(Command("tomorrow"))
async def cmd_tomorrow(message: types.Message):
    await show_unified_schedule(message, offset_days=1, days_count=1, title="Расписание на завтра")

@dp.message(F.text == "🗓 На неделю")
@dp.message(Command("week"))
async def cmd_week(message: types.Message):
    await show_unified_schedule(message, offset_days=0, days_count=7, title="Расписание на неделю")

async def show_unified_schedule(message: types.Message, offset_days=0, days_count=7, title="Расписание"):
    wait_msg = await message.answer("🔄 Загружаю актуальное расписание...")
    
    if not client.auth():
        await wait_msg.edit_text(f"❌ Ошибка входа в кабинет:\n`{client.last_error}`", parse_mode="Markdown")
        return

    data = client.get_state()
    if not data or "state" not in data or "lessons" not in data["state"]:
        await wait_msg.edit_text(f"❌ Не удалось получить список уроков:\n`{client.last_error}`", parse_mode="Markdown")
        return

    all_lessons = data["state"]["lessons"]
    bookings = data["state"].get("bookings", [])
    my_student_id = client.student_id

    # Уроки, на которые пользователь уже записан
    my_booked_lesson_ids = {
        b.get("lessonId") for b in bookings 
        if b.get("studentId") == my_student_id and b.get("status") == "booked"
    }

    now = datetime.now()
    start_date = (now + timedelta(days=offset_days)).strftime("%Y-%m-%d")
    end_date = (now + timedelta(days=offset_days + days_count - 1)).strftime("%Y-%m-%d")

    lessons = [
        l for l in all_lessons 
        if start_date <= l.get("date", "") <= end_date and l.get("bookingStatus") == "open"
    ]
    lessons.sort(key=lambda x: (x.get("date", ""), x.get("start", "")))

    if not lessons:
        await wait_msg.edit_text(f"📋 {title}: уроков не найдено (или запись еще закрыта).")
        return

    builder = InlineKeyboardBuilder()
    text_lines = [f"📋 **{title.upper()}**\n"]

    current_date = ""
    for l in lessons:
        lesson_date = l.get("date", "")
        lesson_id = l.get("id")
        title_name = l.get("title", "Занятие")
        start = l.get("start", "")
        end = l.get("end", "")
        cap = l.get("capacity", 0)
        res = l.get("reservedPlaces", 0)
        free = max(0, cap - res)

        # Крупный заголовок дня недели
        if lesson_date != current_date:
            current_date = lesson_date
            dt = datetime.strptime(lesson_date, "%Y-%m-%d")
            weekday_name = WEEKDAYS_FULL[dt.weekday()]
            d_fmt = dt.strftime("%d.%m")
            text_lin
