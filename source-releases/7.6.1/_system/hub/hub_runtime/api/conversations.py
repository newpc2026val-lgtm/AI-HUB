"""Chat plans, storage, launch options, Arena and vision."""

import contextvars
import json
import os
import re
import shutil
import threading
import time
import uuid

from fastapi import File, Form, Request, UploadFile
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

import hub_core as core
from hub_runtime.services.attachment_upload import store_upload


# Plans and storage
# ──────────────────────────────────────────────────────────────────────
STORAGE_WARN = ("⚠ СХОВИЩЕ ТВОГО ЧАТУ МАЙЖЕ ЗАПОВНЕНЕ ({used}). Перш ніж виконувати запит нижче: "
                "1) важливе передай на ПК користувача (`python3 hub.py send <файл>` або `python3 hub.py write <шлях> --from <файл>`); "
                "2) видали зі свого сховища тимчасове й непотрібне (кеші, node_modules, архіви, дублікати). Потім виконуй запит.\n\n— Запит користувача —\n")


def now():
    return time.time()


class ConversationTools:
    def __init__(self, hub):
        self.hub = hub
        self.chats = hub.chats
        self.bridge = hub.bridge
        self.llm = hub.llm

    # ── тест зору ───────────────────────────────────────────────────────────
    def chat_test(self, c, create=True):
        tid = c.get("vision_test_id")
        t = self.llm.tests.get(tid) if tid else None
        if t is None and create:
            t = self.llm.new_test("chat", c["id"], (c.get("arena") or {}).get("chat_id") or "")
            with self.chats.lock:
                c["vision_test_id"] = t["id"]
            self.chats._save()
        return t

    def gate(self, c):
        if not c.get("vision_test") or c.get("vision_ok"):
            return None
        try:
            t = self.chat_test(c)
        except Exception as e:
            return {"action": "wait", "say": f"Тест зору не підготовлено: {e}. Напиши користувачу про це й заверши хід."}
        if t["status"] == "done" and t["verdict"] == "fail":
            return {"action": "stop", "say": f"❌ Тест зору не пройдено ({t['score']}/100). Не виконуй жодних завдань — напиши користувачу коротко «Тест зору не пройдено» і зупинись."}
        return {"action": "test", "say": self.llm.test_text(t)}

    def launch_files(self, c):
        if c.get("vision_test") and not c.get("vision_ok"):
            try:
                return [self.chat_test(c)["fid"]]
            except Exception:
                return []
        # Ordinary launch attachments must reach the website too, not just the
        # copy in the PC chat folder. While vision is gated, send only its image.
        last = next((m for m in reversed(self.chats._load_messages(c["id"])) if m.get("sender") == "user"), {})
        out, seen = [], set()
        for item in last.get("attachments") or []:
            path = item.get("stored") or item.get("path") or ""
            if path and os.path.isfile(path) and path not in seen:
                seen.add(path)
                out.append(self.bridge.register_local_file(path)["id"])
        return out

    def on_test_answer(self, kind, obj, text):
        if kind == "chat":
            c = obj
            t = self.chat_test(c, create=False)
            if not t:
                return {"say": "Для тебе немає тесту. Виконай `python3 hub.py next`."}
            # 6.0: опис агента — окремим файлом у папці чату (лише опис, як агент його написав)
            try:
                d = os.path.join(c.get("folder") or self.hub.paths.agent_data, "тест-зору")
                os.makedirs(d, exist_ok=True)
                with open(os.path.join(d, "опис-агента.md"), "w", encoding="utf-8") as fh:
                    fh.write(text.strip() + "\n")
            except Exception:
                pass
            t = self.llm.grade(t["id"], text)
            if t["verdict"] == "error":
                return {"say": t["reason"] + " Основне завдання заблоковано до успішної перевірки."}
            ok = t["verdict"] == "pass"
            with self.chats.lock:
                c["vision_ok"] = ok
                c["vision_result"] = {"score": t["score"], "verdict": t["verdict"], "reason": t["reason"], "judge": t.get("judge")}
            self.chats._save()
            self.chats._emit("updated", c["id"])
            if ok:
                if c.get("goal") and not any(m.get("sender") == "user" for m in self.chats.messages(c["id"])):
                    self.chats.add_message(c["id"], c["goal"], "user", via="hub-test")
                return {"say": f"✅ Тест зору пройдено: {t['score']}/100 ({t['reason']}).\nТЕПЕР ОСНОВНА РОБОТА: python3 hub.py next"}
            return {"say": f"❌ Тест зору не пройдено: {t['score']}/100 ({t['reason']}).\nНе виконуй завдань. Напиши користувачу «Тест зору не пройдено» і зупинись."}
        crew = self.hub.crew
        a = obj
        tid = a.get("test_id")
        if not tid or tid not in self.llm.tests:
            return {"say": "Для тебе немає тесту. Виконай `python3 hub.py next`."}
        t = self.llm.grade(tid, text)
        if t["verdict"] == "error":
            return {"say": t["reason"] + " Заверши хід і дочекайся повторної перевірки."}
        if t["verdict"] == "pass":
            a["vision_ok"] = True
            a["score"] = round(float(a.get("score") or 0) + 3, 1)
            crew._commit(a["project"], "test", f"{a['name']} пройшов тест зору ({t['score']}/100)", a["id"])
            return {"say": f"✅ Тест зору пройдено: {t['score']}/100. ДАЛІ: python3 hub.py next"}
        crew._commit(a["project"], "test", f"{a['name']} не пройшов тест зору ({t['score']}/100) — заміна", a["id"])
        crew.fire(a["id"], f"не пройшов тест зору ({t['score']}/100)", by="hub", replace=True)
        return {"say": "❌ Тест зору не пройдено. Тебе виведено з команди. Напиши «Тест не пройдено» і зупинись."}

    # ── план ────────────────────────────────────────────────────────────────
    def set_plan(self, c, items):
        steps = []
        for it in items or []:
            title = it.get("title") if isinstance(it, dict) else it
            title = " ".join(str(title or "").split())[:200]
            if title:
                steps.append({"title": title, "status": "todo", "note": "", "detail": str((it.get("description") if isinstance(it, dict) else "") or "")[:600]})
        if not steps:
            return {"ok": False, "say": "План порожній. Формат plan.json: [{\"title\": \"Крок 1\"}, {\"title\": \"Крок 2\"}]"}
        with self.chats.lock:
            c["plan"] = {"steps": steps[:40], "created": now(), "updated": now()}
        self.chats._save()
        self.chats._emit("plan", c["id"])
        return {"ok": True, "say": f"План із {len(steps)} кроків збережено — користувач бачить прогрес.\n"
                                   "Тепер: python3 hub.py step 1 start → роби → python3 hub.py step 1 done \"що зроблено\" → крок 2…"}

    def step(self, c, n, status, note=""):
        plan = c.get("plan") or {}
        steps = plan.get("steps") or []
        try:
            i = int(n) - 1
        except Exception:
            i = -1
        if not (0 <= i < len(steps)):
            return {"say": f"Немає кроку {n}. У плані {len(steps)} кроків."}
        st = {"start": "doing", "doing": "doing", "done": "done", "skip": "skip", "fail": "fail"}.get(str(status), "doing")
        with self.chats.lock:
            if st == "doing":
                for s in steps:
                    if s["status"] == "doing":
                        s["status"] = "todo"
            steps[i]["status"] = st
            if note:
                steps[i]["note"] = str(note)[:400]
            steps[i]["ts"] = now()
            plan["updated"] = now()
        self.chats._save()
        self.chats._emit("plan", c["id"])
        done = sum(1 for s in steps if s["status"] in ("done", "skip"))
        nxt = next((k + 1 for k, s in enumerate(steps) if s["status"] == "todo"), None)
        tail = f"Далі крок {nxt}: {steps[nxt - 1]['title']}" if nxt else "Усі кроки виконано — надішли підсумок: python3 hub.py reply --file відповідь.md"
        return {"say": f"Крок {i + 1} → {st}. Прогрес {done}/{len(steps)}. {tail}"}

    def plan_hint(self, c):
        if not c.get("plan_mode"):
            return []
        steps = (c.get("plan") or {}).get("steps") or []
        if not steps:
            return ["", "📋 РЕЖИМ «ЗА ПЛАНОМ»: СПОЧАТКУ склади план кроків у plan.json — [{\"title\": \"Крок 1\"}, …] — і надішли:",
                    "python3 hub.py plan plan.json   потім виконуй кроки: python3 hub.py step 1 start … python3 hub.py step 1 done \"що зроблено\""]
        done = sum(1 for s in steps if s["status"] in ("done", "skip"))
        cur = next((k + 1 for k, s in enumerate(steps) if s["status"] in ("doing", "todo")), None)
        return ["", f"📋 План: {done}/{len(steps)} кроків" + (f", поточний — {cur}: {steps[cur - 1]['title']}" if cur else ", усе виконано")]

    # ── сховище агента ──────────────────────────────────────────────────────
    def limits(self):
        cfg = self.hub.config
        return int(cfg.get("storage_limit_mb") or 128) * 1024 * 1024, int(cfg.get("storage_limit_files") or 10000)

    def storage(self, c):
        aid = (c.get("arena") or {}).get("chat_id") or ""
        r = self.bridge.rec(aid, create=False) if aid else None
        st = dict((r or {}).get("storage") or {})
        lim_b, lim_f = self.limits()
        size, files = int(st.get("size") or 0), int(st.get("files") or 0)
        pct = max(size / lim_b if lim_b else 0, files / lim_f if lim_f else 0)
        st.update({"limit_bytes": lim_b, "limit_files": lim_f, "percent": round(pct * 100, 1), "arena_id": aid,
                   "warn": pct >= 0.85, "local_dir": self.bridge.storage_dir(aid) if aid else ""})
        # 6.0: мініатюри картинок (їх робить розширення) — за хешем файлу
        th = getattr(self.bridge, "thumbs", {}) or {}
        if th and st.get("root"):
            out = {}
            def walk(n):
                for c in ((n or {}).get("entries") or {}).values():
                    if c.get("type") == "dir":
                        walk(c)
                    elif c.get("hash") in th:
                        out[c["hash"]] = th[c["hash"]]
            walk(st["root"])
            st["thumbs"] = out
        return st

    @staticmethod
    def flatten(node, prefix=""):
        out = []
        for name, n in ((node or {}).get("entries") or {}).items():
            p = f"{prefix}/{name}" if prefix else name
            if n.get("type") == "dir":
                out += ConversationTools.flatten(n, p)
            elif n.get("hash"):
                out.append({"path": p, "hash": n["hash"], "size": int(n.get("size") or 0)})
        return out

    # ── локальний агент ─────────────────────────────────────────────────────
    def engine(self, c):
        e = c.get("engine") or {}
        if c.get("site_agent"):          # 6.0: агент на сайті (Qwen / Z.ai) працює сам — локальний агент не потрібен
            return None
        return e if e.get("provider") and e.get("provider") != "arena-agent" else None


def _head(path, n=400):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read(n)
    except Exception:
        return ""


def register_plans(app, hub, ctx, who, err, body_of, chat_invite_text, broadcast):
    v = ConversationTools(hub)
    chats, bridge, llm, crew = hub.chats, hub.bridge, hub.llm, hub.crew

    # попередження про сховище дописується до наступного повідомлення людини
    orig_add = chats.add_message

    def add_message(cid, text, sender="user", *a, **kw):
        c = chats.get(cid)
        if c is not None and sender == "user" and c.get("storage_warn_pending"):
            st = v.storage(c)
            used = f"{core.human_size(st.get('size') or 0)} з {core.human_size(st['limit_bytes'])}, файлів {st.get('files') or 0}"
            text = STORAGE_WARN.format(used=used) + str(text or "")
            with chats.lock:
                c["storage_warn_pending"] = False
                c["storage_warned_ts"] = now()
        return orig_add(cid, text, sender, *a, **kw)
    chats.add_message = add_message

    # локальний агент підхоплює нові повідомлення людини
    try:
        import hub_runtime.agents.local as hub_localagent
        hub.localagent = hub_localagent.LocalAgents(hub, v)
        chats.on_change(hub.localagent.on_chat_event)
    except Exception as e:
        hub.log.add("system", f"Локальний агент недоступний: {e}", "warn")
        hub.localagent = None

    bridge.listeners.append(lambda ev: broadcast("steps", ev) if ev.get("kind") == "steps" else None)

    def chat_of(cid):
        c = chats.get(cid)
        if not c:
            err(404, "Чат не знайдено")
        return c

    def llm_call(fn, *a, **kw):
        import hub_runtime.agents.models as hub_llm
        try:
            return fn(*a, **kw)
        except hub_llm.LLMError as e:
            err(503, str(e))

    # ── команди агента ──────────────────────────────────────────────────────
    @app.post("/api/v5/agent/test")
    async def agent_test(request: Request):
        kind, obj = who(request)
        b = await body_of(request)
        text = str(b.get("text") or "").strip()
        if len(text) < 40:
            err(400, "Опис закороткий. Опиши зображення максимально детально (обʼєкти, кольори, кількість, розташування, текст, фон).")
        return await run_in_threadpool(v.on_test_answer, kind, obj, text)

    @app.post("/api/v5/agent/step")
    async def agent_step(request: Request):
        kind, c = who(request)
        if kind != "chat":
            err(400, "step — для чатів (у команді задачі видає next).")
        b = await body_of(request)
        return v.step(c, b.get("n"), b.get("status") or "done", b.get("note") or "")

    @app.post("/api/v5/agent/search")
    async def agent_search(request: Request):
        who(request)
        b = await body_of(request)
        q = str(b.get("query") or "").strip()
        if not q:
            err(400, "Порожній запит")
        text = await run_in_threadpool(llm_call, llm.search, q)
        return {"say": f"🔎 Google AI Mode: «{q}»\n\n{text}"}

    @app.post("/api/v5/agent/ask-ai")
    async def agent_ask_ai(request: Request):
        who(request)
        b = await body_of(request)
        text = await run_in_threadpool(llm_call, llm.call, b.get("provider") or "auto", b.get("prompt") or "", b.get("model") or "")
        return {"say": text}

    # ── моделі ──────────────────────────────────────────────────────────────
    @app.get("/api/v5/models")
    def models():
        return {"providers": llm.available(), "arena_models": llm.arena_models, "history": llm.history[-30:][::-1],
                "judge_provider": hub.config.get("judge_provider") or "arena", "judge_model": hub.config.get("judge_model") or "", "vision_threshold": int(hub.config.get("vision_threshold") or 70),
                "tests_dir": llm.tests_dir, "test_items": [{"name": t["name"], "image": t["image"], "desc": _head(t["desc"])} for t in llm.test_items()],
                "tests": sorted(llm.tests.values(), key=lambda t: -t.get("created_ts", 0))[:40]}

    @app.post("/api/v5/models/chat")
    async def models_chat(request: Request):
        b = await body_of(request)
        text = await run_in_threadpool(llm_call, llm.call, b.get("provider") or "auto", b.get("prompt") or "", b.get("model") or "",
                                       b.get("session") or "", bool(b.get("new_session")))
        return {"ok": True, "text": text}

    @app.post("/api/v5/models/refresh")
    def models_refresh():
        cmd = bridge.command("providers_check", {})
        return {"ok": True, "command": cmd["id"]}

    @app.post("/api/v5/models/settings")
    async def models_settings(request: Request):
        b = await body_of(request)
        if "judge_provider" in b:
            hub.config.set("judge_provider", str(b["judge_provider"] or "arena"))
        if "vision_threshold" in b:
            hub.config.set("vision_threshold", max(10, min(100, int(b["vision_threshold"] or 70))))
        return {"ok": True}

    @app.post("/api/v5/ui/open")
    async def ui_open(request: Request):
        """Розширення просить вікно програми відкрити сторінку (напр. чат)."""
        b = await body_of(request)
        broadcast("ui", {"route": str(b.get("route") or "")[:200]})
        return {"ok": True}

    @app.get("/api/v5/tests/image/{name}")
    def tests_image(name: str):
        for it in llm.test_items():
            if it["name"] == name and os.path.isfile(it["image"]):
                return FileResponse(it["image"])
        err(404, "Немає такого тесту")

    @app.post("/api/v5/tests/add")
    async def tests_add(file: UploadFile = File(...), desc: str = Form(...), name: str = Form("")):
        """Додати пару «зображення + опис» у папку тестів зору."""
        ext = os.path.splitext(file.filename or "")[1].lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
            err(400, "Потрібне зображення: png, jpg, webp або gif")
        if len(desc.strip()) < 40:
            err(400, "Опис закороткий — напишіть хоча б кілька речень, що саме на зображенні")
        base = "".join(c for c in (name or os.path.splitext(file.filename or "тест")[0]) if c not in '<>:"/\\|?*').strip()[:60] or "тест"
        os.makedirs(llm.tests_dir, exist_ok=True)
        stem, i = base, 2
        while any(os.path.exists(os.path.join(llm.tests_dir, stem + e)) for e in (ext, ".txt")):
            stem, i = f"{base} {i}", i + 1
        data = await file.read()
        with open(os.path.join(llm.tests_dir, stem + ext), "wb") as f:
            f.write(data)
        with open(os.path.join(llm.tests_dir, stem + ".txt"), "w", encoding="utf-8") as f:
            f.write(desc.strip() + "\n")
        hub.log.add("llm", f"Новий тест зору: {stem}")
        return {"ok": True, "name": stem}

    @app.post("/api/v5/tests/open")
    def tests_open():
        try:
            if os.name == "nt":
                os.startfile(llm.tests_dir)
        except Exception as e:
            err(500, str(e))
        return {"ok": True, "path": llm.tests_dir}

    @app.post("/api/v5/tests/{tid}/regrade")
    async def tests_regrade(tid: str):
        t = llm.tests.get(tid)
        if not t or not t.get("answer"):
            err(404, "Немає відповіді для повторної оцінки")
        t = await run_in_threadpool(llm.grade, tid, t["answer"])
        return {"ok": True, "test": t}

    # ── запуск (лаунчер розширення й головна програми) ──────────────────────
    @app.post("/api/v5/launch")
    async def launch(request: Request):
        b = await body_of(request)
        text = str(b.get("text") or "").strip()
        if not text:
            err(400, "Опишіть задачу")
        folders = [f for f in (b.get("folders") or []) if f in hub.folders.mapping]
        engine = b.get("engine") or {"provider": "arena-agent"}
        team = int(b.get("team") or 0)
        name = " ".join(text.split()[:6])[:60]
        if team > 1:
            if not folders:
                err(400, "Для команди виберіть папку проєкту")
            p = crew.create_project(name, text, folders, {"team_size": team, "vision_test": False})
            crew.start(p["id"])
            return {"ok": True, "kind": "crew", "id": p["id"]}
        c = chats.create(name, folders, goal=text)
        with chats.lock:
            c["vision_test"] = False
            c["plan_mode"] = bool(b.get("plan"))
            c["engine"] = engine
            if b.get("group"):
                c["group"] = str(b["group"])[:60]
        chats._save()
        if engine.get("provider") in (None, "", "arena-agent"):
            if bridge.status().get("connected"):
                bridge.command("new_agent", {"text": chat_invite_text(c), "code": c["code"], "url": bridge.settings.get("new_chat_url"),
                                             "files": v.launch_files(c)})
        else:
            orig_add(c["id"], text, "user", via="launch")
            if hub.localagent:
                hub.localagent.kick(c["id"])
        return {"ok": True, "kind": "chat", "id": c["id"]}

    # ── живий стан чату для програми ────────────────────────────────────────
    @app.get("/api/v5/chats/{cid}/live")
    def chat_live(cid: str):
        c = chat_of(cid)
        aid = (c.get("arena") or {}).get("chat_id") or ""
        st = v.storage(c)
        steps = (bridge.steps.get(aid) or {}) if aid else {}
        if not steps and hub.localagent:
            steps = hub.localagent.steps(cid)
        test = llm.tests.get(c.get("vision_test_id") or "") if c.get("vision_test_id") else None
        return {"plan": c.get("plan") or None, "plan_mode": bool(c.get("plan_mode")), "storage": st, "steps": steps,
                "vision_test": bool(c.get("vision_test")), "vision_ok": bool(c.get("vision_ok")), "test": test,
                "engine": c.get("engine") or {"provider": "arena-agent"}, "storage_warn_pending": bool(c.get("storage_warn_pending")),
                "local": hub.localagent.state(cid) if hub.localagent else None}

    @app.post("/api/v5/chats/{cid}/flags")
    async def chat_flags(cid: str, request: Request):
        c = chat_of(cid)
        b = await body_of(request)
        with chats.lock:
            for k in ("plan_mode",):
                if k in b:
                    c[k] = bool(b[k])
            if isinstance(b.get("engine"), dict):
                if b["engine"] != c.get("engine"):
                    c["vision_ok"] = False
                    c.pop("vision_test_id", None)
                c["engine"] = b["engine"]
            if (c.get("engine") or {}).get("provider", "arena-agent") != "arena-agent":
                c["vision_test"] = False
                c["vision_ok"] = False
                c.pop("vision_test_id", None)
        chats._save()
        chats._emit("updated", cid)
        return {"ok": True}

    @app.post("/api/v5/chats/{cid}/storage/refresh")
    def storage_refresh(cid: str):
        c = chat_of(cid)
        aid = (c.get("arena") or {}).get("chat_id")
        if not aid:
            err(409, "Чат ще не повʼязаний з arena.ai")
        cmd = bridge.command("ws_refresh", {"arena_id": aid}, arena_id=aid)
        return {"ok": True, "command": cmd["id"]}

    @app.post("/api/v5/chats/{cid}/storage/download")
    async def storage_download(cid: str, request: Request):
        c = chat_of(cid)
        b = await body_of(request)
        aid = (c.get("arena") or {}).get("chat_id")
        st = v.storage(c)
        if not aid or not st.get("root"):
            err(409, "Сховище агента ще не завантажене — відкрийте чат на arena.ai.")
        files = v.flatten(st["root"])
        want = b.get("paths")
        if want and not b.get("all"):
            sel = set()
            for p in want:
                p = str(p).strip("/")
                sel |= {f["path"] for f in files if f["path"] == p or f["path"].startswith(p + "/")}
            files = [f for f in files if f["path"] in sel]
        if not files:
            err(400, "Нічого завантажувати")
        requested = len(files)
        files = files[:5000]
        count = len(files)
        transfer_id = "dl-" + uuid.uuid4().hex[:20]
        total = sum(max(0, int(f.get("size") or 0)) for f in files)
        hub.activity.transfer(cid, transfer_id, f"Сховище Arena · {count} файлів", "download", "queued",
                              total, 0, total_files=count, done_files=0, detail="сховище-агента")
        cmd = bridge.command("ws_download", {"arena_id": aid, "files": files, "transfer_id": transfer_id}, arena_id=aid)
        hub.log.add("bridge", f"Завантаження зі сховища агента: {count} файлів → {st['local_dir']}")
        return {"ok": True, "command": cmd["id"], "transfer": transfer_id, "count": count,
                "truncated": requested > count, "dir": st["local_dir"]}

    @app.post("/api/v5/chats/{cid}/storage/warn")
    def storage_warn(cid: str):
        c = chat_of(cid)
        with chats.lock:
            c["storage_warn_pending"] = True
        chats._save()
        chats._emit("updated", cid)
        return {"ok": True}

    @app.post("/api/v5/chats/{cid}/storage/open")
    def storage_open(cid: str):
        c = chat_of(cid)
        d = v.storage(c).get("local_dir")
        os.makedirs(d, exist_ok=True)
        try:
            if os.name == "nt":
                os.startfile(d)
        except Exception:
            pass
        return {"ok": True, "path": d}

    @app.post("/api/v5/chats/{cid}/local/stop")
    def local_stop(cid: str):
        if hub.localagent:
            hub.localagent.stop(cid)
        return {"ok": True}

    @app.post("/api/v5/chats/{cid}/local/retry")
    def local_retry(cid: str):
        c = chat_of(cid)
        if not hub.localagent or not v.engine(c) or c.get("primary_side"):
            err(400, "Цей чат не використовує локальний агент")
        try:
            hub.localagent.retry(cid)
        except ValueError as e:
            err(409, str(e))
        return {"ok": True}

    # тест зору в команді: агент спершу проходить тест
    if crew is not None:
        orig_decide = crew._decide

        def decide(a):
            p = crew.projects.get(a["project"]) or {}
            if (p.get("settings") or {}).get("vision_test") and not a.get("vision_ok") and a.get("status") not in ("fired", "left"):
                tid = a.get("test_id")
                t = llm.tests.get(tid) if tid else None
                if t is None:
                    try:
                        t = llm.new_test("crew", a["id"], a.get("arena_chat_id") or "")
                        a["test_id"] = t["id"]
                    except Exception:
                        return orig_decide(a)
                if t["status"] in ("sent", "grading"):
                    return {"action": "test", "say": llm.test_text(t), "project": p.get("id")}
            return orig_decide(a)
        crew._decide = decide

        orig_hire = crew.hire

        def hire(pid, count=1, by="user"):
            p = crew.projects.get(pid) or {}
            if not (p.get("settings") or {}).get("vision_test"):
                return orig_hire(pid, count, by)
            # з тестом зору: зображення прикріплюється до першого повідомлення нового агента
            saved = bridge.command
            out = []

            def cmd_with_test(ctype, payload=None, arena_id="", chat_id=None):
                if ctype == "new_agent" and payload and payload.get("agent"):
                    a = crew.agents.get(payload["agent"])
                    try:
                        t = llm.new_test("crew", payload["agent"])
                        if a is not None:
                            a["test_id"] = t["id"]
                        payload["files"] = [t["fid"]]
                        payload["text"] += ("\n\n🧪 Спершу ТЕСТ ЗОРУ: опиши прикріплене зображення максимально детально й надішли "
                                            "`python3 hub.py test --file опис.md`. Роботу отримаєш після тесту.")
                    except Exception:
                        pass
                return saved(ctype, payload, arena_id=arena_id, chat_id=chat_id)
            bridge.command = cmd_with_test
            try:
                out = orig_hire(pid, count, by)
            finally:
                bridge.command = saved
            return out
        crew.hire = hire

    return v


# Per-chat options and launch
# ──────────────────────────────────────────────────────────────────────
ACCESS_CTX = contextvars.ContextVar("hub_access", default="")
LEVELS = ("readonly", "ask", "safe", "full")
# ліміти довжини повідомлення на сайтах (символів); точне значення розширення бере зі сторінки, якщо сайт його задає
SITE_AGENTS = ("qwen", "zai")          # 6.0: сайти з власним агентним режимом
INPUT_LIMITS = {"arena-agent": 120000, "arena": 120000, "arena-video": 2500, "deepseek": 100000, "qwen": 100000, "zai": 100000, "aistudio": 500000, "google": 1800, "designarena": 20000}


def register_launch(app, hub, ctx, who, err, body_of, broadcast):
    import hub_runtime.api.activity as hub_activity
    chats, bridge, llm, crew = hub.chats, hub.bridge, hub.llm, hub.crew
    # команда: двигун (Arena-агенти або GLM на Z.ai), налаштування сайту й рівень доступу зберігаються в проєкті
    if not getattr(hub.paths, 'public_install', False):
        try:
            import hub_runtime.agents.team as hub_crew
            for k, v in (("engine", "arena-agent"), ("provider_opts", {}), ("access", ""), ("vision_test", False)):
                hub_crew.DEFAULT_SETTINGS.setdefault(k, v)
        except Exception:
            pass

        # ── доступ на рівні чату ───────────────────────────────────────────────
    def chat_access(kind, obj):
        if kind == "chat":
            a = (obj or {}).get("access")
        else:
            p = crew.projects.get((obj or {}).get("project")) if crew else None
            a = ((p or {}).get("settings") or {}).get("access")
        return a if a in LEVELS else hub_activity.access_mode(hub)
    hub.chat_access = chat_access
    hub.access_ctx = ACCESS_CTX

    ap = hub.approvals
    orig_need = ap.needs_approval

    def needs_approval(kind, text):
        a = ACCESS_CTX.get()
        if a == "full":
            return False, ""
        if a in ("ask", "readonly"):
            return True, "доступ цього чату: «питати про все»" if a == "ask" else "доступ цього чату: «лише читання»"
        if a == "safe":
            if kind == "process":
                return True, "завершення процесу"
            pat = ap.is_dangerous(text) if kind == "shell" else None
            return (True, f"небезпечний шаблон: {pat}") if pat else (False, "")
        return orig_need(kind, text)
    ap.needs_approval = needs_approval

    def wait_approval(kind, text, detail):
        rec = ap.create(kind, text, detail, runner=lambda: {"ok": True})
        t_end = now() + 150
        while now() < t_end and rec["state"] in ("pending", "approved"):
            time.sleep(0.8)
        return rec["state"] == "done"
    hub.wait_approval = wait_approval

    # ── запуск задачі (головна): папка, доступ, агентний режим, файли, налаштування сайту ──
    orig_launch = None
    for r in app.router.routes:
        if getattr(r, "path", "") == "/api/v5/launch" and "POST" in getattr(r, "methods", set()):
            orig_launch = r
    if orig_launch is not None:
        app.router.routes.remove(orig_launch)

    @app.post("/api/v5/launch")
    async def launch(request: Request):
        b = await body_of(request)
        if getattr(hub.paths, "public_install", False):
            selected = b.get("engine") if isinstance(b.get("engine"), dict) else {}
            if selected.get("provider") != "workbuddy":
                err(409, "Select an official CodeBuddy CLI model or install its provider module")
            if int(b.get("team") or 0) > 1:
                err(409, "Legacy Hub team module is not installed")
        # 6.6: версійні модулі більше не перереєстровують цей маршрут — вони додають
        # хуки. Хуки «до» бачать тіло запиту, хуки «після» — результат.
        _hooks = getattr(hub, "launch_hooks", None)
        if _hooks is not None:
            b = _hooks.run_before(hub, b) or b
        text = str(b.get("text") or "").strip()
        files = [f for f in (b.get("files") or []) if isinstance(f, dict) and f.get("path") and os.path.isfile(f["path"])]
        if not text and not files:
            err(400, "Опишіть задачу")
        folders = [f for f in (b.get("folders") or []) if f in hub.folders.mapping]
        engine = b.get("engine") or {"provider": "arena-agent"}
        prov = engine.get("provider") or "arena-agent"
        if prov=="workbuddy" and getattr(hub.paths,"public_install",False):
            if "agent_mode" in b and type(b["agent_mode"]) is not bool:err(400,"Invalid CodeBuddy task mode")
            if "agent_mode" not in b:b["agent_mode"]=bool(folders)
            if folders and not b["agent_mode"]:err(400,"Enable agent mode to use the selected working folder")
            import wb_preferences
            try:b["provider_opts"]=wb_preferences.native_preferences(revision=b.get("provider_opts"),engine=engine)
            except (ValueError,TypeError):err(400,"Invalid CodeBuddy task settings")
        access = b.get("access") if b.get("access") in LEVELS else hub_activity.access_mode(hub)
        agent_mode = True if prov == "arena-agent" else (bool(b.get("agent_mode")) and prov not in ("google", "designarena"))
        team = int(b.get("team") or 0)
        name = " ".join((text or (files[0]["name"] if files else "Чат")).split()[:6])[:60]
        if team > 1:
            if not folders:
                err(400, "Для команди виберіть папку проєкту")
            settings = {"team_size": team, "vision_test": False, "access": access,
                        "engine": prov if prov in ("arena-agent", "zai") else "arena-agent", "provider_opts": b.get("provider_opts") or {}}
            p = crew.create_project(name, text, folders, settings)
            crew.start(p["id"])
            _res = {"ok": True, "kind": "crew", "id": p["id"]}
            return _hooks.run_after(hub, b, _res) if _hooks is not None else _res
        if not agent_mode:
            folders = []                      # простий чат з моделлю — без папок і без доступу до ПК
        c = chats.create(name, folders, goal=text)
        with chats.lock:
            c["vision_test"] = False
            c["plan_mode"] = bool(b.get("plan")) and agent_mode
            c["engine"] = engine
            c["access"] = access
            c["agent_mode"] = agent_mode
            c["provider_opts"] = b.get("provider_opts") or {}
        chats._save()
        if getattr(hub, "activity", None):
            for i, f in enumerate(files):
                try: n = os.path.getsize(f["path"])
                except OSError: n = 0
                hub.activity.transfer(c["id"], f"launch-{c['id']}-{int(now() * 1000)}-{i}", f.get("name") or "Файл",
                                      "upload", "done", n, n, detail="файли-від-власника")
        conversation_tools = hub.conversation_tools
        if prov == "arena-agent":
            if files:
                chats.add_message(c["id"], text or "📎 Файли на перегляд", "user", via="launch", attachments=[{"name": f.get("name"), "path": f["path"]} for f in files])
            if bridge.status().get("connected"):
                bridge.command("new_agent", {"text": hub.chat_invite_text(c), "code": c["code"], "url": bridge.settings.get("new_chat_url"),
                                             "files": conversation_tools.launch_files(c)})
        elif prov in SITE_AGENTS and agent_mode:
            # 6.0: агентний режим самого сайту (Qwen · Режим агента, Z.ai) — як arena.ai: запрошення в новий чат сайту,
            # агент підключається до хаба сам; нові повідомлення будять його через вкладку сайту
            if files:
                chats.add_message(c["id"], text or "📎 Файли на перегляд", "user", via="launch", attachments=[{"name": f.get("name"), "path": f["path"]} for f in files])
            with chats.lock:
                c["site_agent"] = {"provider": prov, "url": "", "state": "starting"}
            chats._save()
            if bridge.status().get("connected"):
                bridge.command("new_agent", {"provider": prov, "text": hub.chat_invite_text(c), "code": c["code"], "chat": c["id"],
                                             "opts": {**(b.get("provider_opts") or {}), "agent": True}, "files": conversation_tools.launch_files(c)})
        else:
            chats.add_message(c["id"], text or "📎 Файли на перегляд", "user", via="launch",
                              attachments=[{"name": f.get("name"), "path": f["path"]} for f in files])
            if hub.localagent:
                hub.localagent.kick(c["id"])
        _res = {"ok": True, "kind": "chat", "id": c["id"]}
        return _hooks.run_after(hub, b, _res) if _hooks is not None else _res

    # файли до нової задачі (кнопка «+» на головній) — ще до створення чату
    @app.post("/api/v5/launch/attach")
    async def launch_attach(file: UploadFile = File(...)):
        d = os.path.join(hub.paths.upload_dir, "launch")
        os.makedirs(d, exist_ok=True)
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", os.path.basename(file.filename or "file"))[:120]
        dest, n = await store_upload(d, name, file, first=int(now() * 1000))
        return {"ok": True, "name": name, "path": dest, "size": n}

    # налаштування чату: доступ, агентний режим, налаштування сайту
    @app.post("/api/v5/chats/{cid}/settings")
    async def chat_settings(cid: str, request: Request):
        c = chats.get(cid)
        if not c:
            err(404, "Чат не знайдено")
        b = await body_of(request)
        # Contextual preference validation/merge happens while holding the chat lock,
        # never over a stale snapshot taken before the lock.
        native=getattr(hub.paths,"public_install",False) and (c.get("engine") or {}).get("provider")=="workbuddy"
        with chats.lock:
            if native and ("provider_opts" in b or "provider_opts_patch" in b):
                import wb_preferences
                try:b["provider_opts"]=wb_preferences.revise_chat_preferences(c.get("provider_opts") or {},b.get("provider_opts"),b.get("provider_opts_patch"))
                except (ValueError,TypeError):err(400,"Invalid CodeBuddy task settings patch")
            elif "provider_opts_patch" in b:err(400,"Unsupported task settings patch")
            if b.get("access") in LEVELS:
                c["access"] = b["access"]
            if "agent_mode" in b:
                c["agent_mode"] = bool(b["agent_mode"])
            if isinstance(b.get("provider_opts"), dict):
                c["provider_opts"] = b["provider_opts"]
                if c.get("vision_test"):
                    c["vision_ok"] = False
                    c.pop("vision_test_id", None)
        chats._save()
        chats._emit("updated", cid)
        return {"ok": True}

    # ── що можна вибрати на сайті моделі (читає розширення зі сторінки) ────
    def opts_file():
        return os.path.join(hub.paths.providers, "provider_options.json")

    def opts_all():
        try:
            return json.load(open(opts_file(), encoding="utf-8"))
        except Exception:
            return {}

    @app.get("/api/v5/providers/{pid}/options")
    def provider_options(pid: str):
        d = opts_all().get(pid) or {}
        d["limit"] = d.get("max_length") or INPUT_LIMITS.get(pid)
        return d

    @app.post("/api/v5/providers/{pid}/options/refresh")
    async def provider_options_refresh(pid: str, session: str = "", full: int = 0):
        if pid not in ("deepseek", "qwen", "zai", "aistudio", "designarena", "google"):
            err(400, "Для цього сайту налаштувань немає")
        if not bridge.status().get("connected"):
            err(409, "Розширення Chrome не підключене")
        cmd = bridge.command("prov_options", {"provider": pid, "session": session, "full": bool(full)})
        res = await run_in_threadpool(bridge.wait_result, cmd["id"], 300 if full else 90)
        if not res or not res.get("ok"):
            err(503, (res or {}).get("error") or "Сайт не відповів")
        data = res.get("data") or {}
        data["ts"] = now()
        all_ = opts_all()
        prev = all_.get(pid) or {}
        if isinstance(prev.get("model_settings"), dict) and isinstance(data.get("model_settings"), dict):
            data["model_settings"] = {**prev["model_settings"], **data["model_settings"]}
        all_[pid] = data
        try:
            os.makedirs(hub.paths.providers, exist_ok=True)
            with open(opts_file(), "w", encoding="utf-8") as f:
                json.dump(all_, f, ensure_ascii=False, indent=1)
        except Exception:
            pass
        data["limit"] = data.get("max_length") or INPUT_LIMITS.get(pid)
        return data

    @app.get("/api/v5/limits")
    def limits():
        out = dict(INPUT_LIMITS)
        for pid, d in opts_all().items():
            if d.get("max_length"):
                out[pid] = int(d["max_length"])
        return out

    # Compatibility: old clients must not modify signed code/icon assets.
    @app.post("/api/v5/app-icon")
    @app.delete("/api/v5/app-icon")
    def legacy_app_icon():
        err(410, "Виберіть один зі значків Hub у налаштуваннях.")

    # у список чатів для інтерфейсу — індивідуальний доступ, агентний режим і налаштування сайту
    orig_public = chats.public

    def public(c, *a, **k):
        out = orig_public(c, *a, **k)
        out["access"] = c.get("access") or ""
        out["agent_mode"] = c.get("agent_mode") is not False
        out["provider_opts"] = c.get("provider_opts") or {}
        return out
    chats.public = public

    # ── розширенню — лише актуальні чати й команди ─────────────────────────
    orig_view = bridge.view

    def view():
        v = orig_view()
        keep = {}
        for aid, r in (v.get("arena") or {}).items():
            raw = bridge.arena.get(aid) or {}
            linked_chat = raw.get("hub_chat") and chats.get(raw["hub_chat"])
            linked_agent = raw.get("crew_agent") and crew is not None and crew.agents.get(raw["crew_agent"])
            side_chat = hub.side is not None and any(s.get("session") == aid for s in hub.side.items.values())
            if linked_chat or linked_agent or side_chat or r.get("health") == "dead" or r.get("hidden") or (r.get("folder") and not raw.get("hub_chat") and not raw.get("crew_agent")):
                keep[aid] = r
        v["arena"] = keep
        used = {r.get("folder") for r in keep.values() if r.get("folder")}
        v["folders"] = [f for f in v.get("folders") or [] if f in used or not f.startswith(("Хаб · ", "Команда ·"))]
        return v
    bridge.view = view

    # агенти команди на Z.ai (GLM в агентному режимі): запрошення відкривається на chat.z.ai з вибраними налаштуваннями
    orig_command = bridge.command

    def command(ctype, payload=None, arena_id="", chat_id=None):
        if ctype == "new_agent" and payload and payload.get("agent") and crew is not None:
            a = crew.agents.get(payload["agent"]) or {}
            p = crew.projects.get(a.get("project")) or {}
            st = p.get("settings") or {}
            if st.get("engine") == "zai":
                payload = dict(payload, provider="zai", opts=st.get("provider_opts") or {})
        return orig_command(ctype, payload, arena_id=arena_id, chat_id=chat_id)
    bridge.command = command

    # розширення бачить: чати хаба окремою секцією, старі групи згорнуті — завжди
    bridge.settings["hide_linked_in_arena"] = True
    bridge.settings["collapse_old"] = True
    return True


# Arena and quick chats
# ──────────────────────────────────────────────────────────────────────
def safe(s, n=60):
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(s or "")).strip(" .")
    return (s or "чат")[:n]


def register_arena(app, hub, ctx, who, err, body_of, broadcast):
    import hub_runtime.api.activity as hub_activity
    chats, bridge, side, live = hub.chats, hub.bridge, hub.side, hub.live
    data = hub.paths.agent_data

    # ── 1. модальність Auto для arena.ai ────────────────────────────────────
    hub_activity.MODALITIES.setdefault("auto", "Авто")

    # ── 2. папка чату: лише повідомлення людини; відповіді агента — окремо ──
    replies_root = hub.paths.replies

    def replies_dir(c):
        d = os.path.join(replies_root, safe(c.get("name")) + " · " + c["id"])
        os.makedirs(d, exist_ok=True)
        return d

    def who_of(m):
        return "користувач" if m.get("sender") == "user" else core_slug(m.get("agent_name") or "агент")

    def core_slug(s):
        s = re.sub(r"[^\w\-]+", "-", str(s or "агент"), flags=re.U).strip("-").lower()
        return (s or "агент")[:24]

    def message_by_id(c, mid):
        try:
            mid = int(mid)
        except Exception:
            return None
        return next((m for m in chats._load_messages(c["id"]) if int(m.get("id") or 0) == mid), None)

    def write_user_files(c, m):
        return      # 6.5: папку «повідомлення» прибрано — агент отримує текст через `hub.py next`, уся переписка в історія.md
        base = c.get("folder") or ""
        if not base:
            return
        mdir = os.path.join(base, "повідомлення")
        os.makedirs(mdir, exist_ok=True)
        mid = int(m.get("id") or 0)
        body = chats._message_md(m, with_head=True)
        src = message_by_id(c, m.get("reply_to")) if m.get("reply_to") else None
        if src and src.get("sender") != "user":
            body += (f"\n\n---\n\n> Це звернення стосується твого повідомлення #{src.get('id')} — його текст поруч у файлі "
                     f"`{mid:04d}-цитата-{int(src.get('id') or 0):04d}.md`.\n")
            try:
                with open(os.path.join(mdir, f"{mid:04d}-цитата-{int(src.get('id') or 0):04d}.md"), "w", encoding="utf-8") as f:
                    f.write(f"# Твоє повідомлення #{src.get('id')}, на яке відповідає користувач\n\n" + (src.get("text") or "").strip() + "\n")
            except Exception:
                pass
        with open(os.path.join(mdir, f"{mid:04d}-користувач.md"), "w", encoding="utf-8") as f:
            f.write(body)

    def write_reply_file(c, m):
        try:
            d = replies_dir(c)
            with open(os.path.join(d, f"{int(m.get('id') or 0):04d}-{who_of(m)}.md"), "w", encoding="utf-8") as f:
                f.write(chats._message_md(m, with_head=True))
        except Exception:
            pass

    def rebuild_history(c):
        base = c.get("folder") or ""
        if not base:
            return
        try:
            os.makedirs(base, exist_ok=True)
            msgs = [m for m in chats._load_messages(c["id"]) if m.get("sender") == "user"]
            head = [f"# {c.get('name') or c['id']}", "",
                    f"Код чату: `{c.get('code') or ''}` · ID: `{c['id']}` · Створено: {c.get('created') or ''}", "",
                    "_Тут лише повідомлення користувача. Свої відповіді ти вже надіслав — їх тут немає._", ""]
            if c.get("goal"):
                head += [f"**Мета:** {c['goal']}", ""]
            blocks = []
            for m in msgs:
                b = chats._message_md(m, with_head=False)
                src = message_by_id(c, m.get("reply_to")) if m.get("reply_to") else None
                if src and src.get("sender") != "user":
                    q = "\n".join("> " + x for x in (src.get("text") or "").strip().splitlines()[:40])
                    b = f"↪ У відповідь на твоє повідомлення #{src.get('id')}:\n{q}\n\n" + b
                blocks.append(f"### #{m.get('id')} · {m.get('timestamp') or ''}\n\n" + b)
            body = "\n".join(head) + ("\n---\n\n" + "\n---\n\n".join(blocks) if blocks else "_Повідомлень ще немає._\n")
            tmp = os.path.join(base, "історія.md.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(body)
            os.replace(tmp, os.path.join(base, "історія.md"))
        except Exception:
            pass

    def export_message(c, m):
        try:
            if m.get("sender") == "user":
                write_user_files(c, m)
                m["file"] = f"{int(m.get('id') or 0):04d}-користувач.md"
            else:
                write_reply_file(c, m)
        except Exception:
            pass
        rebuild_history(c)

    chats._rebuild_history = rebuild_history
    chats._export_message = export_message
    chats._append_history_fast = export_message

    # у вкладку arena.ai — і текст повідомлення агента, на яке відповідає людина
    orig_wake = chats._build_wake_payload

    def build_wake_payload(c, pending_msgs):
        out = []
        for m in pending_msgs:
            src = message_by_id(c, m.get("reply_to")) if m.get("reply_to") else None
            if src and src.get("sender") != "user" and "⟦hub-quote⟧" not in (m.get("text") or ""):
                q = "\n".join("> " + x for x in (src.get("text") or "").strip().splitlines()[:30])[:3000]
                m = dict(m, text=f"↪ Стосовно твого повідомлення #{src.get('id')}:\n{q}\n\n" + (m.get("text") or ""))
            out.append(m)
        return orig_wake(c, out)
    chats._build_wake_payload = build_wake_payload

    # ── 3. кроки агента arena.ai: структуровано, з історією ходів ───────────
    turns_dir = os.path.join(data, "chat_turns")
    turns_lock = threading.RLock()

    def turns_file(cid):
        return os.path.join(turns_dir, re.sub(r"[^\w\-]", "_", cid) + ".json")

    def turns_load(cid):
        try:
            with open(turns_file(cid), encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def clean_parts(parts):
        out = []
        for p in (parts or [])[-160:]:
            if not isinstance(p, dict) or p.get("t") not in ("text", "think", "tool", "search", "file", "artifact"):
                continue
            q = {"t": p["t"]}
            for k, n in (("md", 30000), ("title", 220), ("body", 6000), ("tool", 40), ("dur", 20), ("sub", 120)):
                if p.get(k):
                    q[k] = str(p[k])[:n]
            if p.get("items"):
                q["items"] = [str(x)[:220] for x in p["items"][:20]]
            if p.get("sections"):
                q["sections"] = [{"label": str(s.get("label") or "")[:30], "text": str(s.get("text") or "")[:3000]}
                                 for s in p["sections"][:4] if isinstance(s, dict)]
            if p.get("status"):
                q["status"] = str(p["status"])[:10]
            if p.get("ts"):
                try:
                    q["ts"] = float(p["ts"])
                except (TypeError, ValueError):
                    pass
            out.append(q)
        return out

    # Додаємо стабільний час появи кожної частини. Без цього UI не може
    # перемежувати події Arena з діями ПК в одному хронологічному потоці.
    live.part_ts = getattr(live, "part_ts", {})
    orig_new_turn = live.new_turn

    def new_turn(aid):
        with live.lock:
            live.part_ts.pop(str(aid), None)
        return orig_new_turn(aid)
    live.new_turn = new_turn

    orig_put = live.put_arena

    def _part_key(p, i):
        return f"{i}:{p.get('t','')}:{p.get('tool','')}:{p.get('title','')[:100]}"

    def put_arena(aid, d):
        aid = str(aid)
        with live.lock:
            previous = live.arena.get(aid) or {}
            previous_parts = list(previous.get("parts") or [])
        rec = orig_put(aid, d)
        if isinstance(d.get("parts"), list):
            cleaned = clean_parts(d["parts"])
            # Якщо DOM тимчасово повернув порожній/частковий список, не стираємо
            # вже зібрані кроки. Переносимо їх лише за спільного префікса — щоб
            # випадково не змішати два різні ходи.
            if previous_parts and len(cleaned) < len(previous_parts):
                # Повертаємо пропущену DOM-віртуалізацією/знімком частину хвоста;
                # новий Arena-чат має окремий aid, а новий запит у чаті очищає Live.
                cleaned.extend(previous_parts[len(cleaned):])
            with live.lock:
                seen = live.part_ts.setdefault(aid, {})
                for i, part in enumerate(cleaned):
                    key = _part_key(part, i)
                    try:
                        ts = float(part.get("ts") or seen.setdefault(key, now()))
                    except (TypeError, ValueError):
                        ts = seen.setdefault(key, now())
                    seen.setdefault(key, ts)
                    part["ts"] = ts
                if len(seen) > 500:
                    live.part_ts[aid] = dict(list(seen.items())[-250:])
                rec["parts"] = cleaned
                # «живий текст» — лише остання проза після останнього кроку (без міркувань)
                tail = []
                for part in reversed(rec["parts"]):
                    if part["t"] != "text":
                        break
                    tail.insert(0, part.get("md") or "")
                rec["text"] = "\n\n".join(tail)[-20000:]
                rec["thinking"] = ""
        elif previous_parts:
            # Невдалий DOM-знімок не повинен прибирати останній валідний список.
            with live.lock:
                rec["parts"] = previous_parts
        # зберегти хід у історію чату
        r = bridge.rec(str(aid), create=False) or {}
        cid = r.get("hub_chat")
        if cid and rec.get("parts"):
            c = chats.get(cid)
            if c:
                msgs = chats._load_messages(cid)
                lu = next((m for m in reversed(msgs) if m.get("sender") == "user"), None)
                key = str((lu or {}).get("id") or 0)
                with turns_lock:
                    t = turns_load(cid)
                    t[key] = {"parts": rec["parts"], "ts": now(), "generating": bool(rec.get("generating"))}
                    if len(t) > 200:
                        for k in sorted(t, key=lambda x: t[x].get("ts") or 0)[:-200]:
                            t.pop(k, None)
                    try:
                        tmp = turns_file(cid) + ".tmp"
                        os.makedirs(turns_dir, exist_ok=True)
                        with open(tmp, "w", encoding="utf-8") as f:
                            json.dump(t, f, ensure_ascii=False)
                        os.replace(tmp, turns_file(cid))
                    except Exception:
                        pass
        return rec
    live.put_arena = put_arena

    @app.get("/api/v5/chats/{cid}/turns")
    def chat_turns(cid: str):
        if not chats.get(cid):
            err(404, "Чат не знайдено")
        with turns_lock:
            t = turns_load(cid)
        # завершені ходи — вже не «живі»
        c = chats.get(cid)
        aid = (c.get("arena") or {}).get("chat_id") or ""
        cur = live.arena.get(aid) or {}
        for k, v in t.items():
            if v.get("generating") and (not cur.get("generating") or now() - float(v.get("ts") or 0) > 600):
                v["generating"] = False
        return {"turns": t}

    # ── 4. Arena Battle / Side by Side / Direct як основний чат ─────────────
    orig_for_chat = side.for_chat

    def for_chat(cid, archived=None):
        return [s for s in orig_for_chat(cid, archived) if not s.get("primary")]
    side.for_chat = for_chat

    orig_emit = side._emit

    def side_emit(s, kind="update"):
        orig_emit(s, kind)
        if s.get("primary") and s.get("chat"):
            c = chats.get(s["chat"])
            if c:
                with chats.lock:
                    c["last_activity_ts"] = now()
    side._emit = side_emit

    # 6.6: /api/v5/launch більше не перереєструється — маршрут один (з hub_conversations),
    # а особлива логіка 5.5 (side-by-side/battle/direct для провайдера arena)
    # стала before-хуком. Хук може «перехопити» запуск: якщо він повертає
    # готовий результат у hub._launch_short_circuit, базовий обробник його віддає.
    def launch55_before(hub_, b_):
        """5.5: позначити в тілі, що запит іде на side-by-side/battle (див. нижче)."""
        b_ = dict(b_ or {})
        eng = b_.get("engine") or {}
        b_["_side_mode"] = eng.get("mode") in ("battle", "side-by-side", "direct")
        return b_

    @app.post("/api/v5/launch/side")
    async def launch_side(request: Request):
        """Окремий маршрут для side-by-side/battle — без перехоплення основного."""
        return await _launch55_impl(request)

    async def _launch55_impl(request: Request):
        b = await body_of(request)
        engine = b.get("engine") or {}
        prov = engine.get("provider") or "arena-agent"
        text = str(b.get("text") or "").strip()
        if prov == "arena" and engine.get("mode") in ("battle", "side-by-side", "direct") and int(b.get("team") or 0) <= 1:
            if not text:
                err(400, "Напишіть запит")
            mode = engine["mode"]
            modality = engine.get("modality") or "chat"
            if modality not in hub_activity.MODALITIES:
                modality = "chat"
            name = " ".join(text.split()[:6])[:60]
            c = chats.create(name, [], goal=text)
            try:
                s = side.create(c["id"], mode, modality, engine.get("model") or "", engine.get("model_b") or "", text)
            except ValueError as e:
                chats._orig_delete(c["id"], remove_files=True) if hasattr(chats, "_orig_delete") else chats.delete(c["id"])
                err(400, str(e))
            with side.lock:
                s["primary"] = True
            side._save()
            with chats.lock:
                c["engine"] = {"provider": "arena", "mode": mode, "modality": modality, "model": engine.get("model") or "", "model_b": engine.get("model_b") or ""}
                c["primary_side"] = s["id"]
                c["agent_mode"] = False
                c["access"] = "readonly"
            chats._save()
            return {"ok": True, "kind": "chat", "id": c["id"]}
        if v54_launch is None:
            err(500, "Запуск недоступний")
        res = await v54_launch(request)
        # Arena · Агент: перше повідомлення людини видно в чаті (агенту воно вже пішло в запрошенні)
        try:
            if prov == "arena-agent" and res.get("kind") == "chat" and text:
                cid = res["id"]
                if not any(m.get("sender") == "user" for m in chats._load_messages(cid)):
                    chats.add_message(cid, text, "user", via="launch")
        except Exception:
            pass
        return res

    @app.post("/api/v5/chats/{cid}/primary/send")
    async def primary_send(cid: str, request: Request):
        c = chats.get(cid)
        if not c or not c.get("primary_side"):
            err(404, "Чат не знайдено")
        b = await body_of(request)
        try:
            s = side.send(c["primary_side"], str(b.get("prompt") or ""))
        except ValueError as e:
            err(400, str(e))
        with chats.lock:
            c["last_activity_ts"] = now()
        return {"ok": True, "item": side.public(s)}

    @app.get("/api/v5/chats/{cid}/primary")
    def primary_get(cid: str):
        c = chats.get(cid)
        if not c or not c.get("primary_side"):
            err(404, "Чат не знайдено")
        s = side.items.get(c["primary_side"])
        if not s:
            err(404, "Розмову не знайдено")
        return {"item": side.public(s)}

    orig_public = chats.public

    def public(c, *a, **k):
        out = orig_public(c, *a, **k)
        out["primary_side"] = c.get("primary_side") or ""
        out["pending_invite"] = bool(c.get("pending_invite")) and not c.get("agent_seen_ts")
        return out
    chats.public = public

    # ── 5. швидке запрошення (картка тунелю на головній) ───────────────────
    def quick_chat():
        for c in chats.all(include_archived=False):
            if c.get("pending_invite") and not c.get("agent_seen_ts"):
                return c
        c = chats.create("Новий чат з агентом", [], goal="")
        with chats.lock:
            c["pending_invite"] = True
            c["engine"] = {"provider": "arena-agent"}
        chats._save()
        return c

    @app.get("/api/v5/invite/quick")
    def invite_quick():
        c = quick_chat()
        return {"text": hub_activity.access_prompt(hub, c["code"], ""), "chat": c["id"], "code": c["code"],
                "url": hub.tunnel_url or "", "directory": hub_activity.directory_urls(hub)}

    orig_bind = chats.bind

    def bind(code, agent_name=""):
        c = orig_bind(code, agent_name)
        if c.get("pending_invite"):
            with chats.lock:
                c["pending_invite"] = False
                if agent_name and c.get("name") == "Новий чат з агентом":
                    c["name"] = f"Чат з {str(agent_name)[:40]}"
            chats._save()
            broadcast("chats", {"kind": "invite-used", "chat": c["id"]})
        return c
    chats.bind = bind

    # ── 6. сканер змін: без службових папок програми, без завалів копій ─────
    ch = getattr(hub, "changes", None)
    if ch is not None:
        ws = os.path.abspath(hub.paths.workspace)
        skip_roots = [os.path.join(ws, "_system"), os.path.join(ws, "_НА_ВИДАЛЕННЯ"), os.path.join(ws, "chats"),
                      hub.paths.agents, os.path.join(ws, "_updates"), os.path.join(ws, "arena_bridge_ext")]
        skip_roots = [os.path.abspath(x) for x in skip_roots]

        def internal(p):
            p = os.path.abspath(p)
            return any(p == r or p.startswith(r + os.sep) for r in skip_roots)

        ch.skip_path = internal

        orig_scan = ch._scan_root

        def scan_root(root):
            return {p: v for p, v in orig_scan(root).items() if not internal(p)}
        ch._scan_root = scan_root

        orig_emitc = ch._emit_change

        def emit_change(path, *a, **k):
            if internal(path):
                return
            return orig_emitc(path, *a, **k)
        ch._emit_change = emit_change

        def prune():
            try:
                d = ch.diff_dir
                files = sorted((os.path.join(d, f) for f in os.listdir(d)), key=lambda x: os.path.getmtime(x))
                cutoff = now() - 7 * 86400
                total = sum(os.path.getsize(f) for f in files)
                for f in files:
                    if os.path.getmtime(f) < cutoff or len(files) > 1500 or total > 40 * 1024 * 1024:
                        try:
                            total -= os.path.getsize(f)
                            os.remove(f)
                            files = files[1:]
                        except Exception:
                            pass
                # записи про службові файли — прибрати з сьогоднішнього журналу
                with ch.lock:
                    ch.items = [x for x in ch.items if not internal(x.get("path") or "")]
            except Exception:
                pass

        def prune_loop():
            while True:
                prune()
                time.sleep(3600)
        threading.Thread(target=prune_loop, daemon=True, name="changes-prune").start()

    hub.log.add("system", "Модуль 5.5 підключено")
    hooks = getattr(hub, "launch_hooks", None)
    if hooks is not None:
        hooks.add_before(launch55_before, "5.5-side-mode")

    return True


# Vision and sidebar
# ──────────────────────────────────────────────────────────────────────
def register_vision(app, hub, ctx, who, err, body_of, broadcast):
    llm = getattr(hub, "llm", None)
    cfg = hub.config

    def clean_tests(force_all=False):
        """Прибирає зламані/завислі результати тесту зору (помилка судді, «агент ще описує» понад 30 хв)."""
        if llm is None:
            return 0
        n = 0
        with llm.lock:
            for tid, t in list(llm.tests.items()):
                age = time.time() - float(t.get("created_ts") or 0)
                broken = t.get("status") == "error" or t.get("verdict") == "error" or \
                    (t.get("status") in ("sent", "grading") and age > 1800)
                if force_all or broken:
                    llm.tests.pop(tid, None)
                    n += 1
        if n:
            llm._save()
        return n

    # ── розширення arena.ai: бічна панель = актуальний стан програми ─────────────
    bridge = getattr(hub, "bridge", None)
    chats = getattr(hub, "chats", None)
    crew = getattr(hub, "crew", None)

    def chat_group(c):
        if c.get("group"):
            return str(c["group"])[:60]
        try:
            fl = chats.folder_names(c)
            return fl[0]["name"] if fl else ""
        except Exception:
            return ""

    def live_link(raw):
        """Чат/агент програми, до якого привʼязаний чат arena.ai (лише ті, що існують зараз)."""
        c = raw.get("hub_chat") and chats is not None and chats.get(raw["hub_chat"])
        if c and not c.get("archived"):
            return "chat", c
        a = raw.get("crew_agent") and crew is not None and crew.agents.get(raw["crew_agent"])
        if a:
            return "agent", a
        side = getattr(hub, "side", None)
        if side is not None and any(x.get("session") == raw.get("id") for x in side.items.values()):
            return "side", None
        return "", None

    def clean_bridge():
        """Прибирає з памʼяті розширення чати й папки, яких у програмі вже немає (і «мертві» без привʼязки)."""
        if bridge is None:
            return 0
        n = 0
        with bridge.lock:
            for aid, raw in list(bridge.arena.items()):
                kind, _obj = live_link(raw)
                if kind or raw.get("queue") or (raw.get("hidden") and raw.get("health") != "dead"):
                    continue
                bridge.arena.pop(aid, None)
                n += 1
            bridge.folders = []
        bridge._save()
        return n

    if bridge is not None:
        orig_view = bridge.view

        def view():
            v = orig_view()
            keep = {}
            for aid, r in (v.get("arena") or {}).items():
                raw = bridge.arena.get(aid) or {}
                kind, obj = live_link(raw)
                if kind == "chat":
                    r["folder"] = chat_group(obj)
                    if obj.get("health") != "dead" and r.get("health") == "dead":
                        pass                                   # агент «мертвий», але чат програми живий — показуємо стан
                elif kind == "agent":
                    p = crew.projects.get(obj.get("project")) if crew is not None else None
                    r["folder"] = "Команда · " + (p.get("name") if p else "")
                elif kind == "side":
                    r["folder"] = ""
                elif r.get("hidden") and r.get("health") != "dead":
                    keep[aid] = r                              # лише для приховування у списку arena.ai
                    continue
                else:
                    continue                                   # чат, якого в програмі вже немає, — не показуємо
                keep[aid] = r
            v["arena"] = keep
            v["folders"] = sorted({r.get("folder") for r in keep.values() if r.get("folder") and not r.get("hidden")})
            return v
        bridge.view = view

        # папка, вибрана в бічній панелі arena.ai, = папка чату в програмі (одна система папок)
        orig_organize = bridge.organize

        def organize(arena_id, folder=None, hidden=None, pinned=None, health=None, title=None):
            raw = bridge.arena.get(arena_id) or {}
            kind, obj = live_link(raw)
            if folder is not None and kind == "chat":
                try:
                    chats.set_group(obj["id"], str(folder or ""))
                except Exception:
                    pass
                folder = None
            return orig_organize(arena_id, folder=folder, hidden=hidden, pinned=pinned, health=health, title=title)
        bridge.organize = organize

    @app.post("/api/v5/bridge/clean")
    def bridge_clean():
        return {"ok": True, "removed": clean_bridge()}

    @app.post("/api/v5/tests/clear")
    async def tests_clear(request: Request):
        b = await body_of(request)
        return {"ok": True, "removed": clean_tests(bool(b.get("all")))}

    @app.delete("/api/v5/tests/result/{tid}")
    def tests_delete(tid: str):
        if llm is None or tid not in llm.tests:
            err(404, "Результат не знайдено")
        with llm.lock:
            llm.tests.pop(tid, None)
        llm._save()
        return {"ok": True}

    @app.post("/api/v5/models/judge")
    async def judge_settings(request: Request):
        b = await body_of(request)
        if "judge_model" in b:
            cfg.set("judge_model", str(b.get("judge_model") or ""))
        return {"ok": True, "judge_model": cfg.get("judge_model") or ""}

    @app.get("/api/v5/models/judge")
    def judge_get():
        return {"judge_provider": "google", "judge_model": cfg.get("judge_model") or ""}
