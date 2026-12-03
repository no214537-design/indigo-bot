import os
import json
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
INDIGO_PASSWORD = "ВАШ_НОВЫЙ_ПАРОЛЬ"  # Вставьте сюда ваш актуальный пароль
SETTINGS_FILE = "user_settings.json"
# ================================================

logging.basicConfig(level=logging.INFO)

AVAILABLE_TOPICS = [
    "Масло", "Акварель", "Графика", "Акрил", 
    "Свободная тема", "Скетчинг", "Пастель", 
    "Анатомия", "Портрет", "Колористика", "Барельеф"
]

def load_settings():
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"auto_book": True, "favorites": ["Масло", "Акварель"], "chat_id": None}

def save_settings(settings):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logging.error(f"Save settings error: {e}")

user_settings = load_settings()

class IndigoClient:
    BASE_URL = "https://indigominsk.online/api"

    def __init__(self, login: str, password: str):
        self.login = login
        self.password = password
        self.session = requests.Session()
        self.student_id = None
        self.last_error = ""
        self.is_authenticated = False  # Флаг: вошли ли мы уже
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "application/json, text/plain, */*",
            "x-kl-ajax-request": "Ajax_Request",
            "Referer": "https://indigominsk.online/",
        })

    def auth(self, force=False) -> bool:
        # Если мы уже вошли, не спамим сервер повторным входом!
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
                self.is_authenticated = False  # Сессия устарела, надо войти снова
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

client = IndigoClient(INDIGO_LOGIN, INDIGO_PASSWORD)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]

# --- ОБРАБОТЧИКИ КОМАНД ---

@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    user_settings["chat_id"] = message.chat.id
    save_settings(user_settings)
    
    keyboard = types.ReplyKeyboardMarkup(
        keyboard=[
            [types.KeyboardButton(text="📅 Сегодня"), types.KeyboardButton(text="🗓 На неделю")],
            [types.KeyboardButton(text="🎨 Мои записи"), types.KeyboardButton(text="⚙️ Настройки автозаписи")]
        ],
        resize_keyboard=True
    )
    await message.answer(
        "👋 **Бот Indigo готов к работе!**\n\n"
        "Пользуйтесь кнопками внизу экрана:\n"
        "• **📅 Сегодня** — занятия на сегодня\n"
        "• **🗓 На неделю** — расписание на 7 дней вперед\n"
        "• **🎨 Мои записи** — ваши активные бронирования\n"
        "• **⚙️ Настройки автозаписи** — выбрать любимые уроки",
        reply_markup=keyboard,
        parse_mode="Markdown"
    )

@dp.message(F.text == "📅 Сегодня")
@dp.message(Command("today"))
async def cmd_today(message: types.Message):
    await show_schedule(message, days_count=0, title="Расписание на сегодня")

@dp.message(F.text == "🗓 На неделю")
@dp.message(Command("week"))
async def cmd_week(message: types.Message):
    await show_schedule(message, days_count=7, title="Расписание на неделю")

async def show_schedule(message: types.Message, days_count=7, title="Расписание"):
    await message.answer("🔄 Загружаю актуальное расписание...")
    
    if not client.auth():
        await message.answer(f"❌ Ошибка входа в кабинет:\n`{client.last_error}`", parse_mode="Markdown")
        return

    data = client.get_state()
    if not data or "state" not in data or "lessons" not in data["state"]:
        await message.answer(f"❌ Не удалось получить список уроков:\n`{client.last_error}`", parse_mode="Markdown")
        return

    all_lessons = data["state"]["lessons"]
    now = datetime.now()
    start_date = now.strftime("%Y-%m-%d")
    end_date = (now + timedelta(days=days_count)).strftime("%Y-%m-%d")

    # Фильтруем открытые уроки в нужном диапазоне дат
    lessons = [
        l for l in all_lessons 
        if start_date <= l.get("date", "") <= end_date and l.get("bookingStatus") == "open"
    ]
    lessons.sort(key=lambda x: (x.get("date", ""), x.get("start", "")))

    if not lessons:
        await message.answer(f"📋 На выбранный период ({title.lower()}) свободных мест нет или запись закрыта.")
        return

    current_date = ""
    for lesson in lessons[:25]:
        lesson_date = lesson.get("date", "")
        if lesson_date != current_date:
            current_date = lesson_date
            dt = datetime.strptime(lesson_date, "%Y-%m-%d")
            weekday = WEEKDAYS[dt.weekday()]
            await message.answer(f"📆 **{weekday}, {lesson_date}**", parse_mode="Markdown")

        lesson_id = lesson.get("id")
        name = lesson.get("title", "Урок")
        start = lesson.get("start", "")
        end = lesson.get("end", "")
        cap = lesson.get("capacity", 0)
        res = lesson.get("reservedPlaces", 0)
        free = max(0, cap - res)

        builder = InlineKeyboardBuilder()
        builder.button(text="Записаться", callback_data=f"book:{lesson_id}")

        text = f"🔹 **{name}**\n⏰ {start} - {end} | Свободно: {free} из {cap}"
        await message.answer(text, reply_markup=builder.as_markup(), parse_mode="Markdown")

@dp.message(F.text == "🎨 Мои записи")
@dp.message(Command("my"))
async def cmd_my(message: types.Message):
    if not client.auth():
        await message.answer(f"❌ Ошибка входа:\n`{client.last_error}`", parse_mode="Markdown")
        return

    data = client.get_state()
    if not data:
        await message.answer("❌ Ошибка получения данных.")
        return

    my_student_id = client.student_id
    bookings = data.get("state", {}).get("bookings", [])
    lessons_dict = {l["id"]: l for l in data.get("state", {}).get("lessons", [])}

    active_bookings = [
        b for b in bookings 
        if b.get("studentId") == my_student_id and b.get("status") == "booked"
    ]

    if not active_bookings:
        await message.answer("ℹ️ У вас сейчас нет активных записей.")
        return

    text = "🎨 **Ваши текущие записи:**\n\n"
    for b in active_bookings:
        lesson = lessons_dict.get(b.get("lessonId"), {})
        name = lesson.get("title", "Занятие")
        date = lesson.get("date", "")
        time = lesson.get("start", "")
        text += f"• **{name}** — {date} в {time}\n"

    await message.answer(text, parse_mode="Markdown")

# --- НАСТРОЙКИ АВТОЗАПИСИ ---

@dp.message(F.text == "⚙️ Настройки автозаписи")
@dp.message(Command("settings"))
async def cmd_settings(message: types.Message):
    builder = InlineKeyboardBuilder()

    status_icon = "✅ ВКЛЮЧЕНА" if user_settings.get("auto_book") else "❌ ВЫКЛЮЧЕНА"
    builder.button(text=f"Автозапись: {status_icon}", callback_data="toggle_autobook")

    favorites = user_settings.get("favorites", [])
    for topic in AVAILABLE_TOPICS:
        icon = "✅" if topic in favorites else "▫️"
        builder.button(text=f"{icon} {topic}", callback_data=f"fav:{topic}")

    builder.adjust(1, 2)
    await message.answer(
        "⚙️ **Настройки автозаписи:**\n\n"
        "Нажимайте на кнопки, чтобы добавить или убрать предмет из автозаписи.\n"
        "Бот постоянно проверяет сайт и сразу запишет вас, как только появится место!",
        reply_markup=builder.as_markup(),
        parse_mode="Markdown"
    )

@dp.callback_query(F.data == "toggle_autobook")
async def toggle_autobook(callback: types.CallbackQuery):
    user_settings["auto_book"] = not user_settings.get("auto_book", True)
    save_settings(user_settings)
    await callback.answer("Режим изменен!")
    await callback.message.delete()
    await cmd_settings(callback.message)

@dp.callback_query(F.data.startswith("fav:"))
async def toggle_favorite(callback: types.CallbackQuery):
    topic = callback.data.split(":")[1]
    favs = user_settings.setdefault("favorites", [])
    if topic in favs:
        favs.remove(topic)
    else:
        favs.append(topic)
    save_settings(user_settings)
    await callback.answer(f"{topic}: обновлено")
    await callback.message.delete()
    await cmd_settings(callback.message)

@dp.callback_query(F.data.startswith("book:"))
async def manual_book(callback: types.CallbackQuery):
    lesson_id = callback.data.split(":")[1]
    await callback.answer("Бронирую...")
    client.auth()
    if client.book(lesson_id):
        await callback.message.reply(f"🎉 **УСПЕХ!**\nВы успешно записаны на занятие `{lesson_id}`!")
    else:
        await callback.message.reply(f"⚠️ Не удалось записаться на `{lesson_id}`. Возможно, уже закончились места.")

# --- АВТОСНАЙПЕР (ФОНОВАЯ ПРОВЕРКА КАЖДЫЕ 5 МИНУТ) ---

async def sniper_loop():
    while True:
        try:
            await asyncio.sleep(300) # проверка каждые 5 минут
            if not user_settings.get("auto_book") or not user_settings.get("favorites"):
                continue

            chat_id = user_settings.get("chat_id")
            if not chat_id:
                continue

            if not client.auth():
                continue

            data = client.get_state()
            if not data:
                continue

            all_lessons = data.get("state", {}).get("lessons", [])
            my_id = client.student_id
            bookings = data.get("state", {}).get("bookings", [])
            already_booked_ids = {
                b.get("lessonId") for b in bookings 
                if b.get("studentId") == my_id and b.get("status") == "booked"
            }

            now_str = datetime.now().strftime("%Y-%m-%d")
            favorites = user_settings.get("favorites", [])

            for lesson in all_lessons:
                if lesson.get("date", "") >= now_str and lesson.get("bookingStatus") == "open":
                    title = lesson.get("title", "")
                    lesson_id = lesson.get("id")

                    if any(fav.lower() in title.lower() for fav in favorites):
                        if lesson_id not in already_booked_ids:
                            free = lesson.get("capacity", 0) - lesson.get("reservedPlaces", 0)
                            if free > 0:
                                if client.book(lesson_id):
                                    already_booked_ids.add(lesson_id)
                                    await bot.send_message(
                                        chat_id,
                                        f"🎯 **АВТОЗАПИСЬ СРАБОТАЛА!**\n\n"
                                        f"Успешно записал вас на: **{title}**\n"
                                        f"📅 Дата: `{lesson.get('date')}`\n"
                                        f"⏰ Время: {lesson.get('start')} - {lesson.get('end')}",
                                        parse_mode="Markdown"
                                    )
        except Exception as e:
            logging.error(f"Sniper loop error: {e}")

# Пустышка веб-сервер для бесплатного тарифа Render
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
    asyncio.create_task(sniper_loop())
    print("🤖 Бот запущен!")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
