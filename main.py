import asyncio, html, logging, os, random, re, sqlite3

from aiogram import Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (CallbackQuery, ChatMemberUpdated, InlineKeyboardButton as Btn,
                           InlineKeyboardMarkup as Kb, Message, ReactionTypeEmoji)

TOKEN = os.environ["BOT_TOKEN"]
OWNER_ID = int(os.getenv("OWNER_ID", "8975803698"))
OWNER_USER = os.getenv("OWNER_USERNAME", "sheyxoga")
DB_PATH = os.getenv("DB_PATH", "bot.db")
MAX_REACTIONS = 100

os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
db = sqlite3.connect(DB_PATH)
db.executescript("""
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, banned INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS admins(id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS subs(chat TEXT PRIMARY KEY, url TEXT);
CREATE TABLE IF NOT EXISTS helpers(token TEXT PRIMARY KEY, username TEXT);
CREATE TABLE IF NOT EXISTS channels(id INTEGER PRIMARY KEY, title TEXT, added_by INTEGER, auto INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
""")

def q(sql, *args):
    rows = db.execute(sql, args).fetchall()
    db.commit()
    return rows

def setting(key, default=""):
    r = q("SELECT value FROM settings WHERE key=?", key)
    return r[0][0] if r else default

def set_setting(key, value):
    q("INSERT OR REPLACE INTO settings VALUES(?,?)", key, value)

def is_admin(uid):
    return uid == OWNER_ID or bool(q("SELECT 1 FROM admins WHERE id=?", uid))

def emojis():
    return setting("emojis", "👍 ❤ 🔥 🥰 👏 🎉 🤩 💯").split()

router = Router()
helpers = {}  # token -> Bot

def helper(token):
    if token not in helpers:
        helpers[token] = Bot(token)
    return helpers[token]

# ---------- Reaksiyalar ----------
async def react_one(bot, chat_id, msg_id):
    pool = emojis()
    random.shuffle(pool)
    for emoji in pool:
        try:
            await bot.set_message_reaction(chat_id, msg_id, reaction=[ReactionTypeEmoji(emoji=emoji)])
            return True
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
        except TelegramBadRequest as e:
            if "REACTION_INVALID" not in str(e):
                logging.warning("Reaksiya xatosi: %s", e)
                return False
        except Exception as e:
            logging.warning("Reaksiya xatosi: %s", e)
            return False
    return False

async def react(main_bot, chat_id, msg_id, count):
    bots = [main_bot] + [helper(t) for (t,) in q("SELECT token FROM helpers")]
    done = 0
    for b in bots:
        if done >= count:
            break
        done += await react_one(b, chat_id, msg_id)
        await asyncio.sleep(0.1)
    return done

tasks = set()

def spawn(coro):
    t = asyncio.create_task(coro)
    tasks.add(t)
    t.add_done_callback(tasks.discard)

CMD = re.compile(r"(?:^|\s)/(\d{1,3})\s*$")

@router.channel_post()
async def channel_post(m: Message, bot: Bot):
    ch = q("SELECT added_by, auto FROM channels WHERE id=?", m.chat.id)
    if not ch:
        return
    added_by, auto = ch[0]
    if not is_admin(added_by) and await missing_subs(bot, added_by):
        return
    text = m.text or m.caption or ""
    found = CMD.search(text)
    if (found or auto) and await warn_bots(bot, added_by, m.chat.id):
        return
    if not found:
        if auto:
            spawn(react(bot, m.chat.id, m.message_id, auto))
        return
    count = min(int(found.group(1)), MAX_REACTIONS)
    clean = text[:found.start()].rstrip()
    target = m.message_id
    try:
        if not clean:  # alohida "/24" xabari: javob berilgan yoki oldingi post
            target = m.reply_to_message.message_id if m.reply_to_message else m.message_id - 1
            await m.delete()
        else:          # post oxiridagi "/24" ni o'chiramiz, formatlash saqlanadi
            limit = len(clean.encode("utf-16-le")) // 2
            ents = [e for e in (m.entities or m.caption_entities or []) if e.offset + e.length <= limit]
            if m.text:
                await m.edit_text(clean, entities=ents, parse_mode=None,
                                  link_preview_options=m.link_preview_options, reply_markup=m.reply_markup)
            else:
                await m.edit_caption(caption=clean, caption_entities=ents, parse_mode=None,
                                     reply_markup=m.reply_markup)
    except TelegramBadRequest as e:
        logging.warning("Buyruqni o'chirib bo'lmadi: %s", e)
    spawn(react(bot, m.chat.id, target, count))

@router.my_chat_member(F.chat.type == "channel")
async def added(ev: ChatMemberUpdated, bot: Bot):
    if ev.new_chat_member.status == "administrator":
        q("INSERT OR IGNORE INTO channels(id,title,added_by) VALUES(?,?,?)",
          ev.chat.id, ev.chat.title, ev.from_user.id)
        try:
            await bot.send_message(ev.from_user.id, f"✅ {ev.chat.title} ulandi. Post oxiriga /24 deb yozing.")
        except Exception:
            pass
    elif ev.new_chat_member.status in ("left", "kicked"):
        q("DELETE FROM channels WHERE id=?", ev.chat.id)

# ---------- Reaksiya botlarini tekshirish ----------
async def missing_bots(bot, chat_id):
    """Kanalga hali admin qilinmagan yordamchi botlar."""
    missing = []
    for token, username in q("SELECT token,username FROM helpers"):
        try:
            member = await bot.get_chat_member(chat_id, int(token.split(":")[0]))
            if member.status != "administrator":
                missing.append(username)
        except Exception:
            missing.append(username)
    return missing

async def warn_bots(bot, uid, chat_id=None):
    """Bot yetishmasa ogohlantiradi va True qaytaradi."""
    if chat_id:
        channels = q("SELECT id,title FROM channels WHERE id=?", chat_id)
    else:
        channels = q("SELECT id,title FROM channels WHERE added_by=?", uid)
    targets = [(title, await missing_bots(bot, cid)) for cid, title in channels]
    if not channels:  # kanal hali ulanmagan: barcha botlar
        me = await bot.me()
        targets = [(None, [me.username] + [u for (u,) in q("SELECT username FROM helpers")])]
    warned = False
    for title, names in targets:
        if not names:
            continue
        warned = True
        me = await bot.me()
        rows = [[Btn(text=f"➕ @{u}", url=f"https://t.me/{u}?startchannel&admin=" +
                     ("edit_messages+delete_messages" if u == me.username else "manage_chat"))]
                for u in names]
        rows.append([Btn(text="✅ Tekshirish", callback_data="bots")])
        where = f"«{title}» kanaliga" if title else "kanalingizga"
        what = "bu botni" if len(names) == 1 else "bu botlarni"
        try:
            await bot.send_message(uid,
                f"⚠️ Diqqat! {where} {what} admin qiling.\n"
                "Admin qilmasangiz, reaksiya boti umuman ishlamaydi!" +
                ("" if title else "\n\nBot allaqachon admin bo'lsa, kanaldan bitta postni shu yerga uzating."),
                reply_markup=Kb(inline_keyboard=rows))
        except Exception as e:
            logging.warning("Ogohlantirish yuborilmadi %s: %s", uid, e)
    return warned

@router.callback_query(F.data == "bots")
async def check_bots(c: CallbackQuery, bot: Bot):
    await c.answer()
    if not await warn_bots(bot, c.from_user.id):
        await c.message.answer("✅ Hamma botlar admin qilingan. Endi ishlatishingiz mumkin.")

# ---------- Majburiy obuna ----------
async def missing_subs(bot, uid):
    missing = []
    for chat, url in q("SELECT chat,url FROM subs"):
        try:
            member = await bot.get_chat_member(chat, uid)
            if member.status in ("left", "kicked"):
                missing.append(url)
        except Exception as e:
            logging.warning("Obunani tekshirib bo'lmadi %s: %s", chat, e)
    return missing

def sub_kb(urls):
    rows = [[Btn(text=f"📢 Kanal {i}", url=u)] for i, u in enumerate(urls, 1)]
    return Kb(inline_keyboard=rows + [[Btn(text="✅ Tekshirish", callback_data="check")]])

async def welcome(bot, uid):
    urls = [] if is_admin(uid) else await missing_subs(bot, uid)
    if urls:
        return await bot.send_message(uid, "Botdan foydalanish uchun obuna bo'ling:", reply_markup=sub_kb(urls))
    me = await bot.me()
    await bot.send_message(uid,
        "👋 Salom! Men reaksiya botiman.\n\n"
        "1. Meni kanalga admin qiling (postlarni tahrirlash va o'chirish huquqi bilan).\n"
        "2. Post oxiriga /24 deb yozing.\n\n"
        "/kanallar — kanallaringiz\n/auto 10 — har bir yangi postga 10 ta (0 = o'chirish)\n"
        f"/admin — boshqaruv\n\n👤 Ega: @{OWNER_USER}",
        reply_markup=Kb(inline_keyboard=[[Btn(text="➕ Kanalga qo'shish",
            url=f"https://t.me/{me.username}?startchannel&admin=edit_messages+delete_messages")]]))
    if setting("ad"):
        await bot.send_message(uid, setting("ad"))
    await warn_bots(bot, uid)

private = F.chat.type == "private"

@router.message(private, CommandStart())
async def start(m: Message, bot: Bot, state: FSMContext):
    await state.clear()
    q("INSERT OR IGNORE INTO users(id) VALUES(?)", m.from_user.id)
    if q("SELECT banned FROM users WHERE id=?", m.from_user.id)[0][0]:
        return await m.answer("⛔ Siz bloklangansiz.")
    await welcome(bot, m.from_user.id)

@router.callback_query(F.data == "check")
async def check(c: CallbackQuery, bot: Bot):
    if await missing_subs(bot, c.from_user.id):
        return await c.answer("Hali obuna bo'lmadingiz!", show_alert=True)
    await c.message.delete()
    await welcome(bot, c.from_user.id)

@router.message(private, Command("kanallar"))
async def my_channels(m: Message, bot: Bot):
    if await warn_bots(bot, m.from_user.id):
        return
    rows = q("SELECT title,auto FROM channels WHERE added_by=?", m.from_user.id)
    await m.answer("\n".join(f"• {t} (avto: {a})" for t, a in rows) or "Kanal yo'q.")

@router.message(private, Command("auto"))
async def auto_cmd(m: Message, bot: Bot):
    if await warn_bots(bot, m.from_user.id):
        return
    arg = (m.text.split() + [""])[1]
    if not arg.isdigit():
        return await m.answer("Masalan: /auto 10")
    n = min(int(arg), MAX_REACTIONS)
    q("UPDATE channels SET auto=? WHERE added_by=?", n, m.from_user.id)
    await m.answer(f"✅ Avto-reaksiya: {n}")

# ---------- Admin panel ----------
class Form(StatesGroup):
    value = State()

PROMPTS = {
    "broadcast": "Hammaga yuboriladigan xabarni yuboring (rasm/video ham mumkin):",
    "ad": "Reklama matnini yuboring (o'chirish uchun: -):",
    "addsub": "Format: @kanal https://t.me/kanal\n(yopiq kanal: -100... https://t.me/+havola)\nBot o'sha kanalda admin bo'lsin.",
    "delsub": "O'chiriladigan kanal (@kanal yoki -100...):",
    "addhelper": "Yordamchi bot tokenini yuboring:",
    "delhelper": "O'chiriladigan yordamchi bot useri (@siz):",
    "emojis": "Emojilarni probel bilan yuboring, masalan: 👍 ❤ 🔥",
    "ban": "Bloklanadigan foydalanuvchi ID:",
    "unban": "Blokdan chiqariladigan ID:",
    "addadmin": "Yangi admin ID:",
    "deladmin": "O'chiriladigan admin ID:",
}
OWNER_ONLY = {"addadmin", "deladmin", "addhelper", "delhelper"}
LABELS = [("stats", "📊 Statistika"), ("broadcast", "✉️ Xabar tarqatish"), ("ad", "📣 Reklama"),
          ("emojis", "😍 Emojilar"), ("addsub", "➕ Majburiy obuna"), ("delsub", "➖ Obunani o'chirish"),
          ("addhelper", "🤖 Yordamchi qo'shish"), ("delhelper", "🗑 Yordamchi o'chirish"),
          ("ban", "⛔ Bloklash"), ("unban", "✅ Blokdan chiqarish"),
          ("addadmin", "👮 Admin qo'shish"), ("deladmin", "❌ Admin o'chirish")]

@router.message(private, Command("admin"))
async def admin(m: Message, state: FSMContext):
    await state.clear()
    if not is_admin(m.from_user.id):
        return
    btns = [Btn(text=t, callback_data="a:" + k) for k, t in LABELS]
    await m.answer("⚙️ Boshqaruv paneli", reply_markup=Kb(inline_keyboard=[btns[i:i+2] for i in range(0, len(btns), 2)]))

@router.callback_query(F.data.startswith("a:"))
async def admin_btn(c: CallbackQuery, state: FSMContext):
    key, uid = c.data[2:], c.from_user.id
    if not is_admin(uid) or (key in OWNER_ONLY and uid != OWNER_ID):
        return await c.answer("Ruxsat yo'q", show_alert=True)
    await c.answer()
    if key == "stats":
        n = lambda t: q(f"SELECT COUNT(*) FROM {t}")[0][0]
        names = " ".join("@" + u for (u,) in q("SELECT username FROM helpers"))
        return await c.message.answer(
            f"👥 Foydalanuvchilar: {n('users')}\n📢 Kanallar: {n('channels')}\n"
            f"🤖 Reaksiya botlari: {n('helpers') + 1}\n👮 Adminlar: {n('admins') + 1}\n{names}")
    await state.set_state(Form.value)
    await state.update_data(key=key)
    await c.message.answer(PROMPTS[key] + "\n\nBekor qilish: /admin")

@router.message(private, Form.value)
async def admin_value(m: Message, state: FSMContext, bot: Bot):
    key = (await state.get_data())["key"]
    uid, text = m.from_user.id, (m.text or "").strip()
    await state.clear()
    if not is_admin(uid) or (key in OWNER_ONLY and uid != OWNER_ID):
        return
    try:
        if key == "broadcast":
            ok = 0
            for (user,) in q("SELECT id FROM users WHERE banned=0"):
                try:
                    await m.copy_to(user)
                    ok += 1
                except TelegramRetryAfter as e:
                    await asyncio.sleep(e.retry_after)
                except Exception:
                    pass
                await asyncio.sleep(0.05)
            return await m.answer(f"✅ {ok} kishiga yuborildi.")
        if not text:
            return await m.answer("Matn yuboring.")
        if key == "ad":
            set_setting("ad", "" if text == "-" else text)
        elif key == "emojis":
            set_setting("emojis", text.replace("\ufe0f", ""))
        elif key == "addsub":
            chat, url = text.split()
            await bot.get_chat_member(chat, uid)
            if not url.startswith("https://t.me/"):
                raise ValueError("havola https://t.me/ bilan boshlansin")
            q("INSERT OR REPLACE INTO subs VALUES(?,?)", chat, url)
        elif key == "delsub":
            q("DELETE FROM subs WHERE chat=?", text)
        elif key == "addhelper":
            await m.delete()  # token chatda qolmasin
            me = await helper(text).get_me()
            q("INSERT OR REPLACE INTO helpers VALUES(?,?)", text, me.username)
            return await m.answer(f"✅ @{me.username} qo'shildi. Uni kanalga admin qiling.")
        elif key == "delhelper":
            q("DELETE FROM helpers WHERE username=?", text.lstrip("@"))
        elif key == "ban":
            q("INSERT OR REPLACE INTO users VALUES(?,1)", int(text))
            q("DELETE FROM channels WHERE added_by=?", int(text))
        elif key == "unban":
            q("UPDATE users SET banned=0 WHERE id=?", int(text))
        elif key == "addadmin":
            q("INSERT OR IGNORE INTO admins VALUES(?)", int(text))
        elif key == "deladmin":
            q("DELETE FROM admins WHERE id=?", int(text))
        await m.answer("✅ Bajarildi.")
    except Exception as e:
        await m.answer(f"❌ Xato: {html.escape(str(e))}")

# ---------- Forward orqali reaksiya ----------
async def connect_channel(bot, chat, uid):
    """Bot allaqachon admin bo'lgan, lekin bazada yo'q kanalni ulaydi."""
    try:
        me = await bot.get_chat_member(chat.id, bot.id)
        user = await bot.get_chat_member(chat.id, uid)
    except Exception as e:
        logging.warning("Kanalni tekshirib bo'lmadi %s: %s", chat.id, e)
        return False
    if me.status != "administrator" or user.status not in ("creator", "administrator"):
        return False
    q("INSERT OR IGNORE INTO channels(id,title,added_by) VALUES(?,?,?)", chat.id, chat.title, uid)
    return True

class Fwd(StatesGroup):
    count = State()

@router.message(private, F.forward_origin.type == "channel")
async def forwarded(m: Message, bot: Bot, state: FSMContext):
    uid, origin = m.from_user.id, m.forward_origin
    if q("SELECT 1 FROM users WHERE id=? AND banned=1", uid):
        return
    ch = q("SELECT added_by FROM channels WHERE id=?", origin.chat.id)
    if not ch and await connect_channel(bot, origin.chat, uid):
        ch = [(uid,)]
    if not ch or (ch[0][0] != uid and not is_admin(uid)):
        await m.answer("❌ Bu kanal sizga ulanmagan.")
        return await warn_bots(bot, uid)
    if not is_admin(uid) and await missing_subs(bot, uid):
        return await welcome(bot, uid)
    if await warn_bots(bot, uid, origin.chat.id):
        return
    await state.set_state(Fwd.count)
    await state.update_data(chat=origin.chat.id, msg=origin.message_id)
    await m.answer("Nechta reaksiya bosay? Masalan: /5")

@router.message(private, Fwd.count)
async def forward_count(m: Message, bot: Bot, state: FSMContext):
    text = (m.text or "").strip().lstrip("/")
    if not text.isdecimal() or not 1 <= int(text) <= MAX_REACTIONS:
        return await m.answer("1 dan 100 gacha son yozing. Masalan: /5")
    data = await state.get_data()
    await state.clear()
    done = await react(bot, data["chat"], data["msg"], int(text))
    await m.answer(f"✅ {done} ta reaksiya bosildi." +
                   ("" if done == int(text) else " Ko'proq bosish uchun yordamchi botlar yetarli emas yoki kanalda admin emas."))

async def main():
    logging.basicConfig(level=logging.INFO)
    bot = Bot(TOKEN)
    dp = Dispatcher()
    dp.include_router(router)
    await bot.delete_webhook()
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())

if __name__ == "__main__":
    asyncio.run(main())
