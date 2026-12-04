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
# Бот сначала проверяет настройки Render (Environment), а если их нет — берет значения по умолчанию
BOT_TOKEN = os.environ.get("BOT_TOKEN", "9040170477:AAE_LroAlicxHWxFiG7lJ2FKExYxZnmk8kI")
INDIGO_LOGIN = os.environ.get("INDIGO_LOGIN", "+375 (29) 627-42-65")
INDIGO_PASSWORD = os.environ.get("INDIGO_PASSWORD", "691154")  # Вставьте актуальный пароль
SETTINGS_FILE = "user_settings.json"
# ================================================

logging.basicConfig(level=logging.INFO)

AVAILABLE_TOPICS = [
    "Масло", "Акварель", "Графика", "Акрил", 
    "Свободная тема", "Скетчинг", "Пастель", 
    "Анатомия", "Портрет", "Колористика", "Барельеф"
]

TIME_FILTERS = {
    "all": "✨ Любое время",
    "morning": "🌅 Утро (10-12)",
    "day": "☀️ День (12-17)",
    "evening": "🌙 Вечер (17-21)"
}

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
    return {
        "auto_book": True,
        "favorites": ["Масло", "Барельеф"],
        "time_pref": "all",
        "max_per_day": 1,
        "chat_id": None
    }

def save_settings(settings):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logging.error(f"Save settings error: {e}")

user_settings = load_settings()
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

# --- ОСНОВНЫЕ КОМАНДЫ ---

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
        "👋 **Бот школы рисования Indigo активирован!**\n\n"
        "• **📅 Сегодня** / **🌅 Завтра** — слоты на выбранный день\n"
        "• **🗓 На неделю** — общее расписание по дням\n"
        "• **🎨 Мои записи** — ваши активные уроки (с кнопками отмены)\n"
        "• **⚙️ Настройки автозаписи** — любимые уроки и удобное время",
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
    wait_msg = await message.answer("🔄 Загружаю и форматирую слоты...")
    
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
        await wait_msg.edit_text(f"📋 {title}: доступных открытых уроков не найдено.")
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

        if lesson_date != current_date:
            current_date = lesson_date
            dt = datetime.strptime(lesson_date, "%Y-%m-%d")
            weekday_name = WEEKDAYS_FULL[dt.weekday()]
            d_fmt = dt.strftime("%d.%m")
            text_lines.append(f"\n━━━━━━━━━━━━━━━━━━━━\n📍 **{weekday_name}, {d_fmt}**\n━━━━━━━━━━━━━━━━━━━━")

        short_d = datetime.strptime(lesson_date, "%Y-%m-%d").strftime("%d.%m")

        if lesson_id in my_booked_lesson_ids:
            text_lines.append(f"  🟢 `{start}-{end}` — **{title_name}** `[ВЫ ЗАПИСАНЫ]`")
            builder.button(text=f"❌ Отменить {short_d} {start}", callback_data=f"cancel:{lesson_id}")
        elif free > 0:
            text_lines.append(f"  ▫️ `{start}-{end}` — **{title_name}** _(свободно {free}/{cap})_")
            builder.button(text=f"✍️ {short_d} {start} {title_name[:7]}", callback_data=f"book:{lesson_id}")
        else:
            text_lines.append(f"  🔒 `{start}-{end}` — ~{title_name}~ _(мест нет)_")

    builder.adjust(2)
    final_text = "\n".join(text_lines)
    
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
    await callback.answer("Бронирую слот...")
    client.auth()
    if client.book(lesson_id):
        await callback.message.reply(f"🎉 **УСПЕХ!**\nВы записаны на `{lesson_id}`!")
    else:
        await callback.message.reply(f"⚠️ Не удалось записаться на `{lesson_id}`.")

@dp.callback_query(F.data.startswith("cancel:"))
async def process_manual_cancel(callback: types.CallbackQuery):
    lesson_id = callback.data.split(":")[1]
    await callback.answer("Отменяю...")
    client.auth()
    if client.cancel(lesson_id):
        await callback.message.reply(f"🗑 Запись на `{lesson_id}` успешно отменена.")
    else:
        await callback.message.reply(f"⚠️ Не удалось отменить запись.")

# --- УПРАВЛЕНИЕ НАСТРОЙКАМИ (С ПОДТВЕРЖДЕНИЕМ И ВРЕМЕНЕМ) ---

@dp.message(F.text == "⚙️ Настройки автозаписи")
@dp.message(Command("settings"))
async def cmd_settings(message: types.Message):
    user_id = message.from_user.id
    edit_drafts.pop(user_id, None)

    status = "✅ ВКЛЮЧЕНА" if user_settings.get("auto_book") else "❌ ВЫКЛЮЧЕНА"
    favs = user_settings.get("favorites", [])
    favs_str = ", ".join(favs) if favs else "Ничего не выбрано"
    time_str = TIME_FILTERS.get(user_settings.get("time_pref", "all"), "Любое")

    text = (
        "⚙️ **ТЕКУЩИЕ НАСТРОЙКИ АВТОЗАПИСИ:**\n\n"
        f"• Режим автозаписи: **{status}**\n"
        f"• Время занятий: **{time_str}**\n"
        f"• Лимит: **не более 1 урока в день**\n"
        f"• Отслеживаемые предметы:\n👉 _{favs_str}_\n\n"
        "Чтобы изменить выбор, нажмите **«✏️ Редактировать»**."
    )

    builder = InlineKeyboardBuilder()
    builder.button(text="✏️ Редактировать", callback_data="settings:start_edit")
    await message.answer(text, reply_markup=builder.as_markup(), parse_mode="Markdown")

@dp.callback_query(F.data == "settings:start_edit")
async def start_edit_settings(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    edit_drafts[user_id] = copy.deepcopy(user_settings)
    await render_edit_menu(callback.message, user_id, is_edit=True)
    await callback.answer()

async def render_edit_menu(message: types.Message, user_id: int, is_edit=False):
    draft = edit_drafts.get(user_id, user_settings)
    builder = InlineKeyboardBuilder()

    status_icon = "✅ ВКЛЮЧЕНА" if draft.get("auto_book") else "❌ ВЫКЛЮЧЕНА"
    builder.button(text=f"Автозапись: {status_icon}", callback_data="draft:toggle_auto")

    # Переключатель времени
    current_time_pref = draft.get("time_pref", "all")
    for key, name in TIME_FILTERS.items():
        icon = "🔘" if key == current_time_pref else "⚪️"
        builder.button(text=f"{icon} {name}", callback_data=f"draft:time:{key}")

    # Предметы
    favs = draft.get("favorites", [])
    for topic in AVAILABLE_TOPICS:
        icon = "✅" if topic in favs else "▫️"
        builder.button(text=f"{icon} {topic}", callback_data=f"draft:fav:{topic}")

    builder.adjust(1, 2, 2, 2)
    builder.row(
        types.InlineKeyboardButton(text="💾 Подтвердить выбор", callback_data="draft:save"),
        types.InlineKeyboardButton(text="❌ Отменить", callback_data="draft:cancel")
    )

    text = (
        "✏️ **РЕЖИМ РЕДАКТИРОВАНИЯ:**\n\n"
        "1. Выберите удобное время суток (Утро / День / Вечер).\n"
        "2. Отметьте нужные предметы галочками.\n"
        "3. Обязательно нажмите **«💾 Подтвердить выбор»** внизу!"
    )
    if is_edit:
        await message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="Markdown")
    else:
        await message.answer(text, reply_markup=builder.as_markup(), parse_mode="Markdown")

@dp.callback_query(F.data == "draft:toggle_auto")
async def draft_toggle_auto(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    if user_id in edit_drafts:
        edit_drafts[user_id]["auto_book"] = not edit_drafts[user_id].get("auto_book", True)
        await render_edit_menu(callback.message, user_id, is_edit=True)
    await callback.answer()

@dp.callback_query(F.data.startswith("draft:time:"))
async def draft_set_time(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    time_key = callback.data.split(":")[2]
    if user_id in edit_drafts:
        edit_drafts[user_id]["time_pref"] = time_key
        await render_edit_menu(callback.message, user_id, is_edit=True)
    await callback.answer()

@dp.callback_query(F.data.startswith("draft:fav:"))
async def draft_toggle_fav(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    topic = callback.data.split(":")[2]
    if user_id in edit_drafts:
        favs = edit_drafts[user_id].setdefault("favorites", [])
        if topic in favs:
            favs.remove(topic)
        else:
            favs.append(topic)
        await render_edit_menu(callback.message, user_id, is_edit=True)
    await callback.answer()

@dp.callback_query(F.data == "draft:save")
async def draft_save(callback: types.CallbackQuery):
    global user_settings
    user_id = callback.from_user.id
    if user_id in edit_drafts:
        user_settings = copy.deepcopy(edit_drafts[user_id])
        save_settings(user_settings)
        edit_drafts.pop(user_id, None)

    await callback.answer("✅ Настройки успешно сохранены!", show_alert=True)
    
    status = "✅ ВКЛЮЧЕНА" if user_settings.get("auto_book") else "❌ ВЫКЛЮЧЕНА"
    favs_str = ", ".join(user_settings.get("favorites", [])) or "Ничего не выбрано"
    time_str = TIME_FILTERS.get(user_settings.get("time_pref", "all"), "Любое")
    
    builder = InlineKeyboardBuilder()
    builder.button(text="✏️ Редактировать снова", callback_data="settings:start_edit")
    
    await callback.message.edit_text(
        "🎉 **НАСТРОЙКИ СОХРАНЕНЫ!**\n\n"
        f"• Режим: **{status}**\n"
        f"• Предпочитаемое время: **{time_str}**\n"
        f"• Список отслеживания:\n👉 _{favs_str}_",
        reply_markup=builder.as_markup(),
        parse_mode="Markdown"
    )

@dp.callback_query(F.data == "draft:cancel")
async def draft_cancel(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    edit_drafts.pop(user_id, None)
    await callback.answer("Отменено")
    await cmd_settings(callback.message)

# --- АВТОСНАЙПЕР И ПЯТНИЧНЫЙ ПУШ ---

def matches_time_preference(start_time: str, preference: str) -> bool:
    if preference == "all":
        return True
    try:
        hour = int(start_time.split(":")[0])
        if preference == "morning" and 10 <= hour < 12:
            return True
        elif preference == "day" and 12 <= hour < 17:
            return True
        elif preference == "evening" and 17 <= hour <= 21:
            return True
    except Exception:
        pass
    return False

async def sniper_loop():
    last_friday_alert = None
    while True:
        try:
            await asyncio.sleep(300) # проверка каждые 5 минут
            
            chat_id = user_settings.get("chat_id")
            now = datetime.now()

            # Пятничное уведомление в 09:00 утра
            if now.weekday() == 4 and now.hour == 9 and chat_id:
                today_str = now.strftime("%Y-%m-%d")
                if last_friday_alert != today_str:
                    last_friday_alert = today_str
                    await bot.send_message(
                        chat_id,
                        "🔔 **Доброе утро, пятница!**\n\n"
                        "Открылась запись на следующую неделю. Автоснайпер уже сканирует сайт и готов перехватить ваши любимые слоты!",
                        parse_mode="Markdown"
                    )

            if not user_settings.get("auto_book") or not user_settings.get("favorites"):
                continue

            if not chat_id or not client.auth():
                continue

            data = client.get_state()
            if not data:
                continue

            all_lessons = data.get("state", {}).get("lessons", [])
            my_id = client.student_id
            bookings = data.get("state", {}).get("bookings", [])
            
            # Собираем даты и ID, где пользователь уже записан
            lessons_by_id = {l["id"]: l for l in all_lessons}
            my_active_bookings = [
                b for b in bookings 
                if b.get("studentId") == my_id and b.get("status") == "booked"
            ]
            already_booked_ids = {b.get("lessonId") for b in my_active_bookings}
            already_booked_dates = {
                lessons_by_id[b.get("lessonId")].get("date") 
                for b in my_active_bookings if b.get("lessonId") in lessons_by_id
            }

            now_str = now.strftime("%Y-%m-%d")
            favorites = user_settings.get("favorites", [])
            time_pref = user_settings.get("time_pref", "all")
            max_per_day = user_settings.get("max_per_day", 1)

            for lesson in all_lessons:
                lesson_date = lesson.get("date", "")
                lesson_id = lesson.get("id")
                start_time = lesson.get("start", "")
                title = lesson.get("title", "")

                # Базовые проверки
                if lesson_date < now_str or lesson.get("bookingStatus") != "open":
                    continue

                # Проверка: не записан ли уже на этот урок
                if lesson_id in already_booked_ids:
                    continue

                # Защита от дублей: если уже есть урок в этот день
                if max_per_day == 1 and lesson_date in already_booked_dates:
                    continue

                # Проверка времени и предмета
                if not matches_time_preference(start_time, time_pref):
                    continue

                if any(fav.lower() in title.lower() for fav in favorites):
                    free = lesson.get("capacity", 0) - lesson.get("reservedPlaces", 0)
                    if free > 0:
                        if client.book(lesson_id):
                            already_booked_ids.add(lesson_id)
                            already_booked_dates.add(lesson_date)
                            await bot.send_message(
                                chat_id,
                                f"🎯 **АВТОЗАПИСЬ СРАБОТАЛА!**\n\n"
                                f"Вы успешно записаны на: **{title}**\n"
                                f"📅 Дата: `{lesson_date}`\n"
                                f"⏰ Время: {start_time} - {lesson.get('end')}",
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
    print("🤖 Бот запущен со всеми улучшениями!")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
