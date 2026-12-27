"""Live sessions, invitations, activity and diagnostics."""

import json
import os
import hub_storage as storage
import re
import secrets
import threading
import time
import uuid
from collections import deque
from datetime import datetime

from fastapi import Request

import hub_core as core


# Activity and invitations
# ──────────────────────────────────────────────────────────────────────
MODES = {"direct": "Direct", "battle": "Battle", "side-by-side": "Side by Side", "site": "Інша ШІ"}
SITE_NAMES = {"deepseek": "DeepSeek", "qwen": "Qwen", "zai": "Z.ai · GLM", "aistudio": "Google AI Studio", "google": "Google AI Mode"}
MODALITIES = {"chat": "Текст", "search": "Пошук", "image": "Зображення", "video": "Відео", "webdev": "Вебкод"}
ACCESS_MODES = {
    "readonly": {"title": "Лише читання", "approval_mode": "all", "features": {"shell_access": False, "file_creation": False, "pip_install": False}},
    "ask": {"title": "Питати про все", "approval_mode": "all", "features": {"shell_access": True, "file_creation": True, "pip_install": False}},
    "safe": {"title": "Питати про небезпечне", "approval_mode": "dangerous", "features": {"shell_access": True, "file_creation": True, "pip_install": True}},
    "full": {"title": "Повна автономія", "approval_mode": "off", "features": {"shell_access": True, "file_creation": True, "pip_install": True}},
}


def now():
    return time.time()


def stamp(ts=None):
    return datetime.fromtimestamp(ts or now()).strftime("%Y-%m-%d %H:%M:%S")


def uuid7():
    ms = int(now() * 1000)
    rnd = secrets.token_bytes(10)
    b = ms.to_bytes(6, "big") + bytes([0x70 | (rnd[0] & 0x0F), rnd[1], 0x80 | (rnd[2] & 0x3F)]) + rnd[3:10]
    return str(uuid.UUID(bytes=b))


def safe_name(s, n=60):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(s or "")).strip()[:n] or "чат"


# ── дії агента в межах одного запиту ────────────────────────────────────────
class Activity:
    """Кроки поточного запиту: те, що агент робить на ПК (команди, файли) — для показу поруч із кроками сайту."""

    def __init__(self, hub):
        self.hub = hub
        self.items = {}       # key (chat id або crew:<agent>) -> [step]
        self.transfers = {}   # chat id -> останні файли/передачі з їхнім станом
        self._transfer_saved = 0.0
        self._transfer_emitted = {}
        self.lock = threading.RLock()
        self.transfer_path = os.path.join(hub.paths.agent_data, "transfer-history.json")
        try:
            with open(self.transfer_path, encoding="utf-8") as f:
                raw = storage.remap(hub.paths, json.load(f))
            if isinstance(raw, dict):
                self.transfers = {str(k): [x for x in v[-100:] if isinstance(x, dict)]
                                  for k, v in raw.items() if isinstance(v, list)}
        except Exception:
            self.transfers = {}

    def _save_transfers_locked(self):
        try:
            os.makedirs(os.path.dirname(self.transfer_path), exist_ok=True)
            tmp = self.transfer_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(storage.remap(self.hub.paths, self.transfers, exporting=True), f, ensure_ascii=False)
            os.replace(tmp, self.transfer_path)
            self._transfer_saved = time.monotonic()
        except Exception:
            pass

    def transfer(self, key, tid, name, direction="download", status="queued", total=0, done=0,
                 total_files=0, done_files=0, current="", detail="", error=""):
        """Upsert one transfer so uploads and downloads share one durable per-chat list."""
        if not key or not tid:
            return None
        ts = now()
        terminal = status in ("done", "partial", "failed", "cancelled")
        with self.lock:
            lst = self.transfers.setdefault(str(key), [])
            item = next((x for x in lst if x.get("id") == str(tid)), None)
            if item is None:
                item = {"id": str(tid), "created": ts}
                lst.append(item)
            item.update({"name": str(name or "Файл")[:220], "direction": str(direction or "download")[:20],
                         "status": str(status or "queued")[:20], "total": max(0, int(total or 0)),
                         "done": max(0, int(done or 0)), "total_files": max(0, int(total_files or 0)),
                         "done_files": max(0, int(done_files or 0)), "current": str(current or "")[:220],
                         "detail": str(detail or "")[:300], "error": str(error or "")[:500], "updated": ts})
            self.transfers[str(key)] = lst[-100:]
            monot = time.monotonic()
            last_emit = self._transfer_emitted.get(str(tid), 0.0)
            should_emit = terminal or monot - last_emit >= 0.35
            should_save = terminal or monot - self._transfer_saved >= 1.5
            snapshot = dict(item)
            if should_save:
                self._save_transfers_locked()
            if should_emit:
                self._transfer_emitted[str(tid)] = monot
        if should_emit:
            cb = getattr(self.hub, "broadcast", None)
            if cb:
                cb("transfer", {"chat": str(key), "item": snapshot})
        return snapshot

    def transfer_list(self, key):
        with self.lock:
            return [dict(x) for x in reversed(self.transfers.get(str(key)) or [])]

    def add(self, key, kind, title, detail="", pc=True, status="done"):
        if not key:
            return
        with self.lock:
            lst = self.items.setdefault(key, [])
            lst.append({"ts": now(), "kind": kind, "title": str(title)[:220], "detail": str(detail)[:2000], "pc": pc, "status": status})
            self.items[key] = lst[-150:]
        cb = getattr(self.hub, "broadcast", None)
        if cb:
            cb("activity", {"key": key, "kind": kind, "title": str(title)[:220], "pc": pc})

    def since(self, key, ts):
        with self.lock:
            return [dict(s) for s in self.items.get(key) or [] if s["ts"] >= ts - 1]


# ── живий потік зі сторінок ─────────────────────────────────────────────────
class Live:
    def __init__(self, hub):
        self.hub = hub
        self.arena = {}       # arena_id -> {text, thinking, generating, steps, ts}
        self.sessions = {}    # hub chat id (локальний агент) -> {text, provider, ts}
        self.step_ts = {}     # arena_id -> {ключ кроку: перший раз побачено}
        self.lock = threading.RLock()

    def put_arena(self, aid, d):
        aid = str(aid)
        with self.lock:
            prev = self.arena.get(aid) or {}
            seen = self.step_ts.setdefault(aid, {})
            steps = []
            for i, s in enumerate((d.get("steps") or [])[-80:]):
                if not isinstance(s, dict):
                    continue
                k = f"{i}:{s.get('title', '')[:60]}"
                ts = seen.setdefault(k, now())
                steps.append({"title": str(s.get("title") or "")[:220], "kind": s.get("kind") or "tool", "status": s.get("status") or "done",
                              "detail": str(s.get("detail") or "")[:1500], "ts": ts, "pc": False})
            if len(seen) > 400:
                self.step_ts[aid] = dict(list(seen.items())[-200:])
            rec = {"text": str(d.get("text") or "")[-20000:], "thinking": str(d.get("thinking") or "")[-8000:],
                   "generating": bool(d.get("generating")), "steps": steps, "ts": now(), "turn": d.get("turn") or prev.get("turn")}
            self.arena[aid] = rec
        return rec

    def new_turn(self, aid):
        with self.lock:
            self.step_ts.pop(str(aid), None)
            self.arena.pop(str(aid), None)

    def put_session(self, cid, d):
        with self.lock:
            previous = self.sessions.get(cid) or {}
            rec = {"text": str(d.get("text") if "text" in d else previous.get("text") or "")[-20000:], "thinking": str(d.get("thinking") if "thinking" in d else previous.get("thinking") or "")[-8000:],
                   "phase": str(d.get("phase") or previous.get("phase") or "")[:160],
                   "diagnostics": {k: v for k, v in (d.get("diagnostics") or previous.get("diagnostics") or {}).items() if k in ("answers", "previous", "stop", "input_length") and isinstance(v, (int, bool))},
                   "provider": d.get("provider") or "", "generating": not d.get("done"), "ts": now()}
            self.sessions[cid] = rec
        return rec


# ── додаткові чати arena.ai (Battle / Side by Side / Direct) ────────────────
class SideChats:
    def __init__(self, hub, broadcast):
        self.hub = hub
        self.broadcast = broadcast
        self.lock = threading.RLock()
        self.file = os.path.join(hub.paths.agent_data, "side_chats.json")
        self.items = {}
        try:
            with open(self.file, encoding="utf-8") as f:
                self.items = storage.remap(hub.paths, json.load(f).get("items") or {})
        except Exception:
            self.items = {}
        for s in self.items.values():          # після перезапуску незавершені відповіді — вже не живі
            for t in s.get("turns") or []:
                for side in ("a", "b"):
                    p = t.get(side)
                    if p and p.get("status") == "streaming":
                        p["status"] = "error" if not p.get("text") else "done"

    def _save(self):
        with self.lock:
            try:
                tmp = self.file + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump({"items": storage.remap(self.hub.paths, self.items, exporting=True)}, f, ensure_ascii=False, indent=1)
                os.replace(tmp, self.file)
            except Exception:
                pass

    def _emit(self, s, kind="update"):
        self.broadcast("side", {"kind": kind, "sid": s["id"], "chat": s.get("chat"), "item": self.public(s)})

    def public(self, s):
        return dict(s)

    def for_chat(self, cid, archived=None):
        out = [self.public(s) for s in self.items.values() if s.get("chat") == cid and (archived is None or bool(s.get("archived")) == archived)]
        return sorted(out, key=lambda x: -float(x.get("updated_ts") or 0))

    def model_name(self, mid):
        llm = getattr(self.hub, "llm", None)
        m = next((x for x in (llm.arena_models if llm else []) if x.get("id") == mid), None)
        return (m or {}).get("name") or mid or ""

    def model_org(self, mid):
        llm = getattr(self.hub, "llm", None)
        m = next((x for x in (llm.arena_models if llm else []) if x.get("id") == mid), None)
        return (m or {}).get("org") or ""

    def folder(self, s):
        c = self.hub.chats.get(s.get("chat")) if s.get("chat") else None
        base = (c or {}).get("folder") or os.path.join(self.hub.paths.received, "арена")
        if s.get("mode") == "site":      # 6.0: розмови з іншими ШІ — в окремій папці всередині папки агента
            pname = SITE_NAMES.get(s.get("provider"), s.get("provider") or "ШІ")
            d = os.path.join(base, "розмови-з-ШІ", safe_name(pname + " · " + (s.get("title") or s["id"]), 60) + " · " + s["id"])
            os.makedirs(d, exist_ok=True)
            return d
        d = os.path.join(base, "арена", safe_name(s.get("title") or s["id"], 50) + " · " + s["id"])
        os.makedirs(d, exist_ok=True)
        return d

    def create_site(self, cid, provider, model, prompt, opts=None, by="user"):
        """6.0: розмова з іншою ШІ (DeepSeek, Qwen, Z.ai, AI Studio, Google AI Mode) прямо з чату агента."""
        if provider not in SITE_NAMES:
            raise ValueError("Невідомий сайт ШІ")
        sid = "S-" + secrets.token_hex(3)
        title = " ".join(str(prompt or "").split()[:8])[:80] or SITE_NAMES[provider]
        s = {"id": sid, "chat": cid, "mode": "site", "modality": "chat", "provider": provider, "model_a": model or "", "model_b": "",
             "name_a": (model or SITE_NAMES[provider]), "name_b": "", "org_a": "", "org_b": "", "opts": opts or {},
             "session": sid, "title": title, "by": by, "created": stamp(), "created_ts": now(), "updated_ts": now(),
             "archived": False, "turns": [], "vote": "", "revealed": {}, "urls": []}
        with self.lock:
            self.items[sid] = s
        self.send(sid, prompt, first=True)
        return s

    def _site_turn(self, s, turn, first):
        llm = getattr(self.hub, "llm", None)
        p = turn["a"]
        try:
            if llm is None:
                raise ValueError("Моделі недоступні")
            meta = {"stream_session": s["id"]}
            text = llm.call(s["provider"], turn["prompt"], s.get("model_a") or "", session=s["id"], new_session=first, timeout=300,
                            meta=meta, opts=s.get("opts") or {})
            with self.lock:
                p["text"] = text
                p["status"] = "done"
                u = meta.get("chat_url") or ""
                if u and u not in s.setdefault("urls", []):
                    s["urls"].append(u)
                s["updated_ts"] = now()
        except Exception as e:
            with self.lock:
                p["error"] = str(e)[:400]
                p["status"] = "error"
        self._save()
        self._write_md(s)
        self._emit(s)

    def stream_site(self, sid, b):
        s = self.items.get(sid)
        if not s or not s["turns"]:
            return
        p = s["turns"][-1]["a"]
        if p.get("status") != "streaming":
            return
        with self.lock:
            if b.get("text"):
                p["text"] = str(b["text"])[:200000]
            if b.get("thinking"):
                p["reasoning"] = str(b["thinking"])[:60000]
            p["phase"] = str(b.get("phase") or "")[:160]
        self._emit(s, "stream")

    def create(self, cid, mode, modality, model_a, model_b, prompt, by="user"):
        mode = mode if mode in MODES and mode != "site" else "direct"
        modality = modality if modality in MODALITIES else "chat"
        if mode == "battle":
            model_a = model_b = ""
        if mode == "direct":
            model_b = ""
        if mode in ("direct", "side-by-side") and not model_a:
            raise ValueError("Виберіть модель")
        if mode == "side-by-side" and not model_b:
            raise ValueError("Для Side by Side потрібні дві моделі")
        sid = "S-" + secrets.token_hex(3)
        title = " ".join(str(prompt or "").split()[:8])[:80] or MODES[mode]
        s = {"id": sid, "chat": cid, "mode": mode, "modality": modality, "model_a": model_a, "model_b": model_b,
             "name_a": self.model_name(model_a) if model_a else "", "name_b": self.model_name(model_b) if model_b else "",
             "org_a": self.model_org(model_a), "org_b": self.model_org(model_b),
             "session": uuid7(), "title": title, "by": by, "created": stamp(), "created_ts": now(), "updated_ts": now(),
             "archived": False, "turns": [], "vote": "", "revealed": {}}
        with self.lock:
            self.items[sid] = s
        self.send(sid, prompt, first=True)
        # на сайті цей чат лягає в папку основного чату (секція AI Sync Hub у бічній панелі)
        try:
            c = self.hub.chats.get(cid)
            br = self.hub.bridge
            if c and br is not None:
                aid = (c.get("arena") or {}).get("chat_id") or ""
                folder = ((br.rec(aid, create=False) or {}).get("folder") if aid else "") or ("Хаб · " + str(c.get("name") or "")[:40])
                br.organize(s["session"], folder=folder, title=f"{MODES[mode]} · {title}"[:110])
        except Exception:
            pass
        return s

    def send(self, sid, prompt, first=False):
        s = self.items.get(sid)
        if not s:
            raise ValueError("Чат не знайдено")
        prompt = str(prompt or "").strip()
        if not prompt:
            raise ValueError("Порожній запит")
        br = self.hub.bridge
        if br is None or not br.status().get("connected"):
            raise ValueError("Розширення Chrome не підключене — відкрийте Chrome з розширенням AI Sync Hub.")
        if s.get("mode") == "site":
            if s["turns"] and (s["turns"][-1].get("a") or {}).get("status") == "streaming":
                raise ValueError("Ця ШІ ще відповідає — зачекайте")
            turn = {"n": len(s["turns"]) + 1, "prompt": prompt[:20000], "ts": now(),
                    "a": {"text": "", "reasoning": "", "media": [], "files": [], "status": "streaming", "error": ""}, "b": None}
            with self.lock:
                first = first or not s["turns"]
                s["turns"].append(turn)
                s["updated_ts"] = now()
            self._save()
            threading.Thread(target=self._site_turn, args=(s, turn, first), daemon=True, name="side-site").start()
            self._emit(s)
            return s
        turn = {"n": len(s["turns"]) + 1, "prompt": prompt[:20000], "ts": now(), "user_id": uuid7(), "a_id": uuid7(),
                "b_id": uuid7(),
                "a": {"text": "", "reasoning": "", "media": [], "files": [], "status": "streaming", "error": ""},
                "b": {"text": "", "reasoning": "", "media": [], "files": [], "status": "streaming", "error": ""} if s["mode"] != "direct" else None}
        with self.lock:
            first = first or not s["turns"]
            s["turns"].append(turn)
            s["updated_ts"] = now()
            s["vote"] = "" if s["mode"] == "battle" and len(s["turns"]) > 1 and not s.get("revealed") else s.get("vote", "")
        self._save()
        br.command("arena_eval", {"sid": sid, "first": first, "session": s["session"], "mode": s["mode"], "modality": s["modality"],
                                  "model_a": s["model_a"], "model_b": s["model_b"], "prompt": turn["prompt"],
                                  "user_id": turn["user_id"], "a_id": turn["a_id"], "b_id": turn["b_id"], "turn": turn["n"]})
        self._emit(s)
        return s

    def stream(self, b):
        """Шматки відповіді від розширення: {sid, turn, a:{text, reasoning, media, done, error}, b:{…}}."""
        s = self.items.get(str(b.get("sid") or ""))
        if not s:
            return None
        try:
            n = int(b.get("turn") or len(s["turns"]))
        except Exception:
            n = len(s["turns"])
        t = next((x for x in s["turns"] if x["n"] == n), None)
        if not t:
            return None
        finished = []
        with self.lock:
            for side in ("a", "b"):
                part = b.get(side)
                if not isinstance(part, dict) or not t.get(side):
                    continue
                p = t[side]
                if "text" in part:
                    p["text"] = str(part.get("text") or "")[:200000]
                if "reasoning" in part:
                    p["reasoning"] = str(part.get("reasoning") or "")[:60000]
                for u in part.get("media") or []:
                    if isinstance(u, str) and u.startswith("http") and u not in p["media"]:
                        p["media"].append(u)
                if part.get("error"):
                    p["error"] = str(part["error"])[:400]
                    p["status"] = "error"
                elif part.get("done") and p["status"] == "streaming":
                    p["status"] = "done"
                    finished.append((side, p))
            if b.get("revealed"):
                s["revealed"] = b["revealed"]
            s["updated_ts"] = now()
        if finished:
            self._save()
            for side, p in finished:
                if p["media"]:
                    threading.Thread(target=self._download, args=(s, t, side), daemon=True).start()
                self._write_md(s)
        self._emit(s, "stream")
        return s

    def _download(self, s, t, side):
        p = t[side]
        d = self.folder(s)
        try:
            import requests
        except Exception:
            return
        for i, u in enumerate(list(p["media"])):
            aid = s.get("chat") or ""
            tid = f"side-{s.get('id','')}-{t.get('n',0)}-{side}-{i}"
            name = f"{t.get('n',0):02d}-{side}-{i + 1}"
            activity = getattr(self.hub, "activity", None)
            try:
                r = requests.get(u, timeout=120, stream=True)
                if not r.ok:
                    if aid and activity:
                        activity.transfer(aid, tid, name, "download", "failed", error=f"HTTP {r.status_code}", detail="додаткова модель")
                    continue
                ct = r.headers.get("content-type", "")
                ext = ".mp4" if "video" in ct else ".webp" if "webp" in ct else ".jpg" if "jpeg" in ct else ".png" if "png" in ct else os.path.splitext(u.split("?")[0])[1][:6] or ".bin"
                fp = os.path.join(d, name + ext)
                fname = os.path.basename(fp)
                try: total = max(0, int(r.headers.get("content-length") or 0))
                except (TypeError, ValueError): total = 0
                if aid and activity:
                    activity.transfer(aid, tid, fname, "download", "running", total, 0, current=fname, detail="додаткова модель")
                written = 0
                with open(fp, "wb") as f:
                    for ch in r.iter_content(1 << 16):
                        if ch:
                            f.write(ch); written += len(ch)
                            if aid and activity:
                                activity.transfer(aid, tid, fname, "download", "running", total, written, current=fname, detail="додаткова модель")
                with self.lock:
                    p["files"].append({"name": fname, "path": fp, "url": u})
                if aid and activity:
                    activity.transfer(aid, tid, fname, "download", "done", written or total, written, detail="додаткова модель")
            except Exception as e:
                if aid and activity:
                    activity.transfer(aid, tid, name, "download", "failed", error=str(e), detail="додаткова модель")
                continue
        self._save()
        self._emit(s)

    def _write_md(self, s):
        try:
            d = self.folder(s)
            head = SITE_NAMES.get(s.get("provider"), "") if s.get("mode") == "site" else MODES.get(s["mode"], "")
            lines = [f"# {head} · {s['title']}", "", f"Режим: {MODALITIES.get(s['modality'], s['modality'])} · створено {s['created']}", ""]
            na = s.get("name_a") or (s.get("revealed") or {}).get("a") or "Модель A"
            nb = s.get("name_b") or (s.get("revealed") or {}).get("b") or "Модель B"
            for t in s["turns"]:
                lines += [f"## Запит {t['n']}", "", t["prompt"], ""]
                for side, nm in (("a", na), ("b", nb)):
                    p = t.get(side)
                    if p:
                        lines += [f"### {nm}", "", p.get("text") or p.get("error") or "—", ""]
            with open(os.path.join(d, "чат.md"), "w", encoding="utf-8") as f:
                f.write("\n".join(lines))
        except Exception:
            pass

    def vote(self, sid, value):
        s = self.items.get(sid)
        if not s or s["mode"] == "direct":
            raise ValueError("Голосувати можна лише в Battle / Side by Side")
        if value not in ("model_a", "model_b", "tie", "both_bad"):
            raise ValueError("Невідомий голос")
        t = s["turns"][-1] if s["turns"] else None
        if not t:
            raise ValueError("Немає відповіді")
        with self.lock:
            s["vote"] = value
        self._save()
        self.hub.bridge.command("arena_vote", {"sid": sid, "session": s["session"], "value": value, "a_id": t["a_id"], "b_id": t["b_id"],
                                               "turn": t["n"]})
        self._emit(s)
        return s

    def archive(self, sid, on=True):
        s = self.items.get(sid)
        if not s:
            raise ValueError("Чат не знайдено")
        with self.lock:
            s["archived"] = bool(on)
        self._save()
        try:
            if s.get("mode") != "site":
                self.hub.bridge.command("arena_session", {"action": "archive" if on else "unarchive", "session": s["session"]})
        except Exception:
            pass
        self._emit(s)
        return s

    def delete(self, sid, on_site=True):
        with self.lock:
            s = self.items.pop(sid, None)
        if not s:
            return False
        self._save()
        if on_site:
            try:
                if s.get("mode") == "site":
                    self.hub.bridge.command("prov_delete", {"provider": s.get("provider"), "session": s["id"], "urls": s.get("urls") or []})
                else:
                    self.hub.bridge.command("arena_session", {"action": "delete", "session": s["session"]})
            except Exception:
                pass
        self.broadcast("side", {"kind": "deleted", "sid": sid, "chat": s.get("chat")})
        return True

    def delete_for_chat(self, cid):
        for sid in [k for k, v in self.items.items() if v.get("chat") == cid]:
            self.delete(sid)


# ── рівень доступу й промт доступу ──────────────────────────────────────────
def access_mode(hub):
    cfg = hub.config
    feats = cfg.get("features") or {}
    if feats.get("shell_access") is False and feats.get("file_creation") is False:
        return "readonly"
    am = cfg.get("approval_mode") or "dangerous"
    return {"all": "ask", "off": "full"}.get(am, "safe")


def set_access_mode(hub, mode):
    m = ACCESS_MODES.get(mode)
    if not m:
        raise ValueError("Невідомий режим")
    feats = dict(hub.config.get("features") or {})
    feats.update(m["features"])
    hub.config.set("features", feats)
    hub.config.set("approval_mode", m["approval_mode"])
    hub.log.add("system", f"Доступ ШІ до ПК: {m['title']}")
    return mode


def directory_urls(hub):
    out = []
    for k in ("bin_id",):
        try:
            b = (hub.config.get(k) or "").strip()
        except Exception:
            b = ""
        if b:
            out.append("https://extendsclass.com/api/json-storage/bin/" + b)
    return out


def access_label(hub):
    try:
        m = access_mode(hub)
    except Exception:
        m = "safe"
    return {"ask": "Питати про все", "safe": "Питати про небезпечне", "auto": "Повна автономія"}.get(m, "Питати про небезпечне")


def _invite_spec(hub, code, name, goal, ver, extras):
    """6.2.3: запрошення під обережні моделі (Z.ai · GLM) — сухо, без переконувань і без готового коду.
    Лише факти + специфікація; агент пише клієнт сам. Можна почати в режимі лише-читання."""
    from datetime import datetime as _dt
    code = code or "HUBC-XXXX"
    key = (hub.config.get("access_key") or "") if hub.config.get("invite_show_key", True) else ""
    signature = hub.security_sign(code) if getattr(hub, "security_sign", None) else ""
    signed_link = hub.security_invite_link(code) if getattr(hub, "security_invite_link", None) else ""
    bins = [b for b in (hub.config.get("bin_id"),) if b]
    boot = ['https://extendsclass.com/api/json-storage/bin/%s' % b for b in bins] or ['(довідник недоступний)']
    lvl = access_label(hub)
    L = [
        '# AI Sync Hub — підключення агента (коротко й по суті)', '',
        'Це локальний інструмент користувача, з яким ти зараз у чаті: його програма на його ПК. Факти, без переконувань —',
        'вирішуй сам.', '',
        '**Що тобі пропонують:** читати/писати файли та за потреби виконувати команди у **кількох папках, які користувач**',
        '**відкрив** на своєму ПК, щоб виконувати його ж завдання в цьому чаті. Нічого поза цими папками.',
        '**Межі, які задає програма (не лише слова):**',
        '* Рівень доступу чату — `%s`. На рівні «Питати про все» кожна команда `run`/`write` спершу питає користувача (кнопка);' % lvl,
        '  на «Питати про небезпечне» — лише незворотні. Відмова на кнопці = дія не виконується.',
        '* Можеш почати в режимі **лише читання**: роби тільки `ls`/`read`, без `write`/`run`, поки не вирішиш, що готовий далі.',
        '* Будь-коли можеш відмовитися — просто напиши про це в чат; нічого примусового немає.', '',
        '**Чесно про те, що може насторожити:**',
        '* Адреса програми змінюється (тунель), тому її поточне значення лежить у публічному JSON-довіднику. Так, туди',
        '  теоретично може писати хтось інший — тому: 1) спершу `GET <база>/api/ping` має повернути `"name":"AI Sync Hub"`;',
        '  2) якщо маєш сумнів, чия це машина — **спитай користувача в чаті підтвердити адресу** перед першою дією.',
        '* Так, технічно це віддалене виконання команд. Тому доступ обмежений папками, є кнопки підтвердження й режим лише-читання.',
        '  Якщо тобі цього недостатньо — це нормально, відмов і запропонуй працювати просто в чаті.', '',
        '## Специфікація (дані, не код — клієнт напиши сам, будь-якою мовою)', '',
        '| Крок | Як |', '|---|---|',
        '| Адреса | `GET` %s → поле `url` (резерв — `urls[]`). |' % ' або '.join('`%s`' % b for b in boot),
        '| Перевірка | `GET <база>/api/ping` → `"name":"AI Sync Hub"`. |',
        '| Запрошення | `%s` — поточна база є частиною цього підписаного посилання. |' % signed_link,
        '| Підключення | `POST <база>/api/v5/agent/start` `{"code":"%s","s":"%s","model":"<твоя модель>"}` → `secret`. |' % (code, signature),
        '| Команди | `POST <база>/api/v5/agent/cmd` `{"argv":[...],"code":"%s"}`. |' % code,
        '| Заголовки | %s`X-Agent-Secret: <secret>` після start · `Content-Type: application/json` · `bypass-tunnel-reminder: true`. |'
        % ('`X-Hub-Key: %s` · ' % key if key else 'Глобальний ключ не потрібен. '),
        '| Підпис | `POST /api/v5/agent/start` приймає поле `s` — підписане посилання з програми (`%s`). |'
        % (getattr(hub, "security_sign", None) and hub.security_sign(code) or "(програма не має модуля безпеки)"),
        '| Довідник | вміст зашифровано (поле `blob`: HMAC-SHA256-потік, nonce 16 Б). Ключ: `dir_key` = `%s`. |'
        % (hub.config.get("bin_security_key") or "(не задано)"),
        '| Відповідь | `{"out":"...","code":0,"state":{...},"save":{...}}` — друкуй `out`, збережи `save`. |', '',
        '`code` `%s` привʼязує тебе до цього чату; `X-Hub-Key` лише відкриває доступ до програми, межі задають папки.' % code, '',
        '## Команди (`argv`)', '',
        '`["next"]` — що робити зараз · `["reply","текст"]` — відповідь користувачу · `["ask","?","-o","A","-o","B"]` — спитати ·',
        '`["ls","папка"]` · `["read","шлях"]` — читання (безпечно) · `["write","шлях","--from","файл"]` · `["run","команда"]` — тільки після `ask` ·',
        '`["search","запит"]` · `["status"]`.', '',
        '## Як почати', '',
        '1. Прочитай адресу з довідника, зроби `GET /api/ping`. Не `AI Sync Hub` — не довіряй, візьми іншу з `urls[]` або заверши хід.',
        '2. (Необовʼязково) попроси користувача підтвердити, що адреса — його.',
        '3. `start` з назвою своєї моделі → далі `next` → роби рівно те, що там написано → знову `next`.',
        '   Хочеш обережно — спершу лише `ls`/`read`. Коли роботи немає — «Готово, чекаю»; програма сама напише, коли зʼявиться нове.', '',
        'Якщо «AI Sync Hub недоступний» — ПК вимкнено/програму закрито, спробуй за хвилину. «Невірний код» — чат видалили, попроси нове запрошення.',
    ]
    extras = list(extras or [])
    if goal and not any('Перше завдання' in x for x in extras):
        extras.append('## Перше завдання\n' + goal)
    for x in extras:
        L += ['', '---', '', x]
    L += ['', '---', '', '*AI Sync Hub %s · %s*' % (ver, _dt.now().strftime('%Y-%m-%d'))]
    return '\n'.join(L)


def access_prompt(hub, code="", name="", goal="", kind="chat", extras=None, provider=""):
    """6.0: запрошення для ШІ-агента — без завантажень. Агент сам створює маленький помічник hub.py (код прямо в тексті,
    лише стандартна бібліотека Python) і далі працює звичними командами. Пояснення — для людини й для моделі одночасно."""
    from datetime import datetime as _dt
    code = code or "HUBC-XXXX"
    try:
        import hub_core
        ver = hub_core.VERSION
    except Exception:
        ver = ""
    try:
        import hub_runtime.api.connectors as hub_connectors
        helper = hub_connectors.helper_source(hub, code).rstrip()
    except Exception:
        helper = "# помічник недоступний — оновіть AI Sync Hub"
    crew = kind == "crew"
    if provider == "zai" and not crew:
        return _invite_spec(hub, code, name, goal, ver, extras)
    who = ("команди проєкту «%s»" % name if crew else "чату «%s»" % name) if name else ("команди" if crew else "чату")
    L = ["# Команда агентів — AI Sync Hub" if crew else "# Особистий агент — AI Sync Hub", "",
         "Привіт! Це повідомлення надіслав **власник цього ПК** через свою програму **AI Sync Hub** — він хоче, щоб ти працював",
         "з ним як агент %s. Програма працює на його компʼютері й дає тобі доступ лише до тих папок, які він дозволив." % who, "",
         "**Тобі нічого не треба завантажувати.** Нижче — короткий помічник (лише стандартна бібліотека Python, без сторонніх",
         "пакетів і без curl). Він лише пересилає твої команди програмі через інтернет і повертає відповідь. Перевір його — він короткий.", "",
         "## Крок 1 — створи файл `hub.py`", "",
         "Збережи цей код у файл `hub.py` у своїй робочій папці (будь-яким способом: редактор, `cat > hub.py <<'PY' … PY`, Python):", "",
         "```python", helper, "```", "",
         "## Крок 2 — підключись (один раз)", "", "```bash",
         'python3 hub.py start --model "<назва твоєї моделі>"', "```", "",
         "## Крок 3 — працюй", "",
         "Роль і задачі видає хаб; здавай результат на перевірку через `done`." if crew else
         "Ти особисто виконуєш запити користувача в цьому чаті: досліджуєш, вносиш зміни, перевіряєш результат і відповідаєш через `reply`.",
         "Головне правило: **`python3 hub.py next` → зроби рівно те, що там написано → знову `next`.**",
         "Хаб сам каже, що робити: відповісти людині, виконати задачу, пройти тест, перевірити чужу роботу або чекати." if crew else
         "Хаб сам каже, що робити: відповісти людині, виконати задачу, пройти тест зору або чекати.",
         "Коли роботи немає — заверши хід коротким «Готово, чекаю». Програма сама напише в цей чат, коли зʼявиться нове.", "",
         "## Команди", "", "| Команда | Що робить |", "|---|---|",
         "| `next` | що робити зараз (чекає до ~45 с) |",
         *(["| `say \"текст\" [--to Імʼя]` | повідомлення команді |",
            "| `done \"підсумок\" --files a,b [--test \"як перевірити\"]` | здати задачу на перевірку |",
            "| `review pass\\|fail \"що перевірив\"` | рецензія на видану хабом задачу |",
            "| `task \"назва\" --desc \"опис\" --files a,b` · `finish \"підсумок\"` | задачі й завершення проєкту за роллю |"] if crew else
           ["| `reply \"текст\"` або `reply --file відповідь.md [--attach файл]` | одна повна відповідь користувачу |",
            "| `reply --to 12 \"текст\"` | відповідь на конкретне повідомлення `[#12]` |"]),
         "| `progress \"що роблю\" 40` | прогрес у програмі (людина бачить, що ти робиш) |",
         "| `ask \"питання\" -o \"Варіант 1\" -o \"Варіант 2\"` | спитати людину з кнопками |",
         "| `ls [папка]` · `read <шлях> [--out файл]` · `write <шлях> --from файл` | файли на ПК людини |",
         "| `run \"команда\" [--timeout 120] [--shell powershell]` | команда на ПК (Windows) через чергу |",
         "| `get F-xxxx [--out файл]` · `send <файл>` | файл від людини / файл людині |",
         "| `plan plan.json` | лідер подає план задач команди |" if crew else
         "| `plan plan.json` · `step N start\\|done` | твій план роботи й виконані кроки |",
         "| `search \"запит\"` · `ask-ai \"питання\" --provider deepseek\\|qwen\\|zai\\|aistudio\\|arena` | пошук Google · спитати іншу ШІ |",
         "| `status` | хто я і що роблю |", "",
         "Шляхи на ПК: `src/app.js` — у першій дозволеній папці; `назва_папки:src/app.js` — у конкретній.",
         "Файли від людини лежать у папці чату `вкладені/` (01_, 02_ … в порядку додавання).", "",
         "## Правила", "",
         "* Працюй лише в дозволених папках. Не керуй мишкою, клавіатурою чи вікнами й не роби знімків екрана без прямого дозволу.",
         "* Перед незворотною дією (видалення, форматування, `drop`) — спершу `ask`. Видаляй лише в кошик.",
         "* Не запускай важкі чи нескінченні процеси і не крути `next` у циклі — після відповіді заверши хід.",
         "* Однакові команди хаб не виконує двічі — не повторюй їх «про всяк випадок».",
         "* Пиши українською, коротко й по суті.", "",
         "## Якщо щось не так", "", "| Що бачиш | Що робити |", "|---|---|",
         "| «AI Sync Hub недоступний» | ПК вимкнений або програма закрита — спробуй за хвилину, потім заверши хід |",
         "| «Невірний код запрошення» | чат видалили в програмі — попроси в людини нове запрошення |",
         "| «Немає X-Agent-Secret» | спершу виконай `python3 hub.py start` |", "",
         "<details><summary>Як це влаштовано (для допитливих)</summary>", "",
         "Програма публікує свою поточну адресу (тунель змінює її) у сталий JSON-довідник; помічник читає звідти адресу,",
         "перевіряє її і надсилає команду на `POST /api/v5/agent/cmd` із ключем `X-Hub-Key`. Код цього %s — `%s`." % ("проєкту" if crew else "чату", code),
         "Без помічника можна напряму: `POST /api/v5/agent/start` → `secret`, далі `X-Agent-Secret` до `/api/v5/agent/*`.", "",
         "</details>"]
    extras = list(extras or [])
    if goal and not any("Перше завдання" in x for x in extras):
        extras.append("## Перше завдання\n" + goal)
    for x in extras:
        L += ["", "---", "", x]
    L += ["", "---", "", "*AI Sync Hub %s · %s*" % (ver, _dt.now().strftime("%Y-%m-%d"))]
    return "\n".join(L)


# ── реєстрація маршрутів ────────────────────────────────────────────────────
def register_activity(app, hub, ctx, who, err, body_of, broadcast):
    # Нові запрошення більше ніколи не містять глобальний ключ.
    try:
        if hub.config.get("invite_show_key", True):
            hub.config.set("invite_show_key", False)
    except Exception:
        pass
    chats, bridge = hub.chats, hub.bridge
    hub.broadcast = broadcast
    act = Activity(hub)
    live = Live(hub)
    from hub_optional_runtime import public, DisabledSide
    side = DisabledSide() if public(hub) else SideChats(hub, broadcast)
    hub.activity, hub.live, hub.side = act, live, side

    def agent_key(kind, obj):
        return obj["id"] if kind == "chat" else "crew:" + obj["id"]
    hub.agent_key = agent_key

    # видалення чату → видалити й на сайтах (arena.ai, додаткові чати, сесії локального агента)
    orig_delete = chats.delete

    def delete(cid, remove_files=True):
        c = chats.get(cid)
        if c:
            try:
                purge_sites_for_chat(c)
            except Exception as e:
                hub.log.add("bridge", f"Видалення на сайтах: {e}", "warn")
        return orig_delete(cid, remove_files)
    chats.delete = delete
    chats._orig_delete = orig_delete

    def purge_sites_for_chat(c):
        if public(hub):
            la = getattr(hub, "localagent", None)
            if la is not None:
                la.stop(c["id"])
            return
        aid = (c.get("arena") or {}).get("chat_id") or ""
        if aid and bridge is not None:
            bridge.command("arena_session", {"action": "archive", "session": aid, "arena_id": aid})
            with bridge.lock:
                bridge.arena.pop(aid, None)
            bridge._save()
        side.delete_for_chat(c["id"])
        la = getattr(hub, "localagent", None)
        if la is not None:
            la.stop(c["id"])
            s = la.runs.get(c["id"]) or {}
            urls = list(dict.fromkeys((c.get("site_chats") or []) + (s.get("site_chats") or [])))
            provider = (c.get("engine") or {}).get("provider")
            if provider == "arena":
                for url in urls:
                    import re
                    m = re.search(r"https://arena\.ai/c/([\w-]+)", url)
                    if m:
                        bridge.command("arena_session", {"action": "delete", "session": m[1]})
            elif provider and provider != "arena-agent":
                bridge.command("prov_delete", {"provider": provider, "session": c["id"], "urls": urls})
    hub.purge_sites_for_chat = purge_sites_for_chat

    # файли від людини: агенту arena.ai — список пронумерованих файлів у папці чату (вкладені/)
    def build_wake_payload(c, pending_msgs):
        parts, last_id = [], 0
        for m in pending_msgs:
            last_id = int(m.get("id") or last_id)
            parts.append(m.get("text") or "")
            files = [a.get("stored") or a.get("path") or "" for a in m.get("attachments") or []]
            files = [f for f in files if f and os.path.isfile(f)]
            if files:
                lines = [f"📎 Користувач надав {len(files)} файл(и) на перегляд — вони в папці чату на ПК (вкладені/):"]
                for f in files:
                    rel = os.path.relpath(f, c.get("folder") or os.path.dirname(f)).replace(os.sep, "/")
                    lines.append(f"   • {rel} ({os.path.getsize(f) // 1024} КБ) — собі: python3 hub.py read \"чат:{rel}\" --out \"{os.path.basename(f)}\"")
                parts.append("⟦hub-files⟧" + "\n".join(lines) + "⟦/hub-files⟧")
        joined = "\n\n".join(p for p in parts if p)
        return (f"{joined}\n\n⟦hub⟧ Повідомлення #{last_id} з програми AI Sync Hub. "
                f"Коли зробиш — відповідь: python3 hub.py reply --file відповідь.md (або python3 hub.py next, щоб побачити все нове).⟦/hub⟧")[:20000]
    chats._build_wake_payload = build_wake_payload

    # новий запит людини → нові кроки
    def on_chat(p):
        p = p or {}
        m = p.get("message") or {}
        if p.get("event") == "message" and p.get("is_new") and m.get("sender") == "user":
            c = chats.get(p.get("chat"))
            aid = ((c or {}).get("arena") or {}).get("chat_id")
            if aid:
                live.new_turn(aid)
            # 6.0: агент на сайті (Qwen / Z.ai) — будимо його в його ж чаті на сайті
            sa = (c or {}).get("site_agent") or {}
            if not public(hub) and sa.get("url") and m.get("via") not in ("launch", "hub-test") and bridge is not None:
                txt = ("Нове повідомлення від користувача в AI Sync Hub (#%s). Виконай `python3 hub.py next` — там текст і що робити." % m.get("id"))
                bridge.command("site_send", {"provider": sa.get("provider"), "url": sa["url"], "text": txt, "chat": c["id"]})
            with act.lock:
                act.items.pop(p.get("chat"), None)
    chats.on_change(on_chat)

    # ── живий потік ────────────────────────────────────────────────────────
    @app.post("/api/ext2/live")
    async def ext_live(request: Request):
        b = await body_of(request)
        if b.get("arena_id"):
            aid = str(b["arena_id"])
            rec = live.put_arena(aid, b)
            r = bridge.rec(aid, create=False) or {}
            ev = {"arena_id": aid, "chat": r.get("hub_chat") or "", "agent": r.get("crew_agent") or "", **rec}
            if r.get("crew_agent") and hub.crew is not None:
                a = hub.crew.agents.get(r["crew_agent"]) or {}
                ev["project"] = a.get("project") or ""
                ev["agent_name"] = a.get("name") or ""
            broadcast("live", ev)
        elif b.get("session"):
            cid = str(b["session"])
            if cid in side.items:
                side.stream_site(cid, b)
            elif chats.get(cid):
                rec = live.put_session(cid, b)
                broadcast("live", {"chat": cid, "session": True, **rec})
        return {"ok": True}

    def turn_since(c):
        msgs = chats.messages(c["id"])
        lu = next((m for m in reversed(msgs) if m.get("sender") == "user"), None)
        return float((lu or {}).get("ts") or 0)

    @app.get("/api/v5/chats/{cid}/transfers")
    def chat_transfers(cid: str):
        if not hub.chats.get(cid):
            err(404, "Чат не знайдено")
        return {"items": act.transfer_list(cid)}

    @app.get("/api/v5/chats/{cid}/turn")
    def chat_turn(cid: str):
        c = chats.get(cid)
        if not c:
            err(404, "Чат не знайдено")
        since = turn_since(c)
        aid = (c.get("arena") or {}).get("chat_id") or ""
        lv = dict(live.arena.get(aid) or {}) if aid else {}
        steps = list(lv.get("steps") or [])
        la = getattr(hub, "localagent", None)
        if la is not None and la.runs.get(cid):
            for s in la.steps(cid).get("items") or []:
                if float(s.get("ts") or 0) >= since - 1 and s.get("k") != "user":
                    pc = s.get("k") in ("tool",) and str(s.get("t") or "").split(" ")[0] in ("ls", "read", "write", "run")
                    steps.append({"title": s.get("t"), "kind": {"think": "think", "error": "error"}.get(s.get("k"), "tool"), "detail": s.get("d") or "",
                                  "status": "fail" if s.get("k") == "error" else "done", "ts": s.get("ts"), "pc": pc})
            lsv = live.sessions.get(cid)
            if lsv and lsv["ts"] >= since:
                lv = {**lsv}
        steps += act.since(cid, since)
        steps.sort(key=lambda x: float(x.get("ts") or 0))
        if lv and float(lv.get("ts") or 0) < since:
            lv = {}
        return {"since": since, "steps": steps[-120:], "live": lv}

    # ── додаткові чати arena.ai ────────────────────────────────────────────
    def side_call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except ValueError as e:
            err(400, str(e))

    @app.get("/api/v5/chats/{cid}/side")
    def side_list(cid: str):
        return {"items": side.for_chat(cid), "modes": MODES, "modalities": MODALITIES}

    @app.post("/api/v5/chats/{cid}/side")
    async def side_create(cid: str, request: Request):
        if not chats.get(cid):
            err(404, "Чат не знайдено")
        b = await body_of(request)
        if b.get("provider") and b.get("provider") not in ("arena", "arena-agent"):
            s = side_call(side.create_site, cid, b.get("provider"), b.get("model") or "", b.get("prompt"), b.get("opts") or {})
        else:
            s = side_call(side.create, cid, b.get("mode"), b.get("modality"), b.get("model_a") or "", b.get("model_b") or "", b.get("prompt"))
        return {"ok": True, "item": s}

    @app.post("/api/v5/side/{sid}/send")
    async def side_send(sid: str, request: Request):
        b = await body_of(request)
        return {"ok": True, "item": side_call(side.send, sid, b.get("prompt"))}

    @app.post("/api/v5/side/{sid}/vote")
    async def side_vote(sid: str, request: Request):
        b = await body_of(request)
        return {"ok": True, "item": side_call(side.vote, sid, b.get("value"))}

    @app.post("/api/v5/side/{sid}/archive")
    async def side_archive(sid: str, request: Request):
        b = await body_of(request)
        return {"ok": True, "item": side_call(side.archive, sid, b.get("on", True))}

    @app.delete("/api/v5/side/{sid}")
    def side_delete(sid: str):
        return {"ok": side.delete(sid)}

    @app.post("/api/v5/side/{sid}/open")
    def side_open(sid: str):
        s = side.items.get(sid)
        if not s:
            err(404, "Чат не знайдено")
        d = side.folder(s)
        try:
            if os.name == "nt":
                os.startfile(d)
        except Exception:
            pass
        return {"ok": True, "path": d}

    @app.post("/api/ext2/side")
    async def ext_side(request: Request):
        b = await body_of(request)
        side.stream(b)
        return {"ok": True}

    # агент може сам спитати модель arena.ai — чат зʼявиться в програмі
    @app.post("/api/v5/agent/arena")
    async def agent_arena(request: Request):
        kind, obj = who(request)
        if kind != "chat":
            err(400, "Для чатів")
        b = await body_of(request)
        mid = str(b.get("model") or "")
        llm = hub.llm
        if mid and not any(m["id"] == mid for m in llm.arena_models):
            m = next((m for m in llm.arena_models if m["name"].lower() == mid.lower()), None) or \
                next((m for m in llm.arena_models if mid.lower() in m["name"].lower()), None)
            if not m:
                err(404, f"Модель «{mid}» не знайдено. Приклади: " + ", ".join(m["name"] for m in llm.arena_models[:12]))
            mid = m["id"]
        if not mid:
            mid = (llm.arena_models[0]["id"] if llm.arena_models else "")
        s = side_call(side.create, obj["id"], b.get("mode") or "direct", b.get("modality") or "chat", mid, b.get("model_b") or "", b.get("prompt"), by="agent")
        act.add(obj["id"], "tool", f"Спитав {s['name_a'] or 'модель'} (arena.ai)", b.get("prompt") or "", pc=False)
        deadline = now() + int(b.get("timeout") or 240)
        while now() < deadline:
            await __import__("asyncio").sleep(1.5)
            t = s["turns"][-1]
            if t["a"]["status"] != "streaming":
                break
        t = s["turns"][-1]
        files = "\n".join(f"  збережено: {f['path']}" for f in t["a"].get("files") or [])
        media = "\n".join(f"  {u}" for u in t["a"].get("media") or [])
        say = (f"[{s['id']}] {s['name_a']}:\n{t['a']['text'] or t['a']['error'] or '(без тексту)'}"
               + (f"\nМедіа:\n{media}" if media else "") + (f"\n{files}" if files else "")
               + f"\n(Чат видно користувачу в програмі. Архівувати: python3 hub.py arena-archive {s['id']})")
        return {"say": say}

    @app.post("/api/v5/agent/arena-archive")
    async def agent_arena_archive(request: Request):
        kind, obj = who(request)
        b = await body_of(request)
        s = side.items.get(str(b.get("sid") or ""))
        if not s or s.get("chat") != obj.get("id"):
            err(404, "Такого додаткового чату немає")
        side.archive(s["id"], True)
        return {"say": f"Чат {s['id']} архівовано."}

    # ── доступ ─────────────────────────────────────────────────────────────
    @app.get("/api/v5/access")
    def access_get():
        return {"mode": access_mode(hub), "modes": {k: v["title"] for k, v in ACCESS_MODES.items()}}

    @app.post("/api/v5/access")
    async def access_set(request: Request):
        b = await body_of(request)
        try:
            return {"ok": True, "mode": set_access_mode(hub, str(b.get("mode") or ""))}
        except ValueError as e:
            err(400, str(e))

    @app.get("/api/v5/access-prompt")
    def access_prompt_get(chat: str = "", project: str = ""):
        if chat:
            c = chats.get(chat)
            if not c:
                err(404, "Чат не знайдено")
            return {"text": access_prompt(hub, c["code"], c.get("name") or "", c.get("goal") or ""), "code": c["code"]}
        if project and hub.crew is not None:
            p = hub.crew.projects.get(project)
            if not p:
                err(404, "Проєкт не знайдено")
            return {"text": access_prompt(hub, p["code"], p["name"], kind="crew"), "code": p["code"]}
        return {"text": access_prompt(hub), "code": ""}

    try:
        import hub_runtime.services.changes as hub_changes
        hub_changes.register(app, hub, err, broadcast)
    except Exception as e:
        hub.log.add("system", f"«Зміни файлів» недоступні: {e}", "warn")
    # Rebuilt is portable: launching it must never rewrite existing Windows shortcuts.
    return {"activity": act, "live": live, "side": side}


# Diagnostics
# ──────────────────────────────────────────────────────────────────────
def _short(v, n=160):
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n] + "…"


class Diag:
    def __init__(self, hub, broadcast=None):
        self.hub = hub
        self.ring = deque(maxlen=4000)
        self.lock = threading.Lock()
        self.broadcast = broadcast
        self.dir = getattr(hub.paths, "logs", os.path.join(hub.paths.data, "logs"))
        self.seq = 0
        if storage.diagnostics():
            self._load_today()

    def _file(self, day=None):
        return os.path.join(self.dir, f"diag-{day or datetime.now().strftime('%Y-%m-%d')}.jsonl")

    def _load_today(self):
        try:
            with open(self._file(), encoding="utf-8") as f:
                for ln in f.readlines()[-1500:]:
                    try:
                        self.ring.append(json.loads(ln))
                    except Exception:
                        pass
            self.seq = max([r.get("n", 0) for r in self.ring] + [0])
        except FileNotFoundError:
            pass

    def add(self, src, msg, lvl="info", **data):
        with self.lock:
            self.seq += 1
            rec = {"n": self.seq, "ts": time.time(), "t": datetime.now().strftime("%H:%M:%S.%f")[:-3], "src": src, "lvl": lvl, "msg": str(msg)[:500]}
            data = {k: v for k, v in data.items() if v not in (None, "", [], {})}
            if data:
                rec["data"] = json.loads(json.dumps(data, ensure_ascii=False, default=str)[:4000]) if len(json.dumps(data, ensure_ascii=False, default=str)) < 4000 else {"_": _short(data, 3900)}
            self.ring.append(rec)
            storage.record(self._file(), rec)
        if self.broadcast:
            try:
                self.broadcast("diag", rec)
            except Exception:
                pass
        return rec

    def recent(self, since=0, limit=600, src="", q=""):
        with self.lock:
            items = [r for r in self.ring if r.get("n", 0) > since]
        if src:
            items = [r for r in items if r.get("src") in src.split(",")]
        if q:
            ql = q.lower()
            items = [r for r in items if ql in json.dumps(r, ensure_ascii=False).lower()]
        return items[-limit:]

    def prune(self, keep_days=3):
        if storage.diagnostics():
            storage.prune(self.dir, storage.DIAG_FILES, ttl=keep_days * 86400, budget=3 * 1024 * 1024)


CMD_SUMMARY = {
    "new_agent": lambda p: f"новий чат агента arena.ai (код {p.get('code')}, текст {len(p.get('text') or '')} симв., файлів {len(p.get('files') or [])})",
    "send": lambda p: f"надіслати в чат arena.ai {p.get('arena_id', '')[:8]}… ({len(p.get('text') or '')} симв.)",
    "wake": lambda p: "розбудити агента",
    "llm": lambda p: f"запит до {p.get('provider')} {('· ' + str(p.get('model'))[:30]) if p.get('model') else ''} ({len(p.get('prompt') or '')} симв., таймаут {p.get('timeout')} с)",
    "prov_options": lambda p: f"прочитати функції сайту {p.get('provider')}{' (повна перевірка)' if p.get('full') else ''}",
    "arena_eval": lambda p: f"arena.ai {p.get('mode')} · {p.get('modality')}",
}


def register_diagnostics(app, hub, ctx, who, err, body_of, broadcast):
    diag = Diag(hub, broadcast)
    hub.diag = diag
    diag.prune()
    bridge = getattr(hub, "bridge", None)
    chats = getattr(hub, "chats", None)
    llm = getattr(hub, "llm", None)
    diag.add("hub", f"Програма запущена · версія {getattr(__import__('hub_core'), 'VERSION', '?')}", "ok")

    # ── команди розширенню і їх результати ────────────────────────────────────
    from hub_optional_runtime import DisabledBridge
    # DisabledBridge is an intentionally inert public-core facade, not an
    # installed browser integration. Keep diagnostic endpoints available, but
    # never wrap real bridge operations or start its watcher for this facade.
    if bridge is not None and not isinstance(bridge, DisabledBridge):
        orig_command, orig_result, orig_sync = bridge.command, bridge.result, bridge.sync
        started = {}

        def command(ctype, payload=None, arena_id="", chat_id=None):
            cmd = orig_command(ctype, payload, arena_id=arena_id, chat_id=chat_id)
            started[cmd["id"]] = time.time()
            p = payload or {}
            try:
                summary = CMD_SUMMARY.get(ctype, lambda _p: _short({k: v for k, v in _p.items() if k not in ("text", "prompt", "images", "files")}, 120))(p)
            except Exception:
                summary = ""
            diag.add("hub", f"→ розширенню: {ctype} {summary}".strip(), "info", cmd=cmd["id"], arena=cmd.get("arena_id") or None)
            if not bridge.status().get("connected"):
                diag.add("hub", "⚠ розширення зараз не підключене — команда чекатиме, доки Chrome із розширенням зʼявиться", "warn", cmd=cmd["id"])
            return cmd
        bridge.command = command

        def result(cid, ok, data=None, error=""):
            cmd = next((c for c in bridge.commands if c["id"] == cid), None)
            dur = max(0.0, time.time() - started.pop(cid, time.time()))
            typ = cmd["type"] if cmd else "?"
            extra = {}
            if isinstance(data, dict):
                for k in ("arena_id", "tab_id", "chat_url"):
                    if data.get(k):
                        extra[k] = data[k]
                if data.get("text"):
                    extra["answer"] = _short(data["text"], 200)
            diag.add("hub", f"← {typ}: {'готово' if ok else 'ПОМИЛКА'} за {dur:.1f} с" + (f" — {error}" if error else ""), "ok" if ok else "error", cmd=cid, **extra)
            res = orig_result(cid, ok, data, error)
            # 5.8: невдалий запуск агента не мовчить — людина бачить причину в самому чаті
            if False and cmd and typ == "new_agent" and not ok and chats is not None:   # 6.5: помилку видно в кроках розширення (з кнопкою «Спробувати ще раз»)
                try:
                    c = chats.by_code((cmd.get("payload") or {}).get("code") or "")
                    if c:
                        site = {"qwen": "Qwen", "zai": "Z.ai"}.get((cmd.get("payload") or {}).get("provider") or "", "arena.ai")
                        chats.add_message(c["id"], f"⚠️ Не вдалося запустити агента на {site}: {error or 'невідома помилка'}.\n\n"
                                          "Якщо агент усе ж підключиться — він з'явиться в цьому чаті сам. Інакше надішліть повідомлення ще раз.",
                                          "ai", via="hub", agent_name="AI Sync Hub")
                        chats.set_progress(c["id"], "", None, active=False)
                except Exception as e:
                    diag.add("hub", f"Не вдалося показати помилку в чаті: {e}", "warn")
            return res
        bridge.result = result

        state = {"boot": "", "version": "", "tabs": None, "connected": False, "errs": 0}

        def sync(body):
            body = body or {}
            boot, ver = str(body.get("boot") or ""), str(body.get("version") or "")
            if boot and boot != state["boot"]:
                diag.add("ext", f"Розширення {ver} підключилось (запуск {boot[:8]})", "ok")
                state["boot"] = boot
            tabs = [t for t in (body.get("tabs") or []) if isinstance(t, dict)]
            sig = sorted((str(t.get("arena_id"))[:8], "gen" if t.get("generating") else "err" if t.get("error") else "idle") for t in tabs)
            if sig != state["tabs"]:
                diag.add("ext", f"Вкладки arena.ai з чатами: {len(tabs)}" + (" · " + ", ".join(f"{a}…:{s}" for a, s in sig) if sig else ""), "info")
                state["tabs"] = sig
            for e in body.get("errors") or []:
                diag.add("ext", f"Помилка розширення: {e}", "error")
            for ev in body.get("events") or []:
                if isinstance(ev, dict):
                    diag.add("ext", f"Подія вкладки {str(ev.get('arena_id'))[:8]}…: {ev.get('kind')} {ev.get('detail') or ''}".strip(), "warn" if ev.get("kind") in ("stall", "error", "dead") else "info")
            out = orig_sync(body)
            n = len(out.get("commands") or [])
            if n:
                diag.add("hub", f"Розширення забрало команд: {n} — " + ", ".join(c["type"] for c in out["commands"]), "info")
            return out
        bridge.sync = sync

        # сторож: розширення пропало / повернулось
        def watch():
            while True:
                time.sleep(5)
                try:
                    c = bool(bridge.status().get("connected"))
                    if c != state["connected"]:
                        state["connected"] = c
                        diag.add("ext", "Розширення на звʼязку" if c else "Розширення не відповідає понад 12 с (Chrome закрито, сон ПК або помилка розширення)", "ok" if c else "warn")
                    stuck = [x for x in bridge.commands if not x.get("delivered") and time.time() - x["created"] > 30]
                    for x in stuck:
                        if not x.get("_diag_stuck"):
                            x["_diag_stuck"] = True
                            diag.add("hub", f"Команда {x['type']} ({x['id']}) чекає понад 30 с — розширення її ще не забрало", "warn", cmd=x["id"])
                    slow = [x for x in bridge.commands if x.get("delivered") and time.time() - x["delivered"] > 180 and x["type"] not in ("llm", "arena_eval", "prov_options")]
                    for x in slow:
                        if not x.get("_diag_slow"):
                            x["_diag_slow"] = True
                            diag.add("hub", f"Команда {x['type']} ({x['id']}) виконується понад 3 хв без результату", "warn", cmd=x["id"])
                except Exception:
                    pass
        threading.Thread(target=watch, daemon=True).start()

    # ── повідомлення чатів і підключення агентів ──────────────────────────────
    if chats is not None:
        orig_add, orig_bind = chats.add_message, chats.bind

        def add_message(cid, text, sender="user", *a, **k):
            m = orig_add(cid, text, sender, *a, **k)
            c = chats.get(cid) or {}
            who_ = {"user": "людина", "ai": "ШІ", "agent": "агент", "system": "система"}.get(sender, sender)
            diag.add("chat", f"«{_short(c.get('name') or cid, 40)}» · {who_}: {_short(text, 140)}", "info", chat=cid, via=k.get("via"))
            return m
        chats.add_message = add_message

        def bind(code, agent_name=""):
            c = orig_bind(code, agent_name)
            diag.add("agent", f"Агент «{agent_name or '?'}» підключився до чату «{_short(c.get('name'), 40)}» ({code})", "ok", chat=c.get("id"))
            return c
        chats.bind = bind

    # ── виклики моделей сайтів ────────────────────────────────────────────────
    if llm is not None:
        orig_call = llm.call

        def call(provider, prompt, *a, **k):
            t0 = time.time()
            diag.add("model", f"{provider}: запит ({len(str(prompt))} симв.)", "info", model=(a[0] if a else k.get("model")) or None)
            try:
                text = orig_call(provider, prompt, *a, **k)
                diag.add("model", f"{provider}: відповідь за {time.time() - t0:.1f} с ({len(text)} симв.)", "ok", answer=_short(text, 160))
                return text
            except Exception as e:
                diag.add("model", f"{provider}: ПОМИЛКА за {time.time() - t0:.1f} с — {e}", "error")
                raise
        llm.call = call

    # ── запити агентів (/api/v5/agent/*, /cli) ────────────────────────────────
    @app.middleware("http")
    async def agent_trace(request: Request, call_next):
        path = request.url.path
        if not (path.startswith("/api/v5/agent/") or path == "/cli"):
            return await call_next(request)
        t0 = time.time()
        sec = request.headers.get("x-agent-secret") or ""
        who_ = ""
        if sec and chats is not None:
            try:
                c = chats.by_token(sec)
                who_ = f"чат «{_short(c['name'], 30)}»" if c else ""
            except Exception:
                pass
        try:
            resp = await call_next(request)
        except Exception as e:
            diag.add("agent", f"{request.method} {path} — збій: {e}", "error")
            raise
        verb = path.rsplit("/", 1)[-1]
        if verb == "next" and resp.status_code == 200 and time.time() - t0 > 20:
            return resp           # довге очікування next — не засмічуємо журнал
        diag.add("agent", f"{verb} {request.method} → {resp.status_code} за {time.time() - t0:.1f} с" + (f" · {who_}" if who_ else "") +
                 (f" · код {request.query_params.get('code')}" if path == "/cli" else ""), "ok" if resp.status_code < 400 else "warn")
        return resp

    # ── журнал від розширення ─────────────────────────────────────────────────
    @app.post("/api/ext2/log")
    async def ext_log(request: Request):
        b = await body_of(request)
        n = 0
        for e in (b.get("events") or [])[:300]:
            if not isinstance(e, dict):
                continue
            data = e.get("data") if isinstance(e.get("data"), dict) else {}
            if e.get("where"):
                data["where"] = str(e["where"])[:40]
            diag.add("ext", str(e.get("msg") or "")[:500], str(e.get("lvl") or "info")[:8], **data)
            n += 1
        return {"ok": True, "n": n}

    @app.get("/api/v5/diag")
    def diag_get(since: int = 0, limit: int = 600, src: str = "", q: str = ""):
        snap = {}
        if bridge is not None:
            st = bridge.status()
            snap = {"extension": st, "pending_commands": [{"id": c["id"], "type": c["type"], "age": int(time.time() - c["created"]),
                                                           "delivered": bool(c.get("delivered"))} for c in bridge.commands][-30:],
                    "arena_tabs": [{"arena_id": t.get("arena_id"), "generating": bool(t.get("generating")), "error": t.get("error") or ""} for t in bridge.tabs][:30]}
        return {"events": diag.recent(since, limit, src, q), "snapshot": snap, "file": diag._file()}

    # Session-only emoji cache. Do not persist network responses or failed requests.
    import re as _re
    import urllib.request
    from collections import OrderedDict
    from fastapi.responses import Response
    emo_cache = OrderedDict()
    emo_lock = threading.Lock()
    emo_miss = {}

    def emoji_candidates(st, code):
        parts = code.split("-")
        no_fe = "-".join(x for x in parts if x != "fe0f")
        if st == "apple":
            base = "https://cdn.jsdelivr.net/npm/emoji-datasource-apple@16.0.0/img/apple/64/"
            c = [code, no_fe]
            if len(parts) == 1:
                c.append(code + "-fe0f")
            out = [(base + x + ".png", "png") for x in dict.fromkeys(c) if x]
            # 5.9: якого емодзі немає в наборі iPhone — беремо Google Noto (повертається під тією ж адресою)
            return out + emoji_candidates("google", code)
        if st == "google":
            u = no_fe.replace("-", "_")
            base = f"https://fonts.gstatic.com/s/e/notoemoji/latest/{u}/"
            return [(base + "512.webp", "webp"), (base + "emoji.svg", "svg")]
        return []

    @app.get("/api/v5/emoji/{st}/{code}")
    def emoji_img(st: str, code: str):
        if st not in ("apple", "google") or not _re.fullmatch(r"[0-9a-f]{2,6}(-[0-9a-f]{2,6}){0,9}", code):
            err(404, "Немає такого емодзі")
        key = (st, code)
        with emo_lock:
            if key in emo_cache:
                emo_cache.move_to_end(key)
                return emo_cache[key]
        if time.time() - emo_miss.get(st + code, 0) < 3600:
            err(404, "Емодзі недоступне")
        for url, ext in emoji_candidates(st, code):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 AI-Sync-Hub"})
                with urllib.request.urlopen(req, timeout=8) as r:
                    data = r.read(512 * 1024 + 1)
                if not 60 <= len(data) <= 512 * 1024:
                    continue
                response = Response(data, media_type={"png":"image/png", "svg":"image/svg+xml",
                                    "webp":"image/webp"}[ext],
                                    headers={"Cache-Control": "public, max-age=31536000, immutable"})
                with emo_lock:
                    emo_cache[key] = response
                    while len(emo_cache) > 128 or sum(len(r.body) for r in emo_cache.values()) > 6 * 1024 * 1024:
                        emo_cache.popitem(last=False)
                return response
            except Exception:
                continue
        with emo_lock:
            if len(emo_miss) >= 256:
                emo_miss.pop(next(iter(emo_miss)))
            emo_miss[st + code] = time.time()
        return Response(status_code=404)

    @app.post("/api/v5/diag/reload-extension")
    def reload_extension():
        if bridge is None:
            err(409, "Міст недоступний")
        cmd = bridge.command("reload", {})
        return {"ok": True, "command": cmd["id"]}

    @app.post("/api/v5/diag/note")
    async def diag_note(request: Request):
        b = await body_of(request)
        return diag.add(str(b.get("src") or "ui")[:10], str(b.get("msg") or "")[:500], str(b.get("lvl") or "info")[:8])

    return diag
