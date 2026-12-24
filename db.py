import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Yerevan")
HOURS = range(10, 19)          # one-hour slots, 10:00 to 18:00
REMIND_BEFORE = timedelta(hours=2)


def now():
    return datetime.now(TZ)


def start_of(day, hour):
    return datetime.fromisoformat(f"{day}T{hour:02d}:00").replace(tzinfo=TZ)


class DB:
    def __init__(self, path="bookings.db"):
        self.c = sqlite3.connect(path)
        self.c.row_factory = sqlite3.Row
        self.c.executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, lang TEXT);
        CREATE TABLE IF NOT EXISTS bookings(
            id INTEGER PRIMARY KEY, user_id INTEGER, name TEXT, service TEXT,
            day TEXT, hour INTEGER, reminded INTEGER DEFAULT 0,
            UNIQUE(day, hour));
        """)

    def set_lang(self, user_id, lang):
        with self.c:
            self.c.execute("INSERT OR REPLACE INTO users VALUES(?,?)", (user_id, lang))

    def lang(self, user_id):
        row = self.c.execute("SELECT lang FROM users WHERE id=?", (user_id,)).fetchone()
        return row["lang"] if row else "en"

    def free_hours(self, day):
        taken = {r["hour"] for r in self.on_day(day)}
        return [h for h in HOURS if h not in taken and start_of(day, h) > now()]

    def book(self, user_id, name, service, day, hour):
        """Return the booking id, or None if the slot is not available."""
        if hour not in self.free_hours(day):
            return None
        late = start_of(day, hour) - now() <= REMIND_BEFORE
        try:
            with self.c:
                return self.c.execute(
                    "INSERT INTO bookings(user_id,name,service,day,hour,reminded) "
                    "VALUES(?,?,?,?,?,?)",
                    (user_id, name, service, day, hour, int(late))).lastrowid
        except sqlite3.IntegrityError:
            return None

    def on_day(self, day):
        return self.c.execute(
            "SELECT * FROM bookings WHERE day=? ORDER BY hour", (day,)).fetchall()

    def cancel(self, booking_id):
        row = self.c.execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone()
        if row:
            with self.c:
                self.c.execute("DELETE FROM bookings WHERE id=?", (booking_id,))
        return row

    def due_reminders(self):
        rows = self.c.execute("SELECT * FROM bookings WHERE reminded=0").fetchall()
        return [r for r in rows
                if timedelta(0) < start_of(r["day"], r["hour"]) - now() <= REMIND_BEFORE]

    def mark_reminded(self, booking_id):
        with self.c:
            self.c.execute("UPDATE bookings SET reminded=1 WHERE id=?", (booking_id,))
