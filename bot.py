import asyncio
import logging
import os
from datetime import timedelta
from html import escape

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from db import DB, now

TOKEN = os.environ["BOT_TOKEN"]
OWNER_ID = int(os.environ["OWNER_ID"])

SERVICES = {
    "cut": {"hy": "Սանրվածք", "ru": "Стрижка", "en": "Haircut"},
    "nails": {"hy": "Մատնահարդարում", "ru": "Маникюр", "en": "Manicure"},
}
T = {
    "service": {"hy": "Ընտրեք ծառայությունը", "ru": "Выберите услугу", "en": "Choose a service"},
    "day": {"hy": "Ընտրեք օրը", "ru": "Выберите день", "en": "Choose a day"},
    "time": {"hy": "Ընտրեք ժամը", "ru": "Выберите время", "en": "Choose a time"},
    "done": {"hy": "Ձեր ամրագրումը հաստատված է", "ru": "Вы записаны", "en": "You're booked"},
    "taken": {"hy": "Այդ ժամն այլևս հասանելի չէ։ Սեղմեք /start",
              "ru": "Это время уже недоступно. Нажмите /start",
              "en": "That time is no longer available. Press /start"},
    "full": {"hy": "Ազատ ժամ չկա։ Սեղմեք /start", "ru": "Свободного времени нет. Нажмите /start",
             "en": "No free times. Press /start"},
    "remind": {"hy": "Հիշեցում ձեր այցի մասին", "ru": "Напоминаем о записи", "en": "Reminder of your visit"},
    "cancelled": {"hy": "Ձեր ամրագրումը չեղարկվել է", "ru": "Ваша запись отменена",
                  "en": "Your booking was cancelled"},
}

db = DB()
dp = Dispatcher()


def keyboard(buttons, width=1):
    made = [InlineKeyboardButton(text=t, callback_data=d) for t, d in buttons]
    return InlineKeyboardMarkup(
        inline_keyboard=[made[i:i + width] for i in range(0, len(made), width)])


def details(row, lang):
    return f"{SERVICES[row['service']][lang]}, {row['day']} {row['hour']:02d}:00"


@dp.message(CommandStart())
async def start(m: Message):
    await m.answer("Լեզու / Язык / Language", reply_markup=keyboard(
        [("Հայերեն", "l|hy"), ("Русский", "l|ru"), ("English", "l|en")]))


@dp.callback_query(F.data.startswith("l|"))
async def choose_lang(q: CallbackQuery):
    lang = q.data.split("|")[1]
    db.set_lang(q.from_user.id, lang)
    await q.message.edit_text(T["service"][lang], reply_markup=keyboard(
        [(names[lang], f"s|{key}") for key, names in SERVICES.items()]))
    await q.answer()


@dp.callback_query(F.data.startswith("s|"))
async def choose_day(q: CallbackQuery):
    service = q.data.split("|")[1]
    lang = db.lang(q.from_user.id)
    days = [now().date() + timedelta(days=i) for i in range(7)]
    await q.message.edit_text(T["day"][lang], reply_markup=keyboard(
        [(d.strftime("%d.%m"), f"d|{service}|{d.isoformat()}") for d in days], 3))
    await q.answer()


@dp.callback_query(F.data.startswith("d|"))
async def choose_time(q: CallbackQuery):
    _, service, day = q.data.split("|")
    lang = db.lang(q.from_user.id)
    hours = db.free_hours(day)
    markup = keyboard([(f"{h:02d}:00", f"t|{service}|{day}|{h}") for h in hours], 3)
    await q.message.edit_text(T["time" if hours else "full"][lang], reply_markup=markup)
    await q.answer()


@dp.callback_query(F.data.startswith("t|"))
async def book(q: CallbackQuery, bot: Bot):
    _, service, day, hour = q.data.split("|")
    user, lang = q.from_user, db.lang(q.from_user.id)
    booking_id = db.book(user.id, user.full_name, service, day, int(hour))
    if booking_id is None:
        await q.message.edit_text(T["taken"][lang])
        return await q.answer()
    text = f"{SERVICES[service][lang]}, {day} {int(hour):02d}:00"
    await q.message.edit_text(f"{T['done'][lang]}: {text}")
    await q.answer()
    await bot.send_message(
        OWNER_ID,
        f'New: <a href="tg://user?id={user.id}">{escape(user.full_name)}</a>, '
        f"{SERVICES[service]['en']}, {day} {int(hour):02d}:00")


# Owner: /today or /tomorrow
@dp.message(Command("today", "tomorrow"), F.from_user.id == OWNER_ID)
async def day_list(m: Message):
    offset = 1 if m.text.startswith("/tomorrow") else 0
    rows = db.on_day((now().date() + timedelta(days=offset)).isoformat())
    if not rows:
        return await m.answer("No bookings.")
    for r in rows:
        await m.answer(f"{escape(r['name'])}: {details(r, 'en')}",
                       reply_markup=keyboard([("Cancel", f"x|{r['id']}")]))


@dp.callback_query(F.data.startswith("x|"), F.from_user.id == OWNER_ID)
async def cancel(q: CallbackQuery, bot: Bot):
    row = db.cancel(int(q.data.split("|")[1]))
    await q.message.edit_text("Cancelled." if row else "Already cancelled.")
    await q.answer()
    if row:
        lang = db.lang(row["user_id"])
        await bot.send_message(row["user_id"], f"{T['cancelled'][lang]}: {details(row, lang)}")

@dp.message(Command("all"), F.from_user.id == OWNER_ID)
async def all_upcoming(m: Message):
    today = now().date()
    found = False
    for i in range(7):
        for r in db.on_day((today + timedelta(days=i)).isoformat()):
            found = True
            await m.answer(f"{escape(r['name'])}: {details(r, 'en')}", reply_markup=keyboard([("Cancel", f"x|{r['id']}")]))
    if not found:
        await m.answer("No bookings.")

async def reminders(bot: Bot):
    while True:
        for r in db.due_reminders():
            lang = db.lang(r["user_id"])
            try:
                await bot.send_message(r["user_id"], f"{T['remind'][lang]}: {details(r, lang)}")
                db.mark_reminded(r["id"])
            except Exception:
                logging.exception("Reminder failed for booking %s", r["id"])
        await asyncio.sleep(60)


async def main():
    logging.basicConfig(level=logging.INFO)
    bot = Bot(TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
    task = asyncio.create_task(reminders(bot))
    try:
        await dp.start_polling(bot)
    finally:
        task.cancel()


if __name__ == "__main__":
    asyncio.run(main())
