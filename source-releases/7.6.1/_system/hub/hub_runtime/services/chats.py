# -*- coding: utf-8 -*-
r"""AI Sync Hub 4.9 — реєстр чатів з AI-агентами (сторінка «Чат з агентом»).

Кожен чат створює людина у вікні хаба: назва + папки, до яких агент матиме доступ.
Хаб дає чату власний ідентифікатор (`chat-xxxxxxxx`) і код `HUBC-XXXX`, який людина
вставляє у новий чат arena.ai разом із готовою інструкцією. Розширення Chrome бачить
код і звʼязує вкладку з цим чатом — далі воно працює ТІЛЬКИ з чатами, створеними в програмі.

Усе, що належить чату, живе в одній папці (назва — та, яку придумала людина):

    <workspace>\chats\<Назва чату>\
        історія.md            уся переписка одним файлом (людина + агенти)
        повідомлення\          кожне повідомлення окремим файлом
        вкладені\              файли, які людина давала у чат
        чат.json               код, папки, мета, стан — щоб агент бачив, де він

Реєстр: Agents\state\chats.json, повідомлення: Agents\state\chats\<id>.json
(папка чату — це експорт для людини й агента, джерело правди — реєстр).

Автоприбирання: увімкнути в «Налаштування → Чати з агентами». Рахується за часом
останньої активності, тож спрацьовує навіть якщо ПК був вимкнений — при наступному старті.
"""
import json
import os
import hub_storage as storage
import re
import secrets
import shutil
import threading
import time
import uuid
from datetime import datetime

import hub_core as core

STATE_UA = {
    "new": "ще не запрошено",
    "linked": "повʼязано з arena.ai",
    "archived": "в архіві",
}

CODE_RE = re.compile(r"HUBC-[0-9A-F]{4,16}")      # 6.3: старі 4-символьні читаються, нові — довші
MAX_MESSAGES = 2000          # скільки повідомлень тримаємо в одному чаті
CLEANUP_EVERY = 3600         # перевірка автоприбирання раз на годину


def _now():
    return time.time()


def _stamp(ts=None):
    return datetime.fromtimestamp(ts or _now()).strftime("%Y-%m-%d %H:%M:%S")


def _file_stamp(ts=None):
    return datetime.fromtimestamp(ts or _now()).strftime("%Y-%m-%d_%H-%M-%S")


def clean_name(name):
    """Одна зрозуміла назва: без переносів рядків і подвійних пробілів.

    Старі чати інколи мали назву з «\n» — у списку вона займала два рядки
    й розтягувала всю шапку. Дані не переписуємо, лише прибираємо зайве.
    """
    return re.sub(r"\s+", " ", str(name or "")).strip()


def slug(name, fallback="чат"):
    """Назва папки з назви чату: без символів, яких не любить Windows."""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", clean_name(name)).strip(" .")
    s = s[:60].strip()
    return s or fallback


ARENA_ERROR_RE = re.compile(r"Something went wrong with this response|please try again|щось пішло не так|спробуйте ще раз", re.I)



def _plan_progress(plan):
    steps = (plan or {}).get("steps") or []
    if not steps:
        return None
    done = sum(1 for x in steps if x.get("status") in ("done", "skip"))
    cur = next((i for i, x in enumerate(steps) if x.get("status") == "doing"), -1)
    return {"done": done, "total": len(steps), "current": steps[cur]["title"] if cur >= 0 else "", "index": cur + 1}

ATT_DIR = "файли-від-власника"      # 6.5: було «вкладені»


class ChatError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class Chats:
    """Чати з одиночними агентами: створення, звʼязок з arena.ai, переписка, експорт у папку."""

    def __init__(self, hub):
        self.hub = hub
        self.paths = hub.paths
        self.config = hub.config
        self.folders = hub.folders
        self.log = hub.log
        self.lock = threading.RLock()
        self.listeners = []
        sfx = f".{hub.profile}" if getattr(hub, "profile", "") else ""
        self.file = os.path.join(self.paths.agent_data, f"chats{sfx}.json")
        self.msg_dir = os.path.join(self.paths.agent_data, f"chats{sfx}")
        self.root = self.paths.chats_root
        self.items = {}
        self._messages = {}
        os.makedirs(self.root, exist_ok=True)
        self._cond = threading.Condition()
        self._waiters = {}
        self._progress = {}
        self._load()
        self._cleaner_stop = threading.Event()
        self._cleaner = threading.Thread(target=self._cleanup_loop, daemon=True)
        self._cleaner.start()

    # ── службове ────────────────────────────────────────────────────────────
    def on_change(self, fn):
        self.listeners.append(fn)

    def _emit(self, event, cid, extra=None):
        payload = {"event": event, "chat": cid}
        if extra:
            payload.update(extra)
        for fn in list(self.listeners):
            try:
                fn(payload)
            except Exception:
                pass

    def _load(self):
        with self.lock:
            self.items = {}
            try:
                with open(self.file, "r", encoding="utf-8") as f:
                    data = storage.remap(self.paths, json.load(f))
                for c in data.get("chats") or []:
                    if isinstance(c, dict) and c.get("id"):
                        c.setdefault("messages_file", "")
                        c.setdefault("arena", {})
                        c.setdefault("folders", [])
                        self.items[c["id"]] = c
            except Exception:
                self.items = {}

    def _save(self):
        with self.lock:
            try:
                os.makedirs(os.path.dirname(self.file), exist_ok=True)
                tmp = self.file + ".tmp"
                payload = {"updated": _stamp(), "version": 4.9,
                           "chats": [self._meta(c) for c in sorted(self.items.values(), key=lambda x: x.get("created_ts") or 0)]}
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(storage.remap(self.paths, payload, exporting=True), f, ensure_ascii=False, indent=1)
                os.replace(tmp, self.file)
            except Exception as e:
                try:
                    self.log.add("chats", f"Реєстр чатів не збережено: {e}", "warn")
                except Exception:
                    pass

    @staticmethod
    def _meta(c):
        """Що пишемо в реєстр (без повідомлень — вони в окремому файлі)."""
        return {k: v for k, v in c.items() if k != "messages"}

    # ── повідомлення: окремий файл на чат ───────────────────────────────────
    def _msg_file(self, cid):
        return os.path.join(self.msg_dir, f"{cid}.json")

    def _load_messages(self, cid):
        with self.lock:
            if cid in self._messages:
                return self._messages[cid]
            items = []
            try:
                with open(self._msg_file(cid), "r", encoding="utf-8") as f:
                    data = storage.remap(self.paths, json.load(f))
                items = [m for m in (data.get("messages") or []) if isinstance(m, dict)]
            except Exception:
                items = []
            self._messages[cid] = items
            return items

    def _save_messages(self, cid):
        items = self._messages.get(cid)
        if items is None:
            return
        try:
            os.makedirs(self.msg_dir, exist_ok=True)
            tmp = self._msg_file(cid) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"updated": _stamp(), "chat": cid, "messages": storage.remap(self.paths, items[-MAX_MESSAGES:], exporting=True)}, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self._msg_file(cid))
        except Exception:
            pass

    # ── створення й редагування ─────────────────────────────────────────────
    def _new_code(self):
        taken = {c.get("code") for c in self.items.values()}
        team = getattr(self.hub, "team", None)
        if team is not None:
            try:
                taken |= {a.get("pairing_code") for a in team.agents.values()}
            except Exception:
                pass
        for _ in range(64):
            code = "HUBC-" + secrets.token_hex(6).upper()      # 6.3: 48 біт замість 16
            if code not in taken:
                return code
        return "HUBC-" + uuid.uuid4().hex[:12].upper()

    def _unique_folder(self, name, cid):
        """Папка чату: назва як у чаті; якщо така вже є — додаємо короткий ідентифікатор."""
        base = slug(name)
        path = os.path.join(self.root, base)
        if not os.path.exists(path):
            return base, path
        alt = f"{base} ({cid[-4:]})"
        path = os.path.join(self.root, alt)
        n = 2
        while os.path.exists(path):
            alt = f"{base} ({cid[-4:]})-{n}"
            path = os.path.join(self.root, alt)
            n += 1
        return alt, path

    def create(self, name, folders=None, goal="", agent_name=""):
        name = clean_name(name)
        if not name:
            raise ChatError("Потрібна назва чату", 400)
        if len(name) > 80:
            name = name[:80]
        cid = "chat-" + uuid.uuid4().hex[:8]
        folder_name, folder_path = self._unique_folder(name, cid)
        t = _now()
        chat = {
            "id": cid,
            "code": self._new_code(),
            "token": "ct-" + secrets.token_hex(12),
            "name": name,
            "folder_name": folder_name,
            "folder": folder_path,
            "folders": self._clean_folders(folders or []),
            "goal": str(goal or "").strip()[:4000],
            "agent_name": str(agent_name or "").strip()[:60],
            "state": "new",
            "arena": {"chat_id": "", "url": "", "title": "", "state": "", "seen": 0, "listed": None, "last_fp": ""},
            "created": _stamp(t), "created_ts": t, "updated": _stamp(t), "updated_ts": t,
            "last_activity_ts": t, "last_msg_id": 0, "unread": 0, "archived": False,
            "delivery": "", "delivery_error": "",
        }
        with self.lock:
            self.items[cid] = chat
            self._messages[cid] = []
        self._make_folder(chat)
        self._save()
        try:
            self.log.add("chats", f"Новий чат з агентом: «{name}» ({cid}), папок: {len(chat['folders'])}")
        except Exception:
            pass
        self._emit("created", cid)
        return chat

    def _clean_folders(self, folders):
        """Лише ті папки, які справді є у списку «Файли й папки»."""
        out = []
        for f in folders or []:
            f = str(f or "").strip()
            if not f or f in out:
                continue
            if f in self.folders.mapping:
                out.append(f)
        return out

    def ensure_token(self, c):
        if c and not c.get("token"):
            with self.lock:
                if not c.get("token"):
                    c["token"] = "ct-" + secrets.token_hex(12)
                    self._save()
        return c.get("token") if c else ""

    def get(self, cid):
        with self.lock:
            return self.items.get(cid)

    def by_token(self, token):
        tok = str(token or "").strip()
        if not tok:
            return None
        with self.lock:
            for c in self.items.values():
                if c.get("token") == tok:
                    return c
        return None

    def code_is_active(self, code):
        """6.6: чи цим кодом ще можна прив'язатись (коди одноразові)."""
        c = self.by_code(code)
        return bool(c and not (c.get("state") == "linked" and c.get("agent_bound_ts")))

    def by_code(self, code):
        code = str(code or "").strip().upper()
        with self.lock:
            return next((c for c in self.items.values() if (c.get("code") or "").upper() == code), None)

    def by_arena(self, arena_chat_id):
        arena_chat_id = str(arena_chat_id or "").strip()
        if not arena_chat_id:
            return None
        with self.lock:
            return next((c for c in self.items.values() if (c.get("arena") or {}).get("chat_id") == arena_chat_id), None)

    def all(self, include_archived=True):
        with self.lock:
            items = list(self.items.values())
        items.sort(key=lambda c: (bool(c.get("archived")) and not include_archived, -(c.get("last_activity_ts") or 0)))
        return [c for c in items if include_archived or not c.get("archived")]

    def rename(self, cid, name):
        c = self.get(cid)
        if not c:
            raise ChatError("Чат не знайдено", 404)
        name = clean_name(name)
        if not name:
            raise ChatError("Потрібна назва чату", 400)
        old_path = c.get("folder") or ""
        with self.lock:
            c["name"] = name[:80]
            c["updated"] = _stamp()
            c["updated_ts"] = _now()
        # папку теж перейменовуємо, щоб назва відповідала
        try:
            if old_path and os.path.isdir(old_path):
                new_name, new_path = self._unique_folder(name, cid)
                if os.path.abspath(new_path) != os.path.abspath(old_path):
                    shutil.move(old_path, new_path)
                    with self.lock:
                        c["folder_name"], c["folder"] = new_name, new_path
        except Exception as e:
            try:
                self.log.add("chats", f"Папку чату не перейменовано: {e}", "warn")
            except Exception:
                pass
        self._make_folder(c)
        self._save()
        self._rebuild_history(c)
        self._emit("updated", cid)
        return c

    def set_folders(self, cid, folders):
        c = self.get(cid)
        if not c:
            raise ChatError("Чат не знайдено", 404)
        with self.lock:
            c["folders"] = self._clean_folders(folders)
            c["updated_ts"] = _now()
        self._save()
        self._write_chat_json(c)
        self._emit("updated", cid)
        return c

    def set_goal(self, cid, goal):
        c = self.get(cid)
        if not c:
            raise ChatError("Чат не знайдено", 404)
        with self.lock:
            c["goal"] = str(goal or "").strip()[:4000]
            c["updated_ts"] = _now()
        self._save()
        self._write_chat_json(c)
        self._emit("updated", cid)
        return c

    def archive(self, cid, on=True):
        c = self.get(cid)
        if not c:
            raise ChatError("Чат не знайдено", 404)
        with self.lock:
            c["archived"] = bool(on)
            c["state"] = "archived" if on else ("linked" if (c.get("arena") or {}).get("chat_id") else "new")
            c["updated_ts"] = _now()
        self._save()
        self._emit("updated", cid)
        return c

    def set_pinned(self, cid, pinned=True):
        """Закріпити чат у списку (не впливає на листування чи папку)."""
        c = self.get(cid)
        if not c:
            raise ChatError("Чат не знайдено", 404)
        with self.lock:
            c["pinned_ts"] = _now() if pinned else 0
            c["updated_ts"] = _now()
        self._save()
        self._emit("updated", cid)
        return c

    def set_group(self, cid, group):
        """5.0: папка чату в бічній панелі (програма й сайт)."""
        c = self.get(cid)
        if not c:
            raise ChatError("Чат не знайдено", 404)
        with self.lock:
            c["group"] = str(group or "").strip()[:60]
        self._save()
        bridge = getattr(self.hub, "bridge", None)
        aid = (c.get("arena") or {}).get("chat_id")
        if bridge is not None and aid:
            bridge.organize(aid, folder=c["group"])
        self._emit("updated", cid)
        return c

    def set_health(self, cid, health):
        c = self.get(cid)
        if not c:
            raise ChatError("Чат не знайдено", 404)
        with self.lock:
            c["health"] = health if health in ("alive", "dead") else "alive"
        self._save()
        self._emit("updated", cid)
        return c

    def delete(self, cid, remove_files=True):
        """Видалити чат: реєстр, повідомлення і (за замовчуванням) його папку."""
        c = self.get(cid)
        if not c:
            raise ChatError("Чат не знайдено", 404)
        path = c.get("folder") or ""
        with self.lock:
            self.items.pop(cid, None)
            self._messages.pop(cid, None)
        try:
            os.remove(self._msg_file(cid))
        except OSError:
            pass
        if remove_files and path and os.path.isdir(path) and os.path.abspath(path).startswith(os.path.abspath(self.root)):
            try:
                shutil.rmtree(path)
            except Exception as e:
                try:
                    self.log.add("chats", f"Папку чату не видалено: {e}", "warn")
                except Exception:
                    pass
        q = getattr(self.hub, "questions", None)
        if q is not None:
            try:
                arena = (c.get("arena") or {}).get("chat_id")
                if arena:
                    q.prune_missing([], [arena], grace=0)
            except Exception:
                pass
        self._save()
        try:
            self.log.add("chats", f"Чат видалено: «{c.get('name')}» ({cid})")
        except Exception:
            pass
        self._emit("deleted", cid)
        return True

    # ── папка чату ──────────────────────────────────────────────────────────
    def _make_folder(self, c):
        r"""Створити структуру папки чату (історія.md, повідомлення\, вкладені\, чат.json)."""
        base = c.get("folder") or ""
        if not base:
            return base
        try:
            os.makedirs(os.path.join(base, ATT_DIR), exist_ok=True)
            self._write_chat_json(c)
            hist = os.path.join(base, "історія.md")
            if not os.path.exists(hist):
                self._rebuild_history(c)
        except Exception as e:
            try:
                self.log.add("chats", f"Папку чату «{c.get('name')}» не створено: {e}", "warn")
            except Exception:
                pass
        return base

    def folder_names(self, c):
        """Назви папок, до яких цей чат має доступ (для інструкції агента)."""
        out = []
        for cid in c.get("folders") or []:
            out.append({"category": cid, "name": self.folders.names.get(cid, cid),
                        "path": self.folders.mapping.get(cid, ""), "role_name": self.folders.role_name(cid),
                        "writable": self.folders.writable(cid)})
        return out

    def _write_chat_json(self, c):
        base = c.get("folder") or ""
        if not base:
            return
        try:
            data = {"чат": c.get("name"), "ідентифікатор": c.get("id"), "код": c.get("code"),
                    "створено": c.get("created"), "мета": c.get("goal"),
                    "папки_доступу": self.folder_names(c),
                    "папка_чату": base,
                    "стан": STATE_UA.get(c.get("state"), c.get("state")),
                    "arena_chat_id": (c.get("arena") or {}).get("chat_id") or "",
                    "адреса_хаба": self.hub.public_url() if hasattr(self.hub, "public_url") else "",
                    "остання_активність": _stamp(c.get("last_activity_ts"))}
            with open(os.path.join(base, "чат.json"), "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    @staticmethod
    def _sender_name(m):
        return "Користувач" if m.get("sender") == "user" else (m.get("agent_name") or "Агент")

    def _message_md(self, m, with_head=False):
        head = ""
        if with_head:
            head = (f"# Повідомлення #{m.get('id')} · {self._sender_name(m)}\n\n"
                    f"- Час: {m.get('timestamp')}\n"
                    f"- Джерело: {m.get('via') or 'hub'}\n"
                    f"- Статус: {m.get('status') or ''}\n\n---\n\n")
        body = (m.get("text") or "").strip() or "(без тексту)"
        atts = m.get("attachments") or []
        if atts:
            body += "\n\n**Файли:**\n" + "\n".join(f"- `{a.get('name')}`" + (f" — {a.get('path')}" if a.get("path") else "") for a in atts)
        return head + body + "\n"

    def _export_message(self, c, m):
        base = c.get("folder") or ""
        if not base:
            return
        # 6.5: окремі файли на кожне повідомлення більше не пишемо — уся переписка в історія.md
        self._rebuild_history(c)

    def _append_history_fast(self, c, m):
        """O(1) дописування нового повідомлення у кінець `історія.md` замість повного перезапису O(N)."""
        base = c.get("folder") or ""
        if not base:
            return
        try:
            hpath = os.path.join(base, "історія.md")
            if not os.path.isfile(hpath):
                self._rebuild_history(c)
            else:
                with open(hpath, "a", encoding="utf-8") as f:
                    f.write("\n---\n\n" + self._message_md(m, with_head=False))
        except Exception:
            self._rebuild_history(c)

    def _rebuild_history(self, c):
        base = c.get("folder") or ""
        if not base:
            return
        try:
            os.makedirs(base, exist_ok=True)
            msgs = self._load_messages(c["id"])
            head = [f"# {c.get('name') or c['id']}", "",
                    f"Код чату: `{c.get('code') or ''}` · ID: `{c['id']}` · Створено: {c.get('created') or ''}", ""]
            if c.get("goal"):
                head += [f"**Мета:** {c['goal']}", ""]
            blocks = [self._message_md(m, with_head=False) for m in msgs]
            body = "\n".join(head) + ("\n---\n\n" + "\n---\n\n".join(blocks) if blocks else "_Повідомлень ще немає._\n")
            tmp = os.path.join(base, "історія.md.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(body)
            os.replace(tmp, os.path.join(base, "історія.md"))
        except Exception:
            pass

    def messages(self, cid, since_id=0, limit=0, mark_ai_read=False):
        if mark_ai_read:
            try:
                self.agent_seen(cid)
                with self.lock:
                    raw_all = self._load_messages(cid)
                    dirty = False
                    for m in raw_all:
                        if m.get("sender") == "user" and (not m.get("read_by_ai") or (m.get("delivery") or "") in ("", "waiting", "queued")):
                            m["read_by_ai"] = True
                            m["read_ts"] = _now()
                            m["delivery"] = "seen"
                            dirty = True
                    if dirty:
                        c_obj = self.get(cid)
                        if c_obj is not None:
                            c_obj["typing_until"] = _now() + 35.0
                        self._save_messages(cid)
                        self._emit("message", cid, {})
            except Exception:
                pass
        c = self.get(cid)
        if not c:
            raise ChatError("Чат не знайдено", 404)
        with self.lock:
            items = [m for m in self._load_messages(cid) if int(m.get("id") or 0) > int(since_id or 0)]
        if limit:
            items = items[-int(limit):]
        return items

    def add_message(self, cid, text, sender="user", reply_to=None, attachments=None, via="hub", status=None, agent_name="", meta=None):
        c = self.get(cid)
        if not c:
            raise ChatError("Чат не знайдено", 404)
        text = str(text or "").strip()
        atts = []
        for a in attachments or []:
            if isinstance(a, dict):
                atts.append(a)
            elif isinstance(a, str) and a:
                atts.append({"name": os.path.basename(a), "path": a})
        if not text and not atts:
            raise ChatError("Порожнє повідомлення", 400)
        if sender == "user" and via != "hub-notice" and c.get("pending_notes"):
            try:                                   # 6.5: примітки про зміну прав — разом із наступним повідомленням
                import hub_runtime.api.connectors as hub_connectors
                with self.lock:
                    notes = hub_connectors.take_notes(c)
                if notes:
                    text = notes + "\n\n" + text
            except Exception:
                pass
        t = _now()
        with self.lock:
            items = self._load_messages(cid)
            mid = max(int(c.get("last_msg_id") or 0), max((int(m.get("id") or 0) for m in items), default=0)) + 1
            c["last_msg_id"] = mid
            c["updated"] = _stamp(t)
            c["updated_ts"] = t
            c["last_activity_ts"] = t
            if sender != "user":
                c["unread"] = int(c.get("unread") or 0) + 1
            if sender != "user" and not reply_to:
                last_u = next((pm for pm in reversed(items) if pm.get("sender") == "user"), None)
                if last_u and last_u.get("id"):
                    reply_to = int(last_u["id"])
            msg = {"id": mid, "chat": cid, "sender": "user" if sender == "user" else "ai",
                   "agent_name": agent_name or c.get("agent_name") or "",
                   "text": text[:60000], "timestamp": _stamp(t), "ts": t,
                   "status": status or ("sent" if sender == "user" else "completed"),
                   "reply_to": reply_to, "via": via, "attachments": atts,
                   "delivery": "", "delivery_error": ""}
            if isinstance(meta, dict):
                for _k, _v in meta.items():
                    if _k not in ("id", "chat", "sender", "text", "timestamp", "ts"):
                        msg[_k] = _v
            if msg["sender"] == "ai":
                # 4.9.4: відповідь агента (його власний POST через тунель) — критерій завершеності.
                # Усі повідомлення людини, що чекали, вважаються відповідженими.
                c["last_answer_ts"] = t
                for pm in items:
                    if pm.get("sender") == "user" and (pm.get("delivery") or "") in ("", "waiting", "queued", "sent", "seen", "failed", "no_extension"):
                        pm["delivery"] = "answered"
                        pm["delivery_error"] = ""
            items.append(msg)
            self._messages[cid] = items[-MAX_MESSAGES:]
        self._store_attachments(c, msg)
        with self.lock:
            self._save_messages(cid)
        self._append_history_fast(c, msg)
        self._save()
        if msg["sender"] == "ai":
            self.set_progress(cid, "", None, active=False)
            q = getattr(self.hub, "questions", None)
            if q is not None:
                try:
                    q.ingest_from_message(cid, msg["text"], agent_name=msg.get("agent_name") or "")
                except Exception:
                    pass
        if msg["sender"] == "user" and via in ("site", "hub-test", "launch"):
            msg["delivery"] = "queued"            # 5.0: прийшло з сайту — уже в черзі мосту, вдруге не шлемо
        elif msg["sender"] == "user":
            self._deliver(c, msg)
        with self._cond:
            self._cond.notify_all()
        self._emit("message", cid, {"message": msg, "is_new": True})
        return msg

    def _store_attachments(self, c, msg):
        r"""Файли, які дала людина, копіюються в папку чату (вкладені\) — так вони лишаються з чатом."""
        base = c.get("folder") or ""
        if not base or not msg.get("attachments"):
            return
        dest_dir = os.path.join(base, ATT_DIR)
        try:
            os.makedirs(dest_dir, exist_ok=True)
        except Exception:
            return
        for a in msg["attachments"]:
            src = a.get("path") or ""
            if not src or not os.path.isfile(src):
                continue
            if os.path.abspath(os.path.dirname(src)) == os.path.abspath(dest_dir):
                a["stored"] = src                     # 5.0: файл уже лежить у папці чату (прийшов із сайту) — не дублюємо
                continue
            try:
                name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", os.path.basename(src))[:90]
                dest = os.path.join(dest_dir, f"{_file_stamp(msg.get('ts'))}_{int(msg.get('id') or 0):04d}_{name}")
                if os.path.abspath(src) != os.path.abspath(dest):
                    shutil.copy2(src, dest)
                a["stored"] = dest
            except Exception:
                pass

    def _build_wake_payload(self, c, pending_msgs):
        """5.0: у вкладку arena.ai іде сам текст людини; службовий хвіст розширення ховає від очей (⟦hub⟧…⟦/hub⟧)."""
        parts = []
        last_id = 0
        bridge = getattr(self.hub, "bridge", None)
        for m in pending_msgs:
            last_id = int(m.get("id") or last_id)
            parts.append(m.get("text") or "")
            for a in m.get("attachments") or []:
                src = a.get("stored") or a.get("path") or ""
                if bridge is not None and src and os.path.isfile(src):
                    try:
                        rec = bridge.register_local_file(src, (c.get("arena") or {}).get("chat_id") or "")
                        parts.append(bridge.file_line(rec["id"]))
                    except Exception:
                        parts.append(f"📎 Файл на ПК: {src}")
        joined = "\n\n".join(p for p in parts if p)
        return (f"{joined}\n\n⟦hub⟧ Повідомлення #{last_id} з програми AI Sync Hub. "
                f"Коли зробиш — відповідь: python3 hub.py reply --file відповідь.md (або python3 hub.py next, щоб побачити все нове).⟦/hub⟧")[:20000]

    def _pump_pending_delivery(self, c):
        """5.0: нові повідомлення людини, яких агент ще не прочитав через API, ставимо в чергу мосту —
        розширення надрукує їх у вкладку arena.ai, щойно агент звільниться."""
        if not c:
            return False
        cid = c["id"]
        if int(self._waiters.get(cid) or 0) > 0:
            return False                     # агент саме чекає через `hub.py next` — отримає напряму
        arena_cid = ((c.get("arena") or {}).get("chat_id") or "").strip()
        bridge = getattr(self.hub, "bridge", None)
        if not arena_cid or bridge is None:
            return False
        with self.lock:
            items = self._load_messages(cid)
            last_ai_id = max([int(m.get("id") or 0) for m in items if m.get("sender") == "ai"] or [0])
            pending = [m for m in items if m.get("sender") == "user" and int(m.get("id") or 0) > last_ai_id
                       and not m.get("read_by_ai") and (m.get("delivery") or "") in ("", "waiting")]
            if not pending:
                return False
            body = self._build_wake_payload(c, pending)
            for m in pending:
                m["delivery"] = "queued"
                m["auto_sent_ts"] = _now()
            self._save_messages(cid)
        try:
            bridge.enqueue(arena_cid, body, source="hub", hub_msg=int(pending[-1].get("id") or 0))
            self._emit("updated", cid)
            return True
        except Exception:
            return False

    def _deliver(self, c, msg):
        """4.12: розумна двостороння доставка (миттєва або відкладена до завершення генерації)."""
        cid = c["id"]
        live_waiters = int(self._waiters.get(cid) or 0)
        arena = c.get("arena") or {}
        arena_cid = (arena.get("chat_id") or "").strip()
        is_generating = bool(arena_cid and arena.get("state") == "generating")
        with self.lock:
            msg["delivery"] = "seen" if live_waiters else "waiting"
            msg["delivery_error"] = ""
            c["delivery"] = msg["delivery"]
            c["delivery_error"] = ""
            self._save_messages(cid)
        if not live_waiters and arena_cid:
            self._pump_pending_delivery(c)        # 5.0: черга мосту сама дочекається, поки агент звільниться
        return msg

    def wait(self, cid, since_id=0, timeout=50):
        """Long-poll для живого звʼязку з агентом чату без затримок опитування."""
        c = self.get(cid)
        if not c:
            raise ChatError("Чат не знайдено", 404)
        self.agent_seen(cid)
        deadline = time.time() + max(1, min(90, int(timeout or 50)))
        since = int(since_id or 0)
        self._waiters[cid] = int(self._waiters.get(cid) or 0) + 1
        try:
            while True:
                items = [m for m in self.messages(cid, since_id=since) if m.get("sender") == "user"]
                q = getattr(self.hub, "questions", None)
                open_q = q.open_items(cid) if q is not None else []
                if items:
                    self.agent_seen(cid)
                    return {"ok": True, "chat": cid, "messages": items, "questions": open_q, "timed_out": False}
                rem = deadline - time.time()
                if rem <= 0:
                    return {"ok": True, "chat": cid, "messages": [], "questions": open_q, "timed_out": True}
                with self._cond:
                    self._cond.wait(timeout=min(rem, 15.0))
        finally:
            self._waiters[cid] = max(0, int(self._waiters.get(cid) or 1) - 1)

    def set_progress(self, cid, text="", percent=None, active=True):
        """Живий індикатор прогресу роботи агента (Ф2)."""
        c = self.get(cid)
        if not c:
            raise ChatError("Чат не знайдено", 404)
        if not active or not str(text or "").strip():
            self._progress.pop(cid, None)
            state = {"active": False, "text": "", "percent": None, "updated_ts": _now()}
        else:
            pct = max(0, min(100, int(percent))) if percent is not None else None
            state = {"active": True, "text": str(text).strip()[:200], "percent": pct, "updated_ts": _now()}
            self._progress[cid] = state
            c["agent_seen_ts"] = _now()
        self._emit("progress", cid, {"progress": state})
        return state

    def search_all(self, query, limit=40):
        """Глобальний пошук по всіх чатах та історії повідомлень (Ф6)."""
        q = str(query or "").strip().lower()
        if not q:
            return []
        hits = []
        for c in self.all(include_archived=True):
            cid = c["id"]
            if q in (c.get("name") or "").lower() or q in (c.get("code") or "").lower():
                hits.append({"chat_id": cid, "chat_name": c.get("name"), "archived": bool(c.get("archived")),
                             "msg_id": 0, "snippet": c.get("goal") or "Збіг за назвою чату"})
            for m in reversed(self._load_messages(cid)):
                txt = m.get("text") or ""
                idx = txt.lower().find(q)
                if idx >= 0:
                    start = max(0, idx - 45)
                    snip = ("…" if start else "") + " ".join(txt[start:idx + 95].split())
                    hits.append({"chat_id": cid, "chat_name": c.get("name"), "archived": bool(c.get("archived")),
                                 "msg_id": int(m.get("id") or 0), "snippet": snip})
                    break
            if len(hits) >= limit:
                break
        return hits

    def agent_seen(self, cid):
        """4.9.4: агент прочитав чергу чату через тунель → позначаємо повідомлення людини
        як прочитані, запамʼятовуємо момент (UI: «агент на звʼязку»)."""
        c = self.get(cid)
        if not c:
            return False
        t = _now()
        changed = False
        with self.lock:
            c["agent_seen_ts"] = t
            for m in self._load_messages(cid):
                if m.get("sender") == "user" and (m.get("delivery") or "") in ("", "waiting", "queued", "sent", "failed", "no_extension"):
                    m["delivery"] = "seen"
                    m["delivery_error"] = ""
                    changed = True
            if changed:
                self._save_messages(cid)
        self._save()
        if changed:
            self._emit("message", cid, {})
        return True

    def bind(self, code, agent_name=""):
        """4.9.4: агент САМ привʼязується до чату за кодом HUBC-XXXX (POST /api/chats/bind) —
        без розширення й без вставки коду у чат arena.ai."""
        code = str(code or "").strip().upper()
        c = self.by_code(code)
        if not c:
            raise ChatError(f"Чат з кодом {code or '—'} не знайдено. Код дивіться у вікні програми.", 404)
        with self.lock:
            # 6.6: код одноразовий — вже прив'язаний чат не можна «перехопити» повторно
            if c.get("state") == "linked" and c.get("agent_bound_ts"):
                raise ChatError("Цей чат уже прив'язано до агента. Коди одноразові — "
                                "створіть новий чат у програмі.", 409)
            c["state"] = "linked"
            c["agent_bound_ts"] = _now()
            c["agent_seen_ts"] = _now()
            if agent_name:
                c["agent_name"] = str(agent_name)[:60]
            c["used_code"] = c.get("code") or ""
            c["code"] = self._new_code()          # 6.6: старий код більше не діє
            c["updated_ts"] = _now()
        self._save()
        try:
            self._write_chat_json(c)
        except Exception:
            pass
        try:
            self.log.add("chats", f"Агент привʼязався до чату «{c.get('name')}» за кодом {code}" + (f" ({agent_name})" if agent_name else ""))
        except Exception:
            pass
        self.ensure_token(c)
        self._emit("linked", c["id"])
        return c

    def mark_done(self, cid, msg_ids, done=True, note="", agent_name=""):
        """4.20: ШІ-агент (або користувач) позначає конкретні прохання користувача у чаті як виконані («✓ Виконано»)."""
        c = self.get(cid)
        if not c:
            return []
        ids = {int(x) for x in (msg_ids if isinstance(msg_ids, (list, tuple, set)) else [msg_ids]) if str(x).strip().isdigit() or isinstance(x, int)}
        if not ids:
            return []
        updated_ids = []
        with self.lock:
            items = self._load_messages(cid)
            for m in items:
                mid_i = int(m.get("id") or 0)
                if mid_i in ids:
                    m["done"] = bool(done)
                    m["done_at"] = _stamp() if done else ""
                    m["done_note"] = str(note or "").strip()[:120] if done else ""
                    if agent_name and done:
                        m["done_by"] = str(agent_name).strip()[:60]
                    updated_ids.append(mid_i)
            if updated_ids:
                self._save_messages(cid)
        if updated_ids:
            self._emit("message", cid, {})
        return updated_ids

    def mark_delivered(self, cid, mid, ok, error=""):
        c = self.get(cid)
        if not c:
            return False
        with self.lock:
            items = self._load_messages(cid)
            m = next((x for x in items if int(x.get("id") or 0) == int(mid or 0)), None)
            if not m:
                return False
            if ok:                                   # 5.0: одна відправка в arena несе всі повідомлення з черги
                for x in items:
                    if x.get("sender") == "user" and int(x.get("id") or 0) < int(mid) and (x.get("delivery") or "") == "queued":
                        x["delivery"] = "sent"
            m["delivery"] = "sent" if ok else "failed"
            m["delivery_error"] = "" if ok else str(error or "")[:300]
            c["delivery"] = m["delivery"]
            c["delivery_error"] = m["delivery_error"]
            self._save_messages(cid)
        self._save()
        self._emit("message", cid, {"message": m})
        return True

    def set_status(self, cid, mid, status, reply=None):
        c = self.get(cid)
        if not c:
            raise ChatError("Чат не знайдено", 404)
        with self.lock:
            items = self._load_messages(cid)
            m = next((x for x in items if int(x.get("id") or 0) == int(mid or 0)), None)
            if not m:
                raise ChatError("Повідомлення не знайдено", 404)
            m["status"] = status
            if reply:
                m["reply"] = reply
            c["last_activity_ts"] = _now()
            self._save_messages(cid)
        self._save()
        self._emit("message", cid, {"message": m})
        return m

    def edit_message(self, cid, mid, text):
        c = self.get(cid)
        if not c:
            raise ChatError("Чат не знайдено", 404)
        text = str(text or "").strip()
        if not text:
            raise ChatError("Порожнє повідомлення", 400)
        with self.lock:
            items = self._load_messages(cid)
            m = next((x for x in items if int(x.get("id") or 0) == int(mid or 0) and x.get("sender") == "user"), None)
            if not m:
                raise ChatError("Повідомлення не знайдено", 404)
            m["text"] = text[:60000]
            m["edited"] = _stamp()
            self._save_messages(cid)
        self._export_message(c, m)
        with self._cond:
            self._cond.notify_all()
        self._emit("message", cid, {"message": m})
        return m

    def delete_message(self, cid, mid):
        c = self.get(cid)
        if not c:
            raise ChatError("Чат не знайдено", 404)
        removed_msgs = []
        with self.lock:
            items = self._load_messages(cid)
            keep = []
            for x in items:
                if int(x.get("id") or 0) == int(mid or 0):
                    removed_msgs.append(x)
                else:
                    keep.append(x)
            self._messages[cid] = keep
            self._save_messages(cid)
            removed = bool(removed_msgs)
        if removed:
            base = c.get("folder") or ""

            def _att_file(a):
                """Файл для прибирання — ЛИШЕ копія всередині папки чату.

                4.22.1: раніше тут брався a["path"] — оригінал людини, тож видалення
                повідомлення викидало у кошик файл із її власної папки (а копія в чаті
                лишалась). Тепер джерело недоторканне, прибираємо тільки «вкладені\\».
                """
                if not isinstance(a, dict):
                    return ""
                fp = a.get("stored") or ""
                if not fp or not base:
                    return ""
                try:
                    root = os.path.normcase(os.path.abspath(base)) + os.sep
                    return fp if os.path.normcase(os.path.abspath(fp)).startswith(root) else ""
                except Exception:
                    return ""

            still_referenced = {
                os.path.normcase(os.path.abspath(_att_file(a)))
                for m in self._messages.get(cid, [])
                for a in (m.get("attachments") or [])
                if _att_file(a)
            }
            blob_store = getattr(self, "_att_blobs", None)
            if blob_store is None:
                self._att_blobs = blob_store = {}
            for rm in removed_msgs:
                backups = []
                for a in (rm.get("attachments") or []):
                    fp = _att_file(a)
                    if not fp or not os.path.isfile(fp):
                        continue
                    try:
                        if os.path.getsize(fp) <= 15 * 1024 * 1024:
                            backups.append((fp, open(fp, "rb").read()))
                    except Exception:
                        pass
                    if os.path.normcase(os.path.abspath(fp)) not in still_referenced:
                        try:
                            core.recycle(fp)
                        except Exception:
                            try:
                                os.remove(fp)
                            except Exception:
                                pass
                if backups:
                    blob_store[(cid, int(rm.get("id") or 0))] = backups
            base = c.get("folder") or ""
            if base:
                mdir = os.path.join(base, "повідомлення")
                if os.path.isdir(mdir):
                    prefix = f"{int(mid or 0):04d}-"
                    for fn in os.listdir(mdir):
                        if fn.startswith(prefix):
                            try:
                                os.remove(os.path.join(mdir, fn))
                            except Exception:
                                pass
            self._rebuild_history(c)
            self._emit("message", cid, {})
        return removed

    def clear(self, cid):
        c = self.get(cid)
        if not c:
            raise ChatError("Чат не знайдено", 404)
        with self.lock:
            self._messages[cid] = []
            self._save_messages(cid)
        base = c.get("folder") or ""
        try:
            d = os.path.join(base, "повідомлення")
            if os.path.isdir(d):
                shutil.rmtree(d)
                os.makedirs(d, exist_ok=True)
        except Exception:
            pass
        self._rebuild_history(c)
        self._emit("cleared", cid)
        return True

    def restore_message(self, cid, msg_dict):
        """4.17: миттєве відновлення видаленого повідомлення разом із вкладеними фото/файлами (Ctrl+Z)."""
        c = self.get(cid)
        if not c or not isinstance(msg_dict, dict):
            return False
        for fp, raw_b in getattr(self, "_att_blobs", {}).pop((cid, int(msg_dict.get("id") or 0)), []):
            try:
                os.makedirs(os.path.dirname(fp), exist_ok=True)
                with open(fp, "wb") as f:
                    f.write(raw_b)
            except Exception:
                pass
        with self.lock:
            items = self._load_messages(cid)
            mid = int(msg_dict.get("id") or 0)
            if any(int(x.get("id") or 0) == mid for x in items):
                return False
            items.append(dict(msg_dict))
            items.sort(key=lambda x: int(x.get("id") or 0))
            self._messages[cid] = items[-MAX_MESSAGES:]
            self._save_messages(cid)
        self._rebuild_history(c)
        self._emit("message", cid, {})
        return True

    def mark_read(self, cid):
        c = self.get(cid)
        if not c or not c.get("unread"):
            return False
        with self.lock:
            c["unread"] = 0
        self._save()
        self._emit("updated", cid)
        return True

    # ── міст з arena.ai (через розширення) ──────────────────────────────────
    def ext_view(self):
        """Що розширення має знати: лише чати, створені в програмі."""
        q = getattr(self.hub, "questions", None)
        open_q = {}
        if q is not None:
            try:
                for item in q.open_items():
                    cid = (self.by_arena(item.get("chat_id")) or {}).get("id")
                    if cid:
                        open_q[cid] = open_q.get(cid, 0) + 1
            except Exception:
                pass
        out = []
        with self.lock:
            for c in self.items.values():
                arena = c.get("arena") or {}
                snippets = []
                ai_snippets = []
                if not c.get("archived"):
                    try:
                        recent_msgs = self._load_messages(c["id"])[-12:]
                        for rm in reversed(recent_msgs):
                            raw_t = " ".join(str(rm.get("text") or "").split())
                            clean_t = re.sub(r"HUBC-[0-9A-F]{4}", "", raw_t).strip(" -·:*")
                            if len(clean_t) >= 20:
                                if rm.get("sender") == "ai" and len(ai_snippets) < 6:
                                    ai_snippets.append(clean_t[:56])
                                elif len(snippets) < 5:
                                    snippets.append(clean_t[:54])
                    except Exception:
                        pass
                tok = str(c.get("token") or "")
                out.append({
                    "id": c["id"],
                    "code": c.get("code"),
                    "token_prefix": tok[:12] if tok.startswith("ct-") else "",
                    "name": c.get("name"),
                    "ai_snippets": ai_snippets,
                    "recent_snippets": snippets,
                    "chat_id": arena.get("chat_id") or "",
                    "url": arena.get("url") or "",
                    "state": c.get("state"),
                    "archived": bool(c.get("archived")),
                    "folders": len(c.get("folders") or []),
                    "questions": open_q.get(c["id"], 0),
                })
        return out

    def known_arena_ids(self):
        with self.lock:
            return {c["id"]: (c.get("arena") or {}).get("chat_id") for c in self.items.values() if (c.get("arena") or {}).get("chat_id")}

    def link_tabs(self, tabs):
        """З /api/ext/report: знайти свої чати серед вкладок за кодом HUBC-XXXX або за chat_id."""
        linked, changed = [], []
        taken = {(c.get("arena") or {}).get("chat_id"): c["id"] for c in self.items.values() if (c.get("arena") or {}).get("chat_id")}
        for tb in tabs or []:
            if not isinstance(tb, dict):
                continue
            raw_aid = str(tb.get("chat_id") or "").strip()
            arena_id = raw_aid if (len(raw_aid) >= 8 and "/" not in raw_aid and raw_aid.lower() not in ("undefined", "null", "new")) else ""
            if not arena_id:
                continue
            chat = None
            matched_hid = str(tb.get("matched_hub_id") or "").strip()
            match_score = int(tb.get("match_score") or 0)
            if matched_hid and match_score >= 80:
                cand_direct = self.get(matched_hid)
                if cand_direct and not cand_direct.get("archived"):
                    cur_d = str((cand_direct.get("arena") or {}).get("chat_id") or "").strip()
                    if not (arena_id and taken.get(arena_id) and taken[arena_id] != cand_direct["id"]):
                        if cur_d != arena_id:
                            with self.lock:
                                if cur_d:
                                    taken.pop(cur_d, None)
                                cand_direct.setdefault("arena", {})["chat_id"] = arena_id
                                taken[arena_id] = cand_direct["id"]
                                cand_direct["state"] = "linked"
                                cand_direct["updated_ts"] = _now()
                            linked.append(cand_direct)
                            self._write_chat_json(cand_direct)
                        chat = cand_direct
            for code in ([] if chat is not None else (tb.get("codes") or [])):
                if not CODE_RE.match(str(code or "").strip()):
                    continue
                cand = self.by_code(code)
                if not cand:
                    continue
                cur = str((cand.get("arena") or {}).get("chat_id") or "").strip()
                if len(cur) >= 8 and "/" not in cur and cur != arena_id:
                    continue
                if arena_id and taken.get(arena_id) and taken[arena_id] != cand["id"]:
                    continue
                if cur != arena_id:
                    with self.lock:
                        if cur:
                            taken.pop(cur, None)
                        cand["arena"]["chat_id"] = arena_id
                        if arena_id:
                            taken[arena_id] = cand["id"]
                        cand["state"] = "linked" if arena_id else "new"
                        cand["updated_ts"] = _now()
                    linked.append(cand)
                    self._write_chat_json(cand)
                chat = cand
                break
            if chat is None and arena_id:
                chat = self.by_arena(arena_id)
            if chat is None:
                continue
            arena = chat.setdefault("arena", {})
            with self.lock:
                arena.update({"url": tb.get("url") or arena.get("url") or "",
                              "title": (tb.get("title") or "")[:120],
                              "state": tb.get("state") or "",
                              "seen": _now(),
                              "listed": tb.get("listed")})
                if tb.get("state") == "generating":
                    chat["last_activity_ts"] = _now()
                if chat.get("state") != "archived" and arena.get("chat_id"):
                    chat["state"] = "linked"
            changed.append(chat)
            # 4.9.4: жодного «імпорту» тексту з вкладки — відповіді агента приходять
            # лише його власним POST /api/chats/{cid}/messages через тунель.
        if linked or changed:
            self._save()
        for c in changed:
            if (c.get("arena") or {}).get("state") == "idle":
                self._pump_pending_delivery(c)
        for c in linked:
            self._emit("linked", c["id"])
            try:
                self.log.add("chats", f"Чат «{c.get('name')}» повʼязано з arena.ai ({(c.get('arena') or {}).get('chat_id')})")
            except Exception:
                pass
        return linked

    # 4.9.4: метод _import_arena ВИДАЛЕНО. Відповіді агента більше не витягуються
    # зі сторінки arena.ai — агент надсилає їх сам через POST /api/chats/{cid}/messages.
    # Саме цей POST і є єдиним критерієм того, що відповідь готова й завершена.

    def prune_missing(self, tabs):
        """Чат архівували/закрили у arena.ai → позначаємо це в реєстрі (питання закриє Questions)."""
        present = {str(t.get("chat_id")) for t in tabs or [] if isinstance(t, dict) and t.get("chat_id")}
        gone = {str(t.get("chat_id")) for t in tabs or [] if isinstance(t, dict) and t.get("listed") is False and t.get("chat_id")}
        changed = False
        with self.lock:
            for c in self.items.values():
                arena = c.get("arena") or {}
                cid = arena.get("chat_id")
                if not cid:
                    continue
                if cid in gone:
                    if arena.get("listed") is not False:
                        arena["listed"] = False
                        c["state"] = "archived" if c.get("archived") else c.get("state")
                        changed = True
                elif cid in present and arena.get("listed") is False:
                    arena["listed"] = True
                    changed = True
        if changed:
            self._save()
            self._emit("updated", "")

    # ── запрошення агента ───────────────────────────────────────────────────
    def invite_text(self, cid, mask=False):
        """Готовий точний текст запрошення для чату arena.ai (4.12: точні category ID, токен чату, long-poll та прогрес)."""
        c = self.get(cid)
        if not c:
            raise ChatError("Чат не знайдено", 404)
        fn = getattr(self.hub, "chat_invite_text", None)          # 5.0: коротке запрошення через hub.py
        if fn is not None:
            return fn(c)
        tok = self.ensure_token(c)
        base = self._public_base()
        key = self.config.get("access_key") or ""
        show_tok = tok
        if mask:
            key = (key[:4] + "…" + key[-4:]) if key else ""
            show_tok = (tok[:6] + "…" + tok[-4:]) if tok else ""
        folders = self.folder_names(c)
        fl = "\n".join(
            "* category `{}` (`{}`) — `{}` ({})".format(
                f["category"], f["name"], f["path"], "читання й запис" if f["writable"] else "лише читання"
            )
            for f in folders
        ) or "* папки не вибрані"
        first_cat = folders[0]["category"] if folders else "received_files"
        boot = self._bootstrap_url()
        lines = [
            f"Ти — агент у чаті «{c['name']}» програми AI Sync Hub на моєму ПК.",
            f"Код цього чату: {c['code']}  (за ним ти привʼяжеш чат до себе; не видаляй цей рядок).",
            "",
            "Адреса хаба: " + (base or "(хаб запускає тунель)"),
            "Підписане посилання (діє 7 днів): " + (getattr(self.hub, "security_invite_link", None) and
                                                     self.hub.security_invite_link(c["code"]) or "(програма не має модуля безпеки)"),
            (f"Ключ доступу (заголовок X-Hub-Key): {key}" if self.config.get("invite_show_key", True)
             else "Ключ доступу: не входить у запрошення (видає програма; можна вимкнути в Налаштуваннях → Безпека)"),
            f"Токен ізоляції цього чату (заголовок X-Chat-Token на кожен запит): {show_tok}",
        ]
        if boot:
            lines += [
                "",
                f"Стала адреса-довідник (якщо тунель зміниться): {boot}",
                "GET без ключа з `?_=<timestamp>` → поле `url` = актуальна адреса хаба (`urls` — запасні).",
            ]
        if str(base or "").endswith(".loca.lt"):
            lines += ["", "⚠ Для доменів `.loca.lt` додавай заголовок `bypass-tunnel-reminder: true`."]
        lines += [
            "",
            "## Твій чат та дозволені папки",
            f"* Ідентифікатор чату: `{c['id']}` · папка чату: `{c.get('folder')}`",
            fl,
            "",
            "## Протокол роботи",
            "## Протокол роботи",
            f'1. `POST {base}/api/chats/bind` {{"code": "{c["code"]}", "agent_name": "<твоє імʼя>"}} — привʼяжи чат першою дією.',
            f'2. `GET {base}/api/chats/{c["id"]}/messages` — прочитай мої повідомлення та вкладення.',
            f'3. Під час довгих завдань показуй прогрес: `POST {base}/api/chats/{c["id"]}/progress` {{"text": "Що роблю…", "percent": 50}}.',
            f'4. Фінальну відповідь надсилай одним цілим повідомленням: `POST {base}/api/chats/{c["id"]}/messages` {{"text": "…", "sender": "ai"}}.',
            f'5. Якщо очікуєш наступну вказівку в межах живого ходу: `GET {base}/api/chats/{c["id"]}/wait?timeout=50`.',
            f'6. Файли: `GET {base}/api/files?category={first_cat}`, `GET /api/fs/tree?category={first_cat}`, `GET /api/fs/read`, `POST /api/fs/write` (лише у дозволених `category` вище).',
            f'7. Якщо потрібне моє уточнення з варіантами: `POST {base}/api/questions` {{"chat_id": "{c["id"]}", "text": "…", "options": ["Варіант 1", "Варіант 2"]}}.',
            "## Правила",
            "* Ніколи не керуй мишкою, клавіатурою чи вікнами користувача й не роби скріншотів без прямого дозволу.",
            "* Працюй лише в межах папок цього чату; перед видаленням важливих даних — запитай.",
            "* Пиши коротко, структуровано й по суті, українською.",
        ]
        if c.get("goal"):
            lines += ["", "## Перше завдання / мета", c["goal"]]
        return "\n".join(lines)

    def _public_base(self):
        try:
            url = (self.hub.tunnel_url or "").strip()
            if url:
                return url.rstrip("/")
        except Exception:
            pass
        return f"http://127.0.0.1:{self.hub.port}"

    def _bootstrap_url(self):
        try:
            cfg = self.config
            bin_id = cfg.get("bin_id") or ""
            provider = cfg.get("bootstrap_provider") or "extendsclass"
            if bin_id and provider == "extendsclass":
                return f"https://extendsclass.com/api/json-storage/bin/{bin_id}"
        except Exception:
            pass
        return ""

    # ── автоприбирання ──────────────────────────────────────────────────────
    def auto_clean_enabled(self):
        return bool(self.config.get("chat_auto_clean", False))

    def auto_clean_days(self):
        try:
            return max(1, int(self.config.get("chat_auto_clean_days", 30)))
        except (TypeError, ValueError):
            return 30

    def auto_clean(self, force=False):
        """Видалити чати, у яких не було активності N днів. Працює і після вимкненого ПК: рахуємо за часовими мітками."""
        if not force and not self.auto_clean_enabled():
            return []
        days = self.auto_clean_days()
        cutoff = _now() - days * 86400
        doomed = [c for c in list(self.items.values()) if not c.get("pinned_ts") and float(c.get("last_activity_ts") or c.get("created_ts") or 0) < cutoff]
        removed = []
        for c in doomed:
            try:
                self.delete(c["id"], remove_files=True)
                removed.append(c.get("name"))
            except Exception:
                pass
        if removed:
            try:
                self.log.add("chats", f"Автоприбирання чатів (понад {days} дн. без активності): {', '.join(removed)}")
            except Exception:
                pass
        return removed

    def _cleanup_loop(self):
        while not self._cleaner_stop.wait(CLEANUP_EVERY):
            try:
                if self.auto_clean_enabled():
                    self.auto_clean()
            except Exception:
                pass

    def stop(self):
        try:
            self._cleaner_stop.set()
        except Exception:
            pass

    # ── для API/UI ──────────────────────────────────────────────────────────
    def public(self, c, with_messages=0):  # noqa: C901
        arena = c.get("arena") or {}
        msgs = self._load_messages(c["id"])
        last_msg = msgs[-1] if msgs else None
        q = getattr(self.hub, "questions", None)
        qopen = 0
        if q is not None:
            try:
                qopen = len(q.open_items(c["id"]))
            except Exception:
                qopen = 0
        out = {"id": c["id"], "code": c.get("code"), "token": self.ensure_token(c), "progress": self._progress.get(c["id"]) or {"active": False, "text": "", "percent": None},
               "name": clean_name(c.get("name")), "goal": c.get("goal"),
               "agent_name": c.get("agent_name"), "folders": c.get("folders") or [], "auto_continue": bool(c.get("auto_continue")), "connections": c.get("connections") or [],
               "folder_names": self.folder_names(c), "folder": c.get("folder"),
               "state": c.get("state"), "state_name": STATE_UA.get(c.get("state"), c.get("state")),
               "archived": bool(c.get("archived")), "pinned": bool(c.get("pinned_ts")),
               "health": c.get("health") or "alive", "group": c.get("group") or "",
               "pinned_ts": c.get("pinned_ts") or 0,
               "arena": {"chat_id": arena.get("chat_id") or "", "url": arena.get("url") or "", "title": arena.get("title") or "",
                         "state": arena.get("state") or "", "seen": arena.get("seen") or 0, "listed": arena.get("listed"),
                         "seen_ago": int(_now() - float(arena.get("seen") or 0)) if arena.get("seen") else None},
               "created": c.get("created"), "updated": c.get("updated"),
               "last_activity": _stamp(c.get("last_activity_ts")) if c.get("last_activity_ts") else "",
               "last_activity_ts": c.get("last_activity_ts") or 0,
               "messages_total": len(msgs), "unread": int(c.get("unread") or 0),
            "typing": float(c.get("typing_until") or 0) > _now(),
               "questions_open": qopen, "last_msg_id": int(c.get("last_msg_id") or 0),
               "last_message": ({"id": int(last_msg.get("id") or 0), "sender": last_msg.get("sender") or "",
                                 "text": clean_name(last_msg.get("text"))[:240], "ts": last_msg.get("timestamp") or ""}
                                if last_msg else None),
               "delivery": c.get("delivery") or "", "delivery_error": c.get("delivery_error") or "",
               # 4.9.4: чесний стан листування — за фактом API-активності агента, а не за сторінкою arena
               "waiting_reply": bool(last_msg and last_msg.get("sender") == "user"),
               "agent_seen_ts": c.get("agent_seen_ts") or 0,
               "agent_seen_ago": int(_now() - float(c.get("agent_seen_ts") or 0)) if c.get("agent_seen_ts") else None,
               "last_answer": _stamp(c.get("last_answer_ts")) if c.get("last_answer_ts") else "",
               # 5.2: двигун, план, тест зору — для лівої панелі й списку чатів
               "engine": c.get("engine") or {"provider": "arena-agent"}, "plan_mode": bool(c.get("plan_mode")),
               "vision_test": bool(c.get("vision_test")), "vision_ok": bool(c.get("vision_ok")),
               "plan_progress": _plan_progress(c.get("plan")),
               "wb_session": c.get("wb_session") or "",
               "wb_pending": (self._wb_pending(c) if c.get("wb_session") else 0)}
        if with_messages:
            out["messages"] = self.messages(c["id"], limit=int(with_messages))
        return out

    def _wb_pending(self, c):
        """Скільки повідомлень Hub ще не записано назад у сесію WorkBuddy."""
        try:
            upto = int(c.get("wb_sync_upto") or 0)
            return sum(1 for m in self._load_messages(c["id"]) if int(m.get("id") or 0) > upto)
        except Exception:
            return 0

    def summary(self):
        with self.lock:
            items = list(self.items.values())
        return {"total": len(items),
                "active": sum(1 for c in items if not c.get("archived")),
                "linked": sum(1 for c in items if (c.get("arena") or {}).get("chat_id")),
                "unread": sum(int(c.get("unread") or 0) for c in items),
                "questions": sum(1 for c in items if self._open_q(c))}

    def _open_q(self, c):
        q = getattr(self.hub, "questions", None)
        if q is None:
            return 0
        try:
            return len(q.open_items(c["id"]))
        except Exception:
            return 0

    # ── список папок для вибору ─────────────────────────────────────────────
    def selectable_folders(self):
        """Папки зі сторінки «Файли й папки»: тільки те, що додав користувач (+ папка чатів)."""
        out = []
        seen = set()
        for f in self.config.get("custom_folders") or []:
            cid, path = f.get("id"), f.get("path")
            if not cid or not path or cid in seen:
                continue
            seen.add(cid)
            out.append({"category": cid, "name": f.get("name") or cid, "path": os.path.abspath(path),
                        "exists": os.path.isdir(path), "system": False})
        for cid in ("chats", "received_files"):
            if cid in self.folders.mapping and cid not in seen:
                seen.add(cid)
                out.append({"category": cid, "name": self.folders.names.get(cid, cid),
                            "path": self.folders.mapping[cid], "exists": os.path.isdir(self.folders.mapping[cid]),
                            "system": True})
        return out
