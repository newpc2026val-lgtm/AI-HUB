# -*- coding: utf-8 -*-
"""AI Sync Hub 5 — міст до розширення Chrome «Arena Bridge 2».

Що тримає хаб (а не розширення), щоб усе переживало перезапуск Chrome і було видно в програмі:

* **arena** — кожен чат arena.ai, який бачило розширення: назва, посилання, папка в бічній панелі,
  здоровʼя (alive / recovering / dead), чи прихований, з яким чатом хаба або агентом команди повʼязаний.
* **черга повідомлень** — що людина поставила в чергу (на сайті або в програмі), поки агент працює.
  Хаб віддає розширенню команду `send`, щойно вкладка вільна.
* **файли з сайту** — те, що arena.ai не приймає (відео, архіви…). Розширення вантажить їх сюди,
  а до повідомлення дописується невидимий для людини рядок-інструкція «завантаж файл …».
* **команди для розширення** — send / wake / reload_tab / new_agent / open.

Звʼязок вкладки з чатом хаба — детермінований: розширення знаходить на сторінці код запрошення
(`HUBC-XXXX` чату або `CREW-XXXX` команди) і повідомляє хабу; після цього звʼязок за id чату arena
зберігається назавжди.
"""
import json
import os
import hub_storage as storage
import re
import secrets
import shutil
import threading
import time
from datetime import datetime

import hub_core as core

CODE_RE = re.compile(r"\b(HUBC|CREW)-[0-9A-F]{4,16}\b")      # 6.3
EXT_VERSION = "3.10.0"


def now():
    return time.time()


def stamp(ts=None):
    return datetime.fromtimestamp(ts or now()).strftime("%Y-%m-%d %H:%M:%S")


class Bridge:
    def __init__(self, hub):
        self.hub = hub
        self.log = hub.log
        sfx = f".{hub.profile}" if getattr(hub, "profile", "") else ""
        self.file = os.path.join(hub.paths.providers, "arena", f"bridge{sfx}.json")
        self.files_dir = os.path.join(hub.paths.received, "з-сайту")
        self.lock = threading.RLock()
        self.listeners = []
        self.arena = {}            # arena_id -> record
        self.folders = []          # назви папок бічної панелі (порядок)
        self.files = {}            # fid -> {name, path, size, ...}
        self.commands = []         # черга команд для розширення
        self.deletions = {}        # durable outbox: cloud deletion must survive a restart
        self.delivery = {}         # 6.0: chat_id -> хід доставки (вкладка, фото, текст, надіслано) — показується в чаті
        self.results = {}          # cmd id -> result
        self.tabs = []             # останній звіт вкладок
        self.steps = {}            # arena_id -> {ts, items} — кроки агента зі сторінки (не зберігаються на диск)
        self.last_sync = 0.0
        self.ext_version = ""
        self.ext_errors = []
        self.settings = {"stall_seconds": 150, "auto_recover": False, "calm_reload": True, "hide_linked_in_arena": True,
                         "collapse_old": True, "new_chat_url": "https://arena.ai/"}
        self._load()

    # ── збереження ──────────────────────────────────────────────────────────
    def _load(self):
        try:
            with open(self.file, "r", encoding="utf-8") as f:
                d = storage.remap(self.hub.paths, json.load(f))
            self.arena = d.get("arena") or {}
            self.folders = d.get("folders") or []
            self.files = d.get("files") or {}
            self.settings.update(d.get("settings") or {})
            self.settings["auto_recover"] = False   # 6.4: без автоперезавантажень сторінок
            self.deletions = d.get("deletions") or {}
            self.delivery = d.get("delivery") or {}
            # Preserve the steps, but never pretend an interrupted send is still running.
            for rec in self.delivery.values():
                if not rec.get("finished"):
                    for step in rec.get("steps") or []:
                        if step.get("state") == "doing":
                            step["state"] = "interrupted"
                    rec.update(finished=now(), ok=False, interrupted=True)
                    rec.setdefault("steps", []).append({"text": "Доставку перервано перезапуском. Перевірте чат перед повторним надсиланням.", "state": "error", "ts": now()})
            # 6.0: DesignArena прибрано з програми — її видалення більше не чекаємо
            self.deletions = {k: c for k, c in self.deletions.items() if (c.get("payload") or {}).get("provider") != "designarena"
                              and "DesignArena" not in str(c.get("error") or "")}
            for c in self.deletions.values():
                if not c.get("error"):
                    c.pop("delivered", None)
                    self.commands.append(c)
        except FileNotFoundError:
            pass
        except Exception as e:
            self.log.add("bridge", f"Стан мосту не прочитано: {e}", "warn")

    def _save(self):
        with self.lock:
            data = {"version": 5, "updated": stamp(), "arena": self.arena, "folders": self.folders,
                    "files": dict(list(self.files.items())[-500:]), "settings": self.settings, "deletions": self.deletions,
                    "delivery": self.delivery}
            tmp = self.file + ".tmp"
            try:
                storage.folder(os.path.dirname(self.file))
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(storage.remap(self.hub.paths, data, exporting=True), f, ensure_ascii=False, indent=1)
                os.replace(tmp, self.file)
            except Exception as e:
                self.log.add("bridge", f"Стан мосту не збережено: {e}", "warn")

    def _emit(self, kind, **extra):
        ev = {"kind": kind, "ts": now()}
        ev.update(extra)
        for fn in list(self.listeners):
            try:
                fn(ev)
            except Exception:
                pass

    # ── адреси ──────────────────────────────────────────────────────────────
    def public_base(self):
        url = (getattr(self.hub, "tunnel_url", "") or "").strip().rstrip("/")
        return url or f"http://127.0.0.1:{self.hub.port}"

    # ── записи чатів arena ──────────────────────────────────────────────────
    def rec(self, arena_id, create=True):
        arena_id = str(arena_id or "").strip()
        if not arena_id:
            return None
        with self.lock:
            r = self.arena.get(arena_id)
            if r is None and create:
                r = {"id": arena_id, "title": "", "url": f"https://arena.ai/agent/{arena_id}", "folder": "", "health": "alive",
                     "hidden": False, "hub_chat": "", "crew_agent": "", "first_seen": now(), "last_seen": 0, "queue": [],
                     "state": "", "recover": {"step": 0, "since": 0, "reason": ""}, "pinned": False}
                self.arena[arena_id] = r
            return r

    def link_code(self, arena_id, code):
        """Розширення знайшло на сторінці код запрошення — повʼязуємо чат arena з чатом хаба/агентом команди."""
        code = str(code or "").upper()
        r = self.rec(arena_id)
        changed = False
        if code.startswith("HUBC-") and getattr(self.hub, "chats", None) is not None:
            c = self.hub.chats.by_code(code)
            if c and not r.get("hub_chat"):
                cur = (c.get("arena") or {}).get("chat_id") or ""
                if not cur or cur == arena_id:
                    with self.hub.chats.lock:
                        c.setdefault("arena", {})["chat_id"] = arena_id
                        c["arena"]["url"] = r["url"]
                        c["state"] = "linked"
                    self.hub.chats._save()
                    r["hub_chat"] = c["id"]
                    if not r.get("folder") and c.get("group"):
                        r["folder"] = c["group"]
                    changed = True
                    self.log.add("bridge", f"Чат «{c.get('name')}» повʼязано з arena.ai ({arena_id})")
        elif code.startswith("CREW-") and getattr(self.hub, "crew", None) is not None:
            crew = self.hub.crew
            agent = next((a for a in crew.agents.values() if a.get("invite_code") == code), None)
            p = crew.by_code(code)
            if agent is None and p:
                agent = next((a for a in crew.agents.values() if a["project"] == p["id"] and not a.get("arena_chat_id")
                              and a["status"] in ("active", "idle", "sleeping", "invited")), None)
            if agent and not r.get("crew_agent"):
                agent["arena_chat_id"] = arena_id
                r["crew_agent"] = agent["id"]
                if not r.get("folder") and p:
                    r["folder"] = f"Команда · {p['name']}"
                changed = True
        if changed:
            self._ensure_folder(r.get("folder"))
            self._save()
            self._emit("linked", arena=arena_id)
        return r

    def _ensure_folder(self, name):
        name = str(name or "").strip()
        if name and name not in self.folders:
            self.folders.append(name)

    def mark_chat(self, arena_id, health, reason=""):
        r = self.rec(arena_id)
        if not r:
            return
        with self.lock:
            r["health"] = health
            r["health_reason"] = reason
            r["health_ts"] = now()
        if health == "dead":
            self.log.add("bridge", f"Чат arena.ai {r.get('title') or arena_id} визнано мертвим: {reason}", "warn")
            c = self._hub_chat(r)
            if c:
                with self.hub.chats.lock:
                    c["health"] = "dead"
                self.hub.chats._save()
            crew = getattr(self.hub, "crew", None)
            if crew and r.get("crew_agent") in crew.agents and crew.agents[r["crew_agent"]]["status"] != "fired":
                try:
                    crew.fire(r["crew_agent"], "чат arena.ai перестав відповідати", by="hub")
                except Exception:
                    pass
        elif health == "alive":
            c = self._hub_chat(r)
            if c and c.get("health") == "dead":
                with self.hub.chats.lock:
                    c["health"] = "alive"
                self.hub.chats._save()
        self._save()
        self._emit("health", arena=arena_id, health=health)

    def _hub_chat(self, r):
        ch = getattr(self.hub, "chats", None)
        if ch is None or not r or not r.get("hub_chat"):
            return None
        return ch.get(r["hub_chat"])

    def organize(self, arena_id, folder=None, hidden=None, pinned=None, health=None, title=None):
        r = self.rec(arena_id)
        with self.lock:
            if folder is not None:
                r["folder"] = str(folder).strip()[:60]
                self._ensure_folder(r["folder"])
            if hidden is not None:
                r["hidden"] = bool(hidden)
            if pinned is not None:
                r["pinned"] = bool(pinned)
            if title:
                r["custom_title"] = str(title)[:120]
        if health in ("alive", "dead"):
            r["recover"] = {"step": 0, "since": 0, "reason": ""}
            self.mark_chat(arena_id, health, "вручну")
        self._save()
        self._emit("organize", arena=arena_id)
        return r

    def set_folders(self, names):
        with self.lock:
            self.folders = [str(n).strip()[:60] for n in names if str(n).strip()]
        self._save()

    def rename_folder(self, old, new):
        new = str(new or "").strip()[:60]
        with self.lock:
            for r in self.arena.values():
                if r.get("folder") == old:
                    r["folder"] = new
            self.folders = [new if f == old else f for f in self.folders if f]
            if not new:
                self.folders = [f for f in self.folders if f]
        self._save()

    # ── черга повідомлень ───────────────────────────────────────────────────
    def enqueue(self, arena_id, text, files=None, source="site", hub_msg=None):
        r = self.rec(arena_id)
        text = str(text or "").strip()
        files = [f for f in (files or []) if f in self.files]
        if not text and not files:
            raise ValueError("Порожнє повідомлення")
        item = {"id": "q-" + secrets.token_hex(4), "text": text[:20000], "files": files, "source": source,
                "created": now(), "state": "queued", "tries": 0, "hub_msg": hub_msg}
        with self.lock:
            r["queue"].append(item)
        self._save()
        self._emit("queue", arena=arena_id)
        return item

    def dequeue(self, arena_id, qid):
        r = self.rec(arena_id, create=False)
        if not r:
            return False
        with self.lock:
            before = len(r["queue"])
            r["queue"] = [q for q in r["queue"] if q["id"] != qid]
        self._save()
        self._emit("queue", arena=arena_id)
        return len(r["queue"]) != before

    def edit_queued(self, arena_id, qid, text):
        r = self.rec(arena_id, create=False)
        for q in (r or {}).get("queue") or []:
            if q["id"] == qid and q["state"] == "queued":
                q["text"] = str(text)[:20000]
                self._save()
                self._emit("queue", arena=arena_id)
                return q
        return None

    def compose(self, item, arena_id=""):
        """Текст, який реально піде в чат arena.ai: текст людини + невидимі для неї рядки про файли."""
        parts = [item.get("text") or ""]
        # 6.0: нові конектори — коротка примітка на самому початку наступного повідомлення агенту
        try:
            r = self.rec(arena_id, create=False) if arena_id else None
            c = self._hub_chat(r) if r else None
            take = getattr(self.hub, "connector_notes_take", None)
            notes = take(c) if (c and take and item.get("source") != "wake") else []
            if notes:
                parts.insert(0, "\n".join(notes))
        except Exception:
            pass
        lines = [self.file_line(fid) for fid in item.get("files") or []]
        lines = [x for x in lines if x]
        if lines:
            parts.append("⟦hub-files⟧\n" + "\n".join(lines) + "\n⟦/hub-files⟧")
        return "\n\n".join(p for p in parts if p).strip()

    def _pump(self, tabs_by_arena):
        """Віддати розширенню наступне повідомлення з черги для кожної вільної вкладки."""
        for arena_id, r in list(self.arena.items()):
            if not r.get("queue"):
                continue
            tab = tabs_by_arena.get(arena_id)
            if not tab or tab.get("generating") or tab.get("hydrating") or tab.get("error"):
                continue
            head = r["queue"][0]
            if head["state"] == "sending" and now() - float(head.get("sent_ts") or 0) < 90:
                continue
            if head["tries"] >= 4:
                head["state"] = "failed"
                r["queue"].pop(0)
                r.setdefault("failed", []).append(head)
                self.log.add("bridge", f"Повідомлення з черги не доставлено в {r.get('title') or arena_id}", "warn")
                continue
            head["state"] = "sending"
            head["sent_ts"] = now()
            head["tries"] += 1
            self.command("send", {"text": self.compose(head, arena_id), "arena_id": arena_id, "queue_id": head["id"]}, arena_id=arena_id)

    # ── 6.0: хід доставки повідомлення агенту (видно в чаті як «живе» завантаження) ──
    def _chat_of_cmd(self, cmd):
        p = cmd.get("payload") or {}
        if p.get("chat"):
            return p["chat"]
        ch = getattr(self.hub, "chats", None)
        if cmd["type"] == "new_agent" and p.get("code") and ch is not None:
            c = ch.by_code(p["code"])
            return c["id"] if c else ""
        if cmd["type"] in ("send", "wake") and cmd.get("arena_id"):
            r = self.rec(cmd["arena_id"], create=False) or {}
            return r.get("hub_chat") or ""
        return ""

    def delivery_step(self, cmd, text, state="doing", finish=None):
        if not cmd or cmd["type"] not in ("new_agent", "send", "site_send"):
            return
        chat = cmd.get("_chat") if "_chat" in cmd else self._chat_of_cmd(cmd)
        cmd["_chat"] = chat
        if not chat:
            return
        with self.lock:
            d = self.delivery.get(chat)
            if d and d.get("cmd") == cmd["id"] and d.get("finished") and finish is None:
                return  # A late page progress event must not revive the spinner.
            if d and d.get("cmd") != cmd["id"] and float(cmd.get("created") or 0) < float(d.get("created") or d.get("started") or 0):
                return  # An old command must not replace a newer message's delivery.
            if not d or d.get("cmd") != cmd["id"]:
                d = {"cmd": cmd["id"], "type": cmd["type"], "steps": [], "created": cmd.get("created") or now(), "started": now(), "finished": 0, "ok": None}
                self.delivery[chat] = d
            for st in d["steps"]:
                if st["state"] == "doing":
                    st["state"] = "done"
            if text:
                d["steps"].append({"text": str(text)[:200], "state": state, "ts": now()})
                d["steps"] = d["steps"][-200:]
            if finish is not None:
                d["finished"], d["ok"] = now(), bool(finish)
            self._save()
        self._emit("delivery", chat=chat, delivery=d)

    def progress(self, cid, text, state="doing"):
        cmd = next((c for c in self.commands if c["id"] == cid), None) or (getattr(self, "_done_cmds", {}) or {}).get(cid)
        if cmd:
            self.delivery_step(cmd, text, state)

    # ── команди для розширення ──────────────────────────────────────────────
    def command(self, ctype, payload=None, arena_id="", chat_id=None):
        arena_id = arena_id or chat_id or (payload or {}).get("arena_id") or ""
        cmd = {"id": "c-" + secrets.token_hex(4), "type": ctype, "payload": payload or {}, "arena_id": arena_id, "created": now()}
        with self.lock:
            # не дублюємо однакові wake/reload для тієї самої вкладки
            if ctype in ("wake", "reload_tab"):
                self.commands = [c for c in self.commands if not (c["type"] == ctype and c["arena_id"] == arena_id)]
            self.commands.append(cmd)
            self.commands = self.commands[-200:]
            if ctype == "prov_delete" or (ctype == "arena_session" and (payload or {}).get("action") == "delete"):
                self.deletions[cmd["id"]] = cmd
                self._save()
        if ctype == "new_agent":
            self.delivery_step(cmd, "Готую запрошення агенту")
        elif ctype in ("send", "site_send"):
            self.delivery_step(cmd, "Повідомлення в черзі на відправку")
        return cmd

    def dismiss_deletions(self):
        """6.0: прибрати зі списку непідтверджені видалення (людина вирішила не чекати)."""
        with self.lock:
            ids = set(self.deletions)
            self.deletions = {}
            self.commands = [c for c in self.commands if c["id"] not in ids]
            self._save()
            return len(ids)

    def retry_deletions(self):
        with self.lock:
            for cid, c in self.deletions.items():
                c.pop("error", None)
                c.pop("delivered", None)
                c["created"] = now()
                if not any(x["id"] == cid for x in self.commands):
                    self.commands.append(c)
            self._save()
            return len(self.deletions)

    # сумісність зі старим кодом чатів (hub_chats викликає team.ext_command)
    def ext_command(self, ctype, payload=None, chat_id=None, wait=0):
        if ctype == "send":
            text = (payload or {}).get("text") or ""
            return self.enqueue(chat_id, text, source="hub")
        return self.command(ctype, payload, arena_id=chat_id or "")

    def wake(self, arena_id, text):
        """Розбудити агента: коротке повідомлення в його вкладку, коли вона вільна (через чергу)."""
        r = self.rec(arena_id)
        if any(q.get("source") == "wake" for q in r["queue"]):
            return None
        return self.enqueue(arena_id, text, source="wake")

    def wait_result(self, cid, timeout=120):
        """Дочекатися результату команди від розширення (для викликів моделей)."""
        with self.lock:
            self._waits = getattr(self, "_waits", {})
            if cid in self.results:
                return self.results[cid]
            ev = self._waits.setdefault(cid, threading.Event())
        ev.wait(timeout)
        with self.lock:
            self._waits.pop(cid, None)
            return self.results.get(cid)

    def result(self, cid, ok, data=None, error=""):
        with self.lock:
            self.results[cid] = {"ok": bool(ok), "data": data or {}, "error": error, "ts": now()}
            ev = getattr(self, "_waits", {}).get(cid)
            if ev is not None:
                ev.set()
            if len(self.results) > 300:
                for k in list(self.results)[:100]:
                    self.results.pop(k, None)
            cmd = next((c for c in self.commands if c["id"] == cid), None)
            if cmd is not None:
                self.commands.remove(cmd)
            if cid in self.deletions:
                if ok:
                    self.deletions.pop(cid, None)
                else:
                    self.deletions[cid]["error"] = error or "Сайт не підтвердив видалення"
                self._save()
        if cmd and cid in self.deletions and not ok:
            self.log.add("bridge", "Чат видалено локально, але видалення на сайті не підтверджено: " + str(error), "warn")
        if cmd and cmd["type"] == "ws_download":
            payload = cmd.get("payload") or {}
            tid = payload.get("transfer_id")
            aid = cmd.get("arena_id") or payload.get("arena_id") or ""
            r = self.rec(aid, create=False) if aid else None
            c = self._hub_chat(r) if r else None
            data = data or {}
            if tid and c and getattr(self.hub, "activity", None):
                files = payload.get("files") or []
                failed = data.get("failed") or ([] if ok else [error or "Розширення не завершило завантаження"])
                done_files = max(0, int(data.get("done") or 0))
                total_files = len(files)
                status = "failed" if failed and not done_files else "partial" if failed or done_files < total_files else "done"
                total = sum(max(0, int(f.get("size") or 0)) for f in files if isinstance(f, dict))
                self.hub.activity.transfer(c["id"], tid, f"Сховище Arena · {total_files} файлів", "download", status,
                    total, max(0, int(data.get("bytes") or 0)), total_files=total_files, done_files=done_files,
                    detail="сховище-агента", error="\n".join(str(x) for x in failed[:10])[:500])
        if cmd and cmd["type"] == "send":
            aid = cmd["arena_id"]
            r = self.rec(aid, create=False)
            qid = (cmd.get("payload") or {}).get("queue_id")
            if r is not None and qid:
                with self.lock:
                    item = next((q for q in r["queue"] if q["id"] == qid), None)
                    if item and ok:
                        r["queue"].remove(item)
                        r.setdefault("sent", []).append({"id": qid, "text": (item.get("text") or "")[:300], "ts": now(), "source": item["source"]})
                        r["sent"] = r["sent"][-30:]
                        if item.get("hub_msg") and self._hub_chat(r):
                            try:
                                self.hub.chats.mark_delivered(r["hub_chat"], item["hub_msg"], True)
                            except Exception:
                                pass
                    elif item:
                        item["state"] = "queued"
                        item["error"] = error
                self._save()
                self._emit("queue", arena=aid)
        if cmd and cmd["type"] in ("new_agent", "send", "site_send"):
            self._done_cmds = getattr(self, "_done_cmds", {})
            self._done_cmds[cid] = cmd
            if len(self._done_cmds) > 50:
                self._done_cmds.pop(next(iter(self._done_cmds)))
            if ok:
                self.delivery_step(cmd, "Агент отримав повідомлення" if cmd["type"] in ("send", "site_send") else "Чат агента створено — агент підключається", "done", finish=True)
            elif not (data or {}).get("busy"):
                self.delivery_step(cmd, "Не вдалося: " + str(error or "помилка")[:150], "error", finish=False)
        if cmd and cmd["type"] == "new_agent" and (cmd.get("payload") or {}).get("provider"):
            # 6.0: агент на сайті (Qwen / Z.ai) — запамʼятовуємо адресу його чату, щоб будити новими повідомленнями
            ch = getattr(self.hub, "chats", None)
            c = ch.get(cmd["payload"].get("chat")) if ch is not None else None
            if c is not None:
                with ch.lock:
                    sa = c.setdefault("site_agent", {"provider": cmd["payload"]["provider"]})
                    sa["state"] = "ok" if ok else "error"
                    if ok and (data or {}).get("url"):
                        sa["url"] = str(data["url"])
                        c.setdefault("site_chats", [])
                        if sa["url"] not in c["site_chats"]:
                            c["site_chats"].append(sa["url"])
                ch._save()
        if cmd and cmd["type"] == "new_agent" and ok:
            data = data or {}
            if data.get("arena_id") and cmd["payload"].get("code"):
                self.link_code(data["arena_id"], cmd["payload"]["code"])
        self._emit("result", command=cmd["type"] if cmd else "", ok=bool(ok))
        return True

    # ── звіт розширення ─────────────────────────────────────────────────────
    def sync(self, body):
        body = body or {}
        self.last_sync = now()
        self.ext_version = str(body.get("version") or "")
        # стара версія розширення, а на диску вже нова (після оновлення програми) — просимо його перезавантажитись
        if self.ext_version and self.ext_version != EXT_VERSION and getattr(self, "_reload_asked", "") != self.ext_version:
            try:
                mf = os.path.join(self.hub.paths.ext_dir, "manifest.json")
                if json.load(open(mf, encoding="utf-8")).get("version") == EXT_VERSION:
                    self._reload_asked = self.ext_version
                    self.command("reload", {})
                    self.hub.log.add("bridge", f"Розширення {self.ext_version} → {EXT_VERSION}: перезавантажую його, щоб підхопило нову версію")
            except Exception:
                pass
        tabs = [t for t in (body.get("tabs") or []) if isinstance(t, dict) and t.get("arena_id")]
        self.tabs = tabs
        errs = body.get("errors") or []
        if errs:
            self.ext_errors = (self.ext_errors + [str(e)[:300] for e in errs])[-30:]
        by_arena = {}
        with self.lock:
            for t in tabs:
                aid = str(t["arena_id"])
                r = self.rec(aid)
                by_arena[aid] = t
                r["last_seen"] = now()
                r["state"] = "generating" if t.get("generating") else ("error" if t.get("error") else "idle")
                if t.get("title"):
                    r["title"] = str(t["title"])[:140]
                for code in t.get("codes") or []:
                    if CODE_RE.match(str(code)):
                        self.link_code(aid, code)
                if t.get("generating"):
                    c = self._hub_chat(r)
                    if c:
                        c["last_activity_ts"] = now()
                        c.setdefault("arena", {})["state"] = "generating"
                elif self._hub_chat(r):
                    self._hub_chat(r).setdefault("arena", {})["state"] = "idle"
            for s in body.get("sidebar") or []:
                if isinstance(s, dict) and s.get("arena_id"):
                    r = self.rec(s["arena_id"])
                    if s.get("title") and not r.get("title"):
                        r["title"] = str(s["title"])[:140]
                    r["listed"] = True
                    r["kind"] = s.get("kind") or r.get("kind") or "agent"
            for aid, st in (body.get("storage") or {}).items():
                if isinstance(st, dict):
                    r = self.rec(aid)
                    th = st.pop("thumbs", None) or {}
                    if isinstance(th, dict) and th:
                        self.thumbs = getattr(self, "thumbs", {})
                        for k, v in th.items():
                            if isinstance(v, str) and v.startswith("data:image/") and len(v) < 60000:
                                self.thumbs[str(k)] = v
                        if len(self.thumbs) > 600:
                            for k in list(self.thumbs)[:150]:
                                self.thumbs.pop(k, None)
                    st["ts"] = now()
                    r["storage"] = st
                    self._emit("storage", arena=str(aid))
            for aid, steps in (body.get("steps") or {}).items():
                if isinstance(steps, list):
                    self.steps[str(aid)] = {"ts": now(), "items": steps[-80:]}
                    self._emit("steps", arena=str(aid))
            for ev in body.get("events") or []:
                self._on_event(ev)
            self._pump(by_arena)
            cmds = [c for c in self.commands if c["id"] in self.deletions or now() - c["created"] < 600]
            self.commands = cmds
            # 5.3: кожна команда віддається розширенню ОДИН раз (на один запуск розширення).
            # Раніше команду повторювали кожні 30 с — довгий new_agent (до 2 хв) встигав прийти двічі-тричі,
            # і в нові чати arena.ai запрошення вставлялось по 2–3 рази.
            boot = str(body.get("boot") or "")
            out_cmds = []
            for c in cmds:
                if c.get("delivered"):
                    if c.get("boot") == boot or not boot:
                        continue
                    if c["type"] in ("new_agent", "send", "wake", "arena_eval", "arena_vote"):   # розширення перезапустилось посеред дії — не дублюємо
                        continue
                c["delivered"] = now()
                c["boot"] = boot
                out_cmds.append(c)
                if c["type"] in ("new_agent", "send", "site_send"):
                    threading.Thread(target=self.delivery_step, args=(c, "Розширення Chrome взяло завдання"), daemon=True).start()
        llm = getattr(self.hub, "llm", None)
        if llm is not None and (body.get("providers") or body.get("arena_models")):
            try:
                llm.update_status(body.get("providers") or {}, body.get("arena_models"))
            except Exception as e:
                self.ext_errors = (self.ext_errors + [f"providers: {e}"])[-30:]
        self._save()
        cfg = self.hub.config
        sett = dict(self.settings, storage_limit_mb=int(cfg.get("storage_limit_mb") or 128), storage_limit_files=int(cfg.get("storage_limit_files") or 10000))
        return {"ok": True, "version": core.VERSION, "ext_version": EXT_VERSION, "settings": sett,
                "commands": out_cmds, "view": self.view(), "base": self.public_base()}

    def _on_event(self, ev):
        """Події здоровʼя від розширення: stall / error / recovered / dead / reloaded / nudged."""
        if not isinstance(ev, dict) or not ev.get("arena_id"):
            return
        aid, kind = str(ev["arena_id"]), str(ev.get("kind") or "")
        r = self.rec(aid)
        if kind in ("stall", "error"):
            r["health"] = "recovering"
            r["recover"] = {"step": int(ev.get("step") or 1), "since": r.get("recover", {}).get("since") or now(), "reason": kind,
                            "detail": str(ev.get("detail") or "")[:200]}
            self.log.add("bridge", f"{r.get('title') or aid}: {'агент завис' if kind == 'stall' else 'помилка сайту'} — крок відновлення {r['recover']['step']}", "warn")
        elif kind == "recovered":
            r["health"] = "alive"
            r["recover"] = {"step": 0, "since": 0, "reason": ""}
            self.log.add("bridge", f"{r.get('title') or aid}: агент знову працює")
        elif kind == "dead":
            r["recover"]["step"] = 99
            self.mark_chat(aid, "dead", ev.get("detail") or "не відновився після 2 перезавантажень і повідомлень")
        elif kind == "sent":
            pass
        self._emit("health", arena=aid, health=r.get("health"))

    # ── файли з сайту ───────────────────────────────────────────────────────
    def store_upload(self, arena_id, name, stream_write):
        """Зберегти файл, який людина кинула на arena.ai. stream_write(dest_path) пише вміст і повертає розмір."""
        r = self.rec(arena_id) if arena_id else None
        c = self._hub_chat(r) if r else None
        base = os.path.join(c["folder"], "файли-від-власника") if c and c.get("folder") else os.path.join(self.files_dir, arena_id or "без-чату")
        os.makedirs(base, exist_ok=True)
        safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", os.path.basename(name or "file"))[:120] or "file"
        dest = os.path.join(base, safe)
        n = 2
        stem, ext = os.path.splitext(dest)
        while os.path.exists(dest):
            dest = f"{stem} ({n}){ext}"
            n += 1
        size = stream_write(dest)
        fid = "F-" + secrets.token_hex(4)
        rec = {"id": fid, "name": os.path.basename(dest), "path": dest, "size": size, "arena_id": arena_id or "",
               "created": now(), "sig": secrets.token_urlsafe(12)}
        with self.lock:
            self.files[fid] = rec
        self._save()
        self.log.add("bridge", f"Файл із сайту збережено: {rec['name']} ({core.human_size(size)}) → {dest}")
        return rec

    # ── великі файли шматками (розширення шле по ~1 МБ) ──────────────────────
    def _transfer(self, arena_id, tid, name, direction, status, total=0, done=0, detail="", error="",
                  total_files=0, done_files=0, current=""):
        r = self.rec(arena_id, create=False) if arena_id else None
        c = self._hub_chat(r) if r else None
        activity = getattr(self.hub, "activity", None)
        if not c or activity is None:
            return None
        return activity.transfer(c["id"], tid, name, direction, status, total, done,
                                total_files=total_files, done_files=done_files, current=current,
                                detail=detail, error=error)

    def upload_start(self, arena_id, name, size, dest="", batch=None):
        uid = "u-" + secrets.token_hex(6)
        tmp_dir = self.hub.paths.upload_dir
        os.makedirs(tmp_dir, exist_ok=True)
        path = os.path.join(tmp_dir, uid + ".part")
        open(path, "wb").close()
        batch = batch if isinstance(batch, dict) else {}
        batch = {"id": str(batch.get("id") or "")[:100], "name": str(batch.get("name") or "Завантаження зі сховища Arena")[:220],
                 "total": max(0, int(batch.get("total") or 0)), "total_files": max(0, int(batch.get("total_files") or 0)),
                 "done_before": max(0, int(batch.get("done_before") or 0)),
                 "files_before": max(0, int(batch.get("files_before") or 0))}
        record = {"arena_id": arena_id, "name": os.path.basename(str(name or "file"))[:220], "size": max(0, int(size or 0)),
                  "path": path, "got": 0, "ts": now(), "dest": str(dest or "")[:1000], "batch": batch}
        with self.lock:
            self._uploads = getattr(self, "_uploads", {})
            self._uploads[uid] = record
        if batch.get("id"):
            self._transfer(arena_id, batch["id"], batch["name"], "download", "running", batch["total"],
                           batch["done_before"], detail=dest or "", total_files=batch["total_files"],
                           done_files=batch["files_before"], current=record["name"])
        else:
            self._transfer(arena_id, uid, record["name"], "download" if dest else "upload", "running",
                           record["size"], 0, detail=dest or "", current=record["name"])
        return uid

    def upload_chunk(self, uid, data):
        with self.lock:
            u = getattr(self, "_uploads", {}).get(uid)
            if not u:
                raise ValueError("Невідоме завантаження")
            chunk = bytes(data or b"")
            if u["size"] and u["got"] + len(chunk) > u["size"]:
                raise ValueError("Розмір передачі перевищує оголошений")
            with open(u["path"], "ab") as f:
                f.write(chunk)
            u["got"] += len(chunk)
            u["ts"] = now()
            got, total, aid = u["got"], u["size"], u["arena_id"]
            name, dest = u["name"], u.get("dest") or ""
        batch = u.get("batch") or {}
        if batch.get("id"):
            self._transfer(aid, batch["id"], batch["name"], "download", "running", batch["total"],
                           batch["done_before"] + got, detail=dest, total_files=batch["total_files"],
                           done_files=batch["files_before"], current=name)
        else:
            self._transfer(aid, uid, name, "download" if dest else "upload", "running", total, got,
                           detail=dest, current=name)
        return got

    def upload_finish(self, uid):
        with self.lock:
            u = getattr(self, "_uploads", {}).pop(uid, None)
        if not u:
            raise ValueError("Невідоме завантаження")
        try:
            if u.get("size") and u["got"] != u["size"]:
                raise ValueError("Передано не весь файл")
            rec = self._store_workspace_file(u) if u.get("dest") else self.store_upload(
                u["arena_id"], u["name"], lambda dest: (os.replace(u["path"], dest), u["got"])[1])
        except Exception as e:
            try:
                if os.path.exists(u["path"]): os.remove(u["path"])
            except OSError:
                pass
            batch = u.get("batch") or {}
            tid = batch.get("id") or uid
            transfer_name = batch.get("name") or u["name"]
            self._transfer(u["arena_id"], tid, transfer_name, "download" if (u.get("dest") or batch.get("id")) else "upload",
                           "failed" if not batch.get("id") else "running", batch.get("total") or u["size"],
                           (batch.get("done_before") or 0) + u["got"], detail=u.get("dest") or "", error=str(e),
                           total_files=batch.get("total_files") or 0, done_files=batch.get("files_before") or 0,
                           current=u["name"])
            raise
        batch = u.get("batch") or {}
        tid = batch.get("id") or uid
        transfer_name = batch.get("name") or u["name"]
        direction = "download" if (u.get("dest") or batch.get("id")) else "upload"
        self._transfer(u["arena_id"], tid, transfer_name, direction, "running" if batch.get("id") else "done",
                       batch.get("total") or u["size"], (batch.get("done_before") or 0) + u["got"],
                       detail=u.get("dest") or ("файл на Arena.ai" if direction == "upload" else "сховище-агента"), total_files=batch.get("total_files") or 0,
                       done_files=(batch.get("files_before") or 0) + (1 if batch.get("id") else 0), current=u["name"])
        r = self.rec(u["arena_id"], create=False) if u.get("arena_id") else None
        c = self._hub_chat(r) if r else None
        activity = getattr(self.hub, "activity", None)
        if c and activity:
            verb = "Завантажено зі сховища Arena" if u.get("dest") else "Файл передано на Arena.ai"
            activity.add(c["id"], "write", f"{verb}: {u['name']}", u.get("dest") or "передача завершена", pc=True)
        return rec

    def upload_abort(self, uid, reason="Передачу перервано"):
        with self.lock:
            u = getattr(self, "_uploads", {}).pop(uid, None)
        if not u:
            return False
        try:
            if os.path.exists(u["path"]): os.remove(u["path"])
        except OSError:
            pass
        batch = u.get("batch") or {}
        self._transfer(u["arena_id"], batch.get("id") or uid, batch.get("name") or u["name"],
                       "download" if (u.get("dest") or batch.get("id")) else "upload",
                       "running" if batch.get("id") else "failed", batch.get("total") or u["size"],
                       (batch.get("done_before") or 0) + u["got"], detail=u.get("dest") or "",
                       error=str(reason)[:500], total_files=batch.get("total_files") or 0,
                       done_files=batch.get("files_before") or 0, current=u["name"])
        return True

    def storage_dir(self, arena_id):
        r = self.rec(arena_id)
        c = self._hub_chat(r)
        base = c["folder"] if c and c.get("folder") else os.path.join(self.hub.paths.received, "з-сайту", arena_id)
        return os.path.join(base, "сховище-агента")

    def _store_workspace_file(self, u):
        """Файл зі сховища агента arena.ai → <папка чату>/сховище-агента/<шлях як у агента>."""
        rel = str(u["dest"]).replace("\\", "/").lstrip("/")
        parts = [re.sub(r'[<>:"|?*\x00-\x1f]', "_", p) for p in rel.split("/") if p not in ("", ".", "..")]
        root = self.storage_dir(u["arena_id"])
        dest = os.path.join(root, *parts) if parts else os.path.join(root, u["name"])
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        os.replace(u["path"], dest)
        return {"id": "", "name": os.path.basename(dest), "path": dest, "size": u["got"]}

    def register_local_file(self, path, arena_id=""):
        """Файл, що вже лежить на ПК (вкладення з програми) — даємо агенту посилання на завантаження."""
        path = os.path.abspath(path)
        for f in self.files.values():
            if f.get("path") == path:
                return f
        fid = "F-" + secrets.token_hex(4)
        rec = {"id": fid, "name": os.path.basename(path), "path": path, "size": os.path.getsize(path), "arena_id": arena_id,
               "created": now(), "sig": secrets.token_urlsafe(12)}
        with self.lock:
            self.files[fid] = rec
        self._save()
        return rec

    def file_line(self, fid):
        f = self.files.get(fid)
        if not f:
            return ""
        base = self.public_base()
        return (f"📎 Користувач прикріпив файл «{f['name']}» ({core.human_size(f['size'])}). Він лежить на його ПК: {f['path']}\n"
                f"   Завантажити собі: curl -L \"{base}/f/{fid}?s={f['sig']}\" -H \"bypass-tunnel-reminder: true\" -o \"{f['name']}\""
                f"   (або python3 hub.py get {fid})")

    def file_by_sig(self, fid, sig):
        f = self.files.get(fid)
        if not f or not sig or not secrets.compare_digest(str(sig), str(f.get("sig") or "")):
            return None
        if now() - float(f.get("created") or 0) > 7 * 86400:
            return None
        return f

    # ── вигляд для розширення та програми ───────────────────────────────────
    # ── 7.0: хід агента arena.ai — з потоку сайту (tap.js), точно як на сайті ──────────────────
    # live    — поточне повідомлення агента (кроки й текст), поки він працює;
    # sync    — повна розмова (GET /api/chat/<id> на сайті) після кожного ходу;
    # actions — кнопки сайту («Чи було це завдання успішним? Так / Ні / Продовжити роботу», план).
    # Зберігаємо в Agents/providers/arena/history/<id>.json, щоб при поверненні в чат усе було одразу, без завантажень.
    def _mirror_file(self, aid):
        d = os.path.join(self.hub.paths.providers, "arena", "history")
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, re.sub(r"[^A-Za-z0-9_-]", "_", aid) + ".json")

    def mirror(self, aid):
        m = getattr(self, "_mirror", None)
        if m is None:
            m = self._mirror = {}
        if aid not in m:
            try:
                with open(self._mirror_file(aid), "r", encoding="utf-8") as f:
                    msgs = json.load(f).get("messages") or []
            except Exception:
                msgs = []
            m[aid] = {"messages": msgs, "live": None, "running": False, "actions": None, "at": 0}
        return m[aid]

    def arena_event(self, b):
        aid = str(b.get("arena_id") or "").strip()
        kind = str(b.get("type") or "")
        if not aid:
            return {"ok": False}
        for code in b.get("codes") or []:
            if isinstance(code, str) and CODE_RE.fullmatch(code):
                self.link_code(aid, code)
        m = self.mirror(aid)
        now_t = now()
        finished = False
        if kind == "live":
            was = m["running"]
            m["live"], m["running"], m["at"] = b.get("message") or {}, bool(b.get("running")), now_t
            finished = was and not m["running"]
        elif kind == "sync":
            seen = {x.get("id"): x.get("seen") for x in m["messages"]}
            msgs = [dict(x, seen=seen.get(x.get("id")) or now_t) for x in (b.get("messages") or []) if isinstance(x, dict) and x.get("id")]
            ids = {x["id"] for x in msgs}
            m["messages"] = ([x for x in m["messages"] if x.get("id") not in ids and (x.get("seen") or 0) < min([y["seen"] for y in msgs] or [now_t])] + msgs)[-200:]
            if not b.get("running") and m["running"]:
                m["running"], finished = False, True
            try:
                tmp = self._mirror_file(aid) + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump({"arena_id": aid, "updated": stamp(), "messages": m["messages"]}, f, ensure_ascii=False)
                os.replace(tmp, self._mirror_file(aid))
            except Exception as e:
                self.log.add("bridge", f"Хід агента не збережено: {e}", "warn")
        elif kind == "actions":
            m["actions"] = b.get("panel") or None
        elif kind == "idle":
            if m["running"]:
                m["running"], finished = False, True
        r = self.rec(aid, create=False) or {}
        chat = r.get("hub_chat") or ""
        if not chat and getattr(self.hub, "chats", None) is not None:
            c = self.hub.chats.by_arena(aid)
            chat = c["id"] if c else ""
        if kind == "live":
            r["state"] = "generating" if m["running"] else "idle"
        if kind == "actions" and m["actions"] and chat and getattr(self.hub, "chats", None) is not None:
            # 6.5: «Авто» — якщо в чаті ввімкнено, хаб сам натискає «Продовжити роботу»
            try:
                c = self.hub.chats.get(chat) or {}
                opts = [str(o) for o in (m["actions"].get("options") or [])]
                cont = next((o for o in opts if re.search(r"продолж|продовж|continue", o, re.I)), "")
                if c.get("auto_continue") and cont:
                    # 6.5: «Авто» натискає через 5 с — у програмі видно відлік на кнопці; встигнете натиснути інше
                    panel = m["actions"]
                    panel["auto_at"] = now() + 5

                    def fire(panel=panel, aid=aid, cont=cont):
                        mm = self.mirror(aid)
                        if mm.get("actions") is panel:
                            mm["actions"] = None
                            self.command("arena_click", {"label": cont}, arena_id=aid)
                            self.log.add("bridge", f"Авто: натиснуто «{cont}» на arena.ai", "ok")
                            self._emit("arena", arena=aid, chat=chat, event="actions", running=mm["running"], live=None, actions=None)
                    threading.Timer(5.0, fire).start()
            except Exception as e:
                self.log.add("bridge", f"Авто-продовження не спрацювало: {e}", "warn")
        self._emit("arena", arena=aid, chat=chat, event=kind, running=m["running"],
                   live=m["live"] if kind == "live" else None, actions=m["actions"] if kind == "actions" else None)
        if finished and chat:
            self._emit("arena_done", arena=aid, chat=chat)
        return {"ok": True, "chat": chat}

    def arena_view(self, aid):
        m = self.mirror(aid)
        return {"arena_id": aid, "messages": m["messages"][-120:], "live": m["live"], "running": m["running"], "actions": m["actions"]}

    def view(self):
        crew = getattr(self.hub, "crew", None)
        ch = getattr(self.hub, "chats", None)
        out = {}
        for aid, r in self.arena.items():
            item = {k: r.get(k) for k in ("id", "title", "url", "folder", "health", "hidden", "pinned", "state", "hub_chat", "crew_agent",
                                          "last_seen", "custom_title", "kind", "health_reason", "first_seen")}
            item["queue"] = [{k: q.get(k) for k in ("id", "text", "files", "source", "state", "created", "error")} for q in r.get("queue") or []]
            item["recover"] = r.get("recover") or {}
            st = r.get("storage") or {}
            if st:
                item["storage"] = {"files": st.get("files"), "size": st.get("size"), "ts": st.get("ts")}
            item["expect"] = False             # чи чекаємо від агента роботи (для детектора зависань)
            if r.get("hub_chat") and ch is not None:
                c = ch.get(r["hub_chat"])
                if c:
                    try:
                        msgs = ch._load_messages(c["id"])
                        item["expect"] = bool(msgs and msgs[-1].get("sender") == "user") or bool((ch._progress.get(c["id"]) or {}).get("active"))
                    except Exception:
                        pass
                    item["hub"] = {"id": c["id"], "name": c.get("name"), "code": c.get("code"), "unread": int(c.get("unread") or 0),
                                   "created_ts": c.get("created_ts") or r.get("first_seen") or 0, "group": c.get("group") or "",
                                   "progress": (ch._progress.get(c["id"]) or {}).get("text") or "",
                                   "warn_pending": bool(c.get("storage_warn_pending")), "plan_mode": bool(c.get("plan_mode")),
                                   "vision_test": bool(c.get("vision_test")), "vision_ok": bool(c.get("vision_ok")),
                                   "plan": [{"t": s.get("title"), "s": s.get("status")} for s in ((c.get("plan") or {}).get("steps") or [])][:40]}
            if r.get("crew_agent") and crew is not None:
                a = crew.agents.get(r["crew_agent"])
                if a:
                    cur = a.get("current") or {}
                    item["expect"] = bool(cur.get("id"))
                    item["agent"] = {"id": a["id"], "name": a["name"], "role": a.get("role"), "score": a.get("score"), "status": a.get("status"),
                                     "project": a["project"], "current": cur.get("id") or ""}
            out[aid] = item
        return {"arena": out, "folders": list(self.folders), "files": {k: {"name": v["name"], "size": v["size"]} for k, v in list(self.files.items())[-50:]}}

    def status(self):
        alive = now() - self.last_sync < 12
        return {"connected": alive, "last_sync_ago": int(now() - self.last_sync) if self.last_sync else None,
                "version": self.ext_version, "expected": EXT_VERSION, "tabs": len(self.tabs),
                "working": sum(1 for t in self.tabs if t.get("generating")), "errors": self.ext_errors[-5:],
                "queued": sum(len(r.get("queue") or []) for r in self.arena.values()),
                "dead": sum(1 for r in self.arena.values() if r.get("health") == "dead"),
                "pending_deletions": len(self.deletions),
                "deletion_errors": [{"id": c["id"], "error": c["error"]} for c in self.deletions.values() if c.get("error")]}
