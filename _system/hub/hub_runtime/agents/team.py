# -*- coding: utf-8 -*-
"""AI Sync Hub 5 — «Команда» (Crew): кілька ШІ-агентів працюють над одним проєктом і не заважають одне одному.

Головна ідея — **агент нічого не вирішує сам про координацію.** Він лише питає хаб «що мені робити?»
(`python3 hub.py next`) і отримує ОДНУ конкретну дію простими словами. Усю логіку тримає хаб:

    ┌──────────┐  next   ┌──────────────────────────────────────────────────────────┐
    │  агент   │ ──────▶ │ 1. звільнений?           → STOP                          │
    │ (arena)  │         │ 2. є відповідь людини / пряме повідомлення → показати     │
    └──────────┘ ◀────── │ 3. має рецензію          → «перевір задачу T-3»           │
       одна дія          │ 4. має свою задачу       → «продовжуй T-5, файли …»       │
                         │ 5. він лідер і плану нема→ «склади план»                  │
                         │ 6. є задача на рецензію  → призначити йому               │
                         │ 7. є вільна задача без конфлікту файлів → видати + бронь │
                         │ 8. інакше                → чекати (long-poll до 50 с)     │
                         └──────────────────────────────────────────────────────────┘

* **Бронювання файлів (lease).** Видаючи задачу, хаб бронює її файли за агентом. Запис у чужі
  заброньовані файли хаб відхиляє (HTTP 409). Бронь живе, поки агент подає ознаки життя.
* **Рецензія іншим агентом.** `done` → задача йде на рецензію агенту, який її НЕ писав.
  Рецензент мусить описати, що саме перевірив (мінімум 40 символів), інакше вердикт не приймається.
* **Рейтинг.** Бали за прийняті задачі й чесні рецензії, мінус — за відхилені задачі й покинуту роботу.
  Найгірших хаб виводить з команди і (якщо дозволено) запрошує нового агента через розширення.
* **Тиша = звільнення задачі.** Агент мовчить довше `lease_minutes` → його задача повертається в чергу.
"""
import json
import os
import re
import secrets
import threading
import time
from datetime import datetime

import hub_core as core

NAMES = ["Сокіл", "Рись", "Лис", "Беркут", "Вовк", "Бобер", "Видра", "Сова", "Борсук", "Олень", "Кіт", "Їжак",
         "Лелека", "Тур", "Зубр", "Ворон", "Чайка", "Кріт", "Лунь", "Орлан", "Тхір", "Ласка", "Лось", "Дятел"]

TASK_STATUS = {"todo": "До роботи", "doing": "В роботі", "review": "На рецензії", "fix": "Доопрацювання",
               "done": "Готово", "cancelled": "Скасовано"}
AGENT_STATUS = {"active": "Працює", "idle": "Чекає", "sleeping": "Мовчить", "fired": "Виведений", "left": "Вийшов",
                "invited": "Запрошений"}

SCORE = {"task_accepted": 10, "task_accepted_after_fix": 6, "task_rejected": -4, "review_done": 2,
         "abandoned": -6, "user_star": 3, "user_minus": -5, "plan_made": 4}

DEFAULT_SETTINGS = {
    "team_size": 3,            # скільки агентів тримати в команді
    "auto_hire": True,         # самі запрошувати нових агентів, коли бракує
    "auto_fire": True,         # самі виводити найгірших
    "fire_below": -12,         # поріг рейтингу для виведення
    "min_tasks_before_fire": 2,
    "lease_minutes": 20,       # скільки агент може мовчати, поки тримає задачу
    "review_required": True,   # кожну задачу перевіряє інший агент
    "max_attempts": 3,         # після стількох невдач задача йде людині
    "vision_test": False,      # 5.2: кожен агент спершу проходить тест зору
}


def now():
    return time.time()


def stamp(ts=None):
    return datetime.fromtimestamp(ts or now()).strftime("%Y-%m-%d %H:%M:%S")


def _norm_path(p):
    p = str(p or "").replace("\\", "/").strip().lstrip("./").strip("/")
    return re.sub(r"/+", "/", p).lower()


def _glob_match(pattern, path):
    """Простий glob: ** — будь-яка глибина, * — у межах сегмента. Папка «src/» означає все всередині."""
    pat = _norm_path(pattern)
    path = _norm_path(path)
    if not pat:
        return False
    if pat == path or path.startswith(pat + "/"):
        return True
    rx = re.escape(pat).replace(r"\*\*", "§§").replace(r"\*", "[^/]*").replace("§§", ".*").replace(r"\?", ".")
    return re.fullmatch(rx, path) is not None


def _overlap(globs_a, globs_b):
    for a in globs_a or []:
        for b in globs_b or []:
            if _glob_match(a, b) or _glob_match(b, a):
                return True
            ra, rb = _norm_path(a).split("*")[0], _norm_path(b).split("*")[0]
            if ra and rb and (ra.startswith(rb) or rb.startswith(ra)) and ("*" in a or "*" in b):
                return True
    return False


class CrewError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class Crew:
    def __init__(self, hub):
        self.hub = hub
        self.log = hub.log
        sfx = f".{hub.profile}" if getattr(hub, "profile", "") else ""
        self.dir = os.path.join(hub.paths.agent_data, f"crew{sfx}")
        self.file = os.path.join(self.dir, "state.json")
        self.events_file = os.path.join(self.dir, "events.jsonl")
        self.lock = threading.RLock()
        self.cv = threading.Condition(self.lock)
        self.listeners = []
        self.projects, self.agents, self.tasks, self.messages, self.questions = {}, {}, {}, [], {}
        self.seq = {"task": 0, "msg": 0, "q": 0, "event": 0}
        self.events = []
        self._load()
        self._stop = threading.Event()
        threading.Thread(target=self._housekeeping, daemon=True, name="crew-hk").start()

    # ── збереження ──────────────────────────────────────────────────────────
    def _load(self):
        try:
            with open(self.file, "r", encoding="utf-8") as f:
                d = json.load(f)
            self.projects = d.get("projects") or {}
            self.agents = d.get("agents") or {}
            self.tasks = d.get("tasks") or {}
            self.messages = d.get("messages") or []
            self.questions = d.get("questions") or {}
            self.seq.update(d.get("seq") or {})
        except FileNotFoundError:
            pass
        except Exception as e:
            self.log.add("crew", f"Стан команди не прочитано: {e}", "warn")
        try:
            with open(self.events_file, "r", encoding="utf-8") as f:
                self.events = [json.loads(x) for x in f.readlines()[-400:] if x.strip()]
        except Exception:
            self.events = []

    def _save(self):
        with self.lock:
            data = {"version": 5, "updated": stamp(), "seq": self.seq, "projects": self.projects, "agents": self.agents,
                    "tasks": self.tasks, "messages": self.messages[-2000:], "questions": self.questions}
            os.makedirs(self.dir, exist_ok=True)
            tmp = self.file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.file)

    def _event(self, pid, kind, text, actor="hub", **extra):
        with self.lock:
            self.seq["event"] = int(self.seq.get("event") or 0) + 1
            ev = {"id": self.seq["event"], "ts": now(), "time": stamp(), "project": pid, "kind": kind, "text": text, "actor": actor}
            ev.update(extra)
            self.events.append(ev)
            self.events = self.events[-400:]
            try:
                os.makedirs(self.dir, exist_ok=True)
                with open(self.events_file, "a", encoding="utf-8") as f:
                    f.write(json.dumps(ev, ensure_ascii=False) + "\n")
            except Exception:
                pass
            self.cv.notify_all()
        for fn in list(self.listeners):
            try:
                fn(ev)
            except Exception:
                pass
        return ev

    def _commit(self, pid, kind, text, actor="hub", **extra):
        self._save()
        return self._event(pid, kind, text, actor, **extra)

    # ── проєкти ─────────────────────────────────────────────────────────────
    def create_project(self, name, goal="", folders=None, settings=None):
        name = " ".join(str(name or "").split())[:80]
        if not name:
            raise CrewError("Потрібна назва проєкту")
        folders = [f for f in (folders or []) if f in self.hub.folders.mapping]
        if not folders:
            raise CrewError("Вибери хоча б одну папку проєкту (вкладка «Файли»).")
        pid = "p-" + secrets.token_hex(3)
        st = dict(DEFAULT_SETTINGS)
        st.update({k: v for k, v in (settings or {}).items() if k in DEFAULT_SETTINGS})
        p = {"id": pid, "name": name, "goal": str(goal or "").strip()[:6000], "folders": folders, "status": "planning",
             "settings": st, "created": stamp(), "created_ts": now(), "code": "CREW-" + secrets.token_hex(2).upper(),
             "token": "cr-" + secrets.token_hex(12), "notes": "", "finished": ""}
        with self.lock:
            self.projects[pid] = p
        self._commit(pid, "project", f"Створено проєкт «{name}»", "user")
        return p

    def update_project(self, pid, **fields):
        p = self._project(pid)
        with self.lock:
            for k in ("name", "goal", "notes"):
                if fields.get(k) is not None:
                    p[k] = str(fields[k]).strip()[:6000]
            if fields.get("folders") is not None:
                fl = [f for f in fields["folders"] if f in self.hub.folders.mapping]
                if fl:
                    p["folders"] = fl
            if fields.get("status") in ("planning", "active", "paused", "done"):
                p["status"] = fields["status"]
            if isinstance(fields.get("settings"), dict):
                for k, v in fields["settings"].items():
                    if k in DEFAULT_SETTINGS:
                        p["settings"][k] = type(DEFAULT_SETTINGS[k])(v)
        self._commit(pid, "project", f"Проєкт «{p['name']}» оновлено", "user")
        return p

    def delete_project(self, pid):
        p = self._project(pid)
        with self.lock:
            self.projects.pop(pid, None)
            for tid in [t for t, v in self.tasks.items() if v["project"] == pid]:
                self.tasks.pop(tid, None)
            for aid in [a for a, v in self.agents.items() if v["project"] == pid]:
                self.agents.pop(aid, None)
            self.messages = [m for m in self.messages if m.get("project") != pid]
            self.questions = {k: v for k, v in self.questions.items() if v.get("project") != pid}
        self._commit(pid, "project", f"Проєкт «{p['name']}» видалено", "user")

    def _project(self, pid):
        p = self.projects.get(pid)
        if not p:
            raise CrewError("Проєкт не знайдено", 404)
        return p

    def by_code(self, code):
        code = str(code or "").strip().upper()
        for p in self.projects.values():
            if p.get("code") == code:
                return p
        for a in self.agents.values():
            if a.get("invite_code") == code:
                return self.projects.get(a["project"])
        return None

    def by_token(self, token):
        for p in self.projects.values():
            if p.get("token") == token:
                return p
        return None

    def primary_folder(self, p):
        return p["folders"][0] if p.get("folders") else "received_files"

    # ── агенти ──────────────────────────────────────────────────────────────
    def _pick_name(self, pid):
        used = {a["name"] for a in self.agents.values() if a["project"] == pid}
        for n in NAMES:
            if n not in used:
                return n
        return f"Агент-{len(used) + 1}"

    def join(self, code_or_token, model="", arena_chat_id="", agent_id=None):
        p = self.by_token(code_or_token) or self.by_code(code_or_token)
        if not p:
            raise CrewError("Невірний код запрошення команди.", 404)
        with self.lock:
            if agent_id and agent_id in self.agents and self.agents[agent_id]["project"] == p["id"]:
                a = self.agents[agent_id]
                if a["status"] == "fired":
                    raise CrewError("Тебе виведено з цієї команди. Заверши роботу.", 403)
                a["last_seen"] = now()
                if a["status"] in ("sleeping", "idle", "left", "invited"):
                    a["status"] = "active"
                self._save()
                return a
            # запрошення з конкретним слотом (найм) — займаємо його
            slot = None
            code_up = str(code_or_token or "").strip().upper()
            for a in self.agents.values():
                if a["project"] == p["id"] and a["status"] == "invited" and a.get("invite_code") == code_up:
                    slot = a
                    break
            if slot is None:
                slot = next((a for a in self.agents.values() if a["project"] == p["id"] and a["status"] == "invited"), None)
            if slot is None:
                aid = "a-" + secrets.token_hex(3)
                slot = {"id": aid, "project": p["id"], "name": self._pick_name(p["id"]), "invite_code": "", "created": stamp()}
                self.agents[aid] = slot
            has_lead = any(x for x in self.agents.values() if x["project"] == p["id"] and x.get("role") == "lead" and x["status"] in ("active", "idle", "sleeping"))
            slot.update({"status": "active", "role": slot.get("role") or ("worker" if has_lead else "lead"),
                         "score": float(slot.get("score") or 0), "model": str(model or slot.get("model") or "")[:60],
                         "joined": stamp(), "joined_ts": now(), "last_seen": now(), "current": None,
                         "stats": slot.get("stats") or {"done": 0, "rejected": 0, "reviews": 0, "abandoned": 0, "fixes": 0},
                         "arena_chat_id": arena_chat_id or slot.get("arena_chat_id") or "", "inbox_seen": 0,
                         "secret": slot.get("secret") or ("ag-" + secrets.token_hex(10))})
            if p["status"] == "planning" and slot["role"] == "lead":
                pass
        self._commit(p["id"], "join", f"{slot['name']} приєднався як {'лідер' if slot['role'] == 'lead' else 'виконавець'}", slot["id"])
        return slot

    def agent(self, aid):
        a = self.agents.get(aid)
        if not a:
            raise CrewError("Агента не знайдено — виконай `python3 hub.py start` ще раз.", 404)
        return a

    def by_secret(self, secret):
        for a in self.agents.values():
            if a.get("secret") == secret:
                return a
        return None

    def touch(self, aid):
        a = self.agents.get(aid)
        if not a:
            return
        a["last_seen"] = now()
        if a["status"] in ("sleeping", "idle"):
            a["status"] = "active"
            a["wake_sent"] = 0

    def set_role(self, aid, role):
        a = self.agent(aid)
        if role not in ("lead", "worker"):
            raise CrewError("Роль: lead або worker")
        with self.lock:
            if role == "lead":
                for x in self.agents.values():
                    if x["project"] == a["project"] and x.get("role") == "lead":
                        x["role"] = "worker"
            a["role"] = role
        self._commit(a["project"], "role", f"{a['name']} тепер {'лідер' if role == 'lead' else 'виконавець'}", "user")

    def rate(self, aid, delta, by="user", reason=""):
        a = self.agent(aid)
        with self.lock:
            a["score"] = round(float(a.get("score") or 0) + float(delta), 1)
        self._commit(a["project"], "rate", f"{a['name']}: {'+' if delta >= 0 else ''}{delta} ({reason or 'оцінка людини'})", by)
        self._maybe_fire(a)
        return a

    def fire(self, aid, reason="", by="user", replace=True):
        a = self.agent(aid)
        p = self.projects.get(a["project"])
        with self.lock:
            a["status"] = "fired"
            a["fired_reason"] = reason
            a["fired_ts"] = now()
            self._release_agent(a, back_to_queue=True)
            if a.get("role") == "lead":
                a["role"] = "worker"
                self._elect_lead(a["project"])
        self._commit(a["project"], "fire", f"{a['name']} виведений з команди{': ' + reason if reason else ''}", by, agent=aid)
        bridge = getattr(self.hub, "bridge", None)
        if bridge and a.get("arena_chat_id"):
            bridge.mark_chat(a["arena_chat_id"], "fired")
        if replace and p and p["settings"].get("auto_hire"):
            self._autohire(p)
        return a

    def hire(self, pid, count=1, by="user"):
        p = self._project(pid)
        out = []
        for _ in range(max(1, min(6, int(count)))):
            with self.lock:
                aid = "a-" + secrets.token_hex(3)
                a = {"id": aid, "project": pid, "name": self._pick_name(pid), "status": "invited", "role": "",
                     "invite_code": "CREW-" + secrets.token_hex(2).upper(), "created": stamp(), "invited_ts": now(), "score": 0}
                self.agents[aid] = a
            out.append(a)
            self._commit(pid, "hire", f"Запрошено нового агента ({a['name']})", by)
            bridge = getattr(self.hub, "bridge", None)
            if bridge:
                bridge.command("new_agent", {"text": self.invite_text(pid, a["invite_code"]), "project": pid, "agent": aid,
                                             "code": a["invite_code"]})
        return out

    def _autohire(self, p):
        st = p["settings"]
        alive = [a for a in self.agents.values() if a["project"] == p["id"] and a["status"] in ("active", "idle", "sleeping", "invited")]
        need = int(st.get("team_size") or 1) - len(alive)
        if need > 0 and p["status"] in ("planning", "active"):
            self.hire(p["id"], need, by="hub")

    def _elect_lead(self, pid):
        cands = [a for a in self.agents.values() if a["project"] == pid and a["status"] in ("active", "idle")]
        if not cands:
            return None
        best = max(cands, key=lambda a: (float(a.get("score") or 0), -float(a.get("joined_ts") or 0)))
        for a in self.agents.values():
            if a["project"] == pid and a.get("role") == "lead" and a is not best:
                a["role"] = "worker"
        best["role"] = "lead"
        self._event(pid, "role", f"{best['name']} став лідером команди")
        return best

    def _maybe_fire(self, a):
        p = self.projects.get(a["project"])
        if not p or not p["settings"].get("auto_fire") or a["status"] == "fired":
            return
        st = a.get("stats") or {}
        finished = int(st.get("done") or 0) + int(st.get("rejected") or 0) + int(st.get("abandoned") or 0)
        if float(a.get("score") or 0) <= float(p["settings"].get("fire_below", -12)) and finished >= int(p["settings"].get("min_tasks_before_fire", 2)):
            self.fire(a["id"], f"рейтинг {a['score']} нижче порогу", by="hub")
        elif int(st.get("abandoned") or 0) >= 3:
            self.fire(a["id"], "тричі покинув задачу", by="hub")

    # ── задачі ──────────────────────────────────────────────────────────────
    def _new_tid(self):
        self.seq["task"] = int(self.seq.get("task") or 0) + 1
        return f"T-{self.seq['task']}"

    def add_task(self, pid, title, description="", files=None, depends=None, priority=3, by="user"):
        self._project(pid)
        title = " ".join(str(title or "").split())[:160]
        if not title:
            raise CrewError("Потрібна назва задачі")
        with self.lock:
            tid = self._new_tid()
            t = {"id": tid, "project": pid, "title": title, "description": str(description or "").strip()[:8000],
                 "files": [str(f).strip() for f in (files or []) if str(f).strip()][:30],
                 "depends": [d for d in (depends or []) if d in self.tasks], "priority": max(1, min(5, int(priority or 3))),
                 "status": "todo", "assignee": None, "reviewer": None, "attempts": 0, "created": stamp(), "created_by": by,
                 "summary": "", "review": None, "history": [], "updated_ts": now()}
            self.tasks[tid] = t
        self._commit(pid, "task", f"Нова задача {tid}: {title}", by, task=tid)
        return t

    def plan(self, aid, items):
        """Лідер подає план: список задач [{title, description, files, depends(індекси або T-id), priority}]."""
        a = self.agent(aid)
        p = self._project(a["project"])
        if a.get("role") != "lead":
            raise CrewError("План складає лише лідер команди.", 403)
        if not isinstance(items, list) or not items:
            raise CrewError("План — це непорожній JSON-список задач.")
        created = []
        for it in items[:40]:
            if not isinstance(it, dict):
                continue
            deps = []
            for d in it.get("depends") or []:
                if isinstance(d, int) and 0 <= d < len(created):
                    deps.append(created[d]["id"])
                elif isinstance(d, str) and d in self.tasks:
                    deps.append(d)
            created.append(self.add_task(p["id"], it.get("title"), it.get("description", ""), it.get("files"), deps,
                                         it.get("priority", 3), by=aid))
        with self.lock:
            p["status"] = "active"
            a["score"] = round(float(a.get("score") or 0) + SCORE["plan_made"], 1)
        self._commit(p["id"], "plan", f"{a['name']} склав план із {len(created)} задач", aid)
        return created

    def update_task(self, tid, by="user", **f):
        t = self.tasks.get(tid)
        if not t:
            raise CrewError("Задачу не знайдено", 404)
        with self.lock:
            for k in ("title", "description"):
                if f.get(k) is not None:
                    t[k] = str(f[k])[:8000]
            if f.get("files") is not None:
                t["files"] = [str(x) for x in f["files"]][:30]
            if f.get("priority") is not None:
                t["priority"] = max(1, min(5, int(f["priority"])))
            if f.get("status") in TASK_STATUS:
                if f["status"] in ("todo", "cancelled") and t.get("assignee"):
                    a = self.agents.get(t["assignee"])
                    if a and a.get("current") and a["current"].get("id") == tid:
                        a["current"] = None
                    t["assignee"] = None
                t["status"] = f["status"]
            t["updated_ts"] = now()
        self._commit(t["project"], "task", f"Задачу {tid} оновлено", by, task=tid)
        return t

    def delete_task(self, tid):
        t = self.tasks.pop(tid, None)
        if t:
            for a in self.agents.values():
                if a.get("current") and a["current"].get("id") == tid:
                    a["current"] = None
            self._commit(t["project"], "task", f"Задачу {tid} видалено", "user")

    def _deps_done(self, t):
        return all(self.tasks.get(d, {}).get("status") in ("done", "cancelled") for d in t.get("depends") or [])

    def _leases(self, pid, exclude_agent=None):
        out = []
        for t in self.tasks.values():
            if t["project"] == pid and t["status"] in ("doing", "fix") and t.get("assignee") and t["assignee"] != exclude_agent:
                out.append((t, t.get("files") or []))
        return out

    def _conflicts(self, t, aid):
        for other, files in self._leases(t["project"], exclude_agent=aid):
            if other["id"] != t["id"] and _overlap(t.get("files") or [], files):
                return other
        return None

    def check_write(self, pid_or_none, relpath, aid=None):
        """Чи можна писати у файл? Повертає None або опис конфлікту (хто тримає бронь)."""
        for t in self.tasks.values():
            if pid_or_none and t["project"] != pid_or_none:
                continue
            if t["status"] in ("doing", "fix") and t.get("assignee") and t["assignee"] != aid:
                if any(_glob_match(g, relpath) for g in t.get("files") or []):
                    holder = self.agents.get(t["assignee"]) or {}
                    return {"task": t["id"], "agent_id": t["assignee"], "agent_name": holder.get("name", "?")}
        return None

    def _assign(self, t, a):
        t["status"] = "doing" if t["status"] == "todo" else t["status"]
        t["assignee"] = a["id"]
        t["started_ts"] = now()
        t["updated_ts"] = now()
        t["history"].append({"ts": stamp(), "event": "assigned", "agent": a["name"]})
        a["current"] = {"kind": "task", "id": t["id"]}
        a["status"] = "active"

    def _release_agent(self, a, back_to_queue=True):
        cur = a.get("current")
        if cur and cur.get("kind") == "task":
            t = self.tasks.get(cur["id"])
            if t and t["status"] in ("doing", "fix") and back_to_queue:
                t["status"] = "todo"          # задачу (і її зауваження рецензента) підхопить інший агент
                t["assignee"] = None
                t["attempts"] = int(t.get("attempts") or 0) + 1
                t["history"].append({"ts": stamp(), "event": "released", "agent": a["name"]})
        elif cur and cur.get("kind") == "review":
            t = self.tasks.get(cur["id"])
            if t and t.get("reviewer") == a["id"]:
                t["reviewer"] = None
        a["current"] = None

    def submit(self, aid, summary, files_changed=None, how_to_test=""):
        a = self.agent(aid)
        cur = a.get("current") or {}
        if cur.get("kind") != "task":
            raise CrewError("У тебе немає задачі в роботі. Виконай `python3 hub.py next`.")
        t = self.tasks[cur["id"]]
        summary = str(summary or "").strip()
        if len(summary) < 20:
            raise CrewError("Опиши зроблене докладніше (мінімум 20 символів): що змінив і як перевірити.")
        p = self._project(t["project"])
        with self.lock:
            t["summary"] = summary[:6000]
            t["how_to_test"] = str(how_to_test or "")[:3000]
            t["files_changed"] = [str(x) for x in (files_changed or [])][:60]
            t["submitted_ts"] = now()
            t["history"].append({"ts": stamp(), "event": "submitted", "agent": a["name"]})
            a["current"] = None
            others = [x for x in self.agents.values() if x["project"] == p["id"] and x["id"] != aid and x["status"] in ("active", "idle")]
            if p["settings"].get("review_required") and others:
                t["status"] = "review"
                t["reviewer"] = None
                msg = f"{a['name']} здав {t['id']} на рецензію"
            else:
                self._accept(t, a, reviewer=None, comment="без рецензії (в команді один агент)")
                msg = f"{a['name']} завершив {t['id']} (рецензента немає — прийнято автоматично)"
        self._commit(p["id"], "submit", msg, aid, task=t["id"])
        return t

    def _accept(self, t, author, reviewer=None, comment=""):
        had_fix = any(h.get("event") == "rejected" for h in t["history"])
        t["status"] = "done"
        t["done_ts"] = now()
        t["review"] = {"verdict": "pass", "comment": comment, "by": reviewer["name"] if reviewer else "хаб", "ts": stamp()}
        t["history"].append({"ts": stamp(), "event": "accepted", "agent": reviewer["name"] if reviewer else "хаб"})
        if author:
            st = author.setdefault("stats", {})
            st["done"] = int(st.get("done") or 0) + 1
            author["score"] = round(float(author.get("score") or 0) + SCORE["task_accepted_after_fix" if had_fix else "task_accepted"], 1)

    def review(self, aid, verdict, comment):
        a = self.agent(aid)
        cur = a.get("current") or {}
        if cur.get("kind") != "review":
            raise CrewError("У тебе немає призначеної рецензії. Виконай `python3 hub.py next`.")
        t = self.tasks[cur["id"]]
        verdict = str(verdict or "").lower().strip()
        if verdict not in ("pass", "fail"):
            raise CrewError("Вердикт: pass (прийняти) або fail (повернути на доопрацювання).")
        comment = str(comment or "").strip()
        if len(comment) < 40:
            raise CrewError("Опиши, що саме ти перевірив (які файли прочитав, які команди запустив, що побачив) — мінімум 40 символів.")
        author = self.agents.get(t.get("assignee") or "")
        with self.lock:
            a["current"] = None
            st = a.setdefault("stats", {})
            st["reviews"] = int(st.get("reviews") or 0) + 1
            a["score"] = round(float(a.get("score") or 0) + SCORE["review_done"], 1)
            if verdict == "pass":
                self._accept(t, author, reviewer=a, comment=comment)
                msg = f"{a['name']} прийняв {t['id']}"
            else:
                t["status"] = "fix"
                t["review"] = {"verdict": "fail", "comment": comment[:4000], "by": a["name"], "ts": stamp()}
                t["history"].append({"ts": stamp(), "event": "rejected", "agent": a["name"]})
                t["attempts"] = int(t.get("attempts") or 0) + 1
                t["reviewer"] = None
                if author:
                    ast = author.setdefault("stats", {})
                    ast["rejected"] = int(ast.get("rejected") or 0) + 1
                    author["score"] = round(float(author.get("score") or 0) + SCORE["task_rejected"], 1)
                p = self.projects.get(t["project"]) or {}
                if t["attempts"] >= int((p.get("settings") or {}).get("max_attempts", 3)):
                    t["status"] = "todo"
                    t["assignee"] = None
                    t["needs_human"] = True
                    msg = f"{a['name']} повернув {t['id']} — задача {t['attempts']} рази не пройшла, потрібна увага людини"
                else:
                    msg = f"{a['name']} повернув {t['id']} на доопрацювання"
        self._commit(t["project"], "review", msg, aid, task=t["id"], verdict=verdict)
        if author:
            self._maybe_fire(author)
        return t

    # ── повідомлення й питання ──────────────────────────────────────────────
    def say(self, pid, sender, text, to=None):
        text = str(text or "").strip()
        if not text:
            raise CrewError("Порожнє повідомлення")
        with self.lock:
            self.seq["msg"] = int(self.seq.get("msg") or 0) + 1
            m = {"id": self.seq["msg"], "project": pid, "from": sender, "to": to, "text": text[:4000], "ts": now(), "time": stamp()}
            self.messages.append(m)
        who = self.agents.get(sender, {}).get("name") if sender in self.agents else ("Людина" if sender == "user" else sender)
        self._commit(pid, "chat", f"{who}: {text[:140]}", sender)
        return m

    def ask(self, aid, text, options=None, timeout=0):
        a = self.agent(aid)
        tmo = max(60, min(7200, int(timeout or 600)))
        with self.lock:
            self.seq["q"] = int(self.seq.get("q") or 0) + 1
            qid = f"Q-{self.seq['q']}"
            q = {"id": qid, "project": a["project"], "agent": aid, "agent_name": a["name"], "text": str(text)[:3000],
                 "options": [str(o)[:200] for o in (options or [])][:8], "status": "open", "answer": "", "created": stamp(), "ts": now(),
                 "timeout_sec": tmo, "deadline_ts": now() + tmo}
            self.questions[qid] = q
        self._commit(a["project"], "question", f"{a['name']} питає: {q['text'][:140]}", aid, question=qid)
        try:
            core.notify("Питання від агента", f"{a['name']}: {q['text'][:120]}", self.hub.config.get("notifications", True))
        except Exception:
            pass
        return q

    def extend(self, qid, seconds=300):
        """5.3: людина просить більше часу на відповідь."""
        q = self.questions.get(qid)
        if not q:
            raise CrewError("Питання не знайдено", 404)
        with self.lock:
            q["deadline_ts"] = max(now(), float(q.get("deadline_ts") or now())) + max(30, min(3600, int(seconds or 300)))
        self._save()
        return q

    def expire_questions(self):
        """Час на відповідь вийшов — агент вирішує сам (питання закривається з поміткою)."""
        for q in list(self.questions.values()):
            if q.get("status") == "open" and q.get("deadline_ts") and now() > float(q["deadline_ts"]):
                with self.lock:
                    q["status"] = "expired"
                    q["answer"] = "Людина не відповіла вчасно — виріши сам найрозумнішим способом і коротко поясни вибір."
                    q["answered"] = stamp()
                    q["seen"] = False
                self._commit(q["project"], "answer", f"Час на відповідь на {q['id']} вийшов — агент вирішує сам", "hub", question=q["id"])
                self._wake(self.agents.get(q["agent"]), "час на відповідь вийшов")

    def answer(self, qid, text):
        q = self.questions.get(qid)
        if not q:
            raise CrewError("Питання не знайдено", 404)
        with self.lock:
            q["status"] = "answered"
            q["answer"] = str(text)[:3000]
            q["answered"] = stamp()
            q["seen"] = False
        self._commit(q["project"], "answer", f"Людина відповіла на {qid}: {q['answer'][:120]}", "user", question=qid)
        self._wake(self.agents.get(q["agent"]), "є відповідь на твоє питання")
        return q

    # ── головне: «що мені робити зараз?» ────────────────────────────────────
    def next(self, aid, wait=0):
        a = self.agent(aid)
        deadline = now() + max(0, min(50, int(wait or 0)))
        while True:
            with self.lock:
                self.touch(aid)
                out = self._decide(a)
                if out["action"] != "wait" or now() >= deadline:
                    self._save()
                    return out
                self.cv.wait(timeout=min(10, max(0.5, deadline - now())))

    def _inbox(self, a):
        """Нове для агента: відповіді людини, прямі повідомлення, згадки в загальному чаті."""
        lines = []
        for q in self.questions.values():
            if q["agent"] == a["id"] and q["status"] in ("answered", "expired") and not q.get("seen"):
                lines.append(f"✉ Людина відповіла на твоє питання {q['id']} («{q['text'][:80]}»): {q['answer']}")
                q["seen"] = True
        seen = int(a.get("inbox_seen") or 0)
        for m in self.messages:
            if m["id"] <= seen or m["project"] != a["project"] or m["from"] == a["id"]:
                continue
            if m.get("to") in (None, "", a["id"]) or ("@" + a["name"]).lower() in m["text"].lower():
                who = self.agents.get(m["from"], {}).get("name") if m["from"] in self.agents else ("Людина" if m["from"] == "user" else m["from"])
                lines.append(f"💬 {who}{' (тобі особисто)' if m.get('to') == a['id'] else ''}: {m['text']}")
        if self.messages:
            a["inbox_seen"] = max(seen, self.messages[-1]["id"])
        return lines[-12:]

    def _team_line(self, a):
        mates = [x for x in self.agents.values() if x["project"] == a["project"] and x["id"] != a["id"] and x["status"] in ("active", "idle", "sleeping")]
        if not mates:
            return "Ти поки один у команді."
        bits = []
        for x in mates:
            cur = x.get("current") or {}
            doing = f"{'рецензує' if cur.get('kind') == 'review' else 'робить'} {cur['id']}" if cur.get("id") else "вільний"
            bits.append(f"{x['name']} ({doing})")
        return "Команда: " + ", ".join(bits)

    def _decide(self, a):
        p = self.projects.get(a["project"])
        if not p:
            return {"action": "stop", "say": "Проєкт видалено. Роботу завершено — більше нічого не роби."}
        if a["status"] == "fired":
            return {"action": "stop", "say": f"Тебе виведено з команди ({a.get('fired_reason') or 'рішення хаба'}). "
                                             "Нічого більше не змінюй у файлах. Напиши користувачу коротке «Завершив роботу» і зупинись."}
        if p["status"] == "paused":
            return {"action": "wait", "say": "Проєкт на паузі. Нічого не роби — просто знову виконай `python3 hub.py next` (команда сама почекає)."}
        if p["status"] == "done":
            return {"action": "stop", "say": "Проєкт завершено. Дякую! Більше нічого не роби."}
        head = self._inbox(a)
        team = self._team_line(a)
        pf = self.primary_folder(p)
        cur = a.get("current") or {}

        def pack(action, say, **extra):
            text = ""
            if head:
                text += "НОВЕ ДЛЯ ТЕБЕ:\n" + "\n".join(head) + "\n\n"
            text += say
            text += f"\n\n({team}. Твій рейтинг: {a.get('score', 0)}.)"
            d = {"action": action, "say": text, "project": p["id"], "folder": pf}
            d.update(extra)
            return d

        # 3. рецензія
        if cur.get("kind") == "review":
            t = self.tasks.get(cur["id"])
            if t and t["status"] == "review":
                return pack("review", self._review_text(t), task=t["id"])
            a["current"] = None
            cur = {}
        # 4. своя задача
        if cur.get("kind") == "task":
            t = self.tasks.get(cur["id"])
            if t and t["status"] in ("doing", "fix") and t.get("assignee") == a["id"]:
                return pack("work", self._work_text(t, resumed=True), task=t["id"], files=t.get("files") or [])
            a["current"] = None
        # своя задача на доопрацюванні
        for t in sorted(self.tasks.values(), key=lambda x: x["priority"]):
            if t["project"] == p["id"] and t["status"] == "fix" and t.get("assignee") == a["id"]:
                a["current"] = {"kind": "task", "id": t["id"]}
                return pack("work", self._work_text(t), task=t["id"], files=t.get("files") or [])
        tasks = [t for t in self.tasks.values() if t["project"] == p["id"]]
        # 5. лідер без плану
        if a.get("role") == "lead" and not [t for t in tasks if t["status"] != "cancelled"]:
            return pack("plan", self._plan_text(p))
        # 6. рецензії
        for t in sorted(tasks, key=lambda x: x.get("submitted_ts") or 0):
            if t["status"] == "review" and not t.get("reviewer") and t.get("assignee") != a["id"]:
                t["reviewer"] = a["id"]
                a["current"] = {"kind": "review", "id": t["id"]}
                t["history"].append({"ts": stamp(), "event": "review_assigned", "agent": a["name"]})
                self._event(p["id"], "review_assigned", f"{a['name']} рецензує {t['id']}", a["id"], task=t["id"])
                return pack("review", self._review_text(t), task=t["id"])
        # 7. вільна задача (пріоритет 1 — найважливіша)
        ready = [t for t in tasks if t["status"] == "todo" and not t.get("needs_human") and self._deps_done(t)]
        ready.sort(key=lambda x: (x["priority"], int(x["id"].split("-")[1])))
        for t in ready:
            if self._conflicts(t, a["id"]):
                continue
            self._assign(t, a)
            self._event(p["id"], "assigned", f"{a['name']} взяв {t['id']}: {t['title']}", a["id"], task=t["id"])
            return pack("work", self._work_text(t), task=t["id"], files=t.get("files") or [])
        # фініш
        open_tasks = [t for t in tasks if t["status"] not in ("done", "cancelled")]
        if tasks and not open_tasks and a.get("role") == "lead" and not p.get("final_check_done"):
            return pack("finish", "УСІ ЗАДАЧІ ГОТОВІ. Зроби фінальну перевірку проєкту цілком (запусти, прогони тести, перевір що все звʼязано).\n"
                                  "Якщо все працює: `python3 hub.py finish \"підсумок для людини: що зроблено і як запустити\"`.\n"
                                  "Якщо знайшов проблему: `python3 hub.py task \"назва\" --desc \"що виправити\" --files шлях` — і продовжуй `next`.")
        # 8. чекати
        blocked = [t for t in open_tasks if t["status"] == "todo"]
        why = ""
        if blocked:
            why = f" Задачі {', '.join(t['id'] for t in blocked[:5])} чекають на інші задачі або на звільнення файлів."
        a["status"] = "idle"
        return pack("wait", "Зараз для тебе роботи немає." + why +
                    "\nНЕ РОБИ нічого самостійно і не чіпай файли. Просто знову виконай `python3 hub.py next` — команда сама почекає на нову роботу.")

    def _work_text(self, t, resumed=False):
        files = ", ".join(t.get("files") or []) or "(не вказані — тримайся теми задачі)"
        lines = [f"{'ПРОДОВЖУЙ' if resumed else 'ТВОЯ ЗАДАЧА'} {t['id']}: {t['title']}"]
        if t.get("description"):
            lines.append("Опис: " + t["description"])
        lines.append(f"Твої файли (заброньовані за тобою, інші їх не чіпають): {files}")
        if (t.get("review") or {}).get("verdict") == "fail":
            lines.append(f"⚠ Рецензент ({t['review'].get('by')}) повернув задачу: {t['review'].get('comment')}")
            lines.append("Виправ саме це.")
        lines += ["",
                  "ЯК ПРАЦЮВАТИ:",
                  "• читати файл:  python3 hub.py read <шлях>      • список:  python3 hub.py ls [папка]",
                  "• записати:     python3 hub.py write <шлях> --from <локальний_файл>",
                  "• команда на ПК: python3 hub.py run \"<команда>\"   (лише коли справді треба; однакові команди хаб не повторює)",
                  "• питання людині: python3 hub.py ask \"питання\" -o \"Варіант 1\" -o \"Варіант 2\"",
                  "• написати команді: python3 hub.py say \"текст\"",
                  "",
                  "КОЛИ ЗАКІНЧИШ: python3 hub.py done \"що зроблено + як перевірити\" --files шлях1,шлях2",
                  "Не берись за інші задачі й не редагуй чужі файли."]
        return "\n".join(lines)

    def _review_text(self, t):
        author = self.agents.get(t.get("assignee") or "", {}).get("name", "?")
        files = ", ".join(t.get("files_changed") or t.get("files") or []) or "(див. опис)"
        return "\n".join([
            f"ТВОЯ РЕЦЕНЗІЯ: задача {t['id']} «{t['title']}» (автор — {author}).",
            "Опис задачі: " + (t.get("description") or "—"),
            "Що каже автор: " + (t.get("summary") or "—"),
            ("Як перевірити: " + t["how_to_test"]) if t.get("how_to_test") else "",
            f"Змінені файли: {files}",
            "",
            "ПЕРЕВІР ПО-СПРАВЖНЬОМУ: прочитай файли (`python3 hub.py read <шлях>`), за потреби запусти (`python3 hub.py run \"…\"`).",
            "Не виправляй сам — тільки оціни.",
            "",
            "ВЕРДИКТ (одна з двох команд):",
            "  python3 hub.py review pass \"що перевірив і чому все добре\"",
            "  python3 hub.py review fail \"що саме не так і як виправити\"",
        ]).replace("\n\n\n", "\n\n")

    def _plan_text(self, p):
        return "\n".join([
            f"ТИ — ЛІДЕР КОМАНДИ проєкту «{p['name']}».",
            "Мета проєкту: " + (p.get("goal") or "(мета не задана — спитай людину через `python3 hub.py ask`)"),
            f"Папка проєкту: {self.hub.folders.mapping.get(self.primary_folder(p), '?')}",
            "",
            "ЗРОБИ ЗАРАЗ: подивись файли (`python3 hub.py ls`), а потім склади план — 3–12 невеликих задач,",
            "кожна на свої файли (щоб агенти не заважали одне одному). Запиши план у файл plan.json:",
            '[{"title": "Сторінка входу", "description": "що зробити і як перевірити", "files": ["src/login.js"], "priority": 1},',
            ' {"title": "Тести входу", "files": ["tests/login.test.js"], "depends": [0], "priority": 2}]',
            "(depends — номери задач з цього ж списку, від 0; priority 1 — найважливіше)",
            "і відправ: python3 hub.py plan plan.json",
            "Після цього виконуй `python3 hub.py next` — ти теж береш задачі.",
        ])

    def finish(self, aid, summary):
        a = self.agent(aid)
        p = self._project(a["project"])
        if a.get("role") != "lead":
            raise CrewError("Завершує проєкт лише лідер.", 403)
        with self.lock:
            p["final_check_done"] = True
            p["status"] = "done"
            p["finished"] = str(summary or "")[:6000]
        self._commit(p["id"], "finish", f"{a['name']} завершив проєкт: {str(summary)[:200]}", aid)
        try:
            core.notify("Команда завершила проєкт", p["name"], self.hub.config.get("notifications", True))
        except Exception:
            pass
        return p

    # ── пробудження та прибирання ───────────────────────────────────────────
    def _wake(self, a, reason):
        if not a or a["status"] in ("fired", "left", "invited"):
            return
        bridge = getattr(self.hub, "bridge", None)
        if bridge and a.get("arena_chat_id") and now() - float(a.get("wake_sent") or 0) > 240:
            a["wake_sent"] = now()
            bridge.wake(a["arena_chat_id"], f"📩 AI Sync Hub: {reason}. Виконай `python3 hub.py next` і дій за інструкцією.")

    def _housekeeping(self):
        while not self._stop.wait(30):
            try:
                self._hk_once()
            except Exception as e:
                try:
                    self.log.add("crew", f"Помилка обслуговування команди: {e}", "warn")
                except Exception:
                    pass

    def _hk_once(self):
        changed = False
        try:
            self.expire_questions()
        except Exception:
            pass
        with self.lock:
            t_now = now()
            for p in list(self.projects.values()):
                if p["status"] not in ("planning", "active"):
                    continue
                lease_s = float(p["settings"].get("lease_minutes", 20)) * 60
                for a in [x for x in self.agents.values() if x["project"] == p["id"]]:
                    if a["status"] in ("fired", "left"):
                        continue
                    if a["status"] == "invited":
                        if t_now - float(a.get("invited_ts") or t_now) > 1800:
                            a["status"] = "left"
                            changed = True
                        continue
                    silent = t_now - float(a.get("last_seen") or 0)
                    if silent > 300 and a["status"] == "active":
                        a["status"] = "sleeping"
                        changed = True
                    if silent > 180 and a.get("current"):
                        self._wake(a, "ти тримаєш задачу, але давно мовчиш")
                    if silent > lease_s and a.get("current"):
                        cur = a["current"]
                        self._release_agent(a, back_to_queue=True)
                        st = a.setdefault("stats", {})
                        st["abandoned"] = int(st.get("abandoned") or 0) + 1
                        a["score"] = round(float(a.get("score") or 0) + SCORE["abandoned"], 1)
                        self._event(p["id"], "abandon", f"{a['name']} мовчить {int(silent // 60)} хв — {cur.get('id')} повернуто в чергу", "hub")
                        changed = True
                        self._maybe_fire(a)
                    # є робота для сплячого — будимо
                    if a["status"] in ("idle", "sleeping") and not a.get("current") and silent > 90:
                        if any(t["project"] == p["id"] and (t["status"] == "review" and not t.get("reviewer") and t.get("assignee") != a["id"]
                                                            or t["status"] == "todo" and self._deps_done(t) and not self._conflicts(t, a["id"]))
                               for t in self.tasks.values()):
                            self._wake(a, "для тебе є робота")
                lead = [x for x in self.agents.values() if x["project"] == p["id"] and x.get("role") == "lead" and x["status"] in ("active", "idle")]
                if not lead and any(x for x in self.agents.values() if x["project"] == p["id"] and x["status"] in ("active", "idle")):
                    self._elect_lead(p["id"])
                    changed = True
                if p["settings"].get("auto_hire") and p.get("started"):
                    self._autohire(p)
        if changed:
            self._save()
            with self.lock:
                self.cv.notify_all()

    def start(self, pid):
        """Людина натиснула «Запустити команду»: проєкт активний, запрошуємо агентів до розміру команди."""
        p = self._project(pid)
        with self.lock:
            p["started"] = True
            if p["status"] in ("paused", "done"):
                p["status"] = "active"
        self._commit(pid, "project", f"Команду проєкту «{p['name']}» запущено", "user")
        self._autohire(p)
        return p

    def stop(self):
        self._stop.set()

    # ── запрошення ──────────────────────────────────────────────────────────
    def invite_text(self, pid, code=None):
        """5.3: те саме, що й промт доступу ДОСТУП-ДЛЯ-ШІ.md, з кодом цього агента."""
        p = self._project(pid)
        code = code or p["code"]
        try:
            import hub_runtime.api.activity as hub_activity
            return hub_activity.access_prompt(self.hub, code, p["name"], kind="crew",
                                         extras=["Працюєш разом з іншими агентами. Координує хаб — ти просто виконуєш його вказівки з `python3 hub.py next`. "
                                                 "Ніколи не бери роботу сам і не чіпай чужі файли."])
        except Exception:
            bridge = getattr(self.hub, "bridge", None)
            base = bridge.public_base() if bridge else ""
            return (f"Ти — ШІ-агент у команді проєкту «{p['name']}». Код: {code}\n"
                    f"curl -sSL \"{base}/cli?code={code}\" -H \"bypass-tunnel-reminder: true\" -o hub.py && python3 hub.py start\n"
                    "Далі: python3 hub.py next")

    # ── перегляд для інтерфейсу ─────────────────────────────────────────────
    def overview(self, pid=None):
        def task_order(task):
            try:
                rank = int(task.get("priority", 3))
            except (TypeError, ValueError, OverflowError):
                rank = 3
            if not 1 <= rank <= 5:
                rank = 3
            tail = str(task.get("id") or "").partition("-")[2]
            numeric = 0 < len(tail) <= 18 and tail.isascii() and tail.isdecimal()
            return rank, not numeric, int(tail) if numeric else 0

        with self.lock:
            projects = [dict(p) for p in self.projects.values() if not pid or p["id"] == pid]
            out = []
            for p in projects:
                ags = [self._agent_public(a) for a in self.agents.values() if a["project"] == p["id"]]
                ts = [dict(t) for t in self.tasks.values() if t["project"] == p["id"]]
                ts.sort(key=task_order)
                qs = [q for q in self.questions.values() if q["project"] == p["id"]]
                msgs = [m for m in self.messages if m["project"] == p["id"]][-80:]
                evs = [e for e in self.events if e.get("project") == p["id"]][-80:]
                counts = {k: sum(1 for t in ts if t.get("status") == k) for k in TASK_STATUS}
                done = counts["done"]
                total = len([t for t in ts if t.get("status") != "cancelled"]) or 0
                p.pop("token", None)
                p.update({"agents": ags, "tasks": ts, "questions": qs, "messages": msgs, "events": evs, "counts": counts,
                          "progress": int(100 * done / total) if total else 0,
                          "invite": self.invite_text(p["id"]) if p.get("code") and p.get("name") else ""})
                out.append(p)
            out.sort(key=lambda x: -float(x.get("created_ts") or 0))
            return out

    def _agent_public(self, a):
        d = {k: v for k, v in a.items() if k not in ("secret",)}
        d["status_name"] = AGENT_STATUS.get(a.get("status"), a.get("status"))
        d["silent_s"] = int(now() - float(a.get("last_seen") or now())) if a.get("last_seen") else None
        return d
