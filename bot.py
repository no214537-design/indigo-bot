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
INDIGO_PASSWORD = "691154"  # Вставьте ваш пароль от indigominsk.online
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
    return {"auto_book": True, "favorites": ["Масло", "Акварель", "Барельеф"], "chat_id": None}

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

WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]

# --- КОМАНДЫ ---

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
        "👋 **Бот школы рисования Indigo готов!**\n\n"
        "Выберите действие на кнопках внизу:\n"
        "• **📅 Сегодня** — расписание на день\n"
        "• **🗓 На неделю** — общее расписание (одним списком)\n"
        "• **🎨 Мои записи** — где вы записаны сейчас\n"
        "• **⚙️ Настройки автозаписи** — выбор приоритетных уроков",
        reply_markup=keyboard,
        parse_mode="Markdown"
    )

@dp.message(F.text == "📅 Сегодня")
@dp.message(Command("today"))
async def cmd_today(message: types.Message):
    await show_unified_schedule(message, days_count=0, title="Расписание на сегодня")

@dp.message(F.text == "🗓 На неделю")
@dp.message(Command("week"))
async def cmd_week(message: types.Message):
    await show_unified_schedule(message, days_count=7, title="Расписание на 7 дней")

async def show_unified_schedule(message: types.Message, days_count=7, title="Расписание"):
    wait_msg = await message.answer("🔄 Загружаю и формирую расписание...")
    
    if not client.auth():
        await wait_msg.edit_text(f"❌ Ошибка входа:\n`{client.last_error}`", parse_mode="Markdown")
        return

    data = client.get_state()
    if not data or "state" not in data or "lessons" not in data["state"]:
        await wait_msg.edit_text(f"❌ Не удалось получить уроки:\n`{client.last_error}`", parse_mode="Markdown")
        return

    all_lessons = data["state"]["lessons"]
    bookings = data["state"].get("bookings", [])
    my_student_id = client.student_id

    # Множество ID уроков, на которые пользователь уже записан
    my_booked_lesson_ids = {
        b.get("lessonId") for b in bookings 
        if b.get("studentId") == my_student_id and b.get("status") == "booked"
    }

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
        await wait_msg.edit_text(f"📋 {title}: занятий на этот период нет или запись еще закрыта.")
        return

    builder = InlineKeyboardBuilder()
    text_lines = [f"📋 **{title.upper()}**\n"]

    current_date = ""
    for l in lessons:
        lesson_date = l.get("date", "")
        lesson_id = l.get("id")
        title_name = l.get("title", "Занятие")
        start = l.get("start", "")
        cap = l.get("capacity", 0)
        res = l.get("reservedPlaces", 0)
        free = max(0, cap - res)

        # Разделитель дней
        if lesson_date != current_date:
            current_date = lesson_date
            dt = datetime.strptime(lesson_date, "%Y-%m-%d")
            weekday = WEEKDAYS[dt.weekday()]
            d_fmt = dt.strftime("%d.%m")
            text_lines.append(f"\n📆 **{weekday}, {d_fmt}**")

        # Проверяем, записан ли пользователь
        if lesson_id in my_booked_lesson_ids:
            text_lines.append(f"  🟢 `{start}` — **{title_name}** `[ВЫ ЗАПИСАНЫ]`")
            # Кнопка для отмены
            short_day = datetime.strptime(lesson_date, "%Y-%m-%d").strftime("%d.%m")
            builder.button(text=f"❌ Отменить {short_day} {start}", callback_data=f"cancel:{lesson_id}")
        elif free > 0:
            text_lines.append(f"  ▫️ `{start}` — **{title_name}** _(свободно {free}/{cap})_")
            # Кнопка для записи
            short_day = datetime.strptime(lesson_date, "%Y-%m-%d").strftime("%d.%m")
            builder.button(text=f"✍️ {short_day} {start} {title_name[:7]}", callback_data=f"book:{lesson_id}")
        else:
            text_lines.append(f"  🔒 `{start}` — ~{title_name}~ _(мест нет)_")

    builder.adjust(2) # Кнопки по 2 в ряд
    
    final_text = "\n".join(text_lines)
    
    # Telegram разрешает до 4096 символов в одном сообщении
    if len(final_text) > 4000:
        await wait_msg.delete()
        await message.answer(final_text[:4000], parse_mode="Markdown")
        await message.answer(final_text[4000:], reply_markup=builder.as_markup(), parse_mode="Markdown")
    else:
        await wait_msg.edit_text(final_text, reply_markup=builder.as_markup(), parse_mode="Markdown")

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

    builder = InlineKeyboardBuilder()
    text = "🎨 **Ваши активные записи:**\n\n"
    for b in active_bookings:
        l_id = b.get("lessonId")
        lesson = lessons_dict.get(l_id, {})
        name = lesson.get("title", "Занятие")
        date = lesson.get("date", "")
        time = lesson.get("start", "")
        text += f"• **{name}** — `{date}` в `{time}`\n"
        builder.button(text=f"❌ Отменить {date[5:]} {time}", callback_data=f"cancel:{l_id}")

    builder.adjust(1)
    await message.answer(text, reply_markup=builder.as_markup(), parse_mode="Markdown")

@dp.callback_query(F.data.startswith("book:"))
async def process_manual_book(callback: types.CallbackQuery):
    lesson_id = callback.data.split(":")[1]
    await callback.answer("Бронирую...")
    client.auth()
    if client.book(lesson_id):
        await callback.message.reply(f"🎉 **УСПЕХ!**\nВы записаны на занятие `{lesson_id}`!")
    else:
        await callback.message.reply(f"⚠️ Не удалось записаться на `{lesson_id}`. Возможно, места закончились.")

@dp.callback_query(F.data.startswith("cancel:"))
async def process_manual_cancel(callback: types.CallbackQuery):
    lesson_id = callback.data.split(":")[1]
    await callback.answer("Отменяю...")
    client.auth()
    if client.cancel(lesson_id):
        await callback.message.reply(f"🗑 Запись на `{lesson_id}` успешно отменена.")
    else:
        await callback.message.reply(f"⚠️ Не удалось отменить запись.")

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
        "Нажимайте на предметы, чтобы бот охотился за ними при открытии слотов.",
        reply_markup=builder.as_markup(),
        parse_mode="Markdown"
    )

@dp.callback_query(F.data == "toggle_autobook")
async def toggle_autobook(callback: types.CallbackQuery):
    user_settings["auto_book"] = not user_settings.get("auto_book", True)
    save_settings(user_settings)
    await callback.answer()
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
    await callback.answer()
    await callback.message.delete()
    await cmd_settings(callback.message)

# --- ФОНОВЫЙ АВТОСНАЙПЕР (КАЖДЫЕ 5 МИНУТ) ---

async def sniper_loop():
    while True:
        try:
            await asyncio.sleep(300)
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
                                        f"Вы автоматически записаны на: **{title}**\n"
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
    print("🤖 Бот запущен со сводным расписанием!")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
