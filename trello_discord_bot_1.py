import discord
from discord import app_commands
import requests
import asyncio
import calendar as pycal
import io
import re
import time
import uuid
from functools import partial
from datetime import datetime, timedelta
import pytz
from PIL import Image, ImageDraw, ImageFont

# ====== ตั้งค่าตรงนี้ ======
import os
DISCORD_TOKEN     = os.environ["DISCORD_TOKEN"]
TRELLO_API_KEY    = os.environ["TRELLO_API_KEY"]
TRELLO_TOKEN      = os.environ["TRELLO_TOKEN"]
TRELLO_BOARD_ID   = os.environ["TRELLO_BOARD_ID"]
NOTIFY_CHANNEL_ID = int(os.environ["NOTIFY_CHANNEL_ID"])
# ==========================

TRELLO_BASE = "https://api.trello.com/1"
TZ = pytz.timezone("Asia/Bangkok")
NOTIFY_TIMES = [(10, 15), (12, 30), (18, 0)]  # ชั่วโมง, นาที — รอบแรกของวันส่งสรุปปฏิทินพ่วงด้วย

# ── ข้อมูลสมาชิก (เพิ่ม/แก้ตรงนี้ที่เดียว) ──────────────────────
# ชื่อ = ชื่อที่อยู่ในชื่อลิสต์ Trello ของคนนั้น, id = Discord user ID (4ก เป็นลิสต์กลาง ไม่มี id)
PEOPLE = {
    "โดม":    {"id": 1447848699718799390, "team": "กราฟิก",   "emoji": "🟣", "color": (155, 114, 207), "desc": "Web master, Support"},
    "ไอซ์":   {"id": 1447848730781945876, "team": "กราฟิก",   "emoji": "🟢", "color": (46, 184, 114),  "desc": "Video, Support, Promotion Shopee, General Affairs"},
    "พี":     {"id": 1448155823623639162, "team": "กราฟิก",   "emoji": "🟡", "color": (232, 179, 38),  "desc": "หน้าร้าน, เบรค, ADS, Event BIC, Merchandise, Support"},
    "4ก":     {"id": None,                "team": "กราฟิก",   "emoji": "🔵", "color": (66, 133, 244),  "desc": "งานกลาง / มอบหมายร่วม"},
    "กาย":    {"id": 1519904425672446073, "team": "กราฟิก",   "emoji": "🟠", "color": (240, 134, 52),  "desc": "Grading, Support, Information"},
    "Best":   {"id": 1328671400726106125, "team": "วิดีโอ",    "emoji": "🔴", "color": (230, 70, 70),   "desc": "ทีมวิดีโอ"},
    "Flow":   {"id": 1447853135665303673, "team": "วิดีโอ",    "emoji": "🩵", "color": (40, 170, 190),  "desc": "ทีมวิดีโอ"},
    "ไอเซฟ":  {"id": 1519619421323264070, "team": "วิดีโอ",    "emoji": "🟤", "color": (140, 100, 70),  "desc": "ทีมวิดีโอ"},
    "ทีมคอนเทนต์": {"id": None, "team": "คอนเทนต์", "emoji": "📝", "color": (180, 90, 40), "desc": "งานกลางทีมคอนเทนต์ / มอบหมายร่วม"},
    "ทีมวีดีโอ": {"id": None,             "team": "วิดีโอ",    "emoji": "🎬", "color": (140, 160, 40),  "desc": "งานกลางทีมวิดีโอ / มอบหมายร่วม"},
    "Stamp":  {"id": 1447873476462645350, "team": "คอนเทนต์", "emoji": "🩷", "color": (236, 110, 170), "desc": "ทีมคอนเทนต์"},
    "SATANG": {"id": 1513433329268166726, "team": "คอนเทนต์", "emoji": "⚫", "color": (70, 75, 95),    "desc": "ทีมคอนเทนต์"},
}
AVATARS = {n: p["emoji"] for n, p in PEOPLE.items()}
MEMBERS = list(PEOPLE.keys())
MEMBER_DISCORD_IDS = {n: p["id"] for n, p in PEOPLE.items() if p["id"]}
DISCORD_ID_TO_MEMBER = {v: k for k, v in MEMBER_DISCORD_IDS.items()}

# เซิร์ฟเวอร์ที่ NOVA ใช้งาน: teams = ทีมที่เซิร์ฟเวอร์นั้นเห็น (สรุปงาน/ปฏิทิน/เมนู), notify_channel_id = ช่องแจ้งเตือนตามเวลา
GUILDS = {
    1447896845501337714: {"name": "4ก", "teams": {"กราฟิก"}, "notify_channel_id": NOTIFY_CHANNEL_ID},
    1565566425098100897: {"name": "Digital Multimedia", "teams": {"กราฟิก", "วิดีโอ", "คอนเทนต์"},
                          "notify_channel_id": 1565572815208456252},
}

def scope_names(guild_id) -> list:
    """รายชื่อสมาชิกที่เซิร์ฟเวอร์นี้เห็น (DM หรือเซิร์ฟเวอร์ที่ไม่รู้จัก = เห็นทุกคน)"""
    cfg = GUILDS.get(guild_id)
    teams = cfg["teams"] if cfg else None
    return [n for n, p in PEOPLE.items() if teams is None or p["team"] in teams]

def notify_targets() -> list:
    return [(gid, cfg["notify_channel_id"], scope_names(gid))
            for gid, cfg in GUILDS.items() if cfg.get("notify_channel_id")]

def member_options(names: list, with_desc: bool = False) -> list:
    return [
        discord.SelectOption(label=f"{PEOPLE[n]['emoji']} {n}", value=n,
                             **({"description": PEOPLE[n]["desc"][:100]} if with_desc else {}))
        for n in names
    ]

# ── Trello helpers ────────────────────────────────────────────────
# แคชสั้นๆ กันยิง API ซ้ำตอนหลายคนกดพร้อมกัน / หลาย step ในคำสั่งเดียว
CACHE_TTL = 15  # วินาที
_cache = {"lists": None, "lists_ts": 0.0, "cards": None, "cards_ts": 0.0}

def invalidate_cache():
    _cache["lists_ts"] = 0.0
    _cache["cards_ts"] = 0.0

def _request_with_retry(method: str, url: str, retries: int = 3, **kwargs):
    """เรียก Trello API พร้อม retry เมื่อเจอปัญหาชั่วคราว (network error / 429 / 5xx)"""
    kwargs.setdefault("timeout", 10)
    last_exc = None
    for attempt in range(retries):
        try:
            r = requests.request(method, url, **kwargs)
        except requests.RequestException as e:
            last_exc = e
            if attempt < retries - 1:
                time.sleep(0.5 * (2 ** attempt))
            continue
        if r.status_code == 429 or r.status_code >= 500:
            last_exc = Exception(f"Trello ตอบ {r.status_code}: {r.text[:200]}")
            if attempt < retries - 1:
                time.sleep(0.5 * (2 ** attempt))
            continue
        return r
    raise last_exc

def _get_lists_sync():
    r = _request_with_retry("GET", f"{TRELLO_BASE}/boards/{TRELLO_BOARD_ID}/lists",
                             params={"key": TRELLO_API_KEY, "token": TRELLO_TOKEN})
    return {lst["name"]: lst["id"] for lst in r.json()}

async def get_lists():
    now = asyncio.get_event_loop().time()
    if _cache["lists"] is not None and now - _cache["lists_ts"] < CACHE_TTL:
        return _cache["lists"]
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(None, _get_lists_sync)
    _cache["lists"], _cache["lists_ts"] = result, now
    return result

def _get_all_cards_sync():
    r = _request_with_retry("GET", f"{TRELLO_BASE}/boards/{TRELLO_BOARD_ID}/cards",
                             params={"key": TRELLO_API_KEY, "token": TRELLO_TOKEN})
    return r.json()

async def get_all_cards():
    now = asyncio.get_event_loop().time()
    if _cache["cards"] is not None and now - _cache["cards_ts"] < CACHE_TTL:
        return _cache["cards"]
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(None, _get_all_cards_sync)
    _cache["cards"], _cache["cards_ts"] = result, now
    return result

def _move_card_sync(card_id, list_id):
    r = _request_with_retry("PUT", f"{TRELLO_BASE}/cards/{card_id}",
                             params={"key": TRELLO_API_KEY, "token": TRELLO_TOKEN},
                             json={"idList": list_id})
    return r.json()

async def move_card(card_id, list_id):
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(None, partial(_move_card_sync, card_id, list_id))
    invalidate_cache()
    return result

async def get_active_entries(names: list = None):
    """งานที่ยังไม่เสร็จ แยกตามเจ้าของลิสต์ — คืน {member: [{name, due, doing, cross}]}"""
    lists = await get_lists()
    done_ids = {v for k, v in lists.items() if "เสร็จ" in k}
    cards = await get_all_cards()
    list_id_to_name = {v: k for k, v in lists.items()}
    result = {}
    for card in cards:
        if card["idList"] in done_ids:
            continue
        list_name = list_id_to_name.get(card["idList"], "")
        member = next((m for m in MEMBERS if m in list_name), None)
        if not member or (names is not None and member not in names):
            continue
        due = None
        if card.get("due"):
            try:
                due = datetime.fromisoformat(card["due"].replace("Z", "+00:00")).astimezone(TZ)
            except Exception:
                pass
        result.setdefault(member, []).append({
            "name": card["name"], "due": due,
            "doing": "กำลังทำ" in list_name,
            "cross": bool(GROUP_RE.search(card.get("desc") or "")),
        })
    return result

async def fetch_member_cards(member: str):
    lists = await get_lists()
    done_ids = {v for k, v in lists.items() if "เสร็จ" in k}
    list_id_to_name = {v: k for k, v in lists.items()}
    cards_raw = await get_all_cards()
    cards = []
    for c in cards_raw:
        ln = list_id_to_name.get(c["idList"], "")
        if c["idList"] in done_ids:
            continue
        if member in ln or member in expand_assignees(parse_assignees(c.get("desc"))):
            cards.append({**c, "list_name": ln})
    return cards

# ── discord setup ─────────────────────────────────────────────────
intents = discord.Intents.default()
intents.message_content = True  # ต้องเปิด "Message Content Intent" ใน Developer Portal ด้วย
client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)

# ── UI helpers ────────────────────────────────────────────────────
def add_cancel_button(view: discord.ui.View):
    btn = discord.ui.Button(label="❌ ยกเลิก", style=discord.ButtonStyle.danger, row=4)
    async def cb(interaction: discord.Interaction):
        await interaction.response.edit_message(content="❌ ยกเลิกแล้ว", view=None)
    btn.callback = cb
    view.add_item(btn)

def trello_link_button(url: str) -> discord.ui.Button:
    return discord.ui.Button(label="🔗 เปิดใน Trello", url=url, style=discord.ButtonStyle.link)

# ── สไตล์ข้อความรวมของ NOVA ───────────────────────────────────────
# สี: เขียว=สำเร็จ แดง=เตือนด่วน ส้ม=สรุป/ติดตาม ม่วง=ข้อมูลทั่วไป
C_OK, C_ALERT, C_WARN, C_INFO = 0x2ECC71, 0xE24B4A, 0xE67E22, 0x7F77DD

def due_dt_of(card: dict):
    """เวลากำหนดส่งของการ์ด (เขตเวลาไทย) — None ถ้าไม่มี"""
    if not card.get("due"):
        return None
    try:
        return datetime.fromisoformat(card["due"].replace("Z", "+00:00")).astimezone(TZ)
    except Exception:
        return None

def iso_to_ts(due_iso: str) -> int:
    return int(pytz.utc.localize(datetime.strptime(due_iso, "%Y-%m-%dT%H:%M:%S.000Z")).timestamp())

def task_line(icon: str, name: str, when: str = None, owner: str = None, extra: str = "") -> str:
    """บรรทัดงานรูปแบบเดียวกันทุกที่: `ไอคอน เวลา • เจ้าของ • ชื่องาน`"""
    parts = [p for p in (when, owner) if p] + [name]
    return f"{icon} " + " • ".join(parts) + extra

def when_label(dt: datetime) -> str:
    """วันที่ + เวลา + เวลาที่เหลือ เช่น '15/12 18:00 (ใน 1 วัน)' ('ทั้งวัน' = 23:59)"""
    return f"{dt.day}/{dt.month} {format_due_time(dt)} ({rel_time(dt)})"

def rel_time(dt: datetime) -> str:
    return f"<t:{int(dt.timestamp())}:R>"  # Discord แสดงเป็น "ใน 7 ชั่วโมง" / "3 วันที่แล้ว" และอัปเดตเอง

def sort_by_due(cards: list) -> list:
    return sorted(cards, key=lambda c: c.get("due") or "9999")

def cards_cap_note(total: int, shown: int = 25) -> str:
    return f" (แสดง {shown} จาก {total} งาน เรียงตามความเร่งด่วน)" if total > shown else ""

# ── คนสั่งงาน: เก็บลง desc ของ card แล้ว DM กลับเมื่องานเสร็จ ─────
REQUESTER_RE = re.compile(r"สั่งโดย: <@(\d+)>")

ASSIGNEES_RE = re.compile(r"^ผู้รับผิดชอบ:\s*(.+)$", re.M)
GROUP_RE = re.compile(r"^กลุ่มงาน:\s*(\w+)$", re.M)

def parse_assignees(desc: str) -> list:
    m = ASSIGNEES_RE.search(desc or "")
    return [x.strip() for x in m.group(1).split(",") if x.strip()] if m else []

def expand_assignees(tokens: list) -> list:
    """แปลงโทเคน 'ทีม:กราฟิก' เป็นสมาชิกทุกคนในทีม (ที่มี Discord ID) รวมกับรายบุคคล"""
    out = []
    for t in tokens or []:
        if t.startswith("ทีม:"):
            out += [n for n, p in PEOPLE.items() if p["team"] == t[4:] and p["id"]]
        elif t in PEOPLE:
            out.append(t)
    return list(dict.fromkeys(out))

def display_assignee(token: str) -> str:
    return "ทีม" + token[4:] if token.startswith("ทีม:") else token

def build_desc(note: str, interaction: discord.Interaction = None, assignees: list = None,
               group: str = None) -> str:
    parts = []
    if note:
        parts.append(note)
    if assignees:
        parts.append("ผู้รับผิดชอบ: " + ", ".join(assignees))
    if group:
        parts.append(f"กลุ่มงาน: {group}")
    if interaction is not None:
        u = interaction.user
        parts.append(f"---\nสั่งโดย: <@{u.id}> ({u.display_name})")
    return "\n\n".join(parts)

def notify_channel_ids() -> set:
    return {cid for _gid, cid, _names in notify_targets()}

def _group_remaining(snapshot: list, id_to_name: dict, done_ids: set, finished: set, desc: str):
    """การ์ดของทีมที่ยังไม่เสร็จในงานข้ามทีมเดียวกัน เป็น [(การ์ด, ชื่อลิสต์)] (None = ไม่ใช่งานข้ามทีม)"""
    gm = GROUP_RE.search(desc or "")
    if not gm:
        return None
    marker = f"กลุ่มงาน: {gm.group(1)}"
    return [(c, id_to_name.get(c["idList"], "?")) for c in snapshot
            if c["id"] not in finished and c["idList"] not in done_ids and marker in (c.get("desc") or "")]

async def notify_requesters(items: list, completer):
    """DM คนสั่งงาน — รวมงานของคนเดียวกันเป็นข้อความเดียว (งานข้ามทีมแจ้งเมื่อครบทุกทีม)"""
    by_uid = {}
    for it in items:
        m = REQUESTER_RE.search(it["desc"])
        if not m or int(m.group(1)) == completer.id or it["left"]:
            continue
        by_uid.setdefault(int(m.group(1)), []).append(it)
    for uid, its in by_uid.items():
        try:
            user = client.get_user(uid) or await client.fetch_user(uid)
            title = "✅ งานที่คุณสั่งเสร็จแล้ว" + (f" ({len(its)} งาน)" if len(its) > 1 else "")
            desc = "\n".join(task_line("✅", it["name"], extra=" — 🔗 ครบทุกทีมแล้ว" if it["left"] == [] else "") for it in its)[:3900]
            embed = discord.Embed(title=title, description=desc, color=C_OK, timestamp=datetime.now(TZ))
            embed.set_footer(text=f"ทำเสร็จโดย {completer.display_name}")
            await user.send(embed=embed)
        except Exception as e:
            print(f"notify_requesters error ({uid}): {e}")

async def announce_done(items: list, user, skip_channel_id: int = None):
    """ประกาศลงห้องกลางของแต่ละเซิร์ฟเวอร์ (เฉพาะงานที่เซิร์ฟเวอร์นั้นเห็นทีม) — หลายงานรวมเป็นข้อความเดียว"""
    try:
        mentioned = {user.id}
        for _gid, cid, names in notify_targets():
            if cid == skip_channel_id:
                continue
            visible = [it for it in items if it["owner"] is None or it["owner"] in names]
            if not visible:
                continue
            # แท็กคนของทีมที่ยังไม่เสร็จ (เฉพาะคนที่ห้องนี้เห็น และแท็กคนละครั้งต่อรอบ ไม่แท็กคนที่เพิ่งกดเสร็จ)
            ping = {u for it in visible for u in it.get("ping_ids", ())
                    if DISCORD_ID_TO_MEMBER.get(u) in names} - mentioned
            def line(it):
                who = f"{AVATARS.get(it['owner'], '')} {it['owner']}" if it["owner"] else None
                note = ""
                if it["left"] is not None:
                    note = f" — 🔗 เหลือ {', '.join(it['left'])}" if it["left"] else " — 🔗 ครบทุกทีมแล้ว 🎉"
                return task_line("✅", it["name"], owner=who, extra=note)
            title = "✅ งานเสร็จแล้ว" + (f" ({len(visible)} งาน)" if len(visible) > 1 else "")
            embed = discord.Embed(title=title, description="\n".join(line(it) for it in visible[:25])[:4000]
                                  + (f"\n…และอีก {len(visible) - 25} งาน" if len(visible) > 25 else ""),
                                  color=C_OK, timestamp=datetime.now(TZ))
            embed.set_footer(text=f"ทำเสร็จโดย {user.display_name}")
            try:
                channel = client.get_channel(cid) or await client.fetch_channel(cid)
                await channel.send(content=" ".join(f"<@{u}>" for u in sorted(ping)) or None, embed=embed,
                                   allowed_mentions=discord.AllowedMentions(users=[discord.Object(u) for u in ping]))
                mentioned |= ping
            except Exception as e:
                print(f"announce_done send error (channel {cid}): {e}")
    except Exception as e:
        print(f"announce_done error: {e}")

async def complete_cards(card_ids: list, done_list_id: str, user, skip_channel_id: int = None):
    """ย้ายการ์ดหลายใบไป 'เสร็จแล้ว' (อ่าน Trello ครั้งเดียว) → DM คนสั่ง → ประกาศห้องกลางเป็นข้อความเดียว
    คืน (moved, failed) เป็นรายการ card dict; การ์ดที่เสร็จอยู่แล้วจะข้ามไปเงียบๆ"""
    lists = await get_lists()
    id_to_name = {v: k for k, v in lists.items()}
    done_ids = {v for k, v in lists.items() if "เสร็จ" in k}
    snapshot = await get_all_cards()
    wanted_ids = set(card_ids)
    loop = asyncio.get_running_loop()
    moved, failed = [], []
    for c in snapshot:
        if c["id"] not in wanted_ids or c["idList"] in done_ids:
            continue
        try:
            await loop.run_in_executor(None, partial(_move_card_sync, c["id"], done_list_id))
            moved.append(c)
        except Exception as e:
            print(f"complete_cards move error ({c['id']}): {e}")
            failed.append(c)
    invalidate_cache()
    if moved:
        finished = {c["id"] for c in moved}
        items = [{
            "id": c["id"], "name": c["name"], "desc": c.get("desc") or "",
            "owner": _member_of_list(id_to_name.get(c["idList"], "")),
        } for c in moved]
        for it, c in zip(items, moved):
            remaining = _group_remaining(snapshot, id_to_name, done_ids, finished, c.get("desc"))
            it["left"] = None if remaining is None else [ln for _c, ln in remaining]
            it["ping_ids"] = set().union(*(card_owner_ids(rc, ln) for rc, ln in remaining)) if remaining else set()
        await notify_requesters(items, user)
        await announce_done(items, user, skip_channel_id)
    return moved, failed

def _target_list_id(lists: dict, member: str):
    """ลิสต์ปลายทางของคน/ทีม: เอาลิสต์ 'รอดำเนินการ' ก่อน ไม่เจอค่อยเอาลิสต์แรกที่มีชื่อ"""
    return next((lid for lname, lid in lists.items()
                 if member in lname and "เสร็จ" not in lname and "กำลังทำ" not in lname), None) \
        or next((lid for lname, lid in lists.items() if member in lname), None)

def _reassign_desc(desc: str, old_owner, new_member: str) -> str:
    """แก้บรรทัด 'ผู้รับผิดชอบ:' ในรายละเอียดการ์ดตอนย้ายเจ้าของ (ไม่งั้นการแท็กยังตามไปที่ทีมเดิม)"""
    tokens = parse_assignees(desc)
    if not tokens:
        return desc
    team_tok = "ทีม:" + PEOPLE[new_member]["team"]
    kept = [t for t in tokens if t not in (old_owner, team_tok, new_member)]
    first = new_member if PEOPLE[new_member]["id"] else team_tok
    line = "ผู้รับผิดชอบ: " + ", ".join([first] + kept)
    return ASSIGNEES_RE.sub(lambda m: line, desc, count=1)

def _reassign_card_sync(card_id: str, list_id: str, desc: str = None):
    body = {"idList": list_id}
    if desc is not None:
        body["desc"] = desc
    r = _request_with_retry("PUT", f"{TRELLO_BASE}/cards/{card_id}",
                            params={"key": TRELLO_API_KEY, "token": TRELLO_TOKEN}, json=body)
    return r.json()

async def announce_reassign(moved: list, new_member: str, actor, claim: bool):
    """ประกาศห้องกลางว่าใครรับ/มอบหมายงานอะไรจากใครไปให้ใคร (เฉพาะห้องที่เห็นทีมที่เกี่ยวข้อง)"""
    try:
        to = f"{AVATARS.get(new_member, '')} {new_member}"
        title = f"🙋 {actor.display_name} รับงาน" if claim else f"🔁 {actor.display_name} มอบหมายงานให้ {to}"
        for _gid, cid, names in notify_targets():
            vis = [(c, o) for c, o in moved if o is None or o in names or new_member in names]
            if not vis:
                continue
            lines = []
            for c, o in vis[:25]:
                dd = due_dt_of(c)
                frm = f"{AVATARS.get(o, '')} {o}" if o else "ไม่ระบุ"
                nm = c["name"] if len(c["name"]) <= 90 else c["name"][:89] + "…"
                lines.append(task_line("🔁", nm, when_label(dd) if dd else "ไม่มีกำหนด", f"{frm} → {to}"))
            if len(vis) > 25:
                lines.append(f"…และอีก {len(vis) - 25} งาน")
            embed = discord.Embed(title=title + (f" ({len(vis)} งาน)" if len(vis) > 1 else ""),
                                  description="\n".join(lines)[:4000], color=C_INFO, timestamp=datetime.now(TZ))
            try:
                channel = client.get_channel(cid) or await client.fetch_channel(cid)
                await channel.send(embed=embed)
            except Exception as e:
                print(f"announce_reassign send error (channel {cid}): {e}")
    except Exception as e:
        print(f"announce_reassign error: {e}")

async def notify_reassigned(new_member: str, cards: list, actor):
    """DM คนที่ได้รับมอบหมายงาน (ข้ามถ้าส่งคืนให้ลิสต์กลางของทีม)"""
    uid = MEMBER_DISCORD_IDS.get(new_member)
    if not uid:
        return
    try:
        lines = []
        for c in cards[:25]:
            dd = due_dt_of(c)
            nm = c["name"] if len(c["name"]) <= 100 else c["name"][:99] + "…"
            lines.append(task_line("⏳" if dd else "📋", nm, when_label(dd) if dd else "ไม่มีกำหนด"))
        embed = discord.Embed(title=f"📥 {actor.display_name} มอบหมายงานให้คุณ" + (f" ({len(cards)} งาน)" if len(cards) > 1 else ""),
                              description="\n".join(lines)[:4000], color=C_INFO, timestamp=datetime.now(TZ))
        user = client.get_user(uid) or await client.fetch_user(uid)
        await user.send(embed=embed)
    except Exception as e:
        print(f"notify_reassigned error ({new_member}): {e}")

async def reassign_cards(card_ids: list, new_member: str, actor):
    """ย้ายการ์ดไปเป็นของ new_member (คนหรือลิสต์กลางของทีม) — แก้ผู้รับผิดชอบในรายละเอียด ประกาศห้องกลาง และ DM
    คืน (moved, failed) เป็นรายการ card dict"""
    lists = await get_lists()
    id_to_name = {v: k for k, v in lists.items()}
    done_ids = {v for k, v in lists.items() if "เสร็จ" in k}
    target = _target_list_id(lists, new_member)
    if not target:
        raise ValueError(f"ไม่พบลิสต์ของ {new_member} ในบอร์ด")
    wanted = set(card_ids)
    loop = asyncio.get_running_loop()
    moved, failed = [], []
    for c in await get_all_cards():
        if c["id"] not in wanted or c["idList"] in done_ids or c["idList"] == target:
            continue
        old_owner = _member_of_list(id_to_name.get(c["idList"], ""))
        desc = c.get("desc") or ""
        new_desc = _reassign_desc(desc, old_owner, new_member)
        try:
            await loop.run_in_executor(None, partial(_reassign_card_sync, c["id"], target, new_desc if new_desc != desc else None))
            moved.append((c, old_owner))
        except Exception as e:
            print(f"reassign error ({c['id']}): {e}")
            failed.append(c)
    invalidate_cache()
    if moved:
        claim = DISCORD_ID_TO_MEMBER.get(actor.id) == new_member
        await announce_reassign(moved, new_member, actor, claim)
        if not claim:
            await notify_reassigned(new_member, [c for c, _ in moved], actor)
    return [c for c, _ in moved], failed

async def complete_card(card_id: str, done_list_id: str, user, card_name: str = None, skip_channel_id: int = None):
    """ย้ายการ์ดใบเดียวไป 'เสร็จแล้ว' (ปุ่ม/คำสั่งที่ทำทีละงาน)"""
    moved, failed = await complete_cards([card_id], done_list_id, user, skip_channel_id)
    if failed and not moved:
        raise RuntimeError("ย้ายการ์ดใน Trello ไม่สำเร็จ")

async def find_duplicate_active_card(card_name: str):
    lists = await get_lists()
    done_ids = {v for k, v in lists.items() if "เสร็จ" in k}
    cards = await get_all_cards()
    wanted = strip_date_prefix(card_name)
    return next((c for c in cards
                 if c["idList"] not in done_ids and strip_date_prefix(c["name"]) == wanted), None)

# ── rate limit สำหรับคนนอกทีม: สร้างได้ไม่เกิน 5 งาน/ชั่วโมง ──────
CARD_RATE_LIMIT = 5
CARD_RATE_WINDOW = 3600  # วินาที
_card_create_log: dict = {}  # user_id -> [เวลาที่สร้างสำเร็จ]

def check_rate_limit(user_id: int) -> bool:
    now = time.time()
    log = [t for t in _card_create_log.get(user_id, []) if now - t < CARD_RATE_WINDOW]
    _card_create_log[user_id] = log
    return len(log) < CARD_RATE_LIMIT

def record_card_creation(user_id: int):
    _card_create_log.setdefault(user_id, []).append(time.time())

SOON_HOURS = 48          # งานที่ครบภายในกี่ชั่วโมงถือว่า "ใกล้ครบ"
SUMMARY_MAX_PER_PERSON = 4

def _due_phrase(due: datetime, now: datetime) -> str:
    if due < now:
        mins = int((now - due).total_seconds() // 60)
        return f"เลย {mins // 1440} วัน" if mins >= 1440 else f"เลย {max(mins // 60, 1)} ชม."
    all_day = (due.hour, due.minute) == (23, 59)
    clock = "" if all_day else f" {due.strftime('%H:%M')}"
    if due.date() == now.date():
        return f"วันนี้{clock}"
    if due.date() == (now + timedelta(days=1)).date():
        return f"พรุ่งนี้{clock}"
    return f"{due.day}/{due.month}{clock}"

SUMMARY_EMBED_BUDGET = 5400  # Discord จำกัดตัวอักษรรวมต่อ embed ที่ 6000 — เกินแล้วขึ้น embed ต่อไป

def _summary_line(e: dict, now: datetime) -> str:
    name = e["name"] if len(e["name"]) <= 100 else e["name"][:99] + "…"
    cross = " 🔗" if e["cross"] else ""
    if e["due"] is None:
        return task_line("🔄" if e["doing"] else "📋", name, "ไม่มีกำหนด", extra=cross)
    icon = "⚠️" if e["due"] < now else ("🔄" if e["doing"] else "⏳")
    return task_line(icon, name, when_label(e["due"]), extra=cross)

def _chunk_lines(lines: list) -> list:
    chunks, cur = [], ""
    for line in lines:
        line = line if len(line) <= 1000 else line[:997] + "…"
        if cur and len(cur) + len(line) + 1 > 1024:
            chunks.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        chunks.append(cur)
    return chunks

def build_summary_embeds(title: str, color: int, now: datetime, active: dict) -> list:
    """สรุปงานค้างครบทุกงาน แยกรายคน เรียงเลยกำหนด → ใกล้ครบ → ไม่มีกำหนด พร้อมวันที่/เวลา
    ถ้ายาวเกินขีดจำกัดของ Discord จะแบ่งเป็นหลาย embed (ส่งต่อกันตามลำดับ)"""
    first = discord.Embed(title=title, color=color, timestamp=now)
    if not active:
        first.description = "ไม่มีงานค้างเลย ดีเยี่ยม 🎉"
        return [first]
    soon_limit = now + timedelta(hours=SOON_HOURS)
    total = overdue_all = soon_all = 0
    blocks = []
    for member in [m for m in PEOPLE if m in active] + [m for m in active if m not in PEOPLE]:
        entries = sorted(active[member], key=lambda e: (e["due"] is None, e["due"] or now))
        overdue = [e for e in entries if e["due"] and e["due"] < now]
        soon = [e for e in entries if e["due"] and now <= e["due"] <= soon_limit]
        total += len(entries); overdue_all += len(overdue); soon_all += len(soon)
        tag = ""
        if overdue or soon:
            tag = " (" + " · ".join(x for x in (f"⚠️ เลย {len(overdue)}" if overdue else "",
                                                 f"⏳ ใกล้ครบ {len(soon)}" if soon else "") if x) + ")"
        blocks.append((f"{AVATARS.get(member, '')} {member} — {len(entries)} งาน{tag}",
                       [_summary_line(e, now) for e in entries]))
    first.title += f" ({total} งาน)"
    first.description = f"⚠️ เลยกำหนด **{overdue_all}** • ⏳ ครบภายใน {SOON_HOURS} ชม. **{soon_all}**"
    embeds = [first]
    for name, lines in blocks:
        for n, chunk in enumerate(_chunk_lines(lines)):
            fname = name if n == 0 else f"{name} (ต่อ)"
            cur = embeds[-1]
            if len(cur.fields) >= 25 or len(cur) + len(fname) + len(chunk) > SUMMARY_EMBED_BUDGET:
                cur = discord.Embed(title=f"{title} (ต่อ)", color=color, timestamp=now)
                embeds.append(cur)
            cur.add_field(name=fname, value=chunk, inline=False)
    return embeds

async def send_summary(send, embeds: list, **kw):
    """ส่ง embed สรุปต่อกันตามลำดับ ปุ่ม 'ดูงานเลยกำหนด' อยู่ที่ข้อความสุดท้าย"""
    for n, e in enumerate(embeds):
        extra = dict(kw)
        if n == len(embeds) - 1:
            extra["view"] = StatusView()
        await send(embed=e, **extra)

def add_lines_fields(embed: discord.Embed, name: str, lines: list):
    """ใส่รายการเป็น field โดยแบ่งเป็นหลาย field เมื่อยาวเกิน 1024 ตัวอักษร (ขีดจำกัดของ Discord)
    และไม่ให้ embed เกิน 25 field / 6000 ตัวอักษรรวม — ส่วนที่เกินจะแจ้งไว้ใน footer"""
    chunks, cur = [], ""
    for line in lines:
        line = line if len(line) <= 1000 else line[:997] + "…"
        if cur and len(cur) + len(line) + 1 > 1024:
            chunks.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        chunks.append(cur)
    for i, chunk in enumerate(chunks):
        fname = name if i == 0 else f"{name} (ต่อ)"
        if len(embed.fields) >= 25 or len(embed) + len(fname) + len(chunk) > 5800:
            embed.set_footer(text="แสดงไม่ครบทุกงาน — ดูของตัวเองทั้งหมดได้ที่ /mywork")
            return
        embed.add_field(name=fname, value=chunk, inline=False)

# ── /status ───────────────────────────────────────────────────────
@tree.command(name="status", description="ดูสรุปงานของทีมตอนนี้")
async def status_command(interaction: discord.Interaction):
    await interaction.response.defer()
    try:
        active = await get_active_entries(scope_names(interaction.guild_id))
        await send_summary(interaction.followup.send,
                           build_summary_embeds("📋 งานที่ยังไม่เสร็จ", C_INFO, datetime.now(TZ), active))
    except Exception as e:
        await interaction.followup.send(f"❌ เกิดข้อผิดพลาด: {e}")

class DoneCardButton(discord.ui.DynamicItem[discord.ui.Button],
                     template=r"nova:done:(?P<card_id>[0-9a-f]{24})"):
    """ปุ่ม 'เสร็จแล้ว' บนข้อความแจ้งเตือน deadline — custom_id มี card id จึงกดได้แม้บอทรีสตาร์ท"""
    def __init__(self, card_id: str):
        super().__init__(discord.ui.Button(
            label="✅ เสร็จแล้ว", style=discord.ButtonStyle.success, custom_id=f"nova:done:{card_id}"
        ))
        self.card_id = card_id

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match, /):
        return cls(match["card_id"])

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            lists = await get_lists()
            target = next((v for k, v in lists.items() if "เสร็จ" in k), None)
            if not target:
                await interaction.followup.send("❌ ไม่พบลิสต์ 'เสร็จแล้ว' ในบอร์ด", ephemeral=True)
                return
            await complete_card(self.card_id, target, interaction.user)
            view = discord.ui.View.from_message(interaction.message, timeout=None)
            for child in view.children:
                if getattr(child, "custom_id", None) == self.item.custom_id:
                    child.disabled = True
                    child.label = "✅ เสร็จแล้ว!"
            await interaction.message.edit(view=view)
        except Exception as e:
            await interaction.followup.send(f"❌ เกิดข้อผิดพลาด: {e}", ephemeral=True)

class DeadlineDoneView(discord.ui.View):
    def __init__(self, card_id: str, card_url: str):
        super().__init__(timeout=None)
        self.add_item(trello_link_button(card_url))
        self.add_item(DoneCardButton(card_id))

# ── background: deadline alert (เช็คทุก 5 นาที) ──────────────────
ALERT_TITLE = "🚨 งานใกล้ครบกำหนด"
ALERT_CHUNK = 25  # งานต่อข้อความ (เท่ากับจำนวนตัวเลือกสูงสุดของเมนู)

def card_owner_ids(card: dict, list_name: str) -> set:
    """Discord ID ของคนที่ควรถูกแท็ก: เจ้าของลิสต์ (ลิสต์กลางทีม = ทุกคนในทีม) + ผู้รับผิดชอบที่ระบุใน desc"""
    names = []
    owner = _member_of_list(list_name)
    if owner:
        p = PEOPLE[owner]
        names += [owner] if p["id"] else [n for n, q in PEOPLE.items() if q["id"] and q["team"] == p["team"]]
    names += expand_assignees(parse_assignees(card.get("desc")))
    return {MEMBER_DISCORD_IDS[n] for n in names if n in MEMBER_DISCORD_IDS}

def _parse_alert_message(msg) -> set:
    """รหัสการ์ดที่อยู่ในข้อความแจ้งเตือนของบอท: แบบเดิม (ปุ่ม nova:done:<id>) และแบบรวม (ตัวเลือกในเมนู)"""
    found = set()
    is_new = bool(msg.embeds) and (msg.embeds[0].title or "").startswith(ALERT_TITLE)
    for row in msg.components:
        for comp in getattr(row, "children", []):
            custom_id = getattr(comp, "custom_id", None) or ""
            if custom_id.startswith("nova:done:"):
                found.add(custom_id.split(":")[-1])
            elif is_new and custom_id == QUICKDONE_ID:
                found.update(o.value for o in getattr(comp, "options", []))
    return found

async def alerted_cards_from_history(hours: int = 26) -> set:
    """อ่านข้อความแจ้งเตือนเดดไลน์ที่บอทส่งไปแล้วในห้องกลาง เพื่อไม่ส่งซ้ำหลังรีสตาร์ต/deploy
    (ค่า alerted อยู่ในหน่วยความจำ จึงหายทุกครั้งที่รีสตาร์ต)"""
    found = set()
    since = datetime.now(TZ) - timedelta(hours=hours)
    for _gid, cid, _names in notify_targets():
        try:
            channel = client.get_channel(cid) or await client.fetch_channel(cid)
            async for msg in channel.history(limit=300, after=since):
                if msg.author.id == client.user.id:
                    found |= _parse_alert_message(msg)
        except Exception as e:
            print(f"alerted history error (channel {cid}): {e}")
    return found

def build_alert_embed(items: list, now: datetime) -> discord.Embed:
    """items: [{card, due, owner}] เรียงตามเวลาครบกำหนด"""
    lines = []
    for it in items:
        c = it["card"]
        name = c["name"] if len(c["name"]) <= 70 else c["name"][:69] + "…"
        who = f"{AVATARS.get(it['owner'], '')} {it['owner']}" if it["owner"] else "ทีม"
        label = name.replace("[", "\\[").replace("]", "\\]")  # วงเล็บเหลี่ยมในชื่องานทำให้ลิงก์ markdown พัง
        lines.append(task_line("⏳", f"[{label}]({c['url']})", when_label(it["due"]), who))
    embed = discord.Embed(title=f"{ALERT_TITLE} ({len(items)} งาน)", color=C_ALERT, timestamp=now,
                          description="\n".join(lines)[:4000])
    embed.set_footer(text="เสร็จแล้วเลือกจากเมนูด้านล่างได้เลย (เลือกหลายงานได้ ต้องกดยืนยัน)")
    return embed

async def send_deadline_alerts(fresh: list, now: datetime):
    """ส่งแจ้งเตือนรอบนี้ — หนึ่งข้อความ (ไม่เกิน ALERT_CHUNK งาน) ต่อห้อง แท็กเจ้าของงาน (แท็กคนละครั้งต่อรอบ)"""
    mentioned = set()
    for _gid, cid, names in notify_targets():
        visible = sorted((f for f in fresh if f["owner"] is None or f["owner"] in names), key=lambda f: f["due"])
        if not visible:
            continue
        try:
            channel = client.get_channel(cid) or await client.fetch_channel(cid)
            ids = set().union(*(f["ids"] for f in visible))
            for n in range(0, len(visible), ALERT_CHUNK):
                chunk = visible[n:n + ALERT_CHUNK]
                to_ping = (ids - mentioned) if n == 0 else set()
                await channel.send(
                    content=" ".join(f"<@{u}>" for u in sorted(to_ping)) or None,
                    embed=build_alert_embed(chunk, now),
                    view=QuickDoneView([f["card"] for f in chunk], persistent=True),
                    allowed_mentions=discord.AllowedMentions(users=[discord.Object(u) for u in to_ping]),
                )
            mentioned |= ids
        except Exception as e:
            print(f"deadline send error (channel {cid}): {e}")

async def deadline_alert():
    await client.wait_until_ready()
    alerted = await alerted_cards_from_history()
    print(f"🔁 โหลดรายการที่แจ้งเตือนไปแล้วจากประวัติห้อง: {len(alerted)} งาน")
    while not client.is_closed():
        try:
            now = datetime.now(TZ)
            cards = await get_all_cards()
            lists = await get_lists()
            done_ids = {v for k, v in lists.items() if "เสร็จ" in k}
            list_id_to_name = {v: k for k, v in lists.items()}
            fresh = []

            for card in cards:
                if not card.get("due"):
                    continue
                # ถ้า card เสร็จแล้วให้ reset alerted เผื่อ reopen
                if card["idList"] in done_ids:
                    alerted.discard(card["id"])
                    continue
                if card["id"] in alerted:
                    continue

                due_dt = datetime.fromisoformat(card["due"].replace("Z", "+00:00")).astimezone(TZ)
                diff_hours = (due_dt - now).total_seconds() / 3600

                if 0 < diff_hours <= 24:
                    list_name = list_id_to_name.get(card["idList"], "")
                    fresh.append({"card": card, "due": due_dt, "owner": _member_of_list(list_name),
                                  "ids": card_owner_ids(card, list_name)})
                elif diff_hours <= 0:
                    alerted.discard(card["id"])

            if fresh:
                await send_deadline_alerts(fresh, now)
                alerted.update(f["card"]["id"] for f in fresh)
                print(f"⚠️ แจ้งเตือนเดดไลน์ {len(fresh)} งาน")
        except Exception as e:
            print(f"deadline alert error: {e}")
        await asyncio.sleep(300)

async def post_daily_summary(cid: int, names: list, now: datetime, title_prefix: str = ""):
    channel = client.get_channel(cid) or await client.fetch_channel(cid)
    active = await get_active_entries(names)
    embeds = build_summary_embeds(f"{title_prefix}⏰ สรุปงานประจำวัน — {now.strftime('%-H:%M น.')}", C_WARN, now, active)
    await send_summary(channel.send, embeds)

# ── background: daily notify (ใช้ last_sent กันยิงซ้ำ) ───────────
NO_SUMMARY_WEEKDAYS = {6}  # วันอาทิตย์ไม่ส่งสรุปประจำวัน (ห้องกลางและ DM) — เหลือเฉพาะแจ้งเตือนงานใกล้เดดไลน์

def daily_summary_allowed(now: datetime) -> bool:
    return now.weekday() not in NO_SUMMARY_WEEKDAYS

async def daily_notify():
    await client.wait_until_ready()
    last_sent: set = set()
    while not client.is_closed():
        now = datetime.now(TZ)
        today = now.date()
        last_sent = {k for k in last_sent if k[0] == today}  # ล้าง key เก่า
        if not daily_summary_allowed(now):
            await asyncio.sleep(30)
            continue
        for h, mn in NOTIFY_TIMES:
            key = (today, h, mn)
            if now.hour == h and now.minute == mn and key not in last_sent:
                last_sent.add(key)
                for _gid, cid, names in notify_targets():
                    try:
                        await post_daily_summary(cid, names, now)
                        print(f"✓ แจ้งเตือนประจำเวลา {h}:{mn:02d} สำเร็จ (channel {cid})")
                        if (h, mn) == NOTIFY_TIMES[0]:  # รอบแรกของวัน: พ่วงสรุปปฏิทิน
                            channel = client.get_channel(cid) or await client.fetch_channel(cid)
                            await post_daily_calendar(channel, names)
                    except Exception as e:
                        print(f"notify error (channel {cid}): {e}")
                await send_personal_summaries(now, h, mn)
        await asyncio.sleep(30)

# ══════════════════════════════════════════════════════════════════
# /newcard  FLOW: สมาชิก → หัวข้อ → ชื่องาน+หมายเหตุ → วันที่ → เวลา
# ══════════════════════════════════════════════════════════════════

CATEGORIES = [
    ("🏪", "หน้าร้าน"),
    ("☕", "เบรค"),
    ("🎨", "เกรดดิ้ง"),
    ("🎬", "วีดีโอ"),
    ("🌐", "เว็บไซต์"),
    ("📌", "อื่นๆ"),
]

# หัวข้องานแยกตามทีม — ร่างจากหัวข้อที่ใช้จริงในการ์ดบน Trello (ทีมวิดีโอ/คอนเทนต์ข้อมูลน้อย แก้รายการตรงนี้ได้เลย)
TEAM_CATEGORIES = {
    "กราฟิก": [("🏪", "หน้าร้าน"), ("🌐", "เว็บไซต์"), ("🎨", "เกรดดิ้ง"), ("🎪", "อีเว้นท์"),
               ("☕", "เบรค"), ("🎬", "วีดีโอ"), ("📌", "อื่นๆ")],
    "วิดีโอ": [("🎬", "วีดีโอ"), ("☕", "เบรค"), ("📌", "อื่นๆ")],
    "คอนเทนต์": [("🌐", "เว็บไซต์"), ("📌", "อื่นๆ")],
}

def category_icon(name: str) -> str:
    for cats in [CATEGORIES, *TEAM_CATEGORIES.values()]:
        for ic, nm in cats:
            if nm == name:
                return ic
    return "📌"

def categories_for(member: str, assignees: list = None) -> list:
    """หัวข้อที่เลือกได้: รวมของทุกทีมที่เกี่ยวข้อง (ไม่ซ้ำ) — ไม่รู้ทีมให้ใช้ชุดกลาง"""
    teams = []
    def add(t):
        if t in TEAM_CATEGORIES and t not in teams:
            teams.append(t)
    if member in PEOPLE:
        add(PEOPLE[member]["team"])
    for tok in assignees or []:
        if tok.startswith("ทีม:"):
            add(tok[4:])
        elif tok in PEOPLE:
            add(PEOPLE[tok]["team"])
    if not teams:
        return list(CATEGORIES)
    out, seen = [], set()
    for t in teams:
        for ic, nm in TEAM_CATEGORIES[t]:
            if nm not in seen:
                seen.add(nm)
                out.append((ic, nm))
    return out[:25]

def make_placements(tokens: list) -> list:
    """หนึ่งการ์ดต่อทีมที่เกี่ยวข้อง: [(ลิสต์ที่วาง, โทเคนผู้รับผิดชอบของการ์ดนั้น)]
    ทีมที่เลือกทั้งทีม → ลิสต์กลางของทีม, คนรายบุคคลของทีมที่ไม่ได้เลือกทั้งทีม → ลิสต์คนแรกของทีมนั้น"""
    teams = [t[4:] for t in tokens if t.startswith("ทีม:")]
    people = [t for t in tokens if not t.startswith("ทีม:")]
    order = TEAM_ORDER + [t for t in {PEOPLE[n]["team"] for n in people} | set(teams) if t not in TEAM_ORDER]
    by_team = {}
    for n in people:
        if PEOPLE[n]["team"] not in teams:
            by_team.setdefault(PEOPLE[n]["team"], []).append(n)
    placements = []
    for t in order:
        if t in teams:
            shared = next((n for n, p in PEOPLE.items() if p["id"] is None and p["team"] == t), None)
            owner = shared or next(n for n, p in PEOPLE.items() if p["team"] == t and p["id"])
            placements.append((owner, [f"ทีม:{t}"]))
        elif t in by_team:
            grp = by_team[t]
            placements.append((grp[0], grp if len(grp) > 1 else []))
    return placements

async def create_task_cards(interaction: discord.Interaction, ctx: dict, card_name: str,
                            due_iso, due_display, cat_icon: str, lists: dict) -> list:
    tokens = ctx.get("assignees") or []
    placements = make_placements(tokens) if tokens else [(ctx["member"], [])]
    for owner, _ in placements:
        if owner not in lists:
            raise Exception(f"ไม่พบลิสต์ของ {owner} ในบอร์ด")
    group = uuid.uuid4().hex[:8] if len(placements) > 1 else None
    loop = asyncio.get_running_loop()
    created = []
    for owner, toks in placements:
        body = {"name": card_name, "idList": lists[owner]}
        if due_iso:
            body["due"] = due_iso
        desc = build_desc(ctx.get("note"), interaction, toks, group)
        if desc:
            body["desc"] = desc
        r = await loop.run_in_executor(None, partial(
            _request_with_retry, "POST", f"{TRELLO_BASE}/cards",
            **{"params": {"key": TRELLO_API_KEY, "token": TRELLO_TOKEN}, "json": body}
        ))
        created.append((owner, toks, r.json()))
    invalidate_cache()
    record_card_creation(interaction.user.id)
    task_text = f"{cat_icon} {ctx.get('category','')} — {ctx['task']}"
    for owner, toks, _card in created:
        await notify_assignment(owner, task_text, due_display, interaction=interaction, assignees=toks or None, due_iso=due_iso)
    return created

class CreatedEditButton(discord.ui.Button):
    """ปุ่มแก้ไขงานที่เพิ่งสร้าง (เฉพาะสมาชิกแผนก ใช้ขั้นตอนเดียวกับ /editcard)"""
    def __init__(self, card: dict):
        super().__init__(label="✏️ แก้ไข", style=discord.ButtonStyle.secondary, row=0)
        self.card = card

    async def callback(self, interaction: discord.Interaction):
        if not is_team_member(interaction):
            await interaction.response.send_message("❌ ใช้ได้เฉพาะสมาชิกในแผนกเท่านั้น", ephemeral=True)
            return
        await interaction.response.edit_message(
            content=f"**{self.card['name']}**\nต้องการแก้ไขส่วนใด?", embed=None, view=EditOptionsView(card=self.card))

def build_created_embed(ctx: dict, cat_icon: str, due_display, created: list, due_iso: str = None, can_edit: bool = False):
    multi = len(created) > 1
    who = (", ".join(display_assignee(x) for x in ctx["assignees"]) if ctx.get("assignees")
           else ", ".join(f"{AVATARS.get(o, '')} {o}" for o, _, _ in created))
    meta = [f"👤 {who}"]
    if due_iso:
        ts = iso_to_ts(due_iso)
        meta.append(f"⏰ <t:{ts}:f> (<t:{ts}:R>)")
    elif due_display:
        meta.append(f"⏰ {due_display}")
    lines = [f"📋 **{new_card_name(ctx) if ctx.get('date') else '[' + ctx.get('category', '') + '] ' + ctx['task']}**", " • ".join(meta)]
    if multi:
        lines.append("📂 การ์ดแยกตามทีม: " + " · ".join(f"{AVATARS.get(o, '')} {o}" for o, _, _ in created))
    if ctx.get("note"):
        lines.append(f"📝 {ctx['note']}")
    embed = discord.Embed(title="✅ สร้างงานเรียบร้อย", description="\n".join(lines)[:4000], color=C_OK)
    if multi:
        embed.set_footer(text="การ์ดแยกให้แต่ละทีม ปิดงานแยกกัน และจะแจ้งคนสั่งเมื่อเสร็จครบทุกทีม")
    link_view = discord.ui.View(timeout=600)
    for owner, _, card in created:
        link_view.add_item(discord.ui.Button(label=f"🔗 {owner}" if multi else "🔗 เปิดใน Trello",
                                             url=card["url"], style=discord.ButtonStyle.link))
    if can_edit and not multi:
        link_view.add_item(CreatedEditButton(created[0][2]))
    if ctx.get("member"):  # ไม่ต้องเลือกคน/หัวข้อซ้ำ ไปกรอกชื่องานต่อได้เลย
        again = {"member": ctx["member"], "category": ctx.get("category", ""), "assignees": list(ctx.get("assignees") or [])}
        link_view.add_item(RepeatChoiceButton(again, row=1, label="➕ สร้างอีกงาน (คนและหัวข้อเดิม)"))
    return embed, link_view

# ── วันครบกำหนด: บังคับตั้งตอนสร้างงาน ─────────────────────────────
def parse_custom_date(text: str) -> tuple:
    """อ่านวันที่ที่ผู้ใช้กรอก (15/6 หรือ 15/6/2569) คืน (d, m, y ค.ศ.) — ไม่ถูกต้อง/ผ่านมาแล้วโยน ValueError"""
    try:
        parts = text.strip().split("/")
        d, m = int(parts[0]), int(parts[1])
        has_year = len(parts) >= 3
        y = int(parts[2]) - 543 if has_year else datetime.now(TZ).year
        picked = datetime(y, m, d).date()
        if not has_year and picked < datetime.now(TZ).date():  # ไม่ระบุปี และวันนี้ผ่านมาแล้ว = หมายถึงปีหน้า
            y += 1
            picked = datetime(y, m, d).date()
    except Exception:
        raise ValueError("กรุณากรอกวันที่ให้ถูกต้อง เช่น 15/6 หรือ 15/6/2569")
    if picked < datetime.now(TZ).date():
        raise ValueError("วันที่นี้ผ่านมาแล้ว กรุณาเลือกวันที่วันนี้หรือหลังจากนี้")
    return d, m, y

def build_due(ctx: dict, time_str: str) -> tuple:
    """คืน (due_iso, due_display) จากวันใน ctx + เวลา ('ทั้งวัน' = 23:59) — ไม่มีวัน/เวลาผ่านไปแล้วโยน ValueError"""
    if not ctx.get("date"):
        raise ValueError("ยังไม่ได้เลือกวันครบกำหนด")
    d, m, y = ctx["date"]
    all_day = time_str == "ทั้งวัน"
    h, mn = (23, 59) if all_day else map(int, time_str.split(":"))
    local_dt = TZ.localize(datetime(y, m, d, h, mn))
    if local_dt < datetime.now(TZ):
        raise ValueError("เวลานี้ผ่านไปแล้ว กรุณาเลือกเวลาที่ยังมาไม่ถึง")
    due_iso = local_dt.astimezone(pytz.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return due_iso, (f"{d}/{m}/{y+543}" if all_day else f"{d}/{m}/{y+543} {time_str} น.")

# ── Custom modals ────────────────────────────────────────────────
class CustomTimeModal(discord.ui.Modal, title="⏰ กรอกเวลาเอง"):
    เวลา = discord.ui.TextInput(
        label="เวลา", placeholder="เช่น 13:30 หรือ 8:00",
        required=True, max_length=5
    )
    def __init__(self, ctx: dict):
        super().__init__()
        self.ctx = ctx

    async def on_submit(self, interaction: discord.Interaction):
        raw = self.เวลา.value.strip().replace(".", ":")
        try:
            parts = raw.split(":")
            h, mn = int(parts[0]), int(parts[1]) if len(parts) > 1 else 0
            if not (0 <= h <= 23 and 0 <= mn <= 59):
                raise ValueError
            time_str = f"{h}:{mn:02d}"
        except Exception:
            await interaction.response.send_message(
                "❌ กรุณากรอกเวลาให้ถูกต้อง เช่น 13:30 หรือ 21.25", ephemeral=True
            )
            return
        try:
            due_iso, due_display = build_due(self.ctx, time_str)
        except ValueError as e:
            await interaction.response.send_message(f"❌ {e}", ephemeral=True)
            return
        await interaction.response.edit_message(
            content=f"**กำลังสร้าง card...** ⏳\n📅 เวลา: **{time_str} น.**",
            view=None
        )
        ctx = self.ctx
        try:
            lists = await get_lists()
            if ctx["member"] not in lists:
                await interaction.followup.send(f"❌ ไม่พบลิสต์ของ {ctx['member']} ในบอร์ด", ephemeral=True)
                return
            cat_icon = category_icon(ctx.get("category", ""))
            card_name = new_card_name(ctx)
            dup = await find_duplicate_active_card(card_name)
            if dup:
                await interaction.edit_original_response(
                    content=f"⚠️ มีงานชื่อ **{card_name}** ค้างอยู่ในบอร์ดแล้ว ยังไม่สร้างซ้ำ\nหากเป็นงานคนละชิ้น กรุณาตั้งชื่อให้ต่างกัน",
                    view=None
                )
                return
            created = await create_task_cards(interaction, ctx, card_name, due_iso, due_display, cat_icon, lists)
            embed, link_view = build_created_embed(ctx, cat_icon, due_display, created, due_iso=due_iso, can_edit=is_team_member(interaction))
            await interaction.edit_original_response(content=None, embed=embed, view=link_view)
        except Exception as e:
            await interaction.edit_original_response(content=f"❌ เกิดข้อผิดพลาด: {e}", view=None)

class CustomDateModal(discord.ui.Modal, title="📅 กรอกวันที่เอง"):
    วันที่ = discord.ui.TextInput(
        label="วันที่", placeholder="เช่น 15/6 หรือ 15/6/2569",
        required=True, max_length=12
    )
    def __init__(self, ctx: dict):
        super().__init__()
        self.ctx = ctx

    async def on_submit(self, interaction: discord.Interaction):
        try:
            d, m, y = parse_custom_date(self.วันที่.value)
            self.ctx["date"] = (d, m, y)
            view = TimeSelectView(ctx=self.ctx)
            await interaction.response.edit_message(
                content=f"**ขั้นตอน 5/5** — เลือกเวลากำหนดส่ง\n📅 วัน: **{d}/{m}/{y+543}**",
                view=view
            )
        except ValueError as e:
            await interaction.response.send_message(f"❌ {e}", ephemeral=True)

# ── Step 4: เลือกเวลา ────────────────────────────────────────────
class TimeSelectView(discord.ui.View):
    TIMES = ["9:00", "10:00", "12:00", "15:00", "18:00", "ทั้งวัน"]

    def __init__(self, ctx: dict):
        super().__init__(timeout=600)
        self.ctx = ctx
        for t in self.TIMES:
            self.add_item(self._make_btn(t))
        btn_custom = discord.ui.Button(label="📝 กรอกเอง", style=discord.ButtonStyle.primary, row=1)
        async def cb_custom(interaction: discord.Interaction):
            await interaction.response.send_modal(CustomTimeModal(ctx=self.ctx))
        btn_custom.callback = cb_custom
        self.add_item(btn_custom)
        add_cancel_button(self)

    def _make_btn(self, label):
        btn = discord.ui.Button(
            label=label,
            style=discord.ButtonStyle.secondary if label != "ทั้งวัน" else discord.ButtonStyle.primary
        )
        async def cb(interaction: discord.Interaction, _label=label):
            await self._submit(interaction, _label)
        btn.callback = cb
        return btn

    async def on_timeout(self):
        pass  # หมดเวลาเฉยๆ ไม่ต้องทำอะไร

    async def _submit(self, interaction: discord.Interaction, time_str: str):
        try:
            due_iso, due_display = build_due(self.ctx, time_str)
        except ValueError as e:  # เลือกเวลาที่ผ่านไปแล้ว: ให้เลือกใหม่ต่อได้ (ไม่ปิดเมนู)
            await interaction.response.send_message(f"❌ {e}", ephemeral=True)
            return
        await interaction.response.defer()
        ctx = self.ctx
        try:
            lists = await get_lists()
            if ctx["member"] not in lists:
                await interaction.followup.send(f"❌ ไม่พบลิสต์ของ {ctx['member']} ในบอร์ด")
                return

            cat_icon = category_icon(ctx.get("category", ""))
            card_name = new_card_name(ctx)

            dup = await find_duplicate_active_card(card_name)
            if dup:
                await interaction.followup.edit_message(
                    interaction.message.id,
                    content=f"⚠️ มีงานชื่อ **{card_name}** ค้างอยู่ในบอร์ดแล้ว ยังไม่สร้างซ้ำ\nหากเป็นงานคนละชิ้น กรุณาตั้งชื่อให้ต่างกัน",
                    view=None
                )
                return

            created = await create_task_cards(interaction, ctx, card_name, due_iso, due_display, cat_icon, lists)
            embed, link_view = build_created_embed(ctx, cat_icon, due_display, created, due_iso=due_iso, can_edit=is_team_member(interaction))
            await interaction.followup.edit_message(interaction.message.id, content=None, embed=embed, view=link_view)
        except Exception as e:
            await interaction.followup.send(f"❌ เกิดข้อผิดพลาด: {e}")

# ── Step 3: เลือกวันที่ ──────────────────────────────────────────
class DateSelectView(discord.ui.View):
    def __init__(self, ctx: dict):
        super().__init__(timeout=600)
        self.ctx = ctx
        now = datetime.now(TZ)
        labels = ["วันนี้", "พรุ่งนี้", "+2 วัน", "+3 วัน", "+7 วัน"]
        deltas = [0, 1, 2, 3, 7]
        for label, delta in zip(labels, deltas):
            btn = discord.ui.Button(
                label=label,
                style=discord.ButtonStyle.secondary if delta is not None else discord.ButtonStyle.danger
            )
            if delta is not None:
                target = now + timedelta(days=delta)
                date_val = (target.day, target.month, target.year)
            else:
                date_val = None
            async def cb(interaction, _label=label, _date=date_val):
                await self._pick(interaction, _label, _date)
            btn.callback = cb
            self.add_item(btn)
        btn_custom = discord.ui.Button(label="📝 กรอกเอง", style=discord.ButtonStyle.primary, row=1)
        async def cb_custom(interaction: discord.Interaction):
            await interaction.response.send_modal(CustomDateModal(ctx=self.ctx))
        btn_custom.callback = cb_custom
        self.add_item(btn_custom)
        add_cancel_button(self)

    async def on_timeout(self):
        pass

    async def _pick(self, interaction: discord.Interaction, label: str, date_val):
        self.ctx["date"] = date_val
        view = TimeSelectView(ctx=self.ctx)
        suffix = f" ({date_val[0]}/{date_val[1]})" if date_val else ""
        await interaction.response.edit_message(
            content=f"**ขั้นตอน 5/5** — เลือกเวลากำหนดส่ง\n📅 วัน: **{label}{suffix}**",
            view=view
        )

# ── Step 2: Modal กรอกชื่องาน ────────────────────────────────────
class CardDetailModal(discord.ui.Modal, title="✏️ รายละเอียดงาน"):
    งาน = discord.ui.TextInput(
        label="ชื่องาน", placeholder="เช่น ภาพโปรโมชั่น Payday",
        required=True, max_length=200
    )
    หมายเหตุ = discord.ui.TextInput(
        label="หมายเหตุ (ไม่บังคับ)", style=discord.TextStyle.paragraph,
        placeholder="รายละเอียดเพิ่มเติม...", required=False, max_length=500
    )

    def __init__(self, ctx: dict):
        super().__init__()
        self.ctx = ctx

    async def on_submit(self, interaction: discord.Interaction):
        self.ctx["task"] = self.งาน.value
        self.ctx["note"] = self.หมายเหตุ.value.strip()
        remember_last_choice(interaction.user.id, self.ctx)
        view = DateSelectView(ctx=self.ctx)
        await interaction.response.edit_message(
            content=f"**ขั้นตอน 4/5** — เลือกวันกำหนดส่ง (จำเป็นต้องระบุ)\n📋 งาน: **{self.งาน.value}**",
            embed=None, view=view
        )

# ── Step 1b: เลือกหัวข้อ ─────────────────────────────────────────
class CategorySelect(discord.ui.Select):
    def __init__(self, member: str, assignees: list = None):
        options = [
            discord.SelectOption(label=f"{ic} {nm}", value=nm)
            for ic, nm in categories_for(member, assignees)
        ]
        super().__init__(placeholder="เลือกหัวข้องาน...", options=options)
        self.member = member
        self.assignees = assignees or []

    async def callback(self, interaction: discord.Interaction):
        ctx = {"member": self.member, "category": self.values[0], "assignees": self.assignees}
        await interaction.response.send_modal(CardDetailModal(ctx=ctx))

class CategorySelectView(discord.ui.View):
    def __init__(self, member: str, assignees: list = None):
        super().__init__(timeout=600)
        self.add_item(CategorySelect(member=member, assignees=assignees))
        add_cancel_button(self)

    async def on_timeout(self):
        pass

# ── Step 1: เลือกสมาชิก ─────────────────────────────────────────
class MemberSelect(discord.ui.Select):
    def __init__(self, names: list = None):
        super().__init__(placeholder="เลือกสมาชิกที่รับผิดชอบ...",
                         options=member_options(names or MEMBERS, with_desc=True))

    async def callback(self, interaction: discord.Interaction):
        member = self.values[0]
        view = CategorySelectView(member=member)
        await interaction.response.edit_message(
            content=f"**ขั้นตอน 2/5** — เลือกหัวข้องาน\n👤 สมาชิก: **{member}**",
            view=view
        )

class AssigneeSelectView(discord.ui.View):
    """เลือกผู้รับผิดชอบหลายคน: เลือกทั้งทีม และ/หรือรายบุคคลผสมกันได้ (ข้ามทีมได้)"""
    def __init__(self, names: list = None):
        super().__init__(timeout=600)
        self.names = names or MEMBERS
        self.people = [n for n in self.names if PEOPLE[n]["id"]]
        self.teams = list(team_groups(self.people).keys())
        self.sel_teams, self.sel_people = [], []
        self._render()

    def _render(self):
        self.clear_items()
        team_opts = [discord.SelectOption(label=f"{TEAM_ICONS.get(t, '👥')} ทั้งทีม{t}", value=t,
                                          description="ทุกคนในทีมได้รับงาน", default=t in self.sel_teams)
                     for t in self.teams]
        ts = discord.ui.Select(placeholder="เลือกทั้งทีม (เลือกได้หลายทีม)...", min_values=0,
                               max_values=len(team_opts), options=team_opts, row=0)
        ts.callback = self._on_teams
        self.add_item(ts)
        people_opts = [discord.SelectOption(label=f"{PEOPLE[n]['emoji']} {n}", value=n,
                                            description=f"ทีม{PEOPLE[n]['team']}", default=n in self.sel_people)
                       for n in self.people[:25]]
        ps = discord.ui.Select(placeholder="เลือกรายบุคคล (เลือกได้หลายคน ข้ามทีมได้)...", min_values=0,
                               max_values=len(people_opts), options=people_opts, row=1)
        ps.callback = self._on_people
        self.add_item(ps)
        nxt = discord.ui.Button(label="ถัดไป ▶", style=discord.ButtonStyle.primary, row=2)
        nxt.callback = self._on_next
        self.add_item(nxt)
        add_cancel_button(self)

    async def _on_teams(self, interaction: discord.Interaction):
        chosen = set(interaction.data.get("values", []))
        self.sel_teams = [t for t in self.teams if t in chosen]
        self._render()
        await interaction.response.edit_message(view=self)

    async def _on_people(self, interaction: discord.Interaction):
        chosen = set(interaction.data.get("values", []))
        self.sel_people = [n for n in self.people if n in chosen]
        self._render()
        await interaction.response.edit_message(view=self)

    async def _on_next(self, interaction: discord.Interaction):
        if not self.sel_teams and not self.sel_people:
            await interaction.response.send_message("เลือกทีมหรือคนอย่างน้อย 1 อย่างก่อนนะ", ephemeral=True)
            return
        if not self.sel_teams and len(self.sel_people) == 1:  # คนเดียว = งานปกติ
            owner, tokens = self.sel_people[0], []
            who, where = owner, owner
        else:
            tokens = [f"ทีม:{t}" for t in self.sel_teams] + self.sel_people
            pl = make_placements(tokens)
            owner = pl[0][0]
            who = ", ".join(display_assignee(t) for t in tokens)
            where = ", ".join(o for o, _ in pl)
        extra = "\n🔗 สร้างการ์ดแยกให้แต่ละลิสต์ ปิดงานแยกกัน" if len(tokens) and len(make_placements(tokens)) > 1 else ""
        await interaction.response.edit_message(
            content=(f"**ขั้นตอน 2/5** — เลือกหัวข้องาน\n👥 ผู้รับผิดชอบ: **{who}**\n"
                     f"📌 การ์ดจะอยู่ในลิสต์: **{where}**{extra}"),
            view=CategorySelectView(member=owner, assignees=tokens)
        )

TEAM_ORDER = ["กราฟิก", "วิดีโอ", "คอนเทนต์"]
TEAM_ICONS = {"กราฟิก": "🎨", "วิดีโอ": "🎬", "คอนเทนต์": "📝"}

def team_groups(names: list) -> dict:
    """จัดกลุ่มรายชื่อตามทีม (เรียง กราฟิก → วิดีโอ → คอนเทนต์)"""
    groups = {}
    for n in names:
        groups.setdefault(PEOPLE[n]["team"], []).append(n)
    ordered = {t: groups[t] for t in TEAM_ORDER if t in groups}
    ordered.update({t: v for t, v in groups.items() if t not in ordered})
    return ordered

class TeamPickView(discord.ui.View):
    """ขั้นเลือกทีมก่อน แล้วค่อยแสดงรายชื่อคนในทีมนั้น (ใช้เมื่อเซิร์ฟเวอร์เห็นหลายทีม)"""
    def __init__(self, names: list, make_view, intro: str, multi_names: list = None):
        super().__init__(timeout=600)
        self.groups, self.make_view, self.intro = team_groups(names), make_view, intro
        self.multi_names = multi_names
        options = [
            discord.SelectOption(label=f"{TEAM_ICONS.get(t, '👥')} ทีม{t}", value=t,
                                 description=f"{len(ns)} รายการ: " + ", ".join(ns)[:80])
            for t, ns in self.groups.items()
        ]
        sel = discord.ui.Select(placeholder="เลือกทีมก่อน...", options=options)
        sel.callback = self._on_team
        self.add_item(sel)
        if multi_names:
            multi = discord.ui.Button(label="👥 หลายคน / หลายทีม", style=discord.ButtonStyle.secondary, row=1)
            multi.callback = self._on_multi
            self.add_item(multi)
        add_cancel_button(self)

    async def _on_multi(self, interaction: discord.Interaction):
        await interaction.response.edit_message(
            content="**ขั้นตอน 1/5** — เลือกผู้รับผิดชอบ (ทั้งทีม และ/หรือรายบุคคลผสมกันได้)",
            view=AssigneeSelectView(self.multi_names)
        )

    async def _on_team(self, interaction: discord.Interaction):
        team = interaction.data["values"][0]
        await interaction.response.edit_message(
            content=f"{self.intro}\n{TEAM_ICONS.get(team, '👥')} ทีม**{team}**",
            view=self.make_view(self.groups[team])
        )

def member_flow_view(names: list, make_view, intro: str, multi: bool = False):
    """เซิร์ฟเวอร์ที่เห็นหลายทีมเริ่มที่การเลือกทีม ส่วนทีมเดียวไปเลือกคนได้เลย"""
    if len(team_groups(names)) > 1:
        return TeamPickView(names, make_view, intro, multi_names=names if multi else None)
    return make_view(names)

class MemberSelectView(discord.ui.View):
    def __init__(self, names: list = None, all_names: list = None):
        super().__init__(timeout=600)
        self.names = all_names or names  # ปุ่ม "หลายคน" เลือกข้ามทีมได้
        self.add_item(MemberSelect(names))
        multi = discord.ui.Button(label="👥 หลายคน / หลายทีม", style=discord.ButtonStyle.secondary, row=1)
        multi.callback = self._on_multi
        self.add_item(multi)
        add_cancel_button(self)

    async def _on_multi(self, interaction: discord.Interaction):
        await interaction.response.edit_message(
            content="**ขั้นตอน 1/5** — เลือกผู้รับผิดชอบ (เลือกได้หลายคน)", view=AssigneeSelectView(self.names)
        )

    async def on_timeout(self):
        pass

# ── เปลี่ยนสถานะงานแบบ dropdown ────────────────────────────────
class TaskStatusSelect(discord.ui.Select):
    def __init__(self, member: str, cards: list):
        options = [
            discord.SelectOption(
                label=c["name"][:80],
                value=c["id"],
                description=c.get("list_name", "")[:50]
            ) for c in sort_by_due(cards)[:25]
        ]
        super().__init__(placeholder="เลือกงานที่ต้องการเปลี่ยนสถานะ...", options=options)
        self.member = member

    async def callback(self, interaction: discord.Interaction):
        card_id = self.values[0]
        card_name = next(o.label for o in self.options if o.value == card_id)
        view = StatusChoiceView(card_id=card_id, card_name=card_name)
        await interaction.response.edit_message(
            content=f"**{card_name}**\nเลือกสถานะใหม่:",
            view=view
        )

class StatusChoiceView(discord.ui.View):
    def __init__(self, card_id: str, card_name: str):
        super().__init__(timeout=600)
        self.card_id = card_id
        self.card_name = card_name

    async def on_timeout(self):
        pass

    @discord.ui.button(label="✅ ทำเสร็จแล้ว", style=discord.ButtonStyle.success)
    async def btn_done(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        try:
            lists = await get_lists()
            target = next((v for k, v in lists.items() if "เสร็จ" in k), None)
            if not target:
                await interaction.followup.send("❌ ไม่พบลิสต์ 'เสร็จแล้ว' ในบอร์ด")
                return
            await complete_card(self.card_id, target, interaction.user, self.card_name)
            await interaction.followup.edit_message(
                interaction.message.id,
                content=f"✅ **{self.card_name}** → เสร็จสมบูรณ์แล้ว 🎉",
                view=None
            )
        except Exception as e:
            await interaction.followup.send(f"❌ เกิดข้อผิดพลาด: {e}")

    @discord.ui.button(label="❌ ยกเลิก", style=discord.ButtonStyle.danger, row=4)
    async def btn_cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(content="❌ ยกเลิกแล้ว", view=None)

class TaskSelectView(discord.ui.View):
    def __init__(self, member: str, cards: list):
        super().__init__(timeout=600)
        self.add_item(TaskStatusSelect(member=member, cards=cards))
        add_cancel_button(self)

    async def on_timeout(self):
        pass

class MemberForStatusSelect(discord.ui.Select):
    def __init__(self, names: list = None):
        super().__init__(placeholder="เลือกสมาชิก...", options=member_options(names or MEMBERS))

    async def callback(self, interaction: discord.Interaction):
        member = self.values[0]
        lists = await get_lists()
        done_ids = {v for k, v in lists.items() if "เสร็จ" in k}
        list_id_to_name = {v: k for k, v in lists.items()}

        # FIX: กรองเฉพาะ list ของ member คนนั้น ไม่ใช่ทุกคน
        all_cards = await get_all_cards()
        cards = [
            {**c, "list_name": list_id_to_name.get(c["idList"], "")}
            for c in all_cards
            if member in list_id_to_name.get(c["idList"], "")
            if c["idList"] not in done_ids
        ]
        if not cards:
            await interaction.response.edit_message(
                content=f"✅ {member} ไม่มีงานค้างแล้ว เยี่ยมมาก!", view=None
            )
            return
        view = TaskSelectView(member=member, cards=cards)
        note = cards_cap_note(len(cards))
        await interaction.response.edit_message(
            content=f"**งานของ {member}** — เลือกงานที่จะเปลี่ยนสถานะ:{note}",
            view=view
        )

class MemberForStatusView(discord.ui.View):
    def __init__(self, names: list = None):
        super().__init__(timeout=600)
        self.add_item(MemberForStatusSelect(names))
        add_cancel_button(self)

    async def on_timeout(self):
        pass

@tree.command(name="changestatus", description="เปลี่ยนสถานะงานแบบเลือก dropdown")
async def changestatus_command(interaction: discord.Interaction):
    if not await require_team_member(interaction):
        return
    intro = "**🔄 เปลี่ยนสถานะงาน** — เลือกสมาชิกที่ต้องการอัปเดตสถานะ"
    view = member_flow_view(scope_names(interaction.guild_id), lambda ns: MemberForStatusView(ns), intro)
    await interaction.response.send_message(intro, view=view, ephemeral=True)

# ผู้รับผิดชอบ/หัวข้อล่าสุดของแต่ละคน — ให้สร้างงานต่อเนื่องโดยข้ามขั้นเลือกได้ (อยู่ในหน่วยความจำ หายเมื่อ deploy)
_last_choice: dict = {}

def remember_last_choice(user_id: int, ctx: dict):
    _last_choice[user_id] = {"member": ctx["member"], "category": ctx.get("category", ""),
                             "assignees": list(ctx.get("assignees") or [])}

def _choice_label(choice: dict) -> str:
    who = ", ".join(display_assignee(x) for x in choice["assignees"]) if choice["assignees"] else choice["member"]
    return f"{who} · {choice['category']}"

class RepeatChoiceButton(discord.ui.Button):
    """ข้ามขั้นเลือกคน/หัวข้อ: ใช้เหมือนครั้งก่อนแล้วไปกรอกชื่องานเลย"""
    def __init__(self, choice: dict, row: int = 3, label: str = None):
        super().__init__(label=(label or f"⚡ เหมือนครั้งก่อน: {_choice_label(choice)}")[:80],
                         style=discord.ButtonStyle.success, row=row)
        self.choice = choice

    async def callback(self, interaction: discord.Interaction):
        if not is_team_member(interaction) and not check_rate_limit(interaction.user.id):
            await interaction.response.send_message(RATE_LIMIT_TEXT, ephemeral=True)
            return
        await interaction.response.send_modal(CardDetailModal(ctx=dict(self.choice, assignees=list(self.choice["assignees"]))))

def newcard_start(interaction: discord.Interaction):
    """(intro, view) ของขั้นแรกของ /newcard — None ถ้าสร้างเกินโควต้าต่อชั่วโมง (คนนอกทีม)"""
    if not is_team_member(interaction) and not check_rate_limit(interaction.user.id):
        return None
    intro = "**📋 สร้างงานใหม่** — มอบหมายงานนี้ให้ใคร?"
    names = scope_names(interaction.guild_id)
    view = member_flow_view(names, lambda ns: MemberSelectView(ns, all_names=names), intro, multi=True)
    last = _last_choice.get(interaction.user.id)
    if last:
        view.add_item(RepeatChoiceButton(last))
    return intro, view

RATE_LIMIT_TEXT = f"⏳ คุณสร้างงานครบ {CARD_RATE_LIMIT} งานในชั่วโมงนี้แล้ว กรุณารอสักครู่แล้วลองใหม่"

@tree.command(name="newcard", description="สร้างงานใหม่แบบ step-by-step")
async def newcard_command(interaction: discord.Interaction):
    start = newcard_start(interaction)
    if start is None:
        await interaction.response.send_message(RATE_LIMIT_TEXT, ephemeral=True)
        return
    await interaction.response.send_message(start[0], view=start[1], ephemeral=True)

# ── /mywork: ดูงานตัวเอง + ปุ่มกดเสร็จ ──────────────────────────
QUICKDONE_ID = "nova:quickdone"

def _quickdone_pairs(message) -> list:
    """อ่านตัวเลือกที่ยังเหลืออยู่จากเมนูบนข้อความ (label, card_id)"""
    for row in getattr(message, "components", None) or []:
        for comp in getattr(row, "children", []):
            if getattr(comp, "custom_id", None) == QUICKDONE_ID:
                return [(o.label, o.value) for o in comp.options]
    return []

QUICKDONE_MAX = 25  # Discord: ตัวเลือกใน dropdown เดียวได้ไม่เกิน 25

def _done_options(cards: list) -> list:
    return [discord.SelectOption(label=c["name"][:90], value=c["id"])
            for c in sort_by_due(cards)[:QUICKDONE_MAX]]

def _done_summary(names: list, failed: list) -> str:
    text = ""
    if names:
        text = f"✅ ทำเสร็จ {len(names)} งาน 🎉\n" + "\n".join(f"• {n}" for n in names[:25])
    if failed:
        text += f"\n❌ ย้ายไม่สำเร็จ {len(failed)} งาน: " + ", ".join(c["name"] for c in failed[:5])
    return text or "ℹ️ งานที่เลือกเสร็จไปแล้ว"

def _confirm_text(names: list) -> str:
    shown = "\n".join(f"• {n[:90]}" for n in names[:15])
    more = f"\n…และอีก {len(names) - 15} งาน" if len(names) > 15 else ""
    return (f"⚠️ **ยืนยันว่าทำเสร็จแล้ว {len(names)} งาน?**\n{shown}{more}\n"
            "งานจะย้ายไป \"เสร็จแล้ว\" และแจ้งห้องกลาง/คนสั่งงานทันที")

class ConfirmDoneView(discord.ui.View):
    """ขั้นยืนยันก่อนย้ายงานไป 'เสร็จแล้ว' สำหรับเมนูบนข้อความสาธารณะ/DM (ข้อความยืนยันเห็นเฉพาะคนกด)"""
    def __init__(self, card_ids: list, source: discord.Message, owner_id: int):
        super().__init__(timeout=300)
        self.card_ids, self.source, self.owner_id = card_ids, source, owner_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.owner_id

    @discord.ui.button(label="✅ ยืนยัน เสร็จแล้ว", style=discord.ButtonStyle.success)
    async def btn_confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        self.stop()
        try:
            lists = await get_lists()
            done_list = next((v for k, v in lists.items() if "เสร็จ" in k), None)
            moved, failed = await complete_cards(self.card_ids, done_list, interaction.user)
            summary = _done_summary([c["name"] for c in moved], failed)
            await interaction.edit_original_response(content=summary, view=None)
            gone = set(self.card_ids) - {c["id"] for c in failed}
            try:  # เอางานที่เสร็จออกจากเมนูบนข้อความต้นทาง (อ่านสถานะล่าสุดก่อน เผื่อมีคนกดไปแล้ว)
                msg = await self.source.channel.fetch_message(self.source.id)
                remaining = [{"id": v, "name": l} for l, v in _quickdone_pairs(msg) if v not in gone]
                await msg.edit(view=QuickDoneView(remaining, persistent=True) if remaining else None)
            except Exception as e:
                print(f"confirm refresh error: {e}")
        except Exception as e:
            await interaction.edit_original_response(content=f"❌ เกิดข้อผิดพลาด: {e}", view=None)

    @discord.ui.button(label="❌ ยกเลิก", style=discord.ButtonStyle.secondary)
    async def btn_cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await interaction.response.edit_message(content="ยกเลิกแล้ว ยังไม่มีงานไหนถูกย้าย", view=None)

class QuickDoneSelect(discord.ui.Select):
    """เมนูกดงานเสร็จบนข้อความสาธารณะ (/overdue) — เลือกได้หลายงานพร้อมกัน"""
    def __init__(self, cards: list):
        options = _done_options(cards)
        super().__init__(placeholder="เลือกงานที่ทำเสร็จแล้ว (เลือกได้หลายงาน)...", options=options,
                         min_values=1, max_values=len(options), custom_id=QUICKDONE_ID)

    async def callback(self, interaction: discord.Interaction):
        card_ids = list(interaction.data.get("values") or [])
        pairs = _quickdone_pairs(interaction.message)
        label_of = {v: l for l, v in pairs}
        await interaction.response.send_message(
            _confirm_text([label_of.get(i, i) for i in card_ids]),
            view=ConfirmDoneView(card_ids, interaction.message, interaction.user.id), ephemeral=True
        )
        try:  # รีเซ็ตเมนูให้กลับเป็นไม่ได้เลือก (ยังไม่ได้ย้ายอะไรจนกว่าจะกดยืนยัน)
            await interaction.message.edit(view=QuickDoneView(
                [{"id": v, "name": l} for l, v in pairs], persistent=True))
        except Exception as e:
            print(f"quickdone reset error: {e}")

class QuickDoneView(discord.ui.View):
    def __init__(self, cards: list, persistent: bool = False):
        # ข้อความสาธารณะต้องกดได้ตลอด (persistent)
        super().__init__(timeout=None if persistent else 600)
        if cards:
            self.add_item(QuickDoneSelect(cards))

class MyWorkDoneSelect(discord.ui.Select):
    def __init__(self, owner, page_cards: list):
        options = _done_options(page_cards)
        super().__init__(placeholder=owner.select_placeholder, options=options,
                         min_values=1, max_values=len(options))
        self.owner = owner

    async def callback(self, interaction: discord.Interaction):
        await self.owner.on_done(interaction, list(interaction.data.get("values") or []))

class MyWorkView(discord.ui.View):
    select_placeholder = "เลือกงานที่ทำเสร็จแล้ว (เลือกได้หลายงาน)..."

    """รายการงานส่วนตัว: แสดงทีละหน้า (25 งาน) เลือกกดเสร็จหลายงาน (ต้องยืนยัน) และสลับมุมมองได้
    modes = [{"label", "title", "empty_text", "cards", "show_age"}] — label คือชื่อปุ่มที่ใช้สลับไปมุมมองนั้น"""
    def __init__(self, member: str, modes: list, show_owner: bool = False, start: int = 0):
        super().__init__(timeout=600)
        self.member, self.modes, self.mode, self.page = member, modes, start, 0
        self.show_owner = show_owner
        self.pending = None  # งานที่เลือกไว้ รอยืนยัน
        self._rebuild()

    @property
    def cards(self) -> list:
        return self.modes[self.mode]["cards"]

    @property
    def pages(self) -> int:
        return max(1, -(-len(self.cards) // QUICKDONE_MAX))

    def _page_cards(self) -> list:
        a = self.page * QUICKDONE_MAX
        return self.cards[a:a + QUICKDONE_MAX]

    def _rebuild(self):
        self.clear_items()
        self.page = min(self.page, self.pages - 1)
        if self.pending:
            for item in self._pending_items():
                self.add_item(item)
            return
        if self.cards:
            self.add_item(MyWorkDoneSelect(self, self._page_cards()))
            if self.pages > 1:
                prev_btn = discord.ui.Button(label="◀ ก่อนหน้า", row=1, disabled=self.page == 0)
                next_btn = discord.ui.Button(label="ถัดไป ▶", row=1, disabled=self.page >= self.pages - 1)
                prev_btn.callback = lambda i: self._goto(i, self.page - 1)
                next_btn.callback = lambda i: self._goto(i, self.page + 1)
                self.add_item(prev_btn)
                self.add_item(next_btn)
        if len(self.modes) > 1:
            other = self.modes[1 - self.mode]
            sw = discord.ui.Button(label=f"{other['label']} ({len(other['cards'])})", style=discord.ButtonStyle.primary, row=2)
            sw.callback = self._switch
            self.add_item(sw)

    def view_or_none(self):
        return self if self.children else None

    # ── การกระทำกับงานที่เลือก (ค่าเริ่มต้น = กดเสร็จ) คลาสลูกเปลี่ยนได้ ──
    def confirm_prompt(self, names: list) -> str:
        return _confirm_text(names)

    def _pending_items(self) -> list:
        ok = discord.ui.Button(label=f"✅ ยืนยัน เสร็จแล้ว {len(self.pending)} งาน", style=discord.ButtonStyle.success)
        back = discord.ui.Button(label="❌ ยกเลิก", style=discord.ButtonStyle.secondary)
        ok.callback, back.callback = self._confirm, self._cancel
        return [ok, back]

    async def perform(self, interaction: discord.Interaction, card_ids: list):
        """คืน (ข้อความสรุป, id ของงานที่ออกจากรายการนี้แล้ว)"""
        lists = await get_lists()
        done_list = next((v for k, v in lists.items() if "เสร็จ" in k), None)
        moved, failed = await complete_cards(card_ids, done_list, interaction.user)
        return _done_summary([c["name"] for c in moved], failed), set(card_ids) - {c["id"] for c in failed}

    def build_embed(self) -> discord.Embed:
        spec = self.modes[self.mode]
        embed = discord.Embed(title=spec["title"], color=C_INFO)
        if not self.cards:
            embed.description = spec["empty_text"]
            return embed
        embed.title += f" ({len(self.cards)} งาน)"
        now = datetime.now(TZ)
        lines = []
        for c in self._page_cards():
            name = c["name"] if len(c["name"]) <= 120 else c["name"][:119] + "…"
            owner = None
            if self.show_owner and (who := _member_of_list(c["list_name"])):
                owner = f"{AVATARS.get(who, '')} {who}"
            dd = due_dt_of(c)
            if spec.get("show_age") and (days := card_idle_days(c, now)) is not None:
                lines.append(task_line("🧹", name, f"เงียบมา {days} วัน", owner))
            elif dd is not None:
                icon = "⚠️" if dd < now else ("🔄" if "กำลังทำ" in c["list_name"] else "⏳")
                lines.append(task_line(icon, name, when_label(dd), owner))
            else:
                lines.append(task_line("🔄" if "กำลังทำ" in c["list_name"] else "📋", name, "ไม่มีกำหนด", owner))
        embed.description = "\n".join(lines)[:4000]
        if self.pages > 1:
            a = self.page * QUICKDONE_MAX
            embed.set_footer(text=f"หน้า {self.page + 1}/{self.pages} • งาน {a + 1}–{a + len(lines)} จาก {len(self.cards)} (เรียงตามกำหนดส่ง)")
        return embed

    async def _goto(self, interaction: discord.Interaction, page: int):
        self.page = page
        self._rebuild()
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    async def _switch(self, interaction: discord.Interaction):
        self.mode, self.page = 1 - self.mode, 0
        self._rebuild()
        await interaction.response.edit_message(embed=self.build_embed(), view=self.view_or_none())

    async def on_done(self, interaction: discord.Interaction, card_ids: list):
        """เลือกงานแล้ว → ขอให้ยืนยันก่อน (ยังไม่ย้ายอะไร)"""
        wanted = set(card_ids)
        self.pending = [c for c in self.cards if c["id"] in wanted]
        self._rebuild()
        await interaction.response.edit_message(
            content=self.confirm_prompt([c["name"] for c in self.pending]), embed=self.build_embed(), view=self)

    async def _cancel(self, interaction: discord.Interaction):
        self.pending = None
        self._rebuild()
        await interaction.response.edit_message(content=None, embed=self.build_embed(), view=self.view_or_none())

    async def _confirm(self, interaction: discord.Interaction):
        await interaction.response.defer()
        card_ids = [c["id"] for c in (self.pending or [])]
        self.pending = None
        try:
            summary, gone = await self.perform(interaction, card_ids)
            for m in self.modes:  # งานเดียวกันอาจอยู่ทั้งสองมุมมอง
                m["cards"] = [c for c in m["cards"] if c["id"] not in gone]
            self._rebuild()
            await interaction.edit_original_response(content=summary, embed=self.build_embed(), view=self.view_or_none())
        except Exception as e:
            self._rebuild()
            await interaction.edit_original_response(content=f"❌ เกิดข้อผิดพลาด: {e}", embed=self.build_embed(), view=self.view_or_none())

async def build_mywork_view(member: str, start: int = 0) -> MyWorkView:
    """/mywork: มุมมอง 'ทั้งหมด' + ปุ่มสลับไป 'เงียบเกิน STALE_DAYS วัน' (รวมงานกลางของทีม)"""
    now = datetime.now(TZ)
    own = sort_by_due(await fetch_member_cards(member))
    stale = filter_stale(await fetch_scope_cards(member), now)
    return MyWorkView(member, [
        {"label": "📋 ทั้งหมด", "title": f"{AVATARS.get(member, '')} งานของ {member} ที่ยังค้างอยู่",
         "empty_text": "ไม่มีงานค้างเลย ดีเยี่ยม 🎉", "cards": own, "show_age": False},
        {"label": f"🧹 เงียบเกิน {STALE_DAYS} วัน",
         "title": f"🧹 งานเงียบเกิน {STALE_DAYS} วัน — {AVATARS.get(member, '')} {member} (รวมงานกลางของทีม)",
         "empty_text": f"ไม่มีงานค้างนานเกิน {STALE_DAYS} วันเลย ดีเยี่ยม 🎉", "cards": stale, "show_age": True},
    ], start=start)

class TeamAssignSelect(discord.ui.Select):
    def __init__(self, owner, names: list):
        super().__init__(placeholder="หรือมอบหมายให้คนอื่นในทีม...", row=1,
                         options=[discord.SelectOption(label=f"{AVATARS.get(n, '')} {n}", value=n) for n in names])
        self.owner = owner

    async def callback(self, interaction: discord.Interaction):
        await self.owner.run_target(interaction, self.values[0])

class ClaimView(MyWorkView):
    """งานในลิสต์กลางของทีม: รับเป็นของตัวเอง หรือมอบหมายให้คนอื่นในทีม (เลือกหลายงานได้)"""
    select_placeholder = "เลือกงานของทีมที่จะรับหรือมอบหมาย (เลือกหลายงานได้)..."

    def __init__(self, member: str, cards: list, team: str):
        self.me, self.team, self.target = member, team, member
        self.mates = [n for n, p in PEOPLE.items() if p["team"] == team and p["id"] and n != member]
        super().__init__(member, [{"label": "", "title": f"🙋 งานของทีม{team} ที่ยังไม่มีเจ้าของ", "cards": cards,
                                   "empty_text": f"ไม่มีงานค้างในลิสต์กลางของทีม{team} 🎉", "show_age": False}])

    def confirm_prompt(self, names: list) -> str:
        shown = "\n".join(f"• {n[:90]}" for n in names[:15]) + (f"\n…และอีก {len(names) - 15} งาน" if len(names) > 15 else "")
        return f"🙋 **เลือกแล้ว {len(names)} งาน**\n{shown}\nกด \"รับเป็นของฉัน\" หรือเลือกคนที่จะมอบหมายให้"

    def _pending_items(self) -> list:
        claim = discord.ui.Button(label=f"🙋 รับเป็นของฉัน ({len(self.pending)} งาน)", style=discord.ButtonStyle.success, row=0)
        claim.callback = lambda i: self.run_target(i, self.me)
        back = discord.ui.Button(label="❌ ยกเลิก", style=discord.ButtonStyle.secondary, row=2)
        back.callback = self._cancel
        items = [claim]
        if self.mates:
            items.append(TeamAssignSelect(self, self.mates))
        return items + [back]

    async def run_target(self, interaction: discord.Interaction, target: str):
        self.target = target
        await self._confirm(interaction)

    async def perform(self, interaction: discord.Interaction, card_ids: list):
        moved, failed = await reassign_cards(card_ids, self.target, interaction.user)
        to = f"{AVATARS.get(self.target, '')} {self.target}"
        text = ""
        if moved:
            text = (f"✅ ย้าย {len(moved)} งานให้ {to} แล้ว\n" + "\n".join(f"• {c['name'][:90]}" for c in moved[:15])
                    + (f"\n…และอีก {len(moved) - 15} งาน" if len(moved) > 15 else ""))
        if failed:
            text += f"\n❌ ย้ายไม่สำเร็จ {len(failed)} งาน: " + ", ".join(c["name"][:40] for c in failed[:5])
        return text or "ℹ️ งานที่เลือกอยู่กับ " + to + " อยู่แล้ว", set(card_ids) - {c["id"] for c in failed}

async def build_claim_view(member: str) -> ClaimView:
    team = PEOPLE[member]["team"]
    cards, seen = [], set()
    for n, p in PEOPLE.items():
        if p["id"] is None and p["team"] == team:  # ลิสต์กลางของทีมนี้
            for c in await fetch_member_cards(n):
                if c["id"] not in seen:
                    seen.add(c["id"])
                    cards.append(c)
    return ClaimView(member, sort_by_due(cards), team)

async def get_overdue_cards(guild_id) -> list:
    """งานที่เลยกำหนดแล้วยังไม่เสร็จ ในขอบเขตของเซิร์ฟเวอร์นั้น เรียงจากเลยมานานสุด"""
    lists = await get_lists()
    done_ids = {v for k, v in lists.items() if "เสร็จ" in k}
    id_to_name = {v: k for k, v in lists.items()}
    names = scope_names(guild_id)
    now = datetime.now(TZ)
    out = []
    for card in await get_all_cards():
        if card["idList"] in done_ids or not card.get("due"):
            continue
        if datetime.fromisoformat(card["due"].replace("Z", "+00:00")).astimezone(TZ) >= now:
            continue
        list_name = id_to_name.get(card["idList"], "")
        member = _member_of_list(list_name)
        if member is not None and member not in names:
            continue
        out.append({**card, "list_name": list_name})
    return sort_by_due(out)

async def build_overdue_view(guild_id) -> MyWorkView:
    cards = await get_overdue_cards(guild_id)
    return MyWorkView("ทีม", [{"label": "", "title": "⚠️ งานที่เลยกำหนดส่งแล้ว", "cards": cards,
                              "empty_text": "ไม่มีงานที่เลยกำหนดส่ง ดีเยี่ยม 🎉", "show_age": False}], show_owner=True)

async def send_overdue_view(interaction: discord.Interaction, note: str = None):
    """ตอบกลับแบบเห็นคนเดียว: งานเลยกำหนดของทั้งทีม กดเสร็จหลายงานได้ (ต้องยืนยัน)"""
    view = await build_overdue_view(interaction.guild_id)
    kwargs = {"view": view} if view.children else {}
    await interaction.followup.send(content=note, embed=view.build_embed(), ephemeral=True, **kwargs)

class StatusView(discord.ui.View):
    """ปุ่มใต้ /status และสรุปประจำวัน — กดได้ตลอด (persistent)"""
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="⚠️ ดูงานเลยกำหนด", style=discord.ButtonStyle.danger, custom_id="nova:status:overdue")
    async def btn_overdue(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        try:
            await send_overdue_view(interaction)
        except Exception as e:
            await interaction.followup.send(f"❌ เกิดข้อผิดพลาด: {e}", ephemeral=True)

MEMBER_CHOICES = [app_commands.Choice(name=n, value=n) for n in PEOPLE]

@tree.command(name="mywork", description="ดูงานของฉัน พร้อมกดเสร็จได้เลย")
@app_commands.describe(ชื่อ="เลือกชื่อ (เว้นว่างไว้ = ดูของตัวเองอัตโนมัติ)")
@app_commands.choices(ชื่อ=MEMBER_CHOICES)
async def mywork_command(interaction: discord.Interaction, ชื่อ: app_commands.Choice[str] = None):
    await interaction.response.defer(ephemeral=True)
    if ชื่อ is not None:
        member = ชื่อ.value
    else:
        member = DISCORD_ID_TO_MEMBER.get(interaction.user.id)
        if member is None:
            await interaction.followup.send(
                "❌ ไม่พบข้อมูลผู้ใช้ กรุณาระบุพารามิเตอร์ 'ชื่อ' ด้วยตนเอง", ephemeral=True
            )
            return
    try:
        view = await build_mywork_view(member)
        kwargs = {"view": view} if view.children else {}  # followup.send รับ view=None ไม่ได้
        await interaction.followup.send(embed=view.build_embed(), ephemeral=True, **kwargs)
    except Exception as e:
        await interaction.followup.send(f"❌ เกิดข้อผิดพลาด: {e}", ephemeral=True)

# ── DM สรุปงานตอนเช้า ─────────────────────────────────────────────
MORNING_DM_TIME = NOTIFY_TIMES[0]  # DM ทักทายตอนเช้า = รอบสรุปแรกของวัน

# ── การมอบหมายงานใหม่: DM แจ้งทันที (ลิสต์กลางอย่าง 4ก/ทีมวีดีโอ = DM ทุกคนในทีมนั้นแยกกัน) ────
async def notify_assignment(member: str, task_text: str, due_display: str = None,
                             interaction: discord.Interaction = None, assignees: list = None, due_iso: str = None):
    shared = PEOPLE.get(member)
    if assignees:  # เลือกผู้รับผิดชอบหลายคน: DM ทุกคนที่ถูกเลือก
        targets = [n for n in expand_assignees(assignees) if n in MEMBER_DISCORD_IDS]
    elif shared and shared["id"] is None:  # ลิสต์กลาง: ทุกคนในทีม
        targets = [n for n, p in PEOPLE.items() if p["team"] == shared["team"] and p["id"]]
    else:
        targets = [member]
    for name in targets:
        uid = MEMBER_DISCORD_IDS.get(name)
        if not uid:
            continue
        try:
            user = client.get_user(uid) or await client.fetch_user(uid)
            lines = [f"📋 **{task_text}**"]
            meta = []
            if due_iso:
                ts = iso_to_ts(due_iso)
                meta.append(f"⏰ <t:{ts}:f> (<t:{ts}:R>)")
            elif due_display:
                meta.append(f"⏰ {due_display}")
            if interaction is not None:
                creator = interaction.user
                by = f"👤 สั่งโดย {creator.mention}"
                role_names = [r.name for r in (getattr(creator, "roles", None) or []) if r.name != "@everyone"]
                if role_names:
                    by += f" ({', '.join(role_names)})"
                meta.insert(0, by)
            if meta:
                lines.append(" • ".join(meta))
            if assignees and (len(assignees) > 1 or assignees[0].startswith("ทีม:")):
                lines.append("👥 ร่วมกับ: " + ", ".join(display_assignee(x) for x in assignees))
            embed = discord.Embed(title=f"📥 งานใหม่ถึงคุณ {AVATARS.get(name, '')} {name}",
                                  description="\n".join(lines)[:4000], color=C_INFO, timestamp=datetime.now(TZ))
            channel = getattr(interaction, "channel", None) if interaction is not None else None
            if channel is not None:
                embed.set_footer(text=f"แจ้งจากห้อง #{getattr(channel, 'name', channel)}")
            await user.send(embed=embed)
        except Exception as e:
            print(f"notify_assignment error ({name}): {e}")

# ── จำกัดสิทธิ์: /editcard, /changestatus ใช้ได้เฉพาะสมาชิกแผนก (ทุกคนในตาราง PEOPLE) ────
def is_team_member(interaction: discord.Interaction) -> bool:
    return interaction.user.id in MEMBER_DISCORD_IDS.values()

async def require_team_member(interaction: discord.Interaction) -> bool:
    if not is_team_member(interaction):
        await interaction.response.send_message(
            "❌ คำสั่งนี้ใช้ได้เฉพาะสมาชิกในแผนกเท่านั้น", ephemeral=True
        )
        return False
    return True

async def send_personal_calendar(user, member: str, now: datetime):
    """DM ปฏิทิน CALENDAR_DAYS วันข้างหน้าเฉพาะงานของคนนั้น (ลิสต์ตัวเอง + ลิสต์กลางทีม + งานที่ระบุชื่อ)"""
    try:
        shared = {n for n, p in PEOPLE.items() if p["id"] is None and p["team"] == PEOPLE[member]["team"]}
        mine = [i for i in await get_calendar_items(None, None)
                if i["member"] == member or i["member"] in shared or member in expand_assignees(i.get("assignees"))]
        if not mine:
            return
        start = now.date()
        loop = asyncio.get_running_loop()
        png = await loop.run_in_executor(None, partial(render_range_png, start, CALENDAR_DAYS, mine, member, None))
        file = discord.File(io.BytesIO(png), filename=f"calendar-{CALENDAR_DAYS}d-{start.isoformat()}.png")
        embeds = build_range_agenda_embeds(start, CALENDAR_DAYS, mine, f"📅 ปฏิทินของคุณ {CALENDAR_DAYS} วันข้างหน้า")
        await user.send(embed=embeds[0], file=file)
        for e in embeds[1:]:
            await user.send(embed=e)
        print(f"✓ ส่งปฏิทินส่วนตัวให้ {member} แล้ว ({len(mine)} งาน)")
    except Exception as e:
        print(f"personal calendar error ({member}): {e}")

async def send_personal_summaries(now: datetime, h: int, mn: int, test: bool = False):
    """DM สรุปงานของแต่ละคน (เฉพาะงานของคนนั้น) พร้อมกับรอบสรุปในช่อง"""
    morning = (h, mn) == MORNING_DM_TIME
    for member, uid in MEMBER_DISCORD_IDS.items():
        try:
            cards = await fetch_member_cards(member)
            for shared_name, sp in PEOPLE.items():  # งานกลางของทีม (ลิสต์ที่ไม่มี Discord ID)
                if sp["id"] is None and sp["team"] == PEOPLE[member]["team"]:
                    cards += await fetch_member_cards(shared_name)
            seen_ids = set()
            cards = sort_by_due([c for c in cards if not (c["id"] in seen_ids or seen_ids.add(c["id"]))])
            if not cards and not morning and not test:
                continue  # รอบสายไม่รบกวนคนที่ไม่มีงานค้าง
            lines, overdue_n = [], 0
            for c in cards:
                dd = due_dt_of(c)
                overdue = bool(dd and dd < now)
                overdue_n += overdue
                name = c["name"] if len(c["name"]) <= 100 else c["name"][:99] + "…"
                if dd is None:
                    lines.append(task_line("🔄" if "กำลังทำ" in c["list_name"] else "📋", name, "ไม่มีกำหนด"))
                else:
                    icon = "⚠️" if overdue else ("🔄" if "กำลังทำ" in c["list_name"] else "⏳")
                    lines.append(task_line(icon, name, when_label(dd)))
            text = "\n".join(lines)
            if len(text) > 3900:
                text = text[:3900].rsplit("\n", 1)[0] + "\n…"
            title = (f"☀️ สวัสดีตอนเช้า {member} มาดูงานวันนี้กัน" if morning and not test
                     else f"⏰ สรุปงานของคุณ — {now.strftime('%-H:%M น.')}")
            if test:
                title = "🧪 ทดสอบระบบ — " + title
            embed = discord.Embed(
                title=title, description=text or "ไม่มีงานค้างเลย ดีเยี่ยม 🎉",
                color=C_WARN, timestamp=now
            )
            foot = f"{len(cards)} งานที่ยังไม่เสร็จ"
            if overdue_n:
                foot += f" • เลยกำหนด {overdue_n} งาน"
            embed.set_footer(text=foot + " • ดูเพิ่มด้วย /mywork")
            user = client.get_user(uid) or await client.fetch_user(uid)
            await user.send(embed=embed)
            print(f"✓ ส่ง DM สรุปให้ {member} แล้ว ({h}:{mn:02d})")
            if (h, mn) == NOTIFY_TIMES[0]:  # รอบแรกของวัน: พ่วงปฏิทินส่วนตัวด้วย เหมือนห้องกลาง
                await send_personal_calendar(user, member, now)
        except Exception as e:
            print(f"personal summary error ({member}): {e}")

# ══════════════════════════════════════════════════════════════════
# /overdue — โชว์งานที่เลยกำหนดแล้วยังไม่เสร็จ
# ══════════════════════════════════════════════════════════════════

@tree.command(name="overdue", description="(ย้ายไปที่ปุ่ม ⚠️ ใต้ /status แล้ว — คำสั่งนี้จะถูกเอาออก)")
async def overdue_command(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    try:
        await send_overdue_view(interaction, note="💡 คำสั่ง `/overdue` จะถูกเอาออกเร็วๆ นี้ — ใช้ `/status` แล้วกดปุ่ม ⚠️ ดูงานเลยกำหนด แทนครับ")
    except Exception as e:
        await interaction.followup.send(f"❌ เกิดข้อผิดพลาด: {e}", ephemeral=True)

# ══════════════════════════════════════════════════════════════════
# /search — ค้นหา card จากชื่อ/หมายเหตุ ข้ามทุก list
# ══════════════════════════════════════════════════════════════════

async def build_search_embed(keyword_raw: str, guild_id) -> discord.Embed:
    lists = await get_lists()
    list_id_to_name = {v: k for k, v in lists.items()}
    cards = await get_all_cards()
    keyword = keyword_raw.strip().lower()
    names = scope_names(guild_id)
    matches = [
        c for c in cards
        if (keyword in c.get("name", "").lower() or keyword in (c.get("desc") or "").lower())
        and _member_of_list(list_id_to_name.get(c["idList"], "")) in (None, *names)
    ]
    matches = sort_by_due(matches)
    kw = keyword_raw.strip()[:100]
    if not matches:
        return discord.Embed(title=f"🔍 ผลค้นหา \"{kw}\"", description="ไม่พบงานที่ตรงกับคำค้นนี้",
                             color=C_INFO, timestamp=datetime.now(TZ))
    embed = discord.Embed(title=f"🔍 ผลค้นหา \"{kw}\" ({len(matches)} งาน)", color=C_INFO, timestamp=datetime.now(TZ))
    now = datetime.now(TZ)
    lines = []
    for c in matches[:25]:
        list_name = list_id_to_name.get(c["idList"], "")
        name = c["name"] if len(c["name"]) <= 100 else c["name"][:99] + "…"
        if "เสร็จ" in list_name:
            lines.append(task_line("✅", name, "เสร็จแล้ว"))
            continue
        who = _member_of_list(list_name)
        owner = f"{AVATARS.get(who, '')} {who}" if who else list_name
        dd = due_dt_of(c)
        icon = "🔄" if "กำลังทำ" in list_name else ("⚠️" if dd and dd < now else "⏳" if dd else "📋")
        lines.append(task_line(icon, name, when_label(dd) if dd else "ไม่มีกำหนด", owner))
    embed.description = "\n".join(lines)[:4000]
    if len(matches) > 25:
        embed.set_footer(text=f"แสดง 25 จาก {len(matches)} งาน เรียงตามความเร่งด่วน")
    return embed

@tree.command(name="search", description="ค้นหา card จากชื่อหรือหมายเหตุ")
@app_commands.describe(คำค้น="คำที่จะค้นหาในชื่อ/หมายเหตุของ card")
async def search_command(interaction: discord.Interaction, คำค้น: str):
    await interaction.response.defer()
    try:
        await interaction.followup.send(embed=await build_search_embed(คำค้น, interaction.guild_id))
    except Exception as e:
        await interaction.followup.send(f"❌ เกิดข้อผิดพลาด: {e}")

# ══════════════════════════════════════════════════════════════════
# /editcard  FLOW: สมาชิก → card → เลือกแก้อะไร → กรอกค่าใหม่
# ══════════════════════════════════════════════════════════════════

# ── Edit modals ──────────────────────────────────────────────────
def _due_update_payload(due_iso: str, due_dt: datetime, card_name: str) -> dict:
    payload = {"due": due_iso}
    renamed = refresh_date_prefix(card_name, due_dt)
    if renamed != card_name:
        payload["name"] = renamed
    return payload

class EditNameModal(discord.ui.Modal, title="✏️ แก้ชื่องาน"):
    ชื่อใหม่ = discord.ui.TextInput(label="ชื่องานใหม่", required=True, max_length=200)

    def __init__(self, card_id: str, card_name: str):
        super().__init__()
        self.card_id = card_id
        self.card_name = card_name
        self.ชื่อใหม่.default = card_name

    async def on_submit(self, interaction: discord.Interaction):
        new_name = self.ชื่อใหม่.value.strip()
        old_prefix = DATE_PREFIX_RE.match(self.card_name or "")
        if old_prefix and not DATE_PREFIX_RE.match(new_name):  # วันที่นำหน้าต้องอยู่เสมอ
            new_name = old_prefix.group(0) + new_name
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, partial(
            _request_with_retry, "PUT", f"{TRELLO_BASE}/cards/{self.card_id}",
            **{"params": {"key": TRELLO_API_KEY, "token": TRELLO_TOKEN},
               "json": {"name": new_name}}
        ))
        invalidate_cache()
        await interaction.response.edit_message(
            content=f"✅ แก้ชื่อแล้ว!\n~~{self.card_name}~~ → **{new_name}**",
            view=None
        )

class EditNoteModal(discord.ui.Modal, title="📝 แก้หมายเหตุ"):
    หมายเหตุใหม่ = discord.ui.TextInput(
        label="หมายเหตุใหม่", style=discord.TextStyle.paragraph,
        required=False, max_length=500
    )

    def __init__(self, card_id: str, current_desc: str):
        super().__init__()
        self.card_id = card_id
        self.หมายเหตุใหม่.default = current_desc

    async def on_submit(self, interaction: discord.Interaction):
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, partial(
            _request_with_retry, "PUT", f"{TRELLO_BASE}/cards/{self.card_id}",
            **{"params": {"key": TRELLO_API_KEY, "token": TRELLO_TOKEN},
               "json": {"desc": self.หมายเหตุใหม่.value}}
        ))
        invalidate_cache()
        await interaction.response.edit_message(content="✅ แก้หมายเหตุแล้ว!", view=None)

async def group_sibling_cards(card: dict) -> list:
    """การ์ดทุกใบของงานข้ามทีมเดียวกัน (รวมใบนี้) ที่ยังไม่เสร็จ — ไม่ใช่งานข้ามทีม = []"""
    gm = GROUP_RE.search(card.get("desc") or "")
    if not gm:
        return []
    marker = f"กลุ่มงาน: {gm.group(1)}"
    lists = await get_lists()
    done_ids = {v for k, v in lists.items() if "เสร็จ" in k}
    id_to_name = {v: k for k, v in lists.items()}
    return [{**c, "list_name": id_to_name.get(c["idList"], "")} for c in await get_all_cards()
            if c["idList"] not in done_ids and marker in (c.get("desc") or "")]

async def apply_due_change(ctx: dict, local_dt: datetime) -> int:
    """ตั้งกำหนดส่งใหม่ให้การ์ดใน ctx['targets'] (ไม่มี = เฉพาะใบเดียว) คืนจำนวนใบที่สำเร็จ"""
    targets = ctx.get("targets") or [{"id": ctx["card_id"], "name": ctx["card_name"]}]
    due_iso = local_dt.astimezone(pytz.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    loop = asyncio.get_running_loop()
    ok = 0
    for t in targets:
        try:
            await loop.run_in_executor(None, partial(
                _request_with_retry, "PUT", f"{TRELLO_BASE}/cards/{t['id']}",
                **{"params": {"key": TRELLO_API_KEY, "token": TRELLO_TOKEN},
                   "json": _due_update_payload(due_iso, local_dt, t["name"])}
            ))
            ok += 1
        except Exception as e:
            print(f"apply_due_change error ({t['id']}): {e}")
    invalidate_cache()
    if ok == 0:
        raise RuntimeError("แก้ใน Trello ไม่สำเร็จ")
    return ok

def due_done_text(ctx: dict, d, m, y, time_str: str, ok: int) -> str:
    n = len(ctx.get("targets") or [])
    if ctx.get("bulk"):
        return (f"✅ แก้กำหนดส่ง **{ctx['bulk']} งาน** ({ok}/{n} ใบ) → "
                f"{d}/{m}/{y+543} {time_str} น. แล้ว!")
    if n > 1:
        return (f"✅ แก้กำหนดส่ง **{strip_date_prefix(ctx['card_name'])}** ทั้งกลุ่ม ({ok}/{n} ใบ) → "
                f"{d}/{m}/{y+543} {time_str} น. แล้ว!")
    return f"✅ แก้กำหนดส่ง **{ctx['card_name']}** → {d}/{m}/{y+543} {time_str} น. แล้ว!"

class EditCustomDateModal(discord.ui.Modal, title="📅 กรอกวันที่ใหม่"):
    วันที่ = discord.ui.TextInput(
        label="วันที่ใหม่", placeholder="เช่น 15/6 หรือ 15/6/2569",
        required=True, max_length=12
    )

    def __init__(self, ctx: dict):
        super().__init__()
        self.ctx = ctx

    async def on_submit(self, interaction: discord.Interaction):
        try:
            d, m, y = parse_custom_date(self.วันที่.value)
            self.ctx["date"] = (d, m, y)
            view = EditTimeSelectView(ctx=self.ctx)
            await interaction.response.edit_message(
                content=f"**{self.ctx['card_name']}**\nเลือกเวลาใหม่\n📅 วัน: **{d}/{m}/{y+543}**",
                view=view
            )
        except ValueError as e:
            await interaction.response.send_message(f"❌ {e}", ephemeral=True)

class EditCustomTimeModal(discord.ui.Modal, title="⏰ กรอกเวลาใหม่"):
    เวลา = discord.ui.TextInput(
        label="เวลา", placeholder="เช่น 13:30", required=True, max_length=5
    )

    def __init__(self, ctx: dict):
        super().__init__()
        self.ctx = ctx

    async def on_submit(self, interaction: discord.Interaction):
        raw = self.เวลา.value.strip().replace(".", ":")
        try:
            parts = raw.split(":")
            h, mn = int(parts[0]), int(parts[1]) if len(parts) > 1 else 0
            if not (0 <= h <= 23 and 0 <= mn <= 59):
                raise ValueError
        except Exception:
            await interaction.response.send_message("❌ รูปแบบเวลาไม่ถูกต้อง เช่น 13:30", ephemeral=True)
            return
        await self._update_due(interaction, f"{h}:{mn:02d}")

    async def _update_due(self, interaction: discord.Interaction, time_str: str):
        try:
            d, m, y = self.ctx["date"]
            h, mn = map(int, time_str.split(":"))
            local_dt = TZ.localize(datetime(y, m, d, h, mn))
            ok = await apply_due_change(self.ctx, local_dt)
            await interaction.response.edit_message(
                content=due_done_text(self.ctx, d, m, y, time_str, ok), view=None
            )
        except Exception as e:
            await interaction.response.edit_message(content=f"❌ เกิดข้อผิดพลาด: {e}", view=None)

# ── Edit time select ──────────────────────────────────────────────
class EditTimeSelectView(discord.ui.View):
    TIMES = ["9:00", "10:00", "12:00", "15:00", "18:00", "23:59"]

    def __init__(self, ctx: dict):
        super().__init__(timeout=600)
        self.ctx = ctx
        for t in self.TIMES:
            self.add_item(self._make_btn(t))
        btn_custom = discord.ui.Button(label="📝 กรอกเอง", style=discord.ButtonStyle.primary, row=1)
        async def cb_custom(interaction: discord.Interaction):
            await interaction.response.send_modal(EditCustomTimeModal(ctx=self.ctx))
        btn_custom.callback = cb_custom
        self.add_item(btn_custom)
        add_cancel_button(self)

    def _make_btn(self, label):
        btn = discord.ui.Button(label=label, style=discord.ButtonStyle.secondary)
        async def cb(interaction: discord.Interaction, _label=label):
            await self._submit(interaction, _label)
        btn.callback = cb
        return btn

    async def on_timeout(self):
        pass

    async def _submit(self, interaction: discord.Interaction, time_str: str):
        await interaction.response.defer()
        try:
            d, m, y = self.ctx["date"]
            h, mn = map(int, time_str.split(":"))
            local_dt = TZ.localize(datetime(y, m, d, h, mn))
            ok = await apply_due_change(self.ctx, local_dt)
            await interaction.followup.edit_message(
                interaction.message.id,
                content=due_done_text(self.ctx, d, m, y, time_str, ok), view=None
            )
        except Exception as e:
            await interaction.followup.send(f"❌ เกิดข้อผิดพลาด: {e}")

# ── Edit date select ──────────────────────────────────────────────
class EditDateSelectView(discord.ui.View):
    def __init__(self, ctx: dict):
        super().__init__(timeout=600)
        self.ctx = ctx
        now = datetime.now(TZ)
        labels = ["วันนี้", "พรุ่งนี้", "+2 วัน", "+3 วัน", "+7 วัน"]
        deltas = [0, 1, 2, 3, 7]
        for label, delta in zip(labels, deltas):
            btn = discord.ui.Button(
                label=label,
                style=discord.ButtonStyle.secondary if delta is not None else discord.ButtonStyle.danger
            )
            if delta is not None:
                target = now + timedelta(days=delta)
                date_val = (target.day, target.month, target.year)
            else:
                date_val = None
            async def cb(interaction, _label=label, _date=date_val):
                await self._pick(interaction, _label, _date)
            btn.callback = cb
            self.add_item(btn)
        btn_custom = discord.ui.Button(label="📝 กรอกเอง", style=discord.ButtonStyle.primary, row=1)
        async def cb_custom(interaction: discord.Interaction):
            await interaction.response.send_modal(EditCustomDateModal(ctx=self.ctx))
        btn_custom.callback = cb_custom
        self.add_item(btn_custom)
        add_cancel_button(self)

    async def on_timeout(self):
        pass

    async def _pick(self, interaction: discord.Interaction, label: str, date_val):
        self.ctx["date"] = date_val
        view = EditTimeSelectView(ctx=self.ctx)
        suffix = f" ({date_val[0]}/{date_val[1]})"
        await interaction.response.edit_message(
            content=f"**{self.ctx['card_name']}**\nเลือกเวลาใหม่\n📅 วัน: **{label}{suffix}**",
            view=view
        )

# ── Reassign member ───────────────────────────────────────────────
class ReassignMemberSelect(discord.ui.Select):
    def __init__(self, card: dict, names: list = None):
        options = [
            discord.SelectOption(label=f"{AVATARS.get(m,'')} {m}", value=m)
            for m in (names or MEMBERS)
        ]
        super().__init__(placeholder="ย้ายให้ใคร?", options=options)
        self.card = card

    async def callback(self, interaction: discord.Interaction):
        new_member = self.values[0]
        await interaction.response.defer()
        try:
            moved, failed = await reassign_cards([self.card["id"]], new_member, interaction.user)
        except ValueError as e:
            await interaction.edit_original_response(content=f"❌ {e}", view=None)
            return
        if failed and not moved:
            await interaction.edit_original_response(content="❌ ย้ายการ์ดใน Trello ไม่สำเร็จ", view=None)
            return
        await interaction.edit_original_response(
            content=(f"✅ ย้าย **{self.card['name']}** ให้ {AVATARS.get(new_member,'')} {new_member} แล้ว!"
                     if moved else f"ℹ️ **{self.card['name']}** อยู่กับ {new_member} อยู่แล้ว"),
            view=None
        )

class ReassignMemberView(discord.ui.View):
    def __init__(self, card: dict, names: list = None):
        super().__init__(timeout=600)
        self.add_item(ReassignMemberSelect(card=card, names=names))
        add_cancel_button(self)

    async def on_timeout(self):
        pass

class EditDueScopeView(discord.ui.View):
    def __init__(self, ctx: dict, card: dict, siblings: list):
        super().__init__(timeout=600)
        self.ctx, self.card, self.siblings = ctx, card, siblings
        all_btn = discord.ui.Button(label=f"👥 ทั้งกลุ่ม ({len(siblings)} ใบ)", style=discord.ButtonStyle.primary)
        all_btn.callback = self._all
        self.add_item(all_btn)
        one_btn = discord.ui.Button(label="เฉพาะใบนี้", style=discord.ButtonStyle.secondary)
        one_btn.callback = self._one
        self.add_item(one_btn)
        add_cancel_button(self)

    async def on_timeout(self):
        pass

    async def _go(self, interaction: discord.Interaction, targets, label: str):
        self.ctx["targets"] = targets
        await interaction.response.edit_message(
            content=f"**{self.card['name']}**\nเลือกกำหนดส่งใหม่ ({label}):", view=EditDateSelectView(ctx=self.ctx))

    async def _all(self, interaction: discord.Interaction):
        await self._go(interaction, [{"id": c["id"], "name": c["name"]} for c in self.siblings],
                       f"ทั้งกลุ่ม {len(self.siblings)} ใบ")

    async def _one(self, interaction: discord.Interaction):
        await self._go(interaction, None, "เฉพาะใบนี้")

# ── Edit options ──────────────────────────────────────────────────
class EditOptionsView(discord.ui.View):
    def __init__(self, card: dict):
        super().__init__(timeout=600)
        self.card = card

    async def on_timeout(self):
        pass

    @discord.ui.button(label="✏️ แก้ชื่องาน", style=discord.ButtonStyle.primary)
    async def btn_name(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(
            EditNameModal(card_id=self.card["id"], card_name=self.card["name"])
        )

    @discord.ui.button(label="📅 แก้กำหนดส่ง", style=discord.ButtonStyle.secondary)
    async def btn_due(self, interaction: discord.Interaction, button: discord.ui.Button):
        ctx = {"card_id": self.card["id"], "card_name": self.card["name"]}
        siblings = await group_sibling_cards(self.card)
        if len(siblings) > 1:  # งานข้ามทีม → ถามว่าแก้ทั้งกลุ่มหรือใบเดียว
            view = EditDueScopeView(ctx=ctx, card=self.card, siblings=siblings)
            owners = "\n".join(f"• {c['list_name']}" for c in siblings)
            await interaction.response.edit_message(
                content=(f"**{self.card['name']}**\n🔗 งานนี้เป็นงานข้ามทีม มี {len(siblings)} ใบ:\n{owners}\n"
                         "ต้องการเปลี่ยนกำหนดส่งของใคร?"),
                view=view)
            return
        view = EditDateSelectView(ctx=ctx)
        await interaction.response.edit_message(
            content=f"**{self.card['name']}**\nเลือกกำหนดส่งใหม่:", view=view
        )

    @discord.ui.button(label="📝 แก้หมายเหตุ", style=discord.ButtonStyle.secondary)
    async def btn_note(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(
            EditNoteModal(card_id=self.card["id"], current_desc=self.card.get("desc", ""))
        )

    @discord.ui.button(label="👤 ย้ายให้คนอื่น", style=discord.ButtonStyle.danger)
    async def btn_move(self, interaction: discord.Interaction, button: discord.ui.Button):
        view = ReassignMemberView(card=self.card, names=scope_names(interaction.guild_id))
        await interaction.response.edit_message(
            content=f"**{self.card['name']}**\nต้องการมอบหมายให้ใคร?", view=view
        )

    @discord.ui.button(label="❌ ยกเลิก", style=discord.ButtonStyle.danger, row=4)
    async def btn_cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(content="❌ ยกเลิกแล้ว", view=None)

# ── Edit card select ──────────────────────────────────────────────
class EditCardSelect(discord.ui.Select):
    def __init__(self, cards: list):
        options = [
            discord.SelectOption(
                label=c["name"][:80],
                value=c["id"],
                description=c.get("list_name", "")[:50]
            ) for c in sort_by_due(cards)[:25]
        ]
        super().__init__(placeholder="เลือกงานที่จะแก้...", options=options)
        self.cards = cards

    async def callback(self, interaction: discord.Interaction):
        card_id = self.values[0]
        card = next(c for c in self.cards if c["id"] == card_id)
        view = EditOptionsView(card=card)
        await interaction.response.edit_message(
            content=f"**{card['name']}**\nต้องการแก้ไขส่วนใด?", view=view
        )

class BulkDueSelect(discord.ui.Select):
    def __init__(self, cards: list):
        shown = sort_by_due(cards)[:25]
        options = [discord.SelectOption(label=c["name"][:80], value=c["id"],
                                        description=c.get("list_name", "")[:50]) for c in shown]
        super().__init__(placeholder="ติ๊กเลือกงานที่จะเปลี่ยนกำหนดส่ง (หลายงานได้)...",
                         options=options, min_values=1, max_values=len(options))
        self.cards = {c["id"]: c for c in shown}

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer()
        targets, seen, picked = [], set(), 0
        for cid in self.values:
            card = self.cards[cid]
            picked += 1
            for c in (await group_sibling_cards(card)) or [card]:  # งานข้ามทีม → รวมทุกใบในกลุ่ม
                if c["id"] not in seen:
                    seen.add(c["id"])
                    targets.append({"id": c["id"], "name": c["name"]})
        # งานที่อยู่กลุ่มเดียวกันนับเป็นงานเดียว
        groups = {GROUP_RE.search(self.cards[cid].get("desc") or "").group(1)
                  for cid in self.values if GROUP_RE.search(self.cards[cid].get("desc") or "")}
        singles = sum(1 for cid in self.values if not GROUP_RE.search(self.cards[cid].get("desc") or ""))
        n_tasks = len(groups) + singles
        ctx = {"card_id": targets[0]["id"], "card_name": f"{n_tasks} งานที่เลือก",
               "targets": targets, "bulk": n_tasks}
        extra = f" (งานข้ามทีมรวมทุกใบ = {len(targets)} ใบ)" if len(targets) > n_tasks else ""
        names = "\n".join(f"• {strip_date_prefix(self.cards[c]['name'])[:60]}" for c in self.values[:10])
        more = f"\n…และอีก {len(self.values) - 10} งาน" if len(self.values) > 10 else ""
        await interaction.edit_original_response(
            content=f"**เปลี่ยนกำหนดส่ง {n_tasks} งาน**{extra}\n{names}{more}\nเลือกกำหนดส่งใหม่:",
            view=EditDateSelectView(ctx=ctx))

class BulkDueView(discord.ui.View):
    def __init__(self, cards: list):
        super().__init__(timeout=600)
        self.add_item(BulkDueSelect(cards))
        add_cancel_button(self)

    async def on_timeout(self):
        pass

class EditCardSelectView(discord.ui.View):
    def __init__(self, cards: list):
        super().__init__(timeout=600)
        self.cards = cards
        self.add_item(EditCardSelect(cards))
        if len(cards) > 1:
            bulk = discord.ui.Button(label="☑️ เลือกหลายงาน เปลี่ยนกำหนดส่ง", style=discord.ButtonStyle.primary, row=1)
            bulk.callback = self._bulk
            self.add_item(bulk)
        add_cancel_button(self)

    async def _bulk(self, interaction: discord.Interaction):
        await interaction.response.edit_message(
            content="**☑️ เปลี่ยนกำหนดส่งหลายงาน** — ติ๊กเลือกงาน (งานข้ามทีมจะแก้ครบทุกใบในกลุ่มให้เอง)",
            view=BulkDueView(self.cards))

    async def on_timeout(self):
        pass

class EditMemberSelect(discord.ui.Select):
    def __init__(self, names: list = None):
        super().__init__(placeholder="เลือกสมาชิก...", options=member_options(names or MEMBERS))

    async def callback(self, interaction: discord.Interaction):
        member = self.values[0]
        cards = await fetch_member_cards(member)
        if not cards:
            await interaction.response.edit_message(
                content=f"✅ {member} ไม่มีงานค้าง", view=None
            )
            return
        view = EditCardSelectView(cards)
        note = cards_cap_note(len(cards))
        await interaction.response.edit_message(
            content=f"**งานของ {member}** — เลือกงานที่จะแก้:{note}", view=view
        )

class EditMemberSelectView(discord.ui.View):
    def __init__(self, names: list = None):
        super().__init__(timeout=600)
        self.add_item(EditMemberSelect(names))
        add_cancel_button(self)

    async def on_timeout(self):
        pass

@tree.command(name="editcard", description="แก้ไขรายละเอียดงาน")
async def editcard_command(interaction: discord.Interaction):
    if not await require_team_member(interaction):
        return
    intro = "**✏️ แก้ไขงาน** — ต้องการแก้ไขงานของใคร?"
    view = member_flow_view(scope_names(interaction.guild_id), lambda ns: EditMemberSelectView(ns), intro)
    await interaction.response.send_message(intro, view=view, ephemeral=True)

# ══════════════════════════════════════════════════════════════════
# ปฏิทินงาน — /calendar (ตารางรายเดือน) + สรุปสัปดาห์ทุกเช้าวันจันทร์
# ══════════════════════════════════════════════════════════════════
THAI_MONTHS = ["มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน",
               "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"]
THAI_DOW_SHORT_SUN_FIRST = ["อา.", "จ.", "อ.", "พ.", "พฤ.", "ศ.", "ส."]
THAI_DOW_FULL = ["จันทร์", "อังคาร", "พุธ", "พฤหัสบดี", "ศุกร์", "เสาร์", "อาทิตย์"]  # index = weekday()
MEMBER_COLORS = {n: p["color"] for n, p in PEOPLE.items()}
UNASSIGNED_COLOR = (130, 130, 140)
WEEKLY_DIGEST_HOUR = 9  # วันจันทร์ 09:00 น.

_FONT_REGULAR = [("/usr/share/fonts/truetype/tlwg/Loma.ttf", 0),
                 ("/System/Library/Fonts/Supplemental/Ayuthaya.ttf", 0),
                 ("/System/Library/Fonts/Thonburi.ttc", 0)]
_FONT_BOLD = [("/usr/share/fonts/truetype/tlwg/Loma-Bold.ttf", 0),
              ("/System/Library/Fonts/Thonburi.ttc", 1),
              ("/System/Library/Fonts/Supplemental/Ayuthaya.ttf", 0)]

def _load_font(candidates, size):
    for path, index in candidates:
        try:
            return ImageFont.truetype(path, size, index=index)
        except Exception:
            continue
    print("⚠️ ไม่พบฟอนต์ไทยสำหรับวาดปฏิทิน ข้อความไทยจะแสดงไม่ถูกต้อง")
    return ImageFont.load_default()

def _fit_text(text, font, max_width):
    if font.getlength(text) <= max_width:
        return text
    while len(text) > 1 and font.getlength(text + "…") > max_width:
        text = text[:-1]
    return text + "…"

def _member_of_list(list_name):
    return next((m for m in MEMBERS if m in list_name), None)

THAI_MONTH_SHORT = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
                    "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]
_CATEGORY_RE = re.compile(r"^\[(.+?)\]\s*(.*)$", re.S)
DATE_PREFIX_RE = re.compile(r"^\d{1,2}/\d{1,2}(?:/\d{2,4})?\s+")

def strip_date_prefix(name: str) -> str:
    """ตัดวันที่นำหน้าชื่อการ์ด (เช่น '11/12 ') ออก"""
    return DATE_PREFIX_RE.sub("", name or "", count=1)

def new_card_name(ctx: dict) -> str:
    """ชื่อการ์ดใหม่: วันกำหนดส่งนำหน้าเสมอ → '11/12 [หัวข้อ] ชื่องาน'"""
    d, m, _y = ctx["date"]
    return f"{d}/{m} [{ctx.get('category', '')}] {ctx['task']}"

def refresh_date_prefix(name: str, due_dt: datetime) -> str:
    """เมื่อเปลี่ยนวันกำหนดส่ง: ถ้าชื่อมีวันนำหน้าอยู่แล้ว ให้เปลี่ยนตาม (การ์ดเก่าที่ไม่มีวันนำหน้าไม่แตะ)"""
    return f"{due_dt.day}/{due_dt.month} {strip_date_prefix(name)}" if DATE_PREFIX_RE.match(name or "") else name

def split_category(name: str):
    name = strip_date_prefix(name)
    m = _CATEGORY_RE.match(name)
    return (m.group(1), m.group(2)) if m else ("", name)

def split_desc(desc: str):
    """แยกหมายเหตุออกจากบรรทัด 'สั่งโดย: <@id>' ที่บอทต่อท้ายไว้"""
    desc = desc or ""
    m = REQUESTER_RE.search(desc)
    requester_id = int(m.group(1)) if m else None
    note = GROUP_RE.sub("", ASSIGNEES_RE.sub("", re.split(r"\n*---\nสั่งโดย:", desc)[0])).strip()
    return note, requester_id

def format_due_time(due: datetime) -> str:
    return "ทั้งวัน" if (due.hour, due.minute) == (23, 59) else due.strftime("%H:%M")

async def get_calendar_items(member_filter: str = None, names: list = None) -> list:
    """งานที่ยังไม่เสร็จและมี due date"""
    lists = await get_lists()
    done_ids = {v for k, v in lists.items() if "เสร็จ" in k}
    list_id_to_name = {v: k for k, v in lists.items()}
    items = []
    for card in await get_all_cards():
        if card["idList"] in done_ids or not card.get("due"):
            continue
        try:
            due = datetime.fromisoformat(card["due"].replace("Z", "+00:00")).astimezone(TZ)
        except Exception:
            continue
        member = _member_of_list(list_id_to_name.get(card["idList"], ""))
        if member_filter and member != member_filter:
            continue
        if names is not None and member is not None and member not in names:
            continue
        category, title = split_category(card["name"])
        note, requester_id = split_desc(card.get("desc"))
        items.append({
            "name": card["name"], "title": title, "category": category,
            "member": member, "due": due, "note": note,
            "requester_id": requester_id, "url": card.get("url", ""),
            "assignees": parse_assignees(card.get("desc")),
        })
    items.sort(key=lambda i: i["due"])
    return items

def _wrap_text(text, font, max_width, max_lines=2):
    """ตัดบรรทัดทีละตัวอักษร (ภาษาไทยไม่มีช่องว่างคั่นคำ) ถ้าเกินจำนวนบรรทัดให้ปิดด้วย …"""
    lines, cur = [], ""
    for ch in text:
        if font.getlength(cur + ch) <= max_width:
            cur += ch
            continue
        lines.append(cur)
        cur = ch
        if len(lines) == max_lines:
            break
    else:
        if cur:
            lines.append(cur)
        return lines or [""]
    last = lines[max_lines - 1]
    while len(last) > 1 and font.getlength(last + "…") > max_width:
        last = last[:-1]
    lines[max_lines - 1] = last + "…"
    return lines

# ภาพปฏิทินเป็น "ภาพรวม" ที่อ่านง่าย: เลขวันใหญ่ แถบจำนวนงาน จุดสีของแต่ละคน และเฉดสีบอกวันที่งานเยอะ
# รายละเอียดชื่องานอยู่ในข้อความใต้ภาพ (build_agenda_embed) เพราะตัวอักษรในภาพเล็กเกินอ่านบนมือถือ
CAL_W, CAL_M = 1000, 20
_BADGE, _BADGE_LATE = (84, 70, 210), (214, 57, 57)

def _members_by_count(items: list) -> list:
    cnt = {}
    for it in items:
        cnt[it["member"]] = cnt.get(it["member"], 0) + 1
    return [m for m, _ in sorted(cnt.items(), key=lambda kv: -kv[1])]

def _cal_header(d, title: str, member_filter, items: list, fonts) -> int:
    f_title, f_sub, f_leg = fonts
    d.text((CAL_M, CAL_M), title, font=f_title, fill=(30, 30, 40))
    sub = f"เฉพาะงานของ {member_filter}" if member_filter else "ทุกคน"
    d.text((CAL_M, CAL_M + 62), f"{sub} • เฉพาะงานที่ยังไม่เสร็จ", font=f_sub, fill=(110, 110, 125))
    y, x = CAL_M + 100, CAL_M
    for m in _members_by_count(items):
        name = m or "ยังไม่ระบุ"
        w = int(f_leg.getlength(name)) + 40
        if x + w > CAL_W - CAL_M:
            x, y = CAL_M, y + 32
        d.ellipse((x, y + 6, x + 18, y + 24), fill=MEMBER_COLORS.get(m, UNASSIGNED_COLOR))
        d.text((x + 26, y), name, font=f_leg, fill=(70, 70, 85))
        x += w
    return y + 44

def _day_tint(count: int, late: bool):
    if late:
        return (255, 242, 242)
    return (255, 255, 255) if count == 0 else (244, 242, 253) if count <= 2 else (228, 224, 249) if count <= 4 else (206, 200, 243)

def _draw_dots(d, x: int, y: int, members: list):
    for k, m in enumerate(members[:6]):
        cx = x + k * 25
        d.ellipse((cx, y, cx + 19, y + 19), fill=MEMBER_COLORS.get(m, UNASSIGNED_COLOR))
    if len(members) > 6:
        d.text((x + 6 * 25 + 2, y - 2), f"+{len(members) - 6}", font=_load_font(_FONT_BOLD, 20), fill=(90, 90, 110))

def _draw_badge(d, right: int, y: int, n: int, font, late: bool):
    label = str(n)
    w = max(int(font.getlength(label)) + 22, 38)
    d.rounded_rectangle((right - w, y, right, y + 36), radius=12, fill=_BADGE_LATE if late else _BADGE)
    d.text((right - w / 2 - font.getlength(label) / 2, y + 2), label, font=font, fill=(255, 255, 255))

def _png(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()

def render_month_png(year: int, month: int, items: list, member_filter: str = None, names: list = None) -> bytes:
    weeks = pycal.Calendar(firstweekday=6).monthdayscalendar(year, month)
    month_items = [it for it in items if it["due"].year == year and it["due"].month == month]
    by_day = {}
    for it in month_items:
        by_day.setdefault(it["due"].day, []).append(it)
    f_title, f_sub, f_leg = _load_font(_FONT_BOLD, 46), _load_font(_FONT_REGULAR, 22), _load_font(_FONT_REGULAR, 21)
    f_dow, f_day, f_badge = _load_font(_FONT_BOLD, 24), _load_font(_FONT_BOLD, 34), _load_font(_FONT_BOLD, 28)
    col_w, CELL_H, DOW_H = (CAL_W - 2 * CAL_M) // 7, 112, 44
    probe = Image.new("RGB", (CAL_W, 10))
    top = _cal_header(ImageDraw.Draw(probe), "", member_filter, month_items, (f_title, f_sub, f_leg))
    H = top + DOW_H + CELL_H * len(weeks) + CAL_M
    img = Image.new("RGB", (CAL_W, H), (250, 250, 252))
    d = ImageDraw.Draw(img)
    _cal_header(d, f"{THAI_MONTHS[month - 1]} {year + 543}", member_filter, month_items, (f_title, f_sub, f_leg))
    now = datetime.now(TZ)
    today = now.date()
    for c, label in enumerate(THAI_DOW_SHORT_SUN_FIRST):
        x = CAL_M + c * col_w
        d.rectangle((x, top, x + col_w, top + DOW_H), fill=(236, 237, 243))
        d.text((x + (col_w - d.textlength(label, font=f_dow)) / 2, top + 6), label, font=f_dow, fill=(70, 70, 85))
    for r, week in enumerate(weeks):
        for c, day in enumerate(week):
            x, y = CAL_M + c * col_w, top + DOW_H + r * CELL_H
            if day == 0:
                d.rectangle((x, y, x + col_w, y + CELL_H), fill=(246, 247, 250), outline=(226, 228, 236))
                continue
            its = by_day.get(day, [])
            date = datetime(year, month, day).date()
            late = bool(its) and any(it["due"] < now for it in its)
            d.rectangle((x, y, x + col_w, y + CELL_H), fill=_day_tint(len(its), late), outline=(226, 228, 236))
            num = str(day)
            if date == today:
                d.ellipse((x + 8, y + 7, x + 56, y + 55), fill=(66, 133, 244))
                d.text((x + 32 - d.textlength(num, font=f_day) / 2, y + 9), num, font=f_day, fill=(255, 255, 255))
            else:
                d.text((x + 14, y + 9), num, font=f_day, fill=(200, 55, 55) if late else (45, 45, 60))
            if its:
                _draw_badge(d, x + col_w - 8, y + 10, len(its), f_badge, late)
                _draw_dots(d, x + 14, y + CELL_H - 32, _members_by_count(its))
    return _png(img)

async def build_calendar_message(year: int, month: int, member_filter: str = None, names: list = None):
    items = await get_calendar_items(member_filter, names)
    loop = asyncio.get_running_loop()
    png = await loop.run_in_executor(None, partial(render_month_png, year, month, items, member_filter, names))
    return discord.File(io.BytesIO(png), filename=f"calendar-{year}-{month:02d}.png"), items

async def build_calendar_file(year: int, month: int, member_filter: str = None, names: list = None) -> discord.File:
    file, _ = await build_calendar_message(year, month, member_filter, names)
    return file

def _text_color_for(bg):
    lum = 0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2]
    return (35, 35, 45) if lum > 165 else (255, 255, 255)

def _week_start_of(day):
    return day - timedelta(days=day.weekday())  # จันทร์

def render_week_png(week_start, items: list, member_filter: str = None, names: list = None) -> bytes:
    days = [week_start + timedelta(days=k) for k in range(7)]
    by_day = {dd: [] for dd in days}
    for it in items:
        if it["due"].date() in by_day:
            by_day[it["due"].date()].append(it)
    week_items = [it for v in by_day.values() for it in v]
    d0, d6 = days[0], days[6]
    rng = (f"{d0.day} – {d6.day} {THAI_MONTHS[d0.month - 1]} {d6.year + 543}" if d0.month == d6.month
           else f"{d0.day} {THAI_MONTH_SHORT[d0.month - 1]} – {d6.day} {THAI_MONTH_SHORT[d6.month - 1]} {d6.year + 543}")
    f_title, f_sub, f_leg = _load_font(_FONT_BOLD, 46), _load_font(_FONT_REGULAR, 22), _load_font(_FONT_REGULAR, 21)
    f_dow, f_num, f_badge = _load_font(_FONT_BOLD, 26), _load_font(_FONT_BOLD, 58), _load_font(_FONT_BOLD, 28)
    f_cnt = _load_font(_FONT_REGULAR, 22)
    col_w, TILE_H = (CAL_W - 2 * CAL_M) // 7, 215
    probe = Image.new("RGB", (CAL_W, 10))
    top = _cal_header(ImageDraw.Draw(probe), "", member_filter, week_items, (f_title, f_sub, f_leg))
    img = Image.new("RGB", (CAL_W, top + TILE_H + CAL_M), (250, 250, 252))
    d = ImageDraw.Draw(img)
    _cal_header(d, rng, member_filter, week_items, (f_title, f_sub, f_leg))
    now = datetime.now(TZ)
    today = now.date()
    for k, day in enumerate(days):
        x, its = CAL_M + k * col_w, by_day[day]
        late = bool(its) and any(it["due"] < now for it in its)
        d.rectangle((x, top, x + col_w, top + TILE_H), fill=_day_tint(len(its), late), outline=(226, 228, 236))
        label = THAI_DOW_SHORT_SUN_FIRST[(day.weekday() + 1) % 7]
        d.text((x + (col_w - d.textlength(label, font=f_dow)) / 2, top + 10), label, font=f_dow, fill=(90, 90, 105))
        num, cx = str(day.day), x + col_w / 2
        if day == today:
            d.ellipse((cx - 40, top + 46, cx + 40, top + 126), fill=(66, 133, 244))
        d.text((cx - d.textlength(num, font=f_num) / 2, top + 48), num, font=f_num,
               fill=(255, 255, 255) if day == today else ((200, 55, 55) if late else (40, 40, 55)))
        if its:
            _draw_badge(d, x + col_w - 8, top + 8, len(its), f_badge, late)
            ms = _members_by_count(its)
            _draw_dots(d, x + (col_w - min(len(ms), 6) * 25 + 6) / 2, top + TILE_H - 44, ms)
        else:
            t = "ว่าง"
            d.text((cx - d.textlength(t, font=f_cnt) / 2, top + TILE_H - 50), t, font=f_cnt, fill=(170, 170, 185))
    return _png(img)

def render_range_png(start, days: int, items: list, member_filter: str = None, names: list = None) -> bytes:
    """ปฏิทินช่วงต่อเนื่อง (เช่น 30 วันนับจากวันนี้) เป็นตารางสัปดาห์ เริ่มวันอาทิตย์ เหมือนมุมมองรายเดือน"""
    end = start + timedelta(days=days - 1)
    by_day = {}
    for it in items:
        if start <= it["due"].date() <= end:
            by_day.setdefault(it["due"].date(), []).append(it)
    range_items = [it for v in by_day.values() for it in v]
    offset = (start.weekday() + 1) % 7  # จำนวนช่องว่างก่อนวันแรก (อาทิตย์ = 0)
    rows = -(-(offset + days) // 7)
    f_title, f_sub, f_leg = _load_font(_FONT_BOLD, 46), _load_font(_FONT_REGULAR, 22), _load_font(_FONT_REGULAR, 21)
    f_dow, f_day, f_badge = _load_font(_FONT_BOLD, 24), _load_font(_FONT_BOLD, 34), _load_font(_FONT_BOLD, 28)
    f_mon = _load_font(_FONT_BOLD, 19)
    col_w, CELL_H, DOW_H = (CAL_W - 2 * CAL_M) // 7, 112, 44
    probe = Image.new("RGB", (CAL_W, 10))
    top = _cal_header(ImageDraw.Draw(probe), "", member_filter, range_items, (f_title, f_sub, f_leg))
    img = Image.new("RGB", (CAL_W, top + DOW_H + CELL_H * rows + CAL_M), (250, 250, 252))
    d = ImageDraw.Draw(img)
    rng = (f"{start.day} {THAI_MONTH_SHORT[start.month - 1]} – {end.day} {THAI_MONTH_SHORT[end.month - 1]} {end.year + 543}")
    _cal_header(d, f"{days} วันข้างหน้า • {rng}", member_filter, range_items, (_load_font(_FONT_BOLD, 40), f_sub, f_leg))
    now = datetime.now(TZ)
    today = now.date()
    for c, label in enumerate(THAI_DOW_SHORT_SUN_FIRST):
        x = CAL_M + c * col_w
        d.rectangle((x, top, x + col_w, top + DOW_H), fill=(236, 237, 243))
        d.text((x + (col_w - d.textlength(label, font=f_dow)) / 2, top + 6), label, font=f_dow, fill=(70, 70, 85))
    for k in range(rows * 7):
        r, c = divmod(k, 7)
        x, y = CAL_M + c * col_w, top + DOW_H + r * CELL_H
        n = k - offset
        if n < 0 or n >= days:
            d.rectangle((x, y, x + col_w, y + CELL_H), fill=(246, 247, 250), outline=(226, 228, 236))
            continue
        day = start + timedelta(days=n)
        its = by_day.get(day, [])
        late = bool(its) and any(it["due"] < now for it in its)
        d.rectangle((x, y, x + col_w, y + CELL_H), fill=_day_tint(len(its), late), outline=(226, 228, 236))
        num = str(day.day)
        if day == today:
            d.ellipse((x + 8, y + 7, x + 56, y + 55), fill=(66, 133, 244))
            d.text((x + 32 - d.textlength(num, font=f_day) / 2, y + 9), num, font=f_day, fill=(255, 255, 255))
        else:
            d.text((x + 14, y + 9), num, font=f_day, fill=(200, 55, 55) if late else (45, 45, 60))
        if day.day == 1 or n == 0:  # บอกเดือนที่วันแรกของช่วงและวันที่ 1 ของแต่ละเดือน
            d.text((x + 14, y + 52), THAI_MONTH_SHORT[day.month - 1], font=f_mon, fill=(120, 90, 200))
        if its:
            _draw_badge(d, x + col_w - 8, y + 10, len(its), f_badge, late)
            _draw_dots(d, x + 14, y + CELL_H - 32, _members_by_count(its))
    return _png(img)

async def build_range_message(start, days: int, member_filter: str = None, names: list = None):
    items = await get_calendar_items(member_filter, names)
    loop = asyncio.get_running_loop()
    png = await loop.run_in_executor(None, partial(render_range_png, start, days, items, member_filter, names))
    return discord.File(io.BytesIO(png), filename=f"calendar-{days}d-{start.isoformat()}.png"), items

async def build_week_message(week_start, member_filter: str = None, names: list = None):
    items = await get_calendar_items(member_filter, names)
    loop = asyncio.get_running_loop()
    png = await loop.run_in_executor(None, partial(render_week_png, week_start, items, member_filter, names))
    return discord.File(io.BytesIO(png), filename=f"calendar-week-{week_start.isoformat()}.png"), items

def _week_caption(week_start, member_filter):
    d0, d6 = week_start, week_start + timedelta(days=6)
    who = f" • {member_filter}" if member_filter else ""
    return (f"📅 **ปฏิทินงาน สัปดาห์ {d0.day} {THAI_MONTH_SHORT[d0.month - 1]} – "
            f"{d6.day} {THAI_MONTH_SHORT[d6.month - 1]} {d6.year + 543}**{who}")

def _shift_month(year, month, delta):
    idx = year * 12 + (month - 1) + delta
    return idx // 12, idx % 12 + 1

def _calendar_caption(year, month, member_filter):
    who = f" • {member_filter}" if member_filter else ""
    return f"📅 **ปฏิทินงาน {THAI_MONTHS[month - 1]} {year + 543}**{who}"

def _item_line(it, with_category=True):
    cat = f"[{it['category']}] " if with_category and it["category"] else ""
    return f"{format_due_time(it['due'])} {AVATARS.get(it['member'], '⚪')} {cat}{it['title']}"

def build_day_embed(year: int, month: int, day: int, day_items: list) -> discord.Embed:
    dow = THAI_DOW_FULL[datetime(year, month, day).weekday()]
    embed = discord.Embed(
        title=f"📅 วัน{dow}ที่ {day} {THAI_MONTHS[month - 1]} {year + 543}",
        description=f"{len(day_items)} งานที่ครบกำหนด" if day_items else "วันนี้ไม่มีงานที่ครบกำหนด",
        color=C_INFO
    )
    total_chars, shown = 0, 0
    for it in day_items:
        parts = [f"ผู้รับผิดชอบ: {AVATARS.get(it['member'], '⚪')} {it['member'] or 'ยังไม่ระบุ'}"]
        co = [display_assignee(n) for n in it.get("assignees", []) if n != it["member"]]
        if co:
            parts[0] += f" • ร่วมกับ: {', '.join(co)}"
        if it["category"]:
            parts[0] += f" • หมวด: {it['category']}"
        parts[0] += f" • ครบ {format_due_time(it['due'])}"
        if it["requester_id"]:
            parts.append(f"สั่งโดย: <@{it['requester_id']}>")
        if it["note"]:
            note = it["note"] if len(it["note"]) <= 300 else it["note"][:297] + "…"
            parts.append(f"หมายเหตุ: {note}")
        if it["url"]:
            parts.append(f"[เปิดใน Trello]({it['url']})")
        value = "\n".join(parts)
        name = f"{format_due_time(it['due'])} • {it['title']}"
        name = name if len(name) <= 250 else name[:247] + "…"
        if total_chars + len(value) + len(name) > 5200 or shown >= 20:
            break
        embed.add_field(name=name, value=value, inline=False)
        total_chars += len(value) + len(name)
        shown += 1
    if shown < len(day_items):
        embed.set_footer(text=f"และอีก {len(day_items) - shown} งาน — ดูทั้งหมดที่ปุ่ม 📋 รายการทั้งเดือน")
    return embed

def _day_label(day, today) -> str:
    dow = THAI_DOW_SHORT_SUN_FIRST[(day.weekday() + 1) % 7]
    rel = "วันนี้" if day == today else "พรุ่งนี้" if day == today + timedelta(days=1) else ""
    return f"{rel + ' • ' if rel else ''}{dow} {day.day} {THAI_MONTH_SHORT[day.month - 1]}"

def build_agenda_embed(mode: str, year: int, month: int, week_start, items: list, member_filter: str = None,
                       title_override: str = None, overdue_all: bool = False) -> discord.Embed:
    """รายการงานของช่วงที่ดู (เดือน/สัปดาห์) เป็นข้อความ: งานเลยกำหนดก่อน แล้วเรียงตามวัน"""
    now = datetime.now(TZ)
    today = now.date()
    if mode == "week":
        end = week_start + timedelta(days=6)
        rng = [i for i in items if week_start <= i["due"].date() <= end]
        title = f"🗓️ สัปดาห์ {week_start.day} {THAI_MONTH_SHORT[week_start.month - 1]} – {end.day} {THAI_MONTH_SHORT[end.month - 1]} ({len(rng)} งาน)"
    else:
        rng = [i for i in items if i["due"].year == year and i["due"].month == month]
        title = f"📅 {THAI_MONTHS[month - 1]} {year + 543} ({len(rng)} งาน)"
    if title_override:  # หัวข้อกำหนดเอง ใส่จำนวนงานช่วงที่ดูให้
        title = f"{title_override} ({len(rng)} งาน)"
    if member_filter:
        title += f" • {member_filter}"
    embed = discord.Embed(title=title, color=C_INFO, timestamp=now)
    late = [i for i in (items if overdue_all else rng) if i["due"] < now]
    if not rng and not late:
        embed.description = "ไม่มีงานที่ครบกำหนดในช่วงนี้ 🎉"
        return embed
    today_n = sum(1 for i in rng if i["due"] >= now and i["due"].date() == today)
    embed.description = " • ".join(x for x in (f"⚠️ เลยกำหนด **{len(late)}**" if late else "",
                                                f"⏳ วันนี้ **{today_n}**" if today_n else "") if x) or None

    def line(it, icon):
        who = f"{AVATARS.get(it['member'], '⚪')} {it['member'] or 'ยังไม่ระบุ'}"
        name = it["name"] if len(it["name"]) <= 90 else it["name"][:89] + "…"
        return task_line(icon, name, format_due_time(it["due"]), who)

    if late:
        lines = [task_line("⚠️", it["name"] if len(it["name"]) <= 90 else it["name"][:89] + "…", when_label(it["due"]),
                           f"{AVATARS.get(it['member'], '⚪')} {it['member'] or 'ยังไม่ระบุ'}") for it in late[:10]]
        if len(late) > 10:
            lines.append(f"…และอีก {len(late) - 10} งาน")
        add_lines_fields(embed, "⚠️ เลยกำหนดแล้ว", lines)
    by_day = {}
    for it in rng:
        if it["due"] >= now:
            by_day.setdefault(it["due"].date(), []).append(it)
    for day in sorted(by_day):
        add_lines_fields(embed, _day_label(day, today), [line(it, "⏳") for it in by_day[day]])
    if embed.footer.text:  # add_lines_fields ตัดรายการเพราะยาวเกินขีดจำกัดของ Discord
        embed.set_footer(text="แสดงไม่ครบ — เลือกวันจากเมนูด้านล่างเพื่อดูรายละเอียดทีละวัน")
    return embed

class DaySelect(discord.ui.Select):
    def __init__(self, day_counts: dict):
        options = []
        for day in sorted(day_counts)[:25]:
            dow = THAI_DOW_SHORT_SUN_FIRST[(day.weekday() + 1) % 7]
            options.append(discord.SelectOption(
                label=f"{dow} {day.day} {THAI_MONTH_SHORT[day.month - 1]} — {day_counts[day]} งาน",
                value=day.isoformat()
            ))
        super().__init__(placeholder="เลือกวัน เพื่อดูรายละเอียดงาน...", options=options, row=1)

class PersonSelect(discord.ui.Select):
    """กรองตามคนในข้อความเดิม ไม่ต้องพิมพ์คำสั่งใหม่"""
    def __init__(self, names: list, current):
        options = [discord.SelectOption(label="👥 ทุกคน", value="__all__", default=current is None)]
        options += [discord.SelectOption(label=f"{AVATARS.get(n, '')} {n}", value=n, default=(n == current))
                    for n in names[:24]]
        super().__init__(placeholder="กรองตามคน...", options=options, row=2)

class CalendarView(discord.ui.View):
    def __init__(self, mode: str, year: int, month: int, week_start, member_filter: str, items: list, names: list = None):
        super().__init__(timeout=600)
        self.names = names
        self.mode, self.year, self.month = mode, year, month
        self.week_start, self.member_filter = week_start, member_filter
        self._sync(items)

    def _range_items(self, items: list) -> list:
        if self.mode == "week":
            end = self.week_start + timedelta(days=6)
            return [i for i in items if self.week_start <= i["due"].date() <= end]
        return [i for i in items if i["due"].year == self.year and i["due"].month == self.month]

    def _caption(self) -> str:
        if self.mode == "week":
            return _week_caption(self.week_start, self.member_filter)
        return _calendar_caption(self.year, self.month, self.member_filter)

    async def _build(self):
        if self.mode == "week":
            return await build_week_message(self.week_start, self.member_filter, self.names)
        return await build_calendar_message(self.year, self.month, self.member_filter, self.names)

    async def render(self):
        """สร้างภาพ + รายการข้อความ + ปุ่ม/เมนูของช่วงที่ดูอยู่ — คืน (ข้อความ, ไฟล์ภาพ, embed)"""
        file, items = await self._build()
        self._sync(items)
        embed = build_agenda_embed(self.mode, self.year, self.month, self.week_start, items, self.member_filter)
        return self._caption(), file, embed

    def _sync(self, items: list):
        week = self.mode == "week"
        self.btn_prev.label = "◀ สัปดาห์ก่อน" if week else "◀ เดือนก่อน"
        self.btn_today.label = "สัปดาห์นี้" if week else "เดือนนี้"
        self.btn_next.label = "สัปดาห์หน้า ▶" if week else "เดือนหน้า ▶"
        self.btn_mode.label = "📅 ดูรายเดือน" if week else "🗓️ ดูรายสัปดาห์"
        for child in list(self.children):
            if isinstance(child, (DaySelect, PersonSelect)):
                self.remove_item(child)
        counts = {}
        for it in self._range_items(items):
            counts[it["due"].date()] = counts.get(it["due"].date(), 0) + 1
        if counts:
            select = DaySelect(counts)
            select.callback = self._on_day
            self.add_item(select)
        people = [n for n in PEOPLE if self.names is None or n in self.names]
        person = PersonSelect(people, self.member_filter)
        person.callback = self._on_person
        self.add_item(person)

    async def _on_person(self, interaction: discord.Interaction):
        value = interaction.data["values"][0]
        self.member_filter = None if value == "__all__" else value
        await self._refresh(interaction)

    async def _on_day(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            day = datetime.strptime(interaction.data["values"][0], "%Y-%m-%d").date()
            items = await get_calendar_items(self.member_filter, self.names)
            day_items = [i for i in items if i["due"].date() == day]
            await interaction.followup.send(
                embed=build_day_embed(day.year, day.month, day.day, day_items), ephemeral=True
            )
        except Exception as e:
            await interaction.followup.send(f"❌ เกิดข้อผิดพลาด: {e}", ephemeral=True)

    async def _refresh(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            content, file, embed = await self.render()
            await interaction.edit_original_response(content=content, attachments=[file], embed=embed, view=self)
        except Exception as e:
            await interaction.followup.send(f"❌ เกิดข้อผิดพลาด: {e}", ephemeral=True)

    @discord.ui.button(label="◀ เดือนก่อน", style=discord.ButtonStyle.secondary, row=0)
    async def btn_prev(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.mode == "week":
            self.week_start -= timedelta(days=7)
        else:
            self.year, self.month = _shift_month(self.year, self.month, -1)
        await self._refresh(interaction)

    @discord.ui.button(label="เดือนนี้", style=discord.ButtonStyle.primary, row=0)
    async def btn_today(self, interaction: discord.Interaction, button: discord.ui.Button):
        now = datetime.now(TZ)
        if self.mode == "week":
            self.week_start = _week_start_of(now.date())
        else:
            self.year, self.month = now.year, now.month
        await self._refresh(interaction)

    @discord.ui.button(label="เดือนหน้า ▶", style=discord.ButtonStyle.secondary, row=0)
    async def btn_next(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.mode == "week":
            self.week_start += timedelta(days=7)
        else:
            self.year, self.month = _shift_month(self.year, self.month, 1)
        await self._refresh(interaction)

    @discord.ui.button(label="🗓️ ดูรายสัปดาห์", style=discord.ButtonStyle.success, row=0)
    async def btn_mode(self, interaction: discord.Interaction, button: discord.ui.Button):
        today = datetime.now(TZ).date()
        if self.mode == "week":
            mid = self.week_start + timedelta(days=3)
            self.mode, self.year, self.month = "month", mid.year, mid.month
        else:
            self.mode = "week"
            if (self.year, self.month) == (today.year, today.month):
                self.week_start = _week_start_of(today)
            else:
                self.week_start = _week_start_of(datetime(self.year, self.month, 1).date())
        await self._refresh(interaction)

VIEW_CHOICES = [
    app_commands.Choice(name="รายเดือน", value="month"),
    app_commands.Choice(name="รายสัปดาห์", value="week"),
]

@tree.command(name="calendar", description="ดูปฏิทินงาน รายเดือนหรือรายสัปดาห์ (เลือกดูเฉพาะคนได้)")
@app_commands.describe(ชื่อ="ดูเฉพาะงานของคนนี้ (เว้นว่าง = ทุกคน)", มุมมอง="รายเดือน (ค่าเริ่มต้น) หรือรายสัปดาห์")
@app_commands.choices(ชื่อ=MEMBER_CHOICES, มุมมอง=VIEW_CHOICES)
async def calendar_command(interaction: discord.Interaction,
                           ชื่อ: app_commands.Choice[str] = None,
                           มุมมอง: app_commands.Choice[str] = None):
    await interaction.response.defer(ephemeral=True)  # ส่วนตัว: เปลี่ยนเดือน/คนได้เอง ไม่ไปรบกวนคนอื่นในห้อง
    member_filter = ชื่อ.value if ชื่อ is not None else None
    mode = มุมมอง.value if มุมมอง is not None else "month"
    now = datetime.now(TZ)
    try:
        view = CalendarView(mode, now.year, now.month, _week_start_of(now.date()), member_filter, [],
                            scope_names(interaction.guild_id))
        content, file, embed = await view.render()
        await interaction.followup.send(content=content, file=file, embed=embed, view=view, ephemeral=True)
    except Exception as e:
        await interaction.followup.send(f"❌ เกิดข้อผิดพลาด: {e}", ephemeral=True)

def build_week_embed(items: list, week_start, overdue_count: int) -> discord.Embed:
    week_end = week_start + timedelta(days=6)
    embed = discord.Embed(
        title=f"🗓️ งานสัปดาห์นี้ ({week_start.day}/{week_start.month} – {week_end.day}/{week_end.month})",
        description=f"{len(items)} งานที่ครบกำหนดในสัปดาห์นี้" if items else "สัปดาห์นี้ไม่มีงานที่ครบกำหนด 🎉",
        color=C_INFO, timestamp=datetime.now(TZ)
    )
    for i in range(7):
        day = week_start + timedelta(days=i)
        day_items = [it for it in items if it["due"].date() == day]
        if not day_items and not items:
            continue
        lines = []
        for it in day_items:
            t = "ทั้งวัน" if (it["due"].hour, it["due"].minute) == (23, 59) else it["due"].strftime("%H:%M")
            lines.append(f"{t} {AVATARS.get(it['member'], '⚪')} {it['name']}")
        value = "\n".join(lines) or "—"
        if len(value) > 1000:
            value = value[:997] + "…"
        embed.add_field(name=f"{THAI_DOW_FULL[i]} {day.day}/{day.month}", value=value, inline=False)
    if overdue_count:
        embed.set_footer(text=f"⚠️ มีงานเลยกำหนดค้างอยู่ {overdue_count} งาน ดูได้ที่ปุ่ม ⚠️ ใต้ /status")
    return embed

CALENDAR_DAYS = 30  # ปฏิทินที่ส่งพ่วงกับสรุปรอบแรกของวัน: กี่วันข้างหน้า (นับวันนี้เป็นวันแรก)

def build_range_agenda_embeds(start, days: int, items: list, title: str) -> list:
    """รายการงานช่วง start..start+days-1 ครบทุกงาน: งานเลยกำหนดทั้งหมดก่อน แล้วเรียงตามวัน
    แบ่งเป็นหลาย embed เมื่อยาวเกินขีดจำกัดของ Discord"""
    now = datetime.now(TZ)
    today = now.date()
    end = start + timedelta(days=days - 1)
    rng = [i for i in items if start <= i["due"].date() <= end and i["due"] >= now]
    late = [i for i in items if i["due"] < now]
    first = discord.Embed(title=f"{title} ({len(rng)} งาน)", color=C_INFO, timestamp=now)
    if not rng and not late:
        first.description = "ไม่มีงานที่ครบกำหนดในช่วงนี้ 🎉"
        return [first]
    first.description = " • ".join(x for x in (f"⚠️ เลยกำหนด **{len(late)}**" if late else "",
                                                f"⏳ วันนี้ **{sum(1 for i in rng if i['due'].date() == today)}**"
                                                if any(i["due"].date() == today for i in rng) else "") if x) or None

    def who(it):
        return f"{AVATARS.get(it['member'], '⚪')} {it['member'] or 'ยังไม่ระบุ'}"
    def name(it):
        return it["name"] if len(it["name"]) <= 90 else it["name"][:89] + "…"
    blocks = []
    if late:
        blocks.append(("⚠️ เลยกำหนดแล้ว", [task_line("⚠️", name(i), when_label(i["due"]), who(i)) for i in late]))
    by_day = {}
    for it in rng:
        by_day.setdefault(it["due"].date(), []).append(it)
    for day in sorted(by_day):
        label = f"{_day_label(day, today)}" + ("" if day.year == today.year else f" {day.year + 543}")
        blocks.append((label, [task_line("⏳", name(i), format_due_time(i["due"]), who(i)) for i in by_day[day]]))
    embeds = [first]
    for fname, lines in blocks:
        for n, chunk in enumerate(_chunk_lines(lines)):
            fn = fname if n == 0 else f"{fname} (ต่อ)"
            cur = embeds[-1]
            if len(cur.fields) >= 25 or len(cur) + len(fn) + len(chunk) > SUMMARY_EMBED_BUDGET:
                cur = discord.Embed(title=f"{title} (ต่อ)", color=C_INFO, timestamp=now)
                embeds.append(cur)
            cur.add_field(name=fn, value=chunk, inline=False)
    return embeds

async def post_daily_calendar(channel, names: list = None):
    """สรุปปฏิทิน CALENDAR_DAYS วันข้างหน้า (เริ่มวันนี้) พร้อมงานเลยกำหนดทั้งหมด — ส่งพ่วงกับสรุปรอบแรกของวัน"""
    start = datetime.now(TZ).date()
    file, items = await build_range_message(start, CALENDAR_DAYS, None, names)
    embeds = build_range_agenda_embeds(start, CALENDAR_DAYS, items, f"📅 ปฏิทิน {CALENDAR_DAYS} วันข้างหน้า")
    await channel.send(embed=embeds[0], file=file, **({"view": StatusView()} if len(embeds) == 1 else {}))
    if len(embeds) > 1:
        await send_summary(channel.send, embeds[1:])

async def post_weekly_digest(channel, names: list = None):
    now = datetime.now(TZ)
    week_start = now.date() - timedelta(days=now.weekday())
    week_end = week_start + timedelta(days=6)
    all_items = await get_calendar_items(None, names)
    week_items = [i for i in all_items if week_start <= i["due"].date() <= week_end]
    overdue = sum(1 for i in all_items if i["due"] < now)
    embed = build_week_embed(week_items, week_start, overdue)
    file, _ = await build_week_message(week_start, None, names)
    embed.set_image(url=f"attachment://{file.filename}")
    await channel.send(embed=embed, file=file)

# ══════════════════════════════════════════════════════════════════
# งานค้างนาน — การ์ดที่ไม่มีความเคลื่อนไหวเกิน STALE_DAYS วัน
# ══════════════════════════════════════════════════════════════════
STALE_DAYS = 14
STALE_REPORT_WEEKDAY, STALE_REPORT_HOUR, STALE_REPORT_MINUTE = 0, 9, 30  # จันทร์ 09:30 น.

def card_idle_days(card: dict, now: datetime):
    """กี่วันแล้วที่การ์ดไม่มีความเคลื่อนไหว (ย้าย/คอมเมนต์/แก้ไข) — None ถ้าไม่มีข้อมูล"""
    raw = card.get("dateLastActivity")
    if not raw:
        return None
    try:
        return (now - datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(TZ)).days
    except Exception:
        return None

async def fetch_scope_cards(member: str) -> list:
    """งานของคนนั้น + งานในลิสต์กลางของทีมเดียวกัน (ไม่ซ้ำ)"""
    cards = await fetch_member_cards(member)
    for shared_name, sp in PEOPLE.items():
        if sp["id"] is None and shared_name != member and sp["team"] == PEOPLE[member]["team"]:
            cards += await fetch_member_cards(shared_name)
    seen = set()
    return [c for c in cards if not (c["id"] in seen or seen.add(c["id"]))]

def filter_stale(cards: list, now: datetime) -> list:
    """เฉพาะงานที่เงียบเกิน STALE_DAYS วัน เรียงจากเงียบนานสุด"""
    out = [(d, c) for c in cards if (d := card_idle_days(c, now)) is not None and d >= STALE_DAYS]
    return [c for _d, c in sorted(out, key=lambda t: -t[0])]

async def send_stale_reports(now: datetime, only: list = None):
    """DM รายงานงานค้างนานให้เจ้าของงานแต่ละคน (เฉพาะคนที่มีงานเข้าข่าย) พร้อมเมนูกดเสร็จหลายงาน"""
    for member, uid in MEMBER_DISCORD_IDS.items():
        if only is not None and member not in only:
            continue
        try:
            stale = filter_stale(await fetch_scope_cards(member), now)
            if not stale:
                continue
            shown = stale[:QUICKDONE_MAX]
            lines = []
            for c in shown:
                name = c["name"] if len(c["name"]) <= 100 else c["name"][:99] + "…"
                lines.append(task_line("🧹", name, f"เงียบมา {card_idle_days(c, now)} วัน"))
            embed = discord.Embed(
                title=f"🧹 งานที่ไม่มีความเคลื่อนไหวเกิน {STALE_DAYS} วัน ({len(stale)} งาน)",
                description=("งานเหล่านี้เสร็จไปแล้วหรือยังทำอยู่ครับ? งานที่เสร็จแล้วเลือกจากเมนูด้านล่างได้เลย (เลือกหลายงานพร้อมกันได้) "
                             "ส่วนงานที่ยังทำอยู่ ให้เข้าไปคอมเมนต์หรือแก้ไขการ์ดสักครั้ง งานจะไม่ถูกนับว่าค้าง\n\n"
                             + "\n".join(lines))[:4000],
                color=C_WARN, timestamp=now
            )
            if len(stale) > len(shown):
                embed.set_footer(text=f"แสดง {len(shown)} จาก {len(stale)} งาน — ดูทั้งหมดและกดเสร็จเพิ่มด้วย /stale")
            user = client.get_user(uid) or await client.fetch_user(uid)
            await user.send(embed=embed, view=QuickDoneView(shown, persistent=True))
            print(f"✓ ส่งรายงานงานค้างนานให้ {member} ({len(stale)} งาน)")
        except Exception as e:
            print(f"stale report error ({member}): {e}")

async def stale_report_loop():
    await client.wait_until_ready()
    last_sent_date = None
    while not client.is_closed():
        now = datetime.now(TZ)
        if (now.weekday() == STALE_REPORT_WEEKDAY and now.hour == STALE_REPORT_HOUR
                and STALE_REPORT_MINUTE <= now.minute < STALE_REPORT_MINUTE + 10  # ไม่ส่งซ้ำถ้ารีสตาร์ตสายในวันนั้น
                and last_sent_date != now.date()):
            last_sent_date = now.date()
            await send_stale_reports(now)
        await asyncio.sleep(60)

@tree.command(name="stale", description="(ย้ายไปที่ปุ่ม 🧹 ใน /mywork แล้ว — คำสั่งนี้จะถูกเอาออก)")
@app_commands.describe(ชื่อ="เลือกชื่อ (เว้นว่างไว้ = ดูของตัวเองอัตโนมัติ)")
@app_commands.choices(ชื่อ=MEMBER_CHOICES)
async def stale_command(interaction: discord.Interaction, ชื่อ: app_commands.Choice[str] = None):
    await interaction.response.defer(ephemeral=True)
    member = ชื่อ.value if ชื่อ is not None else DISCORD_ID_TO_MEMBER.get(interaction.user.id)
    if member is None:
        await interaction.followup.send("❌ ไม่พบข้อมูลผู้ใช้ กรุณาระบุพารามิเตอร์ 'ชื่อ' ด้วยตนเอง", ephemeral=True)
        return
    try:
        view = await build_mywork_view(member, start=1)
        kwargs = {"view": view} if view.children else {}
        await interaction.followup.send(
            content="💡 คำสั่ง `/stale` จะถูกเอาออกเร็วๆ นี้ — ใช้ `/mywork` แล้วกดปุ่ม 🧹 เงียบเกิน 14 วัน แทนครับ",
            embed=view.build_embed(), ephemeral=True, **kwargs)
    except Exception as e:
        await interaction.followup.send(f"❌ เกิดข้อผิดพลาด: {e}", ephemeral=True)

async def weekly_calendar_digest():
    await client.wait_until_ready()
    last_sent_date = None
    while not client.is_closed():
        now = datetime.now(TZ)
        if (now.weekday() == 0 and now.hour == WEEKLY_DIGEST_HOUR and now.minute < 10
                and last_sent_date != now.date()):  # ช่วงสั้นๆ กันส่งซ้ำเมื่อรีสตาร์ตสายในชั่วโมงนั้น
            last_sent_date = now.date()
            for _gid, cid, names in notify_targets():
                try:
                    channel = client.get_channel(cid) or await client.fetch_channel(cid)
                    await post_weekly_digest(channel, names)
                    print(f"✓ ส่งสรุปปฏิทินสัปดาห์แล้ว (channel {cid})")
                except Exception as e:
                    print(f"weekly digest error (channel {cid}): {e}")
        await asyncio.sleep(60)

# ══════════════════════════════════════════════════════════════════
# ตรวจสอบรูปก่อนใช้งาน — ช่อง REVIEW_CHANNEL_ID
# ══════════════════════════════════════════════════════════════════
REVIEW_CHANNEL_ID = 1447896847267004420
REVIEWER_NAMES = ["โดม", "พี", "ไอซ์", "กาย"]
REVIEW_APPROVE_EMOJI = "✅"
REVIEW_REJECT_EMOJI = "❌"
REVIEW_ESCALATE_SECONDS = 300  # 5 นาที
REVIEW_QUORUM = 2  # ต้องมีคนตรวจ (ไม่นับ NOVA และไม่นับคนโพสต์เอง) อย่างน้อยกี่คนถึงจะปิดรีวิว

# message_id -> {"posted_at", "poster_id", "channel_id", "message", "status_id", "votes": {name: "approve"/"reject"}}
pending_reviews: dict = {}

def review_status_text(info: dict, final: bool = False) -> str:
    """ข้อความสถานะใต้รูป: นับเฉพาะผู้ตรวจจริง (ไม่นับคนโพสต์และ NOVA) เพราะตัวเลขอีโมจิใต้รูปรวม NOVA กับคนโพสต์ด้วย"""
    poster_name = DISCORD_ID_TO_MEMBER.get(info["poster_id"])
    ok = [n for n, v in info["votes"].items() if v == "approve"]
    bad = [n for n, v in info["votes"].items() if v == "reject"]
    votes = " • ".join(x for x in (("✅ " + ", ".join(ok)) if ok else "", ("❌ " + ", ".join(bad)) if bad else "") if x)
    if final:
        head = "✅ **ผ่านการตรวจแล้ว**" if not bad else "❌ **ต้องแก้ไข**"
        return f"{head} • {votes}"
    waiting = [n for n in REVIEWER_NAMES if n != poster_name and n not in info["votes"]]
    text = f"🖼️ **ตรวจแล้ว {len(info['votes'])}/{REVIEW_QUORUM} คน**"
    if votes:
        text += f" • {votes}"
    if waiting:
        text += f"\nรอ: {', '.join(waiting)}"
    return text + "\n-# ตัวเลขอีโมจิใต้รูปรวม NOVA และคนโพสต์ ไม่ใช่จำนวนผู้ตรวจจริง"

async def update_review_status(info: dict, final: bool = False):
    status_id = info.get("status_id")
    if not status_id:
        return
    try:
        channel = client.get_channel(info["channel_id"]) or await client.fetch_channel(info["channel_id"])
        await channel.get_partial_message(status_id).edit(
            content=review_status_text(info, final), allowed_mentions=discord.AllowedMentions.none())
    except Exception as e:
        print(f"update review status error: {e}")

# ── DM ผู้ตรวจ: แต่ละคนมี DM เตือนที่ยังอยู่แค่ข้อความเดียว รวมทุกรูปที่ตัวเองยังไม่ตรวจ ──
review_dm: dict = {}         # ชื่อผู้ตรวจ -> {"msg": DM ล่าสุด หรือ None, "at": เวลาที่ส่งล่าสุด}
_review_dm_locks: dict = {}  # กันรูปใหม่กับรอบเตือนส่งชนกันจนเหลือ DM ค้าง 2 ข้อความ
rejected_reviews: dict = {}  # รูปที่สรุปว่าต้องแก้ไขแล้ว: ให้คนที่กด ❌ พลาดเปลี่ยนเป็น ✅ ได้ และลบสถานะตามเมื่อรูปถูกลบ

def reviews_waiting_for(name: str) -> list:
    """รูปในคิวที่คนนี้ยังต้องตรวจ เรียงเก่าก่อน"""
    return sorted((i for i in pending_reviews.values()
                   if i["poster_id"] != MEMBER_DISCORD_IDS.get(name) and name not in i["votes"]),
                  key=lambda i: i["posted_at"])

def build_review_dm(infos: list, new: discord.Message = None) -> discord.Embed:
    n = len(infos)
    if new is not None:
        title = "🖼️ มีรูปใหม่รอตรวจสอบ" + (f" (รวมค้าง {n} รูป)" if n > 1 else "")
    else:
        title = f"🔔 ยังมีรูปรอตรวจสอบ {n} รูป"
    lines = [f"🖼️ [{i['message'].author.display_name}]({i['message'].jump_url}) • โพสต์ <t:{int(i['posted_at'].timestamp())}:R>"
             for i in infos[:15]]
    if n > 15:
        lines.append(f"…และอีก {n - 15} รูป")
    embed = discord.Embed(title=title, description="\n".join(lines), color=C_WARN, timestamp=datetime.now(TZ))
    shown = new or infos[0]["message"]
    if shown.attachments:
        embed.set_image(url=shown.attachments[0].url)
    embed.set_footer(text=f"กด ✅ หรือ ❌ ที่รูปในช่อง • ผ่านเมื่อ ✅ ครบ {REVIEW_QUORUM} คน / ❌ คนเดียวสรุปว่าต้องแก้ไขทันที • เตือนทุก 5 นาทีจนกว่าจะตรวจ")
    return embed

async def _delete_review_dm(name: str):
    live = review_dm.get(name)
    if not live or not live["msg"]:
        return
    old, live["msg"] = live["msg"], None
    try:
        await old.delete()
    except discord.NotFound:
        pass
    except Exception as e:
        print(f"delete review dm error ({name}): {e}")

async def send_review_dm(name: str, new: discord.Message = None):
    """ส่ง DM รวมทุกรูปที่ยังรอคนนี้ แล้วลบ DM เตือนอันก่อน (ไม่มีรูปรอแล้ว = ลบ DM ที่ค้างอยู่)"""
    async with _review_dm_locks.setdefault(name, asyncio.Lock()):
        infos = reviews_waiting_for(name)
        if not infos:
            await _delete_review_dm(name)
            return
        uid = MEMBER_DISCORD_IDS.get(name)
        if not uid:
            return
        try:
            user = client.get_user(uid) or await client.fetch_user(uid)
            sent = await user.send(embed=build_review_dm(infos, new))
        except Exception as e:
            print(f"send_review_dm error ({name}): {e}")
            review_dm.setdefault(name, {"msg": None})["at"] = datetime.now(TZ)  # ลองใหม่รอบหน้า
            return
        await _delete_review_dm(name)
        review_dm[name] = {"msg": sent, "at": datetime.now(TZ)}

async def delete_review_status(info: dict):
    if not info.get("status_id"):
        return
    try:
        channel = client.get_channel(info["channel_id"]) or await client.fetch_channel(info["channel_id"])
        await channel.get_partial_message(info["status_id"]).delete()
    except discord.NotFound:
        pass
    except Exception as e:
        print(f"delete review status error: {e}")

async def drop_review(msg_id: int):
    """รูปถูกลบออกจากห้อง → เลิกตามตรวจ และลบข้อความสถานะใต้รูป"""
    info = pending_reviews.pop(msg_id, None) or rejected_reviews.pop(msg_id, None)
    if info:
        info["deleted"] = True
        await delete_review_status(info)

def review_decided(votes: dict) -> bool:
    """❌ คนเดียวก็ตัดสินแล้วว่าต้องแก้ไข ส่วนผ่านต้อง ✅ ครบจำนวน"""
    return "reject" in votes.values() or len(votes) >= REVIEW_QUORUM

async def finalize_review(msg_id: int, info: dict):
    """สรุปผล: ปิดคิว อัปเดตสถานะใต้รูป และ DM บอกคนโพสต์"""
    pending_reviews.pop(msg_id, None)
    approved = "reject" not in info["votes"].values()
    if not approved:
        rejected_reviews[msg_id] = info
    await update_review_status(info, final=True)
    voters_desc = "\n".join(
        f"{AVATARS.get(n,'')} {n}: {'ผ่าน ✅' if v == 'approve' else 'ต้องแก้ไข ❌'}"
        for n, v in info["votes"].items()
    )
    try:
        poster = client.get_user(info["poster_id"]) or await client.fetch_user(info["poster_id"])
        embed = discord.Embed(
            title=f"ผลตรวจสอบรูปของคุณ: {'ผ่าน ✅' if approved else 'ต้องแก้ไข ❌'}",
            description=f"{voters_desc}\n[ดูรูปในช่อง]({info['message'].jump_url})",
            color=C_OK if approved else C_ALERT,
            timestamp=datetime.now(TZ)
        )
        await poster.send(embed=embed)
    except Exception as e:
        print(f"notify poster review outcome error: {e}")

@client.event
async def on_message(message: discord.Message):
    if message.author.bot:
        return
    if message.channel.id != REVIEW_CHANNEL_ID:
        return
    if not any((a.content_type or "").startswith("image/") for a in message.attachments):
        return
    info = pending_reviews[message.id] = {
        "posted_at": datetime.now(TZ),
        "poster_id": message.author.id,
        "channel_id": message.channel.id,
        "message": message,
        "votes": {},
    }
    try:
        await message.add_reaction(REVIEW_APPROVE_EMOJI)
        await message.add_reaction(REVIEW_REJECT_EMOJI)
    except Exception as e:
        print(f"review react error: {e}")
    try:  # ข้อความสถานะใต้รูป อัปเดตทุกครั้งที่มีผู้ตรวจกด
        status = await message.reply(review_status_text(info), mention_author=False,
                                     allowed_mentions=discord.AllowedMentions.none())
        info["status_id"] = status.id
        if info.get("deleted"):  # รูปถูกลบระหว่างที่กำลังส่งสถานะ
            await delete_review_status(info)
        elif info["votes"]:      # มีคนกดไปแล้วระหว่างที่กำลังส่งสถานะ
            await update_review_status(info, final=message.id not in pending_reviews)
    except Exception as e:
        print(f"review status post error: {e}")
    for name in REVIEWER_NAMES:
        if message.id not in pending_reviews:
            break
        if any(i["message"].id == message.id for i in reviews_waiting_for(name)):
            await send_review_dm(name, new=message)

@client.event
async def on_raw_reaction_add(payload: discord.RawReactionActionEvent):
    if client.user is not None and payload.user_id == client.user.id:
        return  # ไม่นับปฏิกิริยาที่ NOVA ติดให้เองตอนแรก
    if str(payload.emoji) not in (REVIEW_APPROVE_EMOJI, REVIEW_REJECT_EMOJI):
        return
    reviewer_name = DISCORD_ID_TO_MEMBER.get(payload.user_id)
    if reviewer_name not in REVIEWER_NAMES:
        return  # ต้องเป็นคนตรวจที่กำหนดไว้เท่านั้น ถึงจะนับว่าตรวจแล้ว

    pending_info = pending_reviews.get(payload.message_id)
    if pending_info is not None and payload.user_id == pending_info["poster_id"]:
        return  # คนโพสต์เองกดปฏิกิริยาบนงานตัวเอง ไม่นับว่าตรวจ ไม่ต้องทำอะไร

    # เลือกได้แค่อันเดียวต่อคน — ลบปฏิกิริยาฝั่งตรงข้ามของคนเดิมออกเสมอ
    # (ทำก่อนเช็ค pending_reviews เพราะคลิกที่ 2 ของคนเดิมอาจเกิดหลังรีวิวถูกปิดไปแล้ว
    # ถ้าเช็ค pending_reviews ก่อนจะ return ทิ้งไปเลยโดยไม่ทันได้ลบปฏิกิริยาฝั่งตรงข้าม)
    other_emoji = REVIEW_REJECT_EMOJI if str(payload.emoji) == REVIEW_APPROVE_EMOJI else REVIEW_APPROVE_EMOJI
    try:
        channel = client.get_channel(payload.channel_id) or await client.fetch_channel(payload.channel_id)
        message = await channel.fetch_message(payload.message_id)
        member = payload.member
        if member is None and message.guild is not None:
            member = await message.guild.fetch_member(payload.user_id)
        if member is not None:
            await message.remove_reaction(other_emoji, member)
    except Exception as e:
        print(f"remove opposite reaction error: {e}")

    approve = str(payload.emoji) == REVIEW_APPROVE_EMOJI
    rejected = rejected_reviews.get(payload.message_id)
    if approve and rejected and rejected["votes"].get(reviewer_name) == "reject":
        pending_reviews[payload.message_id] = rejected_reviews.pop(payload.message_id)  # กด ❌ พลาด → เปิดคิวใหม่

    if payload.message_id not in pending_reviews:
        return  # ตรวจครบไปแล้วก่อนหน้านี้ แค่ลบปฏิกิริยาฝั่งตรงข้ามให้ก็พอ

    info = pending_reviews[payload.message_id]
    info["votes"][reviewer_name] = "approve" if approve else "reject"
    if review_decided(info["votes"]):
        await finalize_review(payload.message_id, info)
    else:
        await update_review_status(info)  # ยังไม่ครบจำนวนคนตรวจขั้นต่ำ รอคนต่อไป

async def restore_pending_reviews(hours: int = 24 * 14):
    """ตอนบอทเริ่มทำงาน: สร้างคิวตรวจรูปที่ยังไม่สรุปผลขึ้นใหม่จากรูป อีโมจิ และข้อความสถานะเดิมในห้อง (ย้อนหลัง 14 วัน)
    เพราะคิวอยู่ในหน่วยความจำ จึงหายทุกครั้งที่ deploy/รีสตาร์ต — และเก็บกวาดสถานะที่รอตรวจแต่รูปถูกลบไปแล้ว"""
    await client.wait_until_ready()
    try:
        channel = client.get_channel(REVIEW_CHANNEL_ID) or await client.fetch_channel(REVIEW_CHANNEL_ID)
        since = datetime.now(TZ) - timedelta(hours=hours)
        history = [m async for m in channel.history(limit=1000, after=since, oldest_first=False)]  # ใหม่ก่อน
        images, statuses = [], {}
        for m in history:
            if m.author.id == client.user.id and m.reference and m.content.startswith(("🖼️ **ตรวจแล้ว", "✅ **ผ่านการตรวจแล้ว", "❌ **ต้องแก้ไข")):
                statuses.setdefault(m.reference.message_id, []).append(m)  # ใหม่สุดอยู่ตัวแรก
            elif not m.author.bot and any((a.content_type or "").startswith("image/") for a in m.attachments):
                images.append(m)
        restored = 0
        for msg in images:
            if msg.id in pending_reviews or msg.id in rejected_reviews:
                continue
            mine = statuses.get(msg.id, [])
            info = {"posted_at": msg.created_at.astimezone(TZ), "poster_id": msg.author.id, "channel_id": msg.channel.id,
                    "message": msg, "votes": {}, "status_id": mine[0].id if mine else None}
            if any(not s.content.startswith("🖼️") for s in mine):  # สรุปผลไปแล้ว
                if mine[0].content.startswith("❌"):
                    rejected_reviews[msg.id] = info  # จำไว้เพื่อลบสถานะตามเมื่อรูปถูกลบ
                continue
            poster_name = DISCORD_ID_TO_MEMBER.get(msg.author.id)
            vote_reactions = [r for r in msg.reactions if str(r.emoji) in (REVIEW_APPROVE_EMOJI, REVIEW_REJECT_EMOJI)]
            humans = sum(r.count - (1 if r.me else 0) for r in vote_reactions)  # ไม่นับ NOVA
            if not mine:  # รูปที่ไม่มีข้อความสถานะ เดาจากจำนวนอีโมจิ (เรียกดูรายชื่อช้ามากเพราะโดนจำกัดอัตรา)
                if humans >= REVIEW_QUORUM + 1:
                    continue
                if humans >= REVIEW_QUORUM and (datetime.now(TZ) - msg.created_at).total_seconds() > 48 * 3600:
                    continue
            for reaction in (vote_reactions if humans else []):
                async for user in reaction.users():
                    name = DISCORD_ID_TO_MEMBER.get(user.id)
                    if user.bot or name not in REVIEWER_NAMES or name == poster_name:
                        continue
                    info["votes"][name] = "approve" if str(reaction.emoji) == REVIEW_APPROVE_EMOJI else "reject"
            if review_decided(info["votes"]):
                if mine:  # ครบแล้วแต่ยังไม่เคยสรุป (เช่น กดระหว่างบอทปิด) → สรุปและแจ้งคนโพสต์ตอนนี้
                    await finalize_review(msg.id, info)
                continue
            pending_reviews[msg.id] = info
            if mine:
                await update_review_status(info)
            else:
                try:
                    status = await msg.reply(review_status_text(info), mention_author=False,
                                             allowed_mentions=discord.AllowedMentions.none())
                    info["status_id"] = status.id
                except Exception as e:
                    print(f"restore status post error: {e}")
            restored += 1
        print(f"🔁 กู้คิวตรวจรูปที่ค้างอยู่: {restored} รูป", flush=True)

        cleaned, known = 0, {m.id for m in history}
        for ref_id, msgs in statuses.items():
            stale = [s for s in msgs if s.content.startswith("🖼️")]
            if ref_id in known or not stale:
                continue
            try:
                await channel.fetch_message(ref_id)
                continue  # รูปยังอยู่ แค่เก่ากว่าช่วงที่ดึงมา
            except discord.NotFound:
                pass
            except Exception as e:
                print(f"check review image error: {e}")
                continue
            for s in stale:
                try:
                    await s.delete()
                    cleaned += 1
                except Exception as e:
                    print(f"clean review status error: {e}")
        print(f"🧹 ลบสถานะตรวจรูปที่รูปถูกลบไปแล้ว: {cleaned} ข้อความ", flush=True)
    except Exception as e:
        print(f"restore pending reviews error: {e}")

@client.event
async def on_raw_message_delete(payload: discord.RawMessageDeleteEvent):
    await drop_review(payload.message_id)

@client.event
async def on_raw_bulk_message_delete(payload: discord.RawBulkMessageDeleteEvent):
    for msg_id in payload.message_ids:
        await drop_review(msg_id)

async def review_reminder_round():
    """หนึ่งรอบ: ใครครบ 5 นาทีนับจาก DM ล่าสุดและยังมีรูปรออยู่ ส่ง DM รวมอันใหม่แทนอันเก่า"""
    now = datetime.now(TZ)
    due = []
    for name in REVIEWER_NAMES:
        infos = reviews_waiting_for(name)
        live = review_dm.get(name)
        if not infos:
            if live and live["msg"]:
                await send_review_dm(name)  # ตรวจครบแล้ว → ลบ DM เตือนที่ค้าง
            continue
        last = max(live["at"], infos[0]["posted_at"]) if live else infos[0]["posted_at"]
        if (now - last).total_seconds() >= REVIEW_ESCALATE_SECONDS:
            due.append(name)
    if not due:
        return
    for msg_id in {i["message"].id for n in due for i in reviews_waiting_for(n)}:
        info = pending_reviews.get(msg_id)
        if not info:
            continue
        try:
            channel = client.get_channel(info["channel_id"]) or await client.fetch_channel(info["channel_id"])
            info["message"] = await channel.fetch_message(msg_id)
        except discord.NotFound:
            await drop_review(msg_id)
        except Exception as e:  # Discord ขัดข้องชั่วคราว ห้ามตัดรูปออกจากคิว
            print(f"refresh review image error: {e}")
    for name in due:
        await send_review_dm(name)

REVIEW_DM_TITLES = ("🖼️ มีรูปใหม่รอตรวจสอบ", "🖼️ มีรูปรอตรวจสอบ", "🔔 ยังมีรูปรอตรวจสอบ")

async def restore_review_dms():
    """ตอนบอทเริ่ม: หา DM เตือนอันล่าสุดของผู้ตรวจแต่ละคน เพื่อลบเมื่อส่งอันใหม่ (ไม่ให้ค้าง 2 ข้อความหลังรีสตาร์ต)"""
    for name in REVIEWER_NAMES:
        if name in review_dm or not MEMBER_DISCORD_IDS.get(name):
            continue
        try:
            uid = MEMBER_DISCORD_IDS[name]
            user = client.get_user(uid) or await client.fetch_user(uid)
            async for m in user.history(limit=30):
                if m.author.id == client.user.id and m.embeds and (m.embeds[0].title or "").startswith(REVIEW_DM_TITLES):
                    review_dm.setdefault(name, {"msg": m, "at": m.created_at.astimezone(TZ)})
                    break
        except Exception as e:
            print(f"restore review dm error ({name}): {e}")

async def review_escalation():
    """กู้คิวเดิมก่อน แล้วเตือนผู้ตรวจทุก REVIEW_ESCALATE_SECONDS ไม่หยุดจนกว่าจะตรวจ"""
    await restore_pending_reviews()
    await restore_review_dms()
    while not client.is_closed():
        try:
            await review_reminder_round()
        except Exception as e:
            print(f"review escalation error: {e}")
        await asyncio.sleep(20)

# ══════════════════════════════════════════════════════════════════
# /nova — เมนูกลาง: ถามว่าอยากทำอะไร แล้วพาไปทำต่อ
# ══════════════════════════════════════════════════════════════════
class SearchModal(discord.ui.Modal, title="🔍 ค้นหางาน"):
    คำค้น = discord.ui.TextInput(label="คำที่จะค้นหา", placeholder="ชื่องานหรือหมายเหตุ เช่น BIC หรือ Topps",
                                  required=True, max_length=100)

    def __init__(self, new_message: bool = False):
        super().__init__()
        self.new_message = new_message  # True = เปิดจากแผงปุ่มสาธารณะ: ตอบเป็นข้อความใหม่ที่เห็นคนเดียว ไม่แก้ทับแผง

    async def on_submit(self, interaction: discord.Interaction):
        try:
            if self.new_message:
                await interaction.response.defer(ephemeral=True, thinking=True)
                embed = await build_search_embed(self.คำค้น.value, interaction.guild_id)
                await interaction.followup.send(embed=embed, ephemeral=True)
            else:
                await interaction.response.defer()
                embed = await build_search_embed(self.คำค้น.value, interaction.guild_id)
                await interaction.edit_original_response(content=None, embed=embed, view=None)
        except Exception as e:
            msg = f"❌ เกิดข้อผิดพลาด: {e}"
            if self.new_message:
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.edit_original_response(content=msg, embed=None, view=None)

class HubView(discord.ui.View):
    """เมนู /nova — ปุ่มแต่ละอันพาเข้าสู่ขั้นตอนนั้นต่อในข้อความเดิม (เห็นเฉพาะคนที่เรียก)"""
    def __init__(self, member, is_team: bool, owner_id: int):
        super().__init__(timeout=600)
        self.member, self.is_team, self.owner_id = member, is_team, owner_id
        specs = [("➕ สร้างงานใหม่", self._new, discord.ButtonStyle.success, 0, True)]
        if member:
            specs.append(("📋 งานของฉัน", self._mine, discord.ButtonStyle.primary, 0, True))
        specs += [("📊 ภาพรวมทีม", self._overview, discord.ButtonStyle.primary, 0, True),
                  ("⚠️ งานเลยกำหนด", self._overdue, discord.ButtonStyle.danger, 1, True),
                  ("📅 ปฏิทิน", self._calendar, discord.ButtonStyle.secondary, 1, True),
                  ("🔍 ค้นหางาน", self._search, discord.ButtonStyle.secondary, 1, True),
                  ("✏️ แก้ไขงาน", self._edit, discord.ButtonStyle.secondary, 2, is_team),
                  ("🔄 เปลี่ยนสถานะ", self._status, discord.ButtonStyle.secondary, 2, is_team),
                  ("🙋 รับ/มอบหมายงานทีม", self._claim, discord.ButtonStyle.success, 2, bool(member)),
                  ("📌 โพสต์แผงปุ่มในห้องนี้", self._post_panel, discord.ButtonStyle.secondary, 3, is_team)]
        for label, cb, style, row, show in specs:
            if show:
                b = discord.ui.Button(label=label, style=style, row=row)
                b.callback = cb
                self.add_item(b)
        close = discord.ui.Button(label="✖ ปิด", style=discord.ButtonStyle.secondary, row=3)
        async def _close(i: discord.Interaction):
            await i.response.edit_message(content="ปิดเมนูแล้ว พิมพ์ `/nova` เพื่อเรียกใหม่ได้เสมอครับ", embed=None, view=None)
        close.callback = _close
        self.add_item(close)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.owner_id

    async def _fail(self, interaction: discord.Interaction, e: Exception):
        msg = f"❌ เกิดข้อผิดพลาด: {e}"
        if interaction.response.is_done():
            await interaction.edit_original_response(content=msg, embed=None, view=None)
        else:
            await interaction.response.edit_message(content=msg, embed=None, view=None)

    async def _new(self, interaction: discord.Interaction):
        start = newcard_start(interaction)
        if start is None:
            await interaction.response.send_message(RATE_LIMIT_TEXT, ephemeral=True)
            return
        await interaction.response.edit_message(content=start[0], embed=None, view=start[1])

    async def _mine(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            view = await build_mywork_view(self.member)
            await interaction.edit_original_response(content=None, embed=view.build_embed(), view=view.view_or_none())
        except Exception as e:
            await self._fail(interaction, e)

    async def _overview(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            active = await get_active_entries(scope_names(interaction.guild_id))
            embeds = build_summary_embeds("📋 งานที่ยังไม่เสร็จ", C_INFO, datetime.now(TZ), active)
            await interaction.edit_original_response(content=None, embed=embeds[0],
                                                     view=StatusView() if len(embeds) == 1 else None)
            if len(embeds) > 1:
                await send_summary(interaction.followup.send, embeds[1:], ephemeral=True)
        except Exception as e:
            await self._fail(interaction, e)

    async def _overdue(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            view = await build_overdue_view(interaction.guild_id)
            await interaction.edit_original_response(content=None, embed=view.build_embed(), view=view.view_or_none())
        except Exception as e:
            await self._fail(interaction, e)

    async def _calendar(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            now = datetime.now(TZ)
            view = CalendarView("month", now.year, now.month, _week_start_of(now.date()), None, [],
                                scope_names(interaction.guild_id))
            content, file, embed = await view.render()
            await interaction.edit_original_response(content=content, embed=embed, attachments=[file], view=view)
        except Exception as e:
            await self._fail(interaction, e)

    async def _search(self, interaction: discord.Interaction):
        await interaction.response.send_modal(SearchModal())

    async def _claim(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            view = await build_claim_view(self.member)
            await interaction.edit_original_response(content=None, embed=view.build_embed(), view=view.view_or_none())
        except Exception as e:
            await self._fail(interaction, e)

    async def _post_panel(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            await interaction.channel.send(embed=panel_embed(), view=PanelView())
            await interaction.edit_original_response(
                content="✅ โพสต์แผงปุ่มในห้องนี้แล้วครับ (ปักหมุดไว้ได้เลยถ้าต้องการ)", embed=None, view=None)
        except Exception as e:
            await interaction.edit_original_response(
                content=f"❌ โพสต์ไม่สำเร็จ: {e}\nตรวจสอบว่าบอทมีสิทธิ์ส่งข้อความในห้องนี้", embed=None, view=None)

    async def _edit(self, interaction: discord.Interaction):
        intro = "**✏️ แก้ไขงาน** — ต้องการแก้ไขงานของใคร?"
        view = member_flow_view(scope_names(interaction.guild_id), lambda ns: EditMemberSelectView(ns), intro)
        await interaction.response.edit_message(content=intro, embed=None, view=view)

    async def _status(self, interaction: discord.Interaction):
        intro = "**🔄 เปลี่ยนสถานะงาน** — เลือกสมาชิกที่ต้องการอัปเดตสถานะ"
        view = member_flow_view(scope_names(interaction.guild_id), lambda ns: MemberForStatusView(ns), intro)
        await interaction.response.edit_message(content=intro, embed=None, view=view)

async def build_hub(interaction: discord.Interaction):
    """ข้อความทักทาย + เมนู /nova (ใช้ทั้งคำสั่งและปุ่ม 'เมนูเพิ่มเติม' ของแผง)"""
    member = DISCORD_ID_TO_MEMBER.get(interaction.user.id)
    text = f"👋 สวัสดีครับ{(' คุณ' + member) if member else ''} ให้ NOVA ช่วยอะไรดีครับ?"
    if member:
        try:
            cards = await fetch_member_cards(member)
            now = datetime.now(TZ)
            overdue = sum(1 for c in cards if c.get("due") and
                          datetime.fromisoformat(c["due"].replace("Z", "+00:00")).astimezone(TZ) < now)
            text += (f"\nตอนนี้คุณมีงานค้าง **{len(cards)}** งาน" + (f" • ⚠️ เลยกำหนด **{overdue}** งาน" if overdue else "")
                     if cards else "\nตอนนี้คุณไม่มีงานค้างเลย 🎉")
        except Exception as e:
            print(f"nova hub summary error: {e}")
    return text, HubView(member, is_team_member(interaction), interaction.user.id)

@tree.command(name="nova", description="เรียก NOVA — เลือกสิ่งที่อยากทำ แล้วพาไปทำต่อ")
async def nova_command(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    text, view = await build_hub(interaction)
    await interaction.followup.send(text, view=view, ephemeral=True)

# ── แผงปุ่มกลาง: โพสต์ไว้ในห้อง ใครก็กดได้ (ผลลัพธ์เห็นเฉพาะคนกด) ──────────
def panel_embed() -> discord.Embed:
    return discord.Embed(
        title="🧭 NOVA — ศูนย์กลางงาน",
        description="กดปุ่มด้านล่างได้เลย ไม่ต้องพิมพ์คำสั่ง\nผลลัพธ์จะเห็นเฉพาะคนที่กดครับ",
        color=C_INFO)

class PanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def _ephemeral(self, interaction: discord.Interaction, work):
        """ตอบแบบเห็นคนเดียวเสมอ (กันไม่ให้แก้ทับแผงสาธารณะ)"""
        await interaction.response.defer(ephemeral=True)
        try:
            await work()
        except Exception as e:
            await interaction.followup.send(f"❌ เกิดข้อผิดพลาด: {e}", ephemeral=True)

    @discord.ui.button(label="➕ สร้างงานใหม่", style=discord.ButtonStyle.success, custom_id="nova:panel:new", row=0)
    async def btn_new(self, interaction: discord.Interaction, button: discord.ui.Button):
        start = newcard_start(interaction)
        if start is None:
            await interaction.response.send_message(RATE_LIMIT_TEXT, ephemeral=True)
            return
        await interaction.response.send_message(start[0], view=start[1], ephemeral=True)

    @discord.ui.button(label="📋 งานของฉัน", style=discord.ButtonStyle.primary, custom_id="nova:panel:mine", row=0)
    async def btn_mine(self, interaction: discord.Interaction, button: discord.ui.Button):
        async def work():
            member = DISCORD_ID_TO_MEMBER.get(interaction.user.id)
            if member is None:
                await interaction.followup.send("❌ ไม่พบชื่อของคุณในทีม — ใช้ `/mywork` แล้วเลือกชื่อแทนได้ครับ", ephemeral=True)
                return
            view = await build_mywork_view(member)
            kwargs = {"view": view} if view.children else {}
            await interaction.followup.send(embed=view.build_embed(), ephemeral=True, **kwargs)
        await self._ephemeral(interaction, work)

    @discord.ui.button(label="📊 ภาพรวมทีม", style=discord.ButtonStyle.primary, custom_id="nova:panel:overview", row=0)
    async def btn_overview(self, interaction: discord.Interaction, button: discord.ui.Button):
        async def work():
            active = await get_active_entries(scope_names(interaction.guild_id))
            await send_summary(interaction.followup.send,
                               build_summary_embeds("📋 งานที่ยังไม่เสร็จ", C_INFO, datetime.now(TZ), active), ephemeral=True)
        await self._ephemeral(interaction, work)

    @discord.ui.button(label="⚠️ งานเลยกำหนด", style=discord.ButtonStyle.danger, custom_id="nova:panel:overdue", row=1)
    async def btn_overdue(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._ephemeral(interaction, lambda: send_overdue_view(interaction))

    @discord.ui.button(label="📅 ปฏิทิน", style=discord.ButtonStyle.secondary, custom_id="nova:panel:calendar", row=1)
    async def btn_calendar(self, interaction: discord.Interaction, button: discord.ui.Button):
        async def work():
            now = datetime.now(TZ)
            view = CalendarView("month", now.year, now.month, _week_start_of(now.date()), None, [],
                                scope_names(interaction.guild_id))
            content, file, embed = await view.render()
            await interaction.followup.send(content=content, file=file, embed=embed, view=view, ephemeral=True)
        await self._ephemeral(interaction, work)

    @discord.ui.button(label="🔍 ค้นหา", style=discord.ButtonStyle.secondary, custom_id="nova:panel:search", row=1)
    async def btn_search(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(SearchModal(new_message=True))

    @discord.ui.button(label="🙋 รับงานทีม", style=discord.ButtonStyle.success, custom_id="nova:panel:claim", row=1)
    async def btn_claim(self, interaction: discord.Interaction, button: discord.ui.Button):
        async def work():
            member = DISCORD_ID_TO_MEMBER.get(interaction.user.id)
            if member is None:
                await interaction.followup.send("❌ ฟีเจอร์นี้ใช้ได้เฉพาะสมาชิกแผนกที่อยู่ในรายชื่อทีมของ NOVA", ephemeral=True)
                return
            view = await build_claim_view(member)
            kwargs = {"view": view} if view.children else {}
            await interaction.followup.send(embed=view.build_embed(), ephemeral=True, **kwargs)
        await self._ephemeral(interaction, work)

    @discord.ui.button(label="🧭 เมนูเพิ่มเติม", style=discord.ButtonStyle.secondary, custom_id="nova:panel:more", row=1)
    async def btn_more(self, interaction: discord.Interaction, button: discord.ui.Button):
        async def work():
            text, view = await build_hub(interaction)
            await interaction.followup.send(text, view=view, ephemeral=True)
        await self._ephemeral(interaction, work)

_background_tasks_started = False

@client.event
async def on_ready():
    global _background_tasks_started
    await tree.sync()
    print(f"✅ NOVA พร้อมใช้งานแล้ว: {client.user}")
    # on_ready อาจถูกเรียกซ้ำได้ทุกครั้งที่ Discord gateway reconnect
    # กันไม่ให้สร้าง background task ซ้อนกันหลายชุดตลอดอายุ process
    if _background_tasks_started:
        return
    _background_tasks_started = True
    print("⏰ สรุปงานทุกวัน (เว้นวันอาทิตย์) เวลา 10:15, 12:30, 18:00 น.")
    client.loop.create_task(daily_notify())
    client.loop.create_task(deadline_alert())
    client.loop.create_task(review_escalation())
    # สรุปปฏิทินวันจันทร์ 09:00 ยกเลิก: ปฏิทินพ่วงกับสรุปรอบแรกทุกวันแล้ว (weekly_calendar_digest ยังอยู่ในโค้ดแต่ไม่ถูกเรียก)
    client.loop.create_task(stale_report_loop())
    print("🚨 เปิดระบบแจ้งเตือน deadline ล่วงหน้า 24 ชั่วโมงแล้ว")
    print("☀️ เปิดระบบ DM สรุปงานส่วนตัว 10:15 / 12:30 / 18:00 น. แล้ว")
    print("🖼️ เปิดระบบแจ้งเตือนตรวจสอบรูปแล้ว")
    print("🗓️ เปิดระบบสรุปปฏิทินสัปดาห์ทุกเช้าวันจันทร์แล้ว")

async def main():
    client.add_dynamic_items(DoneCardButton)
    client.add_view(QuickDoneView([{"id": "0", "name": "-"}], persistent=True))
    client.add_view(StatusView())
    client.add_view(PanelView())
    async with client:
        await client.start(DISCORD_TOKEN)

if __name__ == "__main__":
    asyncio.run(main())
