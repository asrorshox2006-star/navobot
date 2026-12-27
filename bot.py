import asyncio
import html
import logging
import os
import re
import sqlite3
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import yt_dlp
from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramRetryAfter
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (CallbackQuery, FSInputFile, InlineKeyboardButton,
                           InlineKeyboardMarkup, Message)
from shazamio import Shazam

TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "7936267470"))
MAX_SEND = 49 * 1024 * 1024      # Bot API yuborish limiti
MAX_GET = 20 * 1024 * 1024       # Bot API qabul qilish limiti
SITES = ("instagram.com", "tiktok.com", "youtube.com", "youtu.be",
         "pinterest.com", "pin.it")

# Login talab qiladigan saytlar uchun: COOKIES o'zgaruvchisi yoki admin yuborgan cookies.txt
COOKIES = str(Path(os.getenv("DB_PATH", "bot.db")).with_name("cookies.txt"))
if os.getenv("COOKIES"):
    Path(COOKIES).write_text(os.environ["COOKIES"])

db = sqlite3.connect(os.getenv("DB_PATH", "bot.db"))
db.execute("CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY)")
db.execute("CREATE TABLE IF NOT EXISTS channels(name TEXT PRIMARY KEY)")
db.execute("CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)")
try:
    db.execute("ALTER TABLE users ADD COLUMN joined TEXT")
except sqlite3.OperationalError:
    pass  # ustun allaqachon bor

try:
    db.execute("ALTER TABLE users ADD COLUMN lang TEXT")
except sqlite3.OperationalError:
    pass

TEXTS = {
    "uz": {
        "start": "🔥 Assalomu alaykum!\n\n• Instagram, TikTok, YouTube, Pinterest havolasini yuboring\n• Qo'shiq nomi, ijrochi yoki matnidan parcha yozing\n• Ovozli xabar, audio, video, dumaloq video yoki fayl yuboring — qo'shiqni topaman\n\n/lang — tilni o'zgartirish",
        "sub": "Botdan foydalanish uchun kanallarga obuna bo'ling, so'ng qayta yuboring:",
        "loading": "⏳ Yuklanmoqda...", "searching": "🔎 Qidirilmoqda...",
        "big": "❌ Fayl 50 MB dan katta.", "big20": "❌ Fayl 20 MB dan kichik bo'lsin.",
        "fail": "❌ Yuklab bo'lmadi. Havola yopiq, juda katta yoki vaqtincha bloklangan.",
        "nothing": "❌ Hech narsa topilmadi.", "unknown": "❌ Qo'shiq aniqlanmadi.",
        "old": "Qidiruv eskirgan, qayta yozing.", "site": "❌ Bu sayt qo'llab-quvvatlanmaydi.",
        "login": "🔒 Sayt login talab qilyapti (storya yoki yopiq video). Admin cookies qo'shishi kerak.",
        "caption": "❤️ @{bot} orqali istagan musiqangizni tez va oson toping! 🚀"},
    "ru": {
        "start": "🔥 Здравствуйте!\n\n• Отправьте ссылку Instagram, TikTok, YouTube, Pinterest\n• Напишите название песни, исполнителя или строку из текста\n• Отправьте голосовое, аудио, видео, кружок или файл — я найду песню\n\n/lang — сменить язык",
        "sub": "Чтобы пользоваться ботом, подпишитесь на каналы и отправьте запрос снова:",
        "loading": "⏳ Загружаю...", "searching": "🔎 Ищу...",
        "big": "❌ Файл больше 50 МБ.", "big20": "❌ Файл должен быть меньше 20 МБ.",
        "fail": "❌ Не удалось скачать. Ссылка закрыта, файл слишком большой или временная блокировка.",
        "nothing": "❌ Ничего не найдено.", "unknown": "❌ Песня не распознана.",
        "old": "Поиск устарел, напишите заново.", "site": "❌ Этот сайт не поддерживается.",
        "login": "🔒 Сайт требует вход (сториз или закрытое видео). Администратор должен добавить cookies.",
        "caption": "❤️ Находите любую музыку быстро и легко через @{bot}! 🚀"},
    "en": {
        "start": "🔥 Hello!\n\n• Send an Instagram, TikTok, YouTube or Pinterest link\n• Type a song title, artist or a line of the lyrics\n• Send a voice message, audio, video, video note or file and I'll find the song\n\n/lang — change language",
        "sub": "Please subscribe to these channels to use the bot, then send again:",
        "loading": "⏳ Downloading...", "searching": "🔎 Searching...",
        "big": "❌ The file is over 50 MB.", "big20": "❌ The file must be under 20 MB.",
        "fail": "❌ Download failed. The link is private, too large or temporarily blocked.",
        "nothing": "❌ Nothing found.", "unknown": "❌ Song not recognized.",
        "old": "This search expired, please type it again.", "site": "❌ This site isn't supported.",
        "login": "🔒 The site requires login (story or private video). The admin needs to add cookies.",
        "caption": "❤️ Find any music quickly and easily with @{bot}! 🚀"},
}


def T(uid: int, key: str) -> str:
    row = db.execute("SELECT lang FROM users WHERE id=?", (uid,)).fetchone()
    return TEXTS.get(row[0] if row else None, TEXTS["uz"])[key]


dp = Dispatcher()

LANG_KB = InlineKeyboardMarkup(inline_keyboard=[[
    InlineKeyboardButton(text="🇺🇿 O'zbek", callback_data="l:uz"),
    InlineKeyboardButton(text="🇷🇺 Русский", callback_data="l:ru"),
    InlineKeyboardButton(text="🇬🇧 English", callback_data="l:en")]])


@dp.message(Command("lang"))
async def choose_lang(message: Message):
    add_user(message.from_user.id)
    await message.answer("Tilni tanlang / Выберите язык / Choose a language", reply_markup=LANG_KB)


@dp.callback_query(F.data.startswith("l:"))
async def set_lang(call: CallbackQuery):
    add_user(call.from_user.id)
    with db:
        db.execute("UPDATE users SET lang=? WHERE id=?", (call.data[2:], call.from_user.id))
    await call.answer("✅")
    await call.message.edit_text(T(call.from_user.id, "start"))

slots = asyncio.Semaphore(3)     # bir vaqtda 3 ta yuklash


def add_user(uid):
    with db:
        db.execute("INSERT OR IGNORE INTO users(id, joined) VALUES(?, date('now'))", (uid,))


def channels():
    return [r[0] for r in db.execute("SELECT name FROM channels")]


async def subscribed(bot: Bot, uid: int, answer_to: Message) -> bool:
    add_user(uid)
    if uid == ADMIN_ID:
        return True
    missing = []
    for ch in channels():
        try:
            member = await bot.get_chat_member(ch, uid)
            if member.status in ("left", "kicked"):
                missing.append(ch)
        except Exception:
            logging.exception("Kanalni tekshirib bo'lmadi: %s", ch)
            # Tekshirish imkoni bo'lmasa, majburiy obunani chetlab o'tmaslik uchun bloklaymiz.
            missing.append(ch)
    if missing:
        rows = [[InlineKeyboardButton(text=c, url=f"https://t.me/{c[1:]}")]
                for c in missing]
        await answer_to.answer(
            T(uid, "sub"),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
        return False
    return True


def ytdl(target: str, folder: str, audio: bool) -> Path:
    opts = {
        "outtmpl": f"{folder}/%(id)s.%(ext)s",
        "noplaylist": True,
        "quiet": True,
        "max_filesize": MAX_SEND,
        "cookiefile": COOKIES,
        "proxy": os.getenv("PROXY") or None,
    }
    if audio:
        opts["format"] = "bestaudio/best"
        opts["postprocessors"] = [{"key": "FFmpegExtractAudio",
                                   "preferredcodec": "mp3",
                                   "preferredquality": "192"}]
    else:
        opts["format"] = "bv*[height<=720]+ba/b[height<=720]/b"
        opts["format_sort"] = ["vcodec:h264", "acodec:aac"]
        opts["merge_output_format"] = "mp4"
    with yt_dlp.YoutubeDL(opts) as y:
        y.download([target])
    files = [p for p in Path(folder).iterdir() if p.suffix != ".part"]
    if not files:
        raise RuntimeError("Fayl yuklanmadi yoki juda katta")
    return max(files, key=lambda p: p.stat().st_size)


def yt_search(query: str) -> list:
    opts = {"quiet": True, "extract_flat": True, "cookiefile": COOKIES}
    with yt_dlp.YoutubeDL(opts) as y:
        return y.extract_info(f"ytsearch30:{query}", download=False)["entries"]


async def identify(src: str, folder: str):
    clip = f"{folder}/clip.mp3"
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-loglevel", "error", "-i", src, "-t", "20", "-vn", clip)
        await proc.wait()
        track = (await Shazam().recognize(clip)).get("track")
    except Exception:
        logging.exception("Tanish xatosi")
        return None
    if not track:
        return None
    return f"{track.get('subtitle', '')} - {track.get('title', '')}"


async def send_song(message: Message, name: str):
    await message.answer(f"🎧 <b>{html.escape(name)}</b>", parse_mode="HTML")
    await show_results(message, name)


async def to_mp3(src: str, folder: str):
    out = f"{folder}/music.mp3"
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-y", "-loglevel", "error", "-i", src, "-vn", "-q:a", "2", out)
    await proc.wait()
    ok = proc.returncode == 0 and Path(out).exists() and Path(out).stat().st_size <= MAX_SEND
    return Path(out) if ok else None


async def send_audio(message: Message, path: Path, title: str = ""):
    performer, _, song = title.partition(" - ")
    me = await message.bot.me()
    await message.answer_audio(
        FSInputFile(path, filename=f"{(title or me.username)[:60].replace('/', ' ')}.mp3"),
        title=song or performer or None,
        performer=performer if song else None,
        caption=T(message.chat.id, "caption").format(bot=me.username))


def clean_title(title: str) -> str:
    title = re.split(r"[|(\[]", title)[0]          # qo'shimcha yozuvlarni kesamiz
    title = re.sub(r"[#@]\S+", " ", title)           # heshteg va havolalar
    title = re.sub(r"[^\w\s'ʻʼ‘’-]", " ", title)     # emoji va belgilar
    return " ".join(title.replace(" - ", " ").split()[:6])


def soundcloud(query: str, folder: str) -> Path:
    with yt_dlp.YoutubeDL({"quiet": True, "extract_flat": True}) as y:
        found = y.extract_info(f"scsearch10:{query}", download=False)["entries"]
    words = query.lower().split()
    for n, e in enumerate(found):
        name = f"{e.get('title', '')} {e.get('uploader', '')}".lower()
        length = e.get("duration")
        if sum(w in name for w in words) * 2 < len(words) or (length and length <= 31):
            continue                      # boshqa qo'shiq yoki 30 soniyalik parcha
        sub_folder = Path(folder) / str(n)
        sub_folder.mkdir()
        try:
            return ytdl(e["url"], str(sub_folder), True)
        except Exception:
            logging.warning("SoundCloud natijasi yuklanmadi: %s", e.get("url"))
    raise RuntimeError("mos va ochiq natija topilmadi")


async def fetch(target: str, folder: str, audio: bool, title: str) -> Path:
    try:
        return await asyncio.to_thread(ytdl, target, folder, audio)
    except Exception as first:
        query = clean_title(title)
        if not (audio and query):
            raise
        logging.exception("YouTube ishlamadi, SoundCloud sinab ko'riladi")
        try:
            return await asyncio.to_thread(soundcloud, query, folder)
        except Exception as second:
            raise RuntimeError(
                f"YouTube: {str(first)[:450]}\nSoundCloud ({query}): {str(second)[:150]}")


async def send_media(message: Message, target: str, audio: bool, title: str = ""):
    wait = await message.answer(T(message.chat.id, "loading"))
    try:
        async with slots:
            with tempfile.TemporaryDirectory() as tmp:
                path = await fetch(target, tmp, audio, title)
                if path.stat().st_size > MAX_SEND:
                    await message.answer(T(message.chat.id, "big"))
                elif audio:
                    await send_audio(message, path, title)
                elif path.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
                    await message.answer_photo(FSInputFile(path))
                else:
                    await message.answer_video(FSInputFile(path))
                    mp3 = await to_mp3(str(path), tmp)
                    if mp3:
                        await send_audio(message, mp3)   # MP3 darhol
                        name = await identify(str(path), tmp)
                        if name:
                            await send_song(message, name)
    except Exception as e:
        logging.exception("Yuklash xatosi")
        reason = str(e).lower()
        login = any(w in reason for w in ("login", "log in", "sign in", "cookies"))
        await message.answer(T(message.chat.id, "login" if login else "fail"))
        if message.chat.id == ADMIN_ID:
            await message.answer(f"🛠 Xato: {str(e)[:900]}")
    finally:
        await wait.delete()


SEARCHES = {}  # (chat, xabar) -> (so'rov, natijalar)


def clock(seconds) -> str:
    m, sec = divmod(int(seconds or 0), 60)
    return f"{m}:{sec:02d}" if seconds else ""


def page_view(query: str, found: list, page: int):
    start = page * 10
    part = found[start:start + 10]
    lines = [f"🔍 {html.escape(query)}\n"]
    buttons = []
    for n, e in enumerate(part, 1):
        title = html.escape((e.get("title") or "Nomsiz")[:80])
        lines.append(f"<b>{n}.</b> {title} <b>{clock(e.get('duration'))}</b>")
        buttons.append(InlineKeyboardButton(text=str(n), callback_data=f"s:{e['id']}"))
    rows = [buttons[i:i + 5] for i in range(0, len(buttons), 5)]
    last = (len(found) - 1) // 10
    rows.append([
        InlineKeyboardButton(text="⬅️", callback_data=f"p:{max(page - 1, 0)}"),
        InlineKeyboardButton(text="❌", callback_data="x"),
        InlineKeyboardButton(text="➡️", callback_data=f"p:{min(page + 1, last)}")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def show_results(message: Message, query: str):
    query = query[:100]
    try:
        found = await asyncio.to_thread(yt_search, query)
    except Exception:
        logging.exception("Qidiruv xatosi")
        found = []
    if not found:
        await message.answer(T(message.chat.id, "nothing"))
        return
    text, kb = page_view(query, found, 0)
    sent = await message.answer(text, reply_markup=kb, parse_mode="HTML")
    SEARCHES[(sent.chat.id, sent.message_id)] = (query, found)
    if len(SEARCHES) > 500:
        SEARCHES.pop(next(iter(SEARCHES)))


@dp.callback_query(F.data.startswith("p:"))
async def turn_page(call: CallbackQuery):
    data = SEARCHES.get((call.message.chat.id, call.message.message_id))
    if not data:
        await call.answer(T(call.from_user.id, "old"), show_alert=True)
        return
    await call.answer()
    text, kb = page_view(*data, int(call.data[2:]))
    try:
        await call.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass  # sahifa o'zgarmagan


@dp.callback_query(F.data == "x")
async def close_results(call: CallbackQuery):
    await call.answer()
    await call.message.delete()


@dp.message(CommandStart())
async def start(message: Message, bot: Bot, state: FSMContext):
    await state.clear()
    add_user(message.from_user.id)
    if not await subscribed(bot, message.from_user.id, message):
        return
    row = db.execute("SELECT value FROM settings WHERE key='start'").fetchone()
    if row:
        chat_id, msg_id = map(int, row[0].split(":"))
        try:
            await bot.copy_message(message.chat.id, chat_id, msg_id)
            return
        except Exception:
            logging.exception("Start xabarini yuborib bo'lmadi")
    await message.answer(T(message.from_user.id, "start"))


# ---------- Admin panel ----------
is_admin = F.from_user.id == ADMIN_ID


class Admin(StatesGroup):
    start_msg = State()
    broadcast = State()
    confirm = State()
    channel = State()


def keyboard(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t, callback_data=d)] for t, d in rows])


MENU = keyboard(("📊 Statistika", "a:stats"),
                ("🔒 Majburiy obuna", "a:subs"),
                ("✏️ Start xabari", "a:start"),
                ("📢 Obunachilarga xabar", "a:send"),
                ("👑 Egalikni topshirish", "a:transfer"))
CANCEL = keyboard(("❌ Bekor qilish", "a:cancel"))


@dp.message(Command("admin"), is_admin)
async def admin(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("⚙️ Admin panel", reply_markup=MENU)


async def show_channels(message: Message):
    rows = [(f"🗑 {c}", f"a:del:{c}") for c in channels()]
    rows.append(("➕ Kanal qo'shish", "a:add"))
    await message.answer("Majburiy kanallar (o'chirish uchun bosing):",
                         reply_markup=keyboard(*rows))


@dp.callback_query(F.data.startswith("a:"), is_admin)
async def admin_buttons(call: CallbackQuery, state: FSMContext):
    await call.answer()
    action, msg = call.data[2:], call.message
    if action == "stats":
        total, today, week = db.execute(
            "SELECT COUNT(*), "
            "COUNT(CASE WHEN joined = date('now') THEN 1 END), "
            "COUNT(CASE WHEN joined > date('now', '-7 day') THEN 1 END) "
            "FROM users").fetchone()
        await msg.answer(f"👥 Jami: {total}\n🆕 Bugun: {today}\n📅 7 kunda: {week}")
    elif action == "subs":
        await show_channels(msg)
    elif action.startswith("del:"):
        with db:
            db.execute("DELETE FROM channels WHERE name=?", (action[4:],))
        await show_channels(msg)
    elif action == "add":
        await state.set_state(Admin.channel)
        await msg.answer("Botni kanalga admin qiling, so'ng @kanal_nomi yuboring.",
                         reply_markup=CANCEL)
    elif action == "start":
        await state.set_state(Admin.start_msg)
        await msg.answer("Yangi start xabarini yuboring (matn, rasm yoki video).",
                         reply_markup=keyboard(("↩️ Standart xabar", "a:reset"),
                                               ("❌ Bekor qilish", "a:cancel")))
    elif action == "reset":
        with db:
            db.execute("DELETE FROM settings WHERE key='start'")
        await state.clear()
        await msg.answer("✅ Standart xabar tiklandi.", reply_markup=MENU)
    elif action == "send":
        await state.set_state(Admin.broadcast)
        await msg.answer("Hammaga yuboriladigan xabarni yuboring.", reply_markup=CANCEL)
    elif action == "transfer":
        await msg.answer(
            "👑 Bot egaligini topshirish uchun @BotFather orqali bajaring:\\n"
            "1. /mybots yuboring.\\n"
            "2. Botni tanlang → Bot Settings → Transfer Ownership.\\n"
            "3. Yangi egani tanlab, tasdiqlash bosqichlarini bajaring.\\n\\n"
            "Xavfsizlik uchun yangi egaga faqat ishonchli tarzda topshiring."
        )
    elif action == "go" and await state.get_state() == Admin.confirm.state:
        data = await state.get_data()
        await state.clear()
        await msg.answer("⏳ Yuborilmoqda...")
        await broadcast(call.bot, msg, data["chat"], data["mid"])
    elif action == "cancel":
        await state.clear()
        await msg.answer("Bekor qilindi.", reply_markup=MENU)


async def broadcast(bot: Bot, report: Message, chat_id: int, msg_id: int):
    ok = fail = 0
    for (uid,) in db.execute("SELECT id FROM users").fetchall():
        for _ in range(2):
            try:
                await bot.copy_message(uid, chat_id, msg_id)
                ok += 1
                break
            except TelegramRetryAfter as e:
                await asyncio.sleep(e.retry_after)
            except Exception:
                fail += 1
                break
        await asyncio.sleep(0.05)
    await report.answer(f"✅ Yuborildi: {ok}\n❌ Yetib bormadi: {fail}")


@dp.message(Admin.start_msg, is_admin)
async def save_start(message: Message, state: FSMContext):
    with db:
        db.execute("INSERT OR REPLACE INTO settings VALUES('start', ?)",
                   (f"{message.chat.id}:{message.message_id}",))
    await state.clear()
    await message.answer("✅ Saqlandi. Bu xabarni chatdan o'chirmang.", reply_markup=MENU)


@dp.message(Admin.broadcast, is_admin)
async def ask_confirm(message: Message, state: FSMContext):
    await state.update_data(chat=message.chat.id, mid=message.message_id)
    await state.set_state(Admin.confirm)
    await message.reply("Shu xabar hammaga yuborilsinmi?",
                        reply_markup=keyboard(("✅ Ha, yuborish", "a:go"),
                                              ("❌ Bekor qilish", "a:cancel")))


@dp.message(Admin.channel, is_admin)
async def add_channel(message: Message, bot: Bot, state: FSMContext):
    name = (message.text or "").strip()
    try:
        if not re.fullmatch(r"@\w{4,32}", name):
            raise ValueError
        me = await bot.get_chat_member(name, bot.id)
        if me.status not in ("administrator", "creator"):
            raise ValueError
    except Exception:
        await message.answer("❌ Nomni tekshiring va botni kanalga admin qiling.",
                             reply_markup=CANCEL)
        return
    with db:
        db.execute("INSERT OR IGNORE INTO channels VALUES(?)", (name,))
    await state.clear()
    await message.answer(f"✅ {name} qo'shildi.", reply_markup=MENU)


# ---------- Qo'shiqni tanish ----------
@dp.message(F.document & F.document.file_name.endswith("cookies.txt"), is_admin)
async def save_cookies(message: Message, bot: Bot):
    await bot.download(message.document, destination=COOKIES)
    await message.delete()
    await message.answer("✅ Cookies saqlandi.")


@dp.message(
    F.voice | F.audio | F.video | F.video_note
    | (F.document & F.document.mime_type.regexp(r"^(audio|video)/"))
)
async def recognize(message: Message, bot: Bot):
    if not await subscribed(bot, message.from_user.id, message):
        return
    media = (message.voice or message.audio or message.video
             or message.video_note or message.document)
    if (media.file_size or 0) > MAX_GET:
        await message.answer(T(message.chat.id, "big20"))
        return
    wait = await message.answer(T(message.chat.id, "searching"))
    name = None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            src = f"{tmp}/input"
            await bot.download(media, destination=src)
            if message.video or message.video_note:
                mp3 = await to_mp3(src, tmp)
                if mp3:
                    await send_audio(message, mp3)
            name = await identify(src, tmp)
    except Exception:
        logging.exception("Faylni olishda xato")
    await wait.delete()
    if name:
        await send_song(message, name)
    else:
        await message.answer(T(message.chat.id, "unknown"))


# ---------- Havola va qidiruv ----------
@dp.message(F.text & ~F.text.startswith("/"))
async def text(message: Message, bot: Bot):
    if not await subscribed(bot, message.from_user.id, message):
        return
    link = re.search(r"https?://\S+", message.text)
    if not link:
        await show_results(message, message.text)
        return
    url = link.group()
    host = (urlparse(url).hostname or "").lower()
    if not any(host == s or host.endswith("." + s) for s in SITES):
        await message.answer(T(message.chat.id, "site"))
        return
    await send_media(message, url, audio=False)


@dp.callback_query(F.data.startswith("s:"))
async def pick(call: CallbackQuery, bot: Bot):
    await call.answer()
    if await subscribed(bot, call.from_user.id, call.message):
        vid = call.data[2:]
        data = SEARCHES.get((call.message.chat.id, call.message.message_id))
        title = next((e.get("title") or "" for e in data[1] if e["id"] == vid), "") if data else ""
        await send_media(call.message, f"https://www.youtube.com/watch?v={vid}",
                         audio=True, title=title)


async def main():
    logging.basicConfig(level=logging.INFO)
    if not TOKEN:
        raise RuntimeError(
            "BOT_TOKEN topilmadi. Hosting Secrets/Environment Variables bo'limiga yangi BOT_TOKEN kiriting."
        )
    bot = Bot(TOKEN)
    logging.info("KuyNavo bot ishga tushmoqda. Admin ID: %s", ADMIN_ID)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
