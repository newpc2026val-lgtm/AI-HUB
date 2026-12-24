# -*- coding: utf-8 -*-
"""AI Sync Hub 4.19 — потокобезпечний реєстр прямих інтерактивних запитань ШІ до користувача з таймером, режимом очікування/паралельної роботи, подовженням часу та фото-вкладеннями."""
import hashlib
import json
import os
import re
import threading
import time
from datetime import datetime

MAX_ITEMS = 500
DEDUP_TAIL = 240
DEFAULT_TIMEOUT_SEC = 180


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def norm_key(text):
    return hashlib.sha1(re.sub(r"\s+", " ", (text or "").strip().lower()).encode("utf-8", "ignore")).hexdigest()[:12]


class Questions:
    """Потокобезпечний реєстр прямих запитань від ШІ-агентів із таймером, продовженням часу та вкладеннями."""

    def __init__(self, paths, hub=None):
        self.paths = paths
        self.hub = hub
        sfx = f".{paths.profile}" if getattr(paths, "profile", "") else ""
        self.file = os.path.join(paths.agent_data, f"questions{sfx}.json")
        self.lock = threading.RLock()
        self._cond = threading.Condition(self.lock)
        self.items = []
        self.seq = 0
        self.listeners = []
        self._load()

    def _load(self):
        with self.lock:
            if not os.path.isfile(self.file):
                return
            try:
                with open(self.file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                raw = data.get("items") if isinstance(data, dict) else data
                self.items = []
                for it in list(raw or [])[-MAX_ITEMS:]:
                    if isinstance(it, dict):
                        it.setdefault("status", it.get("state") or "open")
                        it.setdefault("state", it["status"])
                        cts = float(it.get("created_ts") or time.time())
                        tsec = int(it.get("timeout_sec") or DEFAULT_TIMEOUT_SEC)
                        it.setdefault("timeout_sec", tsec)
                        it.setdefault("deadline_ts", cts + tsec)
                        it.setdefault("wait_mode", "waiting")
                        it.setdefault("parallel_note", "")
                        self.items.append(it)
                self.seq = int((data.get("seq") if isinstance(data, dict) else 0) or len(self.items))
            except Exception:
                self.items = []

    def _save(self):
        with self.lock:
            os.makedirs(os.path.dirname(self.file), exist_ok=True)
            tmp = self.file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"seq": self.seq, "items": self.items[-MAX_ITEMS:]}, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.file)

    def _emit(self, event, item):
        with self._cond:
            self._cond.notify_all()
        snap = dict(item) if isinstance(item, dict) else item
        for cb in list(self.listeners):
            try:
                cb(event, snap)
            except Exception:
                pass

    def _resolve_chat_ids(self, chat_id):
        cid = str(chat_id or "").strip()
        if not cid:
            return set()
        aliases = {cid}
        ch = getattr(self.hub, "chats", None) if self.hub else None
        if ch is not None:
            try:
                c = ch.get(cid) or ch.by_arena(cid)
                if c:
                    aliases.add(c["id"])
                    ac = ((c.get("arena") or {}).get("chat_id") or "").strip()
                    if ac:
                        aliases.add(ac)
            except Exception:
                pass
        return aliases

    def _chat_title(self, hub_cid, fallback=""):
        ch = getattr(self.hub, "chats", None) if self.hub else None
        if ch is not None and hub_cid:
            c = ch.get(hub_cid)
            if c:
                return c.get("name") or fallback
        return fallback

    def create(self, text, chat_id="", agent_name="", title="", options=None, default_option="",
               source="api", url="", timeout_sec=DEFAULT_TIMEOUT_SEC, wait_mode="waiting", parallel_note=""):
        qtext = str(text or "").strip()
        if not qtext:
            raise ValueError("порожній текст запитання")
        key = norm_key(qtext)
        aliases = self._resolve_chat_ids(chat_id)
        tsec = max(15, min(7200, int(timeout_sec or DEFAULT_TIMEOUT_SEC)))
        wmode = "parallel" if str(wait_mode or "").strip().lower() in ("parallel", "background", "async") else "waiting"
        with self.lock:
            for it in reversed(self.items[-DEDUP_TAIL:]):
                st = it.get("status") or it.get("state")
                if st == "open" and it.get("hash") == key:
                    if not aliases or it.get("chat_id") in aliases or it.get("hub_chat_id") in aliases:
                        return self.public(it)
            self.seq += 1
            hub_cid = next((x for x in aliases if x.startswith("chat-")), str(chat_id or ""))
            norm_opts = []
            for idx, o in enumerate(options or []):
                if isinstance(o, dict):
                    lbl = str(o.get("label") or o.get("text") or o.get("id") or "").strip()
                    oid = str(o.get("id") or f"opt_{idx + 1}")
                else:
                    lbl = str(o).strip()
                    oid = f"opt_{idx + 1}"
                if lbl:
                    norm_opts.append({"id": oid, "label": lbl[:160], "text": lbl[:160]})
            now_t = time.time()
            stamp = now_str()
            item = {
                "id": f"Q-{self.seq}",
                "seq": self.seq,
                "chat_id": str(chat_id or hub_cid),
                "hub_chat_id": hub_cid,
                "kind": "single" if hub_cid else "chat",
                "agent_name": str(agent_name or "")[:80],
                "title": str(title or self._chat_title(hub_cid) or agent_name or "")[:160],
                "text": qtext[:2000],
                "options": norm_opts[:6],
                "default_option": str(default_option or "")[:160],
                "url": str(url or "")[:300],
                "source": source,
                "hash": key,
                "status": "open",
                "state": "open",
                "answer": "",
                "attachments": [],
                "answered_at": "",
                "created": stamp,
                "last_seen": stamp,
                "created_ts": now_t,
                "timeout_sec": tsec,
                "deadline_ts": now_t + tsec,
                "extended_sec": 0,
                "wait_mode": wmode,
                "parallel_note": str(parallel_note or "")[:240],
            }
            self.items.append(item)
            if len(self.items) > MAX_ITEMS:
                del self.items[:len(self.items) - MAX_ITEMS]
            self._save()
        self._emit("created", item)
        return self.public(item)

    def public(self, item):
        if not isinstance(item, dict):
            return None
        d = dict(item)
        d["remaining_sec"] = max(0, int(round(float(d.get("deadline_ts") or 0) - time.time())))
        return d

    def extend_deadline(self, qid, extra_seconds=120):
        add_s = max(15, min(3600, int(extra_seconds or 120)))
        with self.lock:
            target = next((it for it in self.items if it.get("id") == qid), None)
            if not target:
                return None
            base_dl = max(time.time(), float(target.get("deadline_ts") or time.time()))
            target["deadline_ts"] = base_dl + add_s
            target["extended_sec"] = int(target.get("extended_sec") or 0) + add_s
            target["timeout_sec"] = int(target.get("timeout_sec") or DEFAULT_TIMEOUT_SEC) + add_s
            snap = dict(target)
            self._save()
        self._emit("extended", snap)
        return self.public(snap)

    def ingest(self, chat_id, text="", title="", url="", options=None, fingerprint="", kind="api",
               agent_name="", source="api", timeout_sec=DEFAULT_TIMEOUT_SEC, wait_mode="waiting", parallel_note=""):
        if not text:
            return None
        return self.create(
            text, chat_id=chat_id, agent_name=agent_name, title=title, options=options,
            source=kind or source, url=url, timeout_sec=timeout_sec,
            wait_mode=wait_mode, parallel_note=parallel_note,
        )

    def ingest_from_message(self, chat_id, text, agent_name="", source="chat"):
        return []

    def wait_for_answer(self, qid, timeout=30.0):
        req_cap = time.time() + max(0.5, min(600.0, float(timeout or 30.0)))
        with self._cond:
            while True:
                it = next((x for x in self.items if x.get("id") == qid), None)
                if not it:
                    return None
                st = it.get("status") or it.get("state")
                if st != "open":
                    return self.public(it)
                ext_s = int(it.get("extended_sec") or 0)
                cap_dl = req_cap + ext_s
                rem = min(cap_dl, float(it.get("deadline_ts") or cap_dl)) - time.time()
                if rem <= 0 and ext_s == 0:
                    return self.public(it)
                if rem <= 0:
                    return self.public(it)
                self._cond.wait(timeout=min(rem, 2.0))

    def report_from_tabs(self, tabs):
        return {"open": len(self.open_items())}

    def mark_delivered(self, qid, ok, error=""):
        with self.lock:
            it = next((x for x in self.items if x.get("id") == qid), None)
            if not it:
                return None
            it["delivered"] = bool(ok)
            it["delivery_error"] = str(error or "")[:200]
            self._save()
            return self.public(it)

    def all(self, status=None, chat_id=None, limit=100, state=None):
        want = status or state
        if want == "all":
            want = None
        aliases = self._resolve_chat_ids(chat_id) if chat_id else None
        with self.lock:
            out = []
            for it in reversed(self.items):
                st = it.get("status") or it.get("state") or "open"
                if want and st != want:
                    continue
                if aliases and it.get("chat_id") not in aliases and it.get("hub_chat_id") not in aliases:
                    continue
                d = self.public(it)
                d["status"] = st
                d["state"] = st
                out.append(d)
                if len(out) >= int(limit or 100):
                    break
            return out

    def open_items(self, chat_id=None):
        return self.all(status="open", chat_id=chat_id, limit=200)

    def by_chat(self, chat_id, status="open"):
        return self.all(status=status, chat_id=chat_id, limit=50)

    def get(self, qid):
        with self.lock:
            for it in self.items:
                if it.get("id") == qid:
                    return self.public(it)
        return None

    def answer(self, qid, answer_text, by="user", via="hub", agent="", send_to_chat=True, attachments=None):
        ans = str(answer_text or "").strip()
        atts = [f for f in (attachments or []) if f and os.path.isfile(str(f))]
        if not ans and not atts:
            return None, "empty"
        with self.lock:
            target = next((it for it in self.items if it.get("id") == qid), None)
            if not target:
                return None, "not_found"
            if target.get("state") == "answered":
                return self.public(target), "closed"
            target["status"] = "answered"
            target["state"] = "answered"
            target["answer"] = (ans or "(додано фото)")[:2000]
            target["answered_by"] = agent or by
            target["via"] = via
            target["answered_at"] = now_str()
            snap = dict(target)
            self._save()
        sent_msg = None
        if send_to_chat and self.hub is not None:
            ch = getattr(self.hub, "chats", None)
            aliases = self._resolve_chat_ids(snap.get("hub_chat_id") or snap.get("chat_id"))
            hub_cid = next((x for x in aliases if x.startswith("chat-")), None)
            if ch is not None and hub_cid and ch.get(hub_cid):
                try:
                    sent_msg = ch.add_message(hub_cid, ans or "(фото до відповіді)", sender="user", attachments=atts, via="hub")
                except Exception:
                    pass
        if sent_msg and sent_msg.get("attachments"):
            with self.lock:
                target = next((it for it in self.items if it.get("id") == qid), None)
                if target is not None:
                    target["attachments"] = sent_msg.get("attachments") or []
                    snap = dict(target)
                    self._save()
        self._emit("answered", snap)
        return self.public(snap), ""

    def auto_answer(self, qid, agent="", note="", actor="auto", **_):
        item = self.get(qid)
        if not item:
            return None, "not_found"
        chosen = (note or "").strip() or (item.get("default_option") or "").strip()
        if not chosen and item.get("options"):
            opt0 = item["options"][0]
            chosen = opt0.get("label") or opt0.get("text") or ""
        if not chosen:
            chosen = "Дій самостійно за найбільш безпечним і раціональним варіантом."
        who = (agent or actor or "auto").strip()
        return self.answer(qid, chosen, by=who, send_to_chat=True)

    def auto_route(self, qid, agent="", note="", actor="auto", **_):
        return self.auto_answer(qid, agent=agent, note=note, actor=actor)

    def dismiss(self, qid):
        with self.lock:
            target = next((it for it in self.items if it.get("id") == qid), None)
            if not target:
                return None
            target["status"] = "dismissed"
            target["state"] = "dismissed"
            target["answered_at"] = now_str()
            snap = dict(target)
            self._save()
        self._emit("dismissed", snap)
        return self.public(snap)

    def dismiss_for_chat(self, chat_id):
        aliases = self._resolve_chat_ids(chat_id)
        if not aliases:
            return 0
        changed = []
        with self.lock:
            for it in self.items:
                st = it.get("status") or it.get("state")
                if st == "open" and (it.get("chat_id") in aliases or it.get("hub_chat_id") in aliases):
                    it["status"] = "answered"
                    it["state"] = "answered"
                    it["answered_at"] = now_str()
                    changed.append(dict(it))
            if changed:
                self._save()
        for snap in changed:
            self._emit("answered", snap)
        return len(changed)

    def summary(self):
        with self.lock:
            open_list = [it for it in self.items if (it.get("status") or it.get("state")) == "open"]
            ans_n = sum(1 for it in self.items if (it.get("status") or it.get("state")) == "answered")
            chats = sorted({it.get("hub_chat_id") or it.get("chat_id") or "" for it in open_list if (it.get("hub_chat_id") or it.get("chat_id"))})
            return {"open": len(open_list), "answered": ans_n, "total": len(self.items), "chats": chats}
