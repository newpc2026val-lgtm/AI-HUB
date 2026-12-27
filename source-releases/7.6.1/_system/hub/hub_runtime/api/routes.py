"""API orchestration, web interface and event stream."""

import asyncio
import base64
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import threading
import time

from fastapi import File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool

import hub_core as core
from hub_runtime.services.attachment_upload import store_upload


# Hub routes
# ──────────────────────────────────────────────────────────────────────
from hub_runtime import CODE_DIR as HERE
UI_DIR = os.path.join(os.path.dirname(HERE), "ui")
CLI_FILE = os.path.join(HERE, "agent_cli.py")
EXEMPT_PREFIXES = ("/cli", "/ui", "/f/")


class Ctx:
    """Що маршрутам v5 треба від основного API (перевірки, запуск команд)."""

    def __init__(self, **kw):
        self.__dict__.update(kw)


def register(app, hub, ctx):
    err = ctx.err
    chats = hub.chats
    folders = hub.folders
    bridge = hub.bridge
    crew = hub.crew

    def room_state():
        # The public core deliberately has no Rooms package. An absent room
        # instance is a capability boundary, not a broken connection.
        rooms = getattr(hub, "rooms", None)
        if rooms is None:
            return {"state": "off", "available": False, "installed": False}
        from hub_runtime.rooms.gateway import status as room_status
        return room_status(rooms)

    # ── живі події для інтерфейсу ───────────────────────────────────────────
    subscribers = set()
    loop_holder = {}

    def broadcast(kind, data):
        loop = loop_holder.get("loop")
        if not loop or not subscribers:
            return
        msg = json.dumps({"kind": kind, "data": data, "ts": time.time()}, ensure_ascii=False, default=str)
        for q in list(subscribers):
            try:
                loop.call_soon_threadsafe(q.put_nowait, msg)
            except Exception:
                pass

    hub.log.listeners.append(lambda rec: broadcast("log", rec))
    if chats is not None:
        chats.on_change(lambda p: broadcast("chat", p))
    if crew is not None:
        crew.listeners.append(lambda ev: broadcast("crew", ev))
    if bridge is not None:
        bridge.listeners.append(lambda ev: broadcast("bridge", ev))
    hub.approvals.listeners.append(lambda rec: broadcast("approval", {k: v for k, v in rec.items() if not k.startswith("_")}))
    if getattr(hub, "questions", None) is not None:
        hub.questions.listeners.append(lambda kind, item: broadcast("question", {"event": kind, "item": item}))

    @app.get("/api/v5/events")
    async def events(request: Request):
        loop_holder["loop"] = asyncio.get_running_loop()
        q = asyncio.Queue(maxsize=500)
        subscribers.add(q)

        async def gen():
            try:
                yield "retry: 2000\n\n"
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        msg = await asyncio.wait_for(q.get(), timeout=15)
                        yield f"data: {msg}\n\n"
                    except asyncio.TimeoutError:
                        yield ": ping\n\n"
            finally:
                subscribers.discard(q)

        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ── інтерфейс (статичні файли) ──────────────────────────────────────────
    def _ui_index():
        """index.html із вписаним номером збірки — щоб браузер не тримав старий JS/CSS."""
        build = core.ui_build()
        try:
            with open(os.path.join(UI_DIR, "index.html"), "r", encoding="utf-8") as f:
                page = f.read()
        except OSError:
            return HTMLResponse("<h1>AI Sync Hub</h1><p>Немає _system/ui/index.html</p>", status_code=500)
        page = page.replace("__BUILD__", build)
        if getattr(hub.paths, "public_install", False):
            # Only whitelisted cosmetic values; no user-controlled HTML.
            # Use the actual saved profile before the very first paint.
            theme = core.normalize_theme(hub.config.get("theme"))
            icons = {"orbit": "app-icon.png", "slate": "icon-slate.png",
                     "tide": "icon-tide.png", "paper": "icon-paper.png"}
            mark = hub.config.get("icon_variant")
            icon = icons.get(mark, icons["orbit"]) if isinstance(mark, str) else icons["orbit"]
            page = page.replace("__HUB_INITIAL_THEME__", theme, 1)
            page = page.replace('href="/ui/app-icon.png"', 'href="/ui/' + icon + '"', 1)
        return HTMLResponse(page, headers={"Cache-Control": "no-store", "X-Hub-Build": build})

    @app.get("/ui")
    @app.get("/ui/")
    def ui_root():
        return _ui_index()

    @app.get("/ui/{path:path}")
    def ui_file(path: str):
        fp = os.path.abspath(os.path.join(UI_DIR, path or "index.html"))
        if path in ("", "index.html"):
            return _ui_index()
        if not fp.startswith(os.path.abspath(UI_DIR) + os.sep) or not os.path.isfile(fp):
            return PlainTextResponse("Файл інтерфейсу не знайдено", status_code=404)
        mt = mimetypes.guess_type(fp)[0] or "application/octet-stream"
        if fp.endswith(".js"):
            mt = "text/javascript"
        return FileResponse(fp, media_type=mt, headers={"Cache-Control": "no-cache"})

    @app.get("/api/v5/ui/build")
    def ui_build_info():
        """Відбиток UI: якщо змінився — відкрита сторінка перезавантажується сама."""
        code = ""
        try:
            code = core.code_build()
        except Exception:
            pass
        return {"build": core.ui_build(), "code": code, "version": core.VERSION}

    # ── помічник агента ─────────────────────────────────────────────────────
    def cli_config(code="", token=""):
        bin_id = hub.config.get("bin_id") or ""
        spare = hub.config.get("spare_bin_id") or ""
        boot = [f"https://extendsclass.com/api/json-storage/bin/{b}" for b in (bin_id,) if b]
        return {"base": bridge.public_base() if bridge else "", "spare": (hub.config.get("url_history") or [])[:3],
                "boot": boot, "key": (hub.config.get("access_key") or "") if hub.config.get("invite_show_key", True) else "", "code": code, "token": token,
                "sig": hub.security_sign(code) if getattr(hub, "security_sign", None) else "",
                "dir_key": hub.config.get("bin_read_key") or ""}      # read-only; never expose the v3 write key

    @app.get("/cli")
    def cli(code: str = "", t: str = "", s: str = "", request: Request = None):
        code = code.strip().upper()
        ok = False
        # 6.3: посилання з програми підписане HMAC і має термін дії; без підпису — лише з цього ПК
        try:
            owner = bool(s) and bool(getattr(hub, "security_check_sig", None)) and hub.security_check_sig(code, s)
        except Exception:
            owner = False
        try:
            local = (request.client.host if request is not None and request.client else "") in ("127.0.0.1", "::1", "testclient")
        except Exception:
            local = False
        if code.startswith("HUBC-") and chats is not None and chats.by_code(code):
            ok = True
        elif code.startswith("CREW-") and crew is not None and crew.by_code(code):
            ok = True
        elif t and chats is not None and chats.by_token(t):
            ok = True
        if not ok:
            return PlainTextResponse("print('Невірний код запрошення. Попроси користувача надіслати нове запрошення з програми AI Sync Hub.')\n",
                                     status_code=404)
        if not (owner or local or t):
            return PlainTextResponse("print('Це посилання без підпису. Візьми запрошення в програмі: Налаштування → Безпека → "
                                     "«Підписане посилання».')\n", status_code=403)
        with open(CLI_FILE, encoding="utf-8") as source:
            src = source.read()
        src = src.replace("__HUB_CONFIG__", json.dumps(cli_config(code, t), ensure_ascii=False))
        return PlainTextResponse(src, headers={"Content-Disposition": "attachment; filename=hub.py"})

    def who(request: Request):
        """Агент за X-Agent-Secret: ('chat', chat) або ('crew', agent)."""
        sec = request.headers.get("x-agent-secret") or ""
        if not sec:
            err(401, "Немає X-Agent-Secret — виконай спершу `python3 hub.py start`.")
        if chats is not None:
            c = chats.by_token(sec)
            if c:
                return "chat", c
        if crew is not None:
            a = crew.by_secret(sec)
            if a:
                crew.touch(a["id"])
                return "crew", a
        err(403, "Невідомий агент. Виконай `python3 hub.py start` ще раз.")

    def track(kind, obj, k, title, detail="", pc=True):
        """5.3: дія агента на ПК → кроки поточного запиту в програмі."""
        a = getattr(hub, "activity", None)
        if a is not None and obj:
            try:
                a.add(obj["id"] if kind == "chat" else "crew:" + obj["id"], k, title, detail, pc=pc)
            except Exception:
                pass

    def vision_guard(kind, obj):
        return      # 6.5: тест зору більше не блокує роботу — агент отримує тест і задачу разом, суддя оцінює опис окремо
        required = obj.get("vision_test") if kind == "chat" else ((crew.projects.get(obj.get("project")) or {}).get("settings") or {}).get("vision_test")
        if required and not obj.get("vision_ok"):
            err(409, "Спершу пройди тест зору: python3 hub.py test --file опис.md. Роботу на ПК ще не дозволено.")

    def crew_call(fn, *a, **kw):
        if crew is None:
            err(404, "Crew module is not installed")
        import hub_runtime.agents.team as hub_crew
        try:
            return fn(*a, **kw)
        except hub_crew.CrewError as e:
            err(e.status, str(e))

    def rules_text():
        return ("ПРАВИЛА: не керуй мишкою/клавіатурою/вікнами користувача і не роби скріншотів без дозволу; "
                "не запускай важкі чи нескінченні процеси; видаляй лише через кошик; пиши українською, коротко й по суті.")

    @app.post("/api/v5/agent/start")
    async def agent_start(request: Request):
        b = await request.json()
        code = str(b.get("code") or "").upper()
        token = str(b.get("token") or "")
        sig = str(b.get("s") or b.get("signature") or "")          # 6.3: підпис запрошення
        model = str(b.get("model") or "")
        signed = bool(sig and getattr(hub, "security_check_sig", None) and hub.security_check_sig(code, sig))
        owner_key = not (request.headers.get("x-agent-secret") or request.headers.get("x-chat-token")) and hub.check_key(request.headers.get("x-hub-key") or "")
        if (code.startswith("HUBC-") or token.startswith("ct-")) and chats is not None:
            c = chats.by_code(code) if code.startswith("HUBC-") else chats.by_token(token)
            if not c:
                err(404, "Чат за цим кодом не знайдено.")
            session_token = token or request.headers.get("x-agent-secret") or request.headers.get("x-chat-token") or ""
            token_chat = chats.by_token(session_token) if session_token else None
            if not (signed or owner_key or (token_chat and token_chat["id"] == c["id"])):
                err(403, "Запрошення без підпису: візьми посилання з програми (Налаштування → Безпека).")
            c = chats.bind(c["code"], agent_name=model or "Arena Agent")
            fl = chats.folder_names(c)
            lines = [f"ПІДКЛЮЧЕНО. Ти — агент у чаті «{c['name']}» програми AI Sync Hub.",
                     f"Папка чату на ПК: {c.get('folder')}"]
            if fl:
                lines.append("Дозволені папки (шлях у командах: <папка>:<файл>, або просто <файл> — тоді перша папка):")
                for f in fl:
                    lines.append(f"  • {f['category']} → {f['path']} ({'читання й запис' if f['writable'] else 'лише читання'})")
            if c.get("goal"):
                lines += ["", "Мета чату: " + c["goal"]]
            lines += ["", rules_text(), "", "ТЕПЕР ВИКОНАЙ: python3 hub.py next"]
            return {"mode": "chat", "secret": c["token"], "name": c.get("agent_name"), "chat": c["id"], "say": "\n".join(lines)}
        if code.startswith("CREW-") and crew is not None:
            if not (signed or owner_key):
                err(403, "Запрошення команди потребує підпису.")
            a = crew_call(crew.join, code, model=model, agent_id=str(b.get("agent_id") or "") or None)
            p = crew.projects[a["project"]]
            say = "\n".join([f"ПІДКЛЮЧЕНО до команди проєкту «{p['name']}». Твоє імʼя в команді: {a['name']}. "
                             f"Роль: {'ЛІДЕР (складаєш план, робиш фінальну перевірку)' if a['role'] == 'lead' else 'виконавець'}.",
                             "Мета проєкту: " + (p.get("goal") or "—"), "", rules_text(),
                             "Ніколи не бери роботу сам — роботу видає хаб.", "", "ТЕПЕР ВИКОНАЙ: python3 hub.py next"])
            return {"mode": "crew", "secret": a["secret"], "agent_id": a["id"], "name": a["name"], "say": say}
        err(404, "Невірний код запрошення.")

    @app.post("/api/v5/agent/enroll")
    async def agent_enroll(request: Request):
        """Одноразове універсальне запрошення: створює окремий видимий чат без доступу до папок."""
        b = await request.json()
        invite = str(b.get("invite_token") or "")[:256]
        model = str(b.get("model") or b.get("provider") or "Зовнішній агент").strip()[:60]
        name = str(b.get("name") or ("Чат — " + model)).strip()[:80]
        lock = getattr(hub, "shared_invite_lock", None)
        if lock is None:
            err(503, "Універсальне запрошення ще не ініціалізовано. Перезапусти AI Sync Hub.")
        with lock:
            current = str(getattr(hub, "shared_invite_token", "") or "")
            if not current or not invite or not hmac.compare_digest(current, invite):
                err(403, "Запрошення недійсне або вже використане. Попроси власника надіслати актуальний ДОСТУП-ДЛЯ-ШІ.md.")
            # Retire this legacy single-use token before creating a chat.
            hub.shared_invite_token = secrets.token_urlsafe(32)
            try:
                c = chats.create(name or "Чат із зовнішнім ШІ", [],
                    "Чат створено через універсальне запрошення. Папки ПК не надано автоматично; попроси власника додати потрібний доступ в опціях чату.",
                    model)
            except Exception as exc:
                err(getattr(exc, "status", 500), f"Не вдалося створити чат: {exc}")
            try:
                link = hub.security_invite_link(c["code"])
            except Exception:
                sig = hub.security_sign(c["code"]) if getattr(hub, "security_sign", None) else ""
                bridge = getattr(hub, "bridge", None)
                base = bridge.public_base() if bridge else ""
                link = f"{base}/cli?code={c['code']}&s={sig}"
            hub.log.add("security", f"Створено чат через одноразове універсальне запрошення ({c['id']}) · {model}", "ok")
            return {"ok": True, "chat_id": c["id"], "chat_name": c["name"], "code": c["code"],
                    "cli_url": link, "folders": [], "next_invite_written": True,
                    "say": "Чат створено й показано власнику в AI Sync Hub. Завантаж CLI за cli_url і виконай `python3 hub.py start --model 'назва моделі'`. Доступ до папок не видано автоматично."}

    def _chat_inbox(c, wait):
        cid = c["id"]
        conversation_tools = getattr(hub, "conversation_tools", None)
        if conversation_tools is not None:
            gate = conversation_tools.gate(c)                    # 5.2: спершу тест зору, якщо його увімкнено
            if gate:
                return gate
        since = int(c.get("cli_seen_id") or 0)
        res = chats.wait(cid, since, timeout=max(1, min(50, int(wait or 0)))) if wait else {"messages": []}
        items = [m for m in chats.messages(cid, since_id=since, mark_ai_read=True) if m.get("sender") == "user"]
        q = getattr(hub, "questions", None)
        if items:
            with chats.lock:
                c["cli_seen_id"] = max(int(m.get("id") or 0) for m in items)
            chats._save()
            lines = ["НОВЕ ВІД КОРИСТУВАЧА:"]
            take = getattr(hub, "connector_notes_take", None)
            notes = take(c) if take else []
            if notes:
                lines = notes + [""] + lines
            for m in items:
                lines.append(f"\n[#{m['id']} · {m.get('timestamp', '')}]\n{m.get('text') or ''}")
                fl = [a.get("stored") or a.get("path") or "" for a in m.get("attachments") or []]
                fl = [f for f in fl if f and os.path.isfile(f)]
                if fl:
                    lines.append(f"📎 Файли від користувача ({len(fl)}) — у папці чату, пронумеровані в порядку додавання:")
                    for src in fl:
                        rel = os.path.relpath(src, c.get("folder") or os.path.dirname(src)).replace(os.sep, "/")
                        lines.append(f"   • {rel} ({core.human_size(os.path.getsize(src))}) — собі: python3 hub.py read \"чат:{rel}\" --out \"{os.path.basename(src)}\"")
            if conversation_tools is not None:
                lines += conversation_tools.plan_hint(c)
            lines += ["", "ЗРОБИ, що просить користувач. Під час довгої роботи: python3 hub.py progress \"що роблю\" 40",
                      "КОЛИ ГОТОВО — одна повна відповідь: python3 hub.py reply --file відповідь.md (можна --attach файл)",
                      "Щоб відповісти на конкретне повідомлення — додай його номер: python3 hub.py reply --to 12 \"текст\"",
                      "Потім знову: python3 hub.py next"]
            return {"action": "work", "say": "\n".join(lines)}
        return {"action": "wait", "say": "Нових повідомлень від користувача немає.\n"
                                        "Якщо ти все зробив — ЗАВЕРШИ свій хід коротким «Готово, чекаю» (не крути next у циклі).\n"
                                        "Програма сама напише тобі в цей чат, коли користувач щось надішле."}

    @app.get("/api/instructions")
    def instructions():
        fp = hub.paths.instructions_file("ai_instructions.md")
        try:
            return PlainTextResponse(open(fp, encoding="utf-8").read())
        except Exception:
            return PlainTextResponse("Виконай `python3 hub.py next` і дій за інструкцією.")

    @app.get("/api/v5/agent/next")
    async def agent_next(request: Request, wait: int = 45):
        kind, obj = who(request)
        if kind == "chat":
            return await run_in_threadpool(_chat_inbox, obj, wait)
        return await run_in_threadpool(crew_call, crew.next, obj["id"], wait)

    @app.post("/api/v5/agent/reply")
    async def agent_reply(request: Request):
        kind, c = who(request)
        if kind != "chat":
            err(400, "reply — для чатів. У команді: python3 hub.py say / done.")
        b = await request.json()
        atts = []
        for f in b.get("files") or []:
            name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", os.path.basename(str(f.get("name") or "file")))[:120]
            d = os.path.join(c.get("folder") or hub.paths.received, "від-агента")
            os.makedirs(d, exist_ok=True)
            fp = os.path.join(d, name)
            with open(fp, "wb") as fh:
                fh.write(base64.b64decode(f.get("b64") or ""))
            atts.append({"name": name, "path": fp, "size": os.path.getsize(fp)})
        # 5.2.2: агент може відповісти на конкретне повідомлення (next показує [#id]).
        rt = b.get("reply_to")
        try:
            rt = int(str(rt).lstrip("#")) if rt not in (None, "") else None
        except (TypeError, ValueError):
            rt = None
        m = chats.add_message(c["id"], str(b.get("text") or ""), "ai", reply_to=rt, attachments=atts, via="cli", agent_name=c.get("agent_name") or "")
        if ctx.ui_bridge is not None:
            try:
                ctx.ui_bridge.notify(c.get("name") or "Агент", str(b.get("text") or "")[:160])
            except Exception:
                pass
        return {"ok": True, "say": f"Відповідь #{m['id']} доставлено користувачу. Далі: python3 hub.py next (або заверши хід, якщо все зроблено)."}

    @app.post("/api/v5/agent/progress")
    async def agent_progress(request: Request):
        kind, obj = who(request)
        b = await request.json()
        text = str(b.get("text") or "")
        if text:
            track(kind, obj, "progress", text[:200], pc=False)
        if kind == "chat":
            chats.set_progress(obj["id"], text, b.get("percent"), active=bool(text))
        else:
            cur = (obj.get("current") or {}).get("id")
            if cur and cur in crew.tasks:
                crew.tasks[cur]["progress"] = {"text": text[:200], "percent": b.get("percent"), "ts": time.time()}
                crew._event(obj["project"], "progress", f"{obj['name']}: {text[:120]}", obj["id"], task=cur)
        return {"ok": True, "say": "Прогрес показано."}

    @app.post("/api/v5/agent/ask")
    async def agent_ask(request: Request):
        kind, obj = who(request)
        b = await request.json()
        text = str(b.get("text") or "").strip()
        if not text:
            err(400, "Порожнє питання")
        opts = [str(o) for o in (b.get("options") or [])][:8]
        tmo = int(b.get("timeout") or 0)
        track(kind, obj, "ask", "Питання до вас: " + text[:160], pc=False)
        if kind == "crew":
            q = crew_call(crew.ask, obj["id"], text, opts, tmo)
            return {"ok": True, "say": f"Питання {q['id']} поставлено людині. Відповідь прийде в `python3 hub.py next`. Поки чекаєш — продовжуй іншу частину роботи або виконай next."}
        qs = getattr(hub, "questions", None)
        if qs is None:
            err(503, "Питання недоступні")
        item = qs.create(text, chat_id=obj["id"], agent_name=obj.get("agent_name") or "", options=opts, timeout_sec=tmo or 600)
        wait = int(b.get("wait") or 0)
        if wait > 0:
            ans = await run_in_threadpool(qs.wait_for_answer, item["id"], float(min(wait, 180)))
            if ans and ans.get("answer"):
                return {"ok": True, "say": f"Відповідь користувача: {ans['answer']}"}
        return {"ok": True, "say": "Питання показано користувачу з кнопками. Відповідь прийде як нове повідомлення (`python3 hub.py next`). "
                                   "Якщо без відповіді продовжувати не можна — заверши хід; програма розбудить тебе."}

    @app.post("/api/v5/agent/say")
    async def agent_say(request: Request):
        kind, a = who(request)
        if kind != "crew":
            err(400, "say — для команди. У чаті: python3 hub.py reply")
        b = await request.json()
        to = None
        if b.get("to"):
            name = str(b["to"]).lstrip("@").lower()
            m = next((x for x in crew.agents.values() if x["project"] == a["project"] and x["name"].lower() == name), None)
            to = m["id"] if m else None
        crew_call(crew.say, a["project"], a["id"], b.get("text"), to)
        return {"ok": True, "say": "Надіслано команді."}

    @app.post("/api/v5/agent/done")
    async def agent_done(request: Request):
        kind, a = who(request)
        if kind != "crew":
            err(400, "done — для команди. У чаті: python3 hub.py reply")
        b = await request.json()
        t = crew_call(crew.submit, a["id"], b.get("summary"), b.get("files"), b.get("how_to_test"))
        nxt = "на рецензію іншому агенту" if t["status"] == "review" else "прийнято"
        return {"ok": True, "say": f"Задачу {t['id']} здано ({nxt}). ДАЛІ: python3 hub.py next"}

    @app.post("/api/v5/agent/review")
    async def agent_review(request: Request):
        kind, a = who(request)
        if kind != "crew":
            err(400, "review — для команди.")
        b = await request.json()
        t = crew_call(crew.review, a["id"], b.get("verdict"), b.get("comment"))
        return {"ok": True, "say": f"Вердикт по {t['id']} записано. ДАЛІ: python3 hub.py next"}

    @app.post("/api/v5/agent/plan")
    async def agent_plan(request: Request):
        kind, a = who(request)
        b = await request.json()
        if kind == "chat":
            return hub.conversation_tools.set_plan(a, b.get("items"))
        items = crew_call(crew.plan, a["id"], b.get("items"))
        return {"ok": True, "say": "План прийнято: " + ", ".join(f"{t['id']} {t['title']}" for t in items) + "\nДАЛІ: python3 hub.py next"}

    @app.post("/api/v5/agent/task")
    async def agent_task(request: Request):
        kind, a = who(request)
        if kind != "crew":
            err(400, "task — для команди.")
        b = await request.json()
        t = crew_call(crew.add_task, a["project"], b.get("title"), b.get("description", ""), b.get("files"), None, b.get("priority", 3), by=a["id"])
        return {"ok": True, "say": f"Додано {t['id']}. ДАЛІ: python3 hub.py next"}

    @app.post("/api/v5/agent/finish")
    async def agent_finish(request: Request):
        kind, a = who(request)
        if kind != "crew":
            err(400, "finish — для команди.")
        b = await request.json()
        crew_call(crew.finish, a["id"], b.get("summary"))
        return {"ok": True, "say": "Проєкт завершено. Напиши користувачу короткий підсумок і зупинись."}

    # ── файли для агента ────────────────────────────────────────────────────
    def roots_for(kind, obj):
        out = []
        if kind == "chat":
            if obj.get("folder"):
                out.append(("чат", os.path.abspath(obj["folder"]), True, None))
            for cat in obj.get("folders") or []:
                if cat in folders.mapping and folders.role(cat) != "hidden":
                    out.append((cat, os.path.abspath(folders.mapping[cat]), folders.writable(cat), cat))
            if out and len(out) > 1:
                out = out[1:] + out[:1]          # першою йде вибрана людиною папка, а не службова папка чату
        else:
            p = crew.projects.get(obj["project"]) or {}
            for cat in p.get("folders") or []:
                if cat in folders.mapping and folders.role(cat) != "hidden":
                    out.append((cat, os.path.abspath(folders.mapping[cat]), folders.writable(cat), cat))
        return out

    def resolve(kind, obj, path):
        roots = roots_for(kind, obj)
        if not roots:
            err(403, "Для тебе не вибрано жодної папки. Попроси користувача додати папку.")
        path = str(path or "").strip().replace("\\", "/")
        label, root, writable, cat = roots[0]
        m = re.match(r"^([\w\-.а-яіїєґ]+):(?!/)(.*)$", path, re.I)
        if m and not re.match(r"^[a-z]$", m.group(1), re.I):
            hit = next((r for r in roots if r[0].lower() == m.group(1).lower()), None)
            if hit is None:
                err(404, f"Папки «{m.group(1)}» немає. Доступні: {', '.join(r[0] for r in roots)}")
            label, root, writable, cat = hit
            path = m.group(2)
        if os.path.isabs(path) or re.match(r"^[a-z]:/", path, re.I):
            ap = os.path.abspath(path)
            hit = next((r for r in roots if ap == r[1] or ap.startswith(r[1] + os.sep)), None)
            if hit is None:
                err(403, "Цей шлях поза дозволеними папками.")
            label, root, writable, cat = hit
            full = ap
        else:
            full = os.path.abspath(os.path.join(root, path.lstrip("/")))
        if not (full == root or full.startswith(root + os.sep)):
            err(403, "Шлях виходить за межі дозволеної папки.")
        real_root, real_full = os.path.realpath(root), os.path.realpath(full)      # 6.3: symlink/junction
        if real_full != real_root and not real_full.startswith(real_root + os.sep):
            err(403, "Шлях веде за межі дозволеної папки через посилання.")
        rel = os.path.relpath(full, root).replace(os.sep, "/")
        return full, rel, writable, label, roots

    @app.get("/api/v5/agent/ls")
    async def agent_ls(request: Request, path: str = ""):
        kind, obj = who(request)
        full, rel, writable, label, roots = resolve(kind, obj, path)
        if not os.path.isdir(full):
            err(404, "Папки не існує")
        rows = []
        for name in sorted(os.listdir(full), key=lambda n: (not os.path.isdir(os.path.join(full, n)), n.lower()))[:400]:
            fp = os.path.join(full, name)
            if name in ("node_modules", "__pycache__", ".git"):
                rows.append(f"  {name}/  (пропущено)")
                continue
            try:
                rows.append(f"  {name}/" if os.path.isdir(fp) else f"  {name}  ({core.human_size(os.path.getsize(fp))})")
            except OSError:
                continue
        head = f"{label}:{'' if rel == '.' else rel} → {full}  ({'запис дозволено' if writable else 'лише читання'})"
        track(kind, obj, "read", f"Переглянув папку {label}:{'' if rel == '.' else rel}", full)
        other = "Інші папки: " + ", ".join(f"{r[0]}:" for r in roots if r[0] != label) if len(roots) > 1 else ""
        return {"say": "\n".join([head] + (rows or ["  (порожньо)"]) + ([other] if other else []))}

    @app.get("/api/v5/agent/read")
    async def agent_read(request: Request, path: str):
        kind, obj = who(request)
        full, *_ = resolve(kind, obj, path)
        if not os.path.isfile(full):
            err(404, f"Файл не знайдено: {path}")
        if os.path.getsize(full) > 200 * 1024 * 1024:
            err(413, "Файл завеликий (>200 MB)")
        track(kind, obj, "read", f"Прочитав {os.path.basename(full)}", full)
        return FileResponse(full)

    @app.post("/api/v5/agent/write")
    async def agent_write(request: Request):
        kind, obj = who(request)
        vision_guard(kind, obj)
        b = await request.json()
        ctx.feature("file_creation", "створення файлів")
        full, rel, writable, label, roots = resolve(kind, obj, b.get("path"))
        if not writable:
            err(403, f"Папка «{label}» лише для читання.")
        acc = hub.chat_access(kind, obj) if hasattr(hub, "chat_access") else ""
        if acc == "readonly":
            err(403, "Доступ цього чату — «лише читання»: змінювати файли не можна. Опиши, що треба змінити, користувачу.")
        if acc == "ask":
            ok = await run_in_threadpool(hub.wait_approval, "write", f"запис {label}:{rel}", f"{obj.get('name') or obj.get('agent_name') or 'агент'} · доступ «питати про все»")
            if not ok:
                err(403, "Людина не дозволила цей запис (або не відповіла). Не повторюй — спитай або зроби інакше.")
        if kind == "crew":
            conflict = crew.check_write(obj["project"], rel, obj["id"])
            if conflict:
                err(409, f"Файл «{rel}» заброньований за {conflict['agent_name']} (задача {conflict['task']}). "
                         "Не чіпай його — напиши через `python3 hub.py say --to Імʼя`, якщо потрібна зміна.")
        data = base64.b64decode(b.get("b64") or "")
        ctx.guard_disk(full, len(data))
        chg = getattr(hub, "changes", None)
        before = chg.snapshot(full) if chg is not None else None
        os.makedirs(os.path.dirname(full), exist_ok=True)
        tmp = full + ".hub-tmp"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, full)
        hub.exec_gate.invalidate()
        who_name = obj.get("name") or obj.get("agent_name") or "агент"
        hub.log.add("file", f"{who_name}: записано {full} ({core.human_size(len(data))})")
        if chg is not None:
            chg.record(full, before, who_name)
        track(kind, obj, "write", f"{'Змінив' if before and before.get('exists') else 'Створив'} {label}:{rel}", full)
        return {"ok": True, "say": f"Записано {label}:{rel} ({core.human_size(len(data))})."}

    @app.post("/api/v5/agent/run")
    async def agent_run(request: Request):
        kind, obj = who(request)
        vision_guard(kind, obj)
        b = await request.json()
        ctx.feature("shell_access", "виконання команд")
        cmd = str(b.get("command") or "").strip()
        if not cmd:
            err(400, "Порожня команда")
        cwd = b.get("cwd") or ""
        if cwd:
            cwd_full = resolve(kind, obj, cwd)[0]
        else:
            r = roots_for(kind, obj)
            cwd_full = r[0][1] if r else hub.paths.workspace
        actor = (obj.get("name") or obj["id"]) if kind == "crew" else f"чат:{obj.get('name')}"
        acc = hub.chat_access(kind, obj) if hasattr(hub, "chat_access") else ""
        if acc == "readonly":
            err(403, "Доступ цього чату — «лише читання»: команди на ПК запускати не можна.")
        track(kind, obj, "run", f"Команда: {cmd[:160]}", cwd_full)
        tok = hub.access_ctx.set(acc) if hasattr(hub, "access_ctx") else None
        try:
            res = await run_in_threadpool(ctx.run_agent_command, cmd, b.get("shell") or "cmd", int(b.get("timeout") or 120), cwd_full, actor)
        finally:
            if tok is not None:
                hub.access_ctx.reset(tok)
        try:
            rc = (res or {}).get("returncode")
            if rc not in (None, 0):
                track(kind, obj, "error", f"Команда завершилась з кодом {rc}", str((res or {}).get("stderr") or (res or {}).get("output") or "")[-800:])
        except Exception:
            pass
        return res

    @app.get("/api/v5/agent/file/{fid}/info")
    async def agent_file_info(request: Request, fid: str):
        who(request)
        f = bridge.files.get(fid) if bridge else None
        if not f:
            err(404, "Файл не знайдено")
        return {"id": fid, "name": f["name"], "size": f["size"]}

    @app.get("/api/v5/agent/file/{fid}")
    async def agent_file(request: Request, fid: str):
        who(request)
        f = bridge.files.get(fid) if bridge else None
        if not f or not os.path.isfile(f["path"]):
            err(404, "Файл не знайдено")
        return FileResponse(f["path"], filename=f["name"])

    @app.get("/f/{fid}")
    def public_file(fid: str, s: str = ""):
        f = bridge.file_by_sig(fid, s) if bridge else None
        if not f or not os.path.isfile(f["path"]):
            return PlainTextResponse("Посилання недійсне або застаріле.", status_code=404)
        return FileResponse(f["path"], filename=f["name"])

    @app.post("/api/v5/agent/send")
    async def agent_send(request: Request):
        kind, obj = who(request)
        b = await request.json()
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", os.path.basename(str(b.get("name") or "file")))[:120]
        base = obj.get("folder") if kind == "chat" else None
        d = os.path.join(base or hub.paths.received, "від-агента")
        os.makedirs(d, exist_ok=True)
        fp = os.path.join(d, name)
        with open(fp, "wb") as fh:
            fh.write(base64.b64decode(b.get("b64") or ""))
        hub.log.add("file", f"Агент передав файл {fp}")
        track(kind, obj, "write", f"Передав файл {name}", fp)
        if getattr(hub, "activity", None):
            key = obj.get("id") if kind == "chat" else "crew:" + str(obj.get("id") or "")
            n = os.path.getsize(fp)
            hub.activity.transfer(key, "agent-" + secrets.token_hex(8), name, "download", "done", n, n,
                                  detail="від-агента")
        return {"ok": True, "say": f"Файл збережено на ПК: {fp}"}

    @app.get("/api/v5/agent/status")
    async def agent_status(request: Request):
        kind, obj = who(request)
        if kind == "chat":
            return {"say": f"Ти — агент чату «{obj.get('name')}». Повідомлень у чаті: {len(chats.messages(obj['id']))}. Далі: python3 hub.py next"}
        cur = obj.get("current") or {}
        return {"say": f"Ти — {obj['name']} ({'лідер' if obj.get('role') == 'lead' else 'виконавець'}), рейтинг {obj.get('score')}. "
                       f"Зараз: {cur.get('kind', '—')} {cur.get('id', '')}. Далі: python3 hub.py next"}

    # ── команда: керування з програми ───────────────────────────────────────
    async def body_of(request):
        try:
            return await request.json()
        except Exception:
            return {}

    @app.get("/api/v5/crew")
    def crew_overview(project: str = ""):
        if crew is None:
            return {"projects": [], "statuses": {}, "defaults": {}}
        import hub_runtime.agents.team as hub_crew
        return {"projects": crew.overview(project or None) if crew else [], "statuses": hub_crew.TASK_STATUS,
                "defaults": hub_crew.DEFAULT_SETTINGS}

    @app.post("/api/v5/crew/projects")
    async def crew_create(request: Request):
        b = await body_of(request)
        p = crew_call(crew.create_project, b.get("name"), b.get("goal", ""), b.get("folders"), b.get("settings"))
        return {"ok": True, "project": crew.overview(p["id"])[0]}

    @app.patch("/api/v5/crew/projects/{pid}")
    async def crew_patch(pid: str, request: Request):
        b = await body_of(request)
        crew_call(crew.update_project, pid, **b)
        return {"ok": True}

    @app.delete("/api/v5/crew/projects/{pid}")
    def crew_delete(pid: str):
        for a in [x for x in crew.agents.values() if x.get("project") == pid and x.get("arena_chat_id")]:
            bridge.command("arena_session", {"action": "delete", "session": a["arena_chat_id"], "arena_id": a["arena_chat_id"]})
        crew_call(crew.delete_project, pid)
        return {"ok": True}

    @app.post("/api/v5/crew/projects/{pid}/{action}")
    async def crew_action(pid: str, action: str, request: Request):
        b = await body_of(request)
        if action == "start":
            crew_call(crew.start, pid)
        elif action == "pause":
            crew_call(crew.update_project, pid, status="paused")
        elif action == "resume":
            crew_call(crew.update_project, pid, status="active")
        elif action == "hire":
            crew_call(crew.hire, pid, int(b.get("count") or 1))
        elif action == "task":
            crew_call(crew.add_task, pid, b.get("title"), b.get("description", ""), b.get("files"), b.get("depends"), b.get("priority", 3))
        elif action == "say":
            crew_call(crew.say, pid, "user", b.get("text"), b.get("to"))
        elif action == "invite":
            return {"ok": True, "text": crew_call(crew.invite_text, pid)}
        else:
            err(404, "Невідома дія")
        return {"ok": True}

    @app.post("/api/v5/crew/agents/{aid}/{action}")
    async def crew_agent_action(aid: str, action: str, request: Request):
        b = await body_of(request)
        if action == "fire":
            crew_call(crew.fire, aid, b.get("reason") or "рішення людини", "user", bool(b.get("replace", True)))
        elif action == "rate":
            d = float(b.get("delta") or 0)
            crew_call(crew.rate, aid, d, "user", b.get("reason") or "")
        elif action == "role":
            crew_call(crew.set_role, aid, b.get("role"))
        elif action == "wake":
            a = crew_call(crew.agent, aid)
            a["wake_sent"] = 0
            crew._wake(a, "людина просить продовжити")
        elif action == "remove":
            crew.agents.pop(aid, None)
            crew._save()
        else:
            err(404, "Невідома дія")
        return {"ok": True}

    @app.post("/api/v5/crew/tasks/{tid}")
    async def crew_task_update(tid: str, request: Request):
        b = await body_of(request)
        crew_call(crew.update_task, tid, "user", **b)
        return {"ok": True}

    @app.delete("/api/v5/crew/tasks/{tid}")
    def crew_task_delete(tid: str):
        crew.delete_task(tid)
        return {"ok": True}

    @app.post("/api/v5/crew/questions/{qid}/answer")
    async def crew_answer(qid: str, request: Request):
        b = await body_of(request)
        crew_call(crew.answer, qid, b.get("text") or "")
        return {"ok": True}

    @app.post("/api/v5/crew/questions/{qid}/extend")
    async def crew_extend(qid: str, request: Request):
        b = await body_of(request)
        q = crew_call(crew.extend, qid, int(b.get("seconds") or 300))
        return {"ok": True, "deadline_ts": q.get("deadline_ts")}

    # ── міст: керування з програми ──────────────────────────────────────────
    @app.get("/api/v5/bridge")
    def bridge_view():
        return {"view": bridge.view(), "status": bridge.status(), "settings": bridge.settings}

    @app.post("/api/v5/bridge/deletions/retry")
    def bridge_retry_deletions():
        return {"ok": True, "pending": bridge.retry_deletions()}

    @app.post("/api/v5/bridge/deletions/dismiss")
    def bridge_dismiss_deletions():
        return {"ok": True, "dismissed": bridge.dismiss_deletions()}

    @app.post("/api/v5/bridge/organize")
    async def bridge_organize(request: Request):
        b = await body_of(request)
        bridge.organize(b.get("arena_id"), folder=b.get("folder"), hidden=b.get("hidden"), pinned=b.get("pinned"),
                        health=b.get("health"), title=b.get("title"))
        return {"ok": True, "view": bridge.view()}

    @app.post("/api/v5/bridge/folders")
    async def bridge_folders(request: Request):
        b = await body_of(request)
        if b.get("rename"):
            bridge.rename_folder(b["rename"], b.get("to") or "")
        elif isinstance(b.get("folders"), list):
            bridge.set_folders(b["folders"])
        elif b.get("add"):
            bridge._ensure_folder(b["add"])
            bridge._save()
        return {"ok": True, "folders": bridge.folders}

    @app.post("/api/v5/bridge/settings")
    async def bridge_settings(request: Request):
        b = await body_of(request)
        for k, v in b.items():
            if k in bridge.settings:
                bridge.settings[k] = type(bridge.settings[k])(v) if bridge.settings[k] is not None else v
        bridge._save()
        return {"ok": True, "settings": bridge.settings}

    # ── розширення Arena Bridge 2 ───────────────────────────────────────────
    @app.post("/api/ext2/sync")
    async def ext_sync(request: Request):
        b = await body_of(request)
        return await run_in_threadpool(bridge.sync, b)

    @app.post("/api/ext2/result")
    async def ext_result(request: Request):
        b = await body_of(request)
        bridge.result(b.get("id"), b.get("ok"), b.get("data"), b.get("error") or "")
        return {"ok": True}

    @app.post("/api/ext2/progress")
    async def ext_progress(request: Request):
        b = await body_of(request)
        bridge.progress(str(b.get("id") or ""), str(b.get("text") or "")[:200], str(b.get("state") or "doing"))
        return {"ok": True}

    # ── 7.0: хід агента arena.ai (потік сайту) і кнопки сайту ──────────────
    @app.post("/api/ext2/arena")
    async def ext_arena(request: Request):
        b = await body_of(request)
        return await run_in_threadpool(bridge.arena_event, b)

    def _arena_of(cid):
        c = chats.get(cid) if chats is not None else None
        if not c:
            err(404, "Чат не знайдено")
        return c, (c.get("arena") or {}).get("chat_id") or ""

    @app.get("/api/v5/chats/{cid}/arena")
    def chat_arena(cid: str):
        c, aid = _arena_of(cid)
        return bridge.arena_view(aid) if aid else {"arena_id": "", "messages": [], "live": None, "running": False, "actions": None}

    @app.post("/api/v5/chats/{cid}/arena/click")
    async def chat_arena_click(cid: str, request: Request):
        c, aid = _arena_of(cid)
        b = await body_of(request)
        if not aid:
            err(400, "Чат не повʼязаний з arena.ai")
        bridge.mirror(aid)["actions"] = None
        cmd = bridge.command("arena_click", {"label": str(b.get("label") or "")}, arena_id=aid)
        res = await run_in_threadpool(bridge.wait_result, cmd["id"], 15)
        return {"ok": bool(res and res.get("ok")), "error": (res or {}).get("error") or ""}

    @app.post("/api/v5/chats/{cid}/arena/stop")
    def chat_arena_stop(cid: str):
        c, aid = _arena_of(cid)
        if aid:
            bridge.command("arena_stop", {}, arena_id=aid)
        return {"ok": bool(aid)}

    def _on_arena_done(ev):
        if ev.get("kind") != "arena_done":
            return
        c = chats.get(ev.get("chat")) if chats is not None else None
        if not c:
            return
        try:
            core.play_sound("message", bool(hub.config.get("sound_message", True)), hub.paths.data)
            if ctx.ui_bridge is not None:
                ctx.ui_bridge.notify(c.get("name") or "Агент", "Агент закінчив роботу")
        except Exception:
            pass
    if bridge is not None:
        bridge.listeners.append(_on_arena_done)

    @app.get("/api/v5/chats/{cid}/delivery")
    def chat_delivery(cid: str):
        return {"delivery": bridge.delivery.get(cid)}

    @app.post("/api/ext2/upload")
    async def ext_upload(arena_id: str = Form(""), file: UploadFile = File(...)):
        ctx.feature("file_creation", "приймання файлів")
        ctx.guard_disk(hub.paths.received, 0)

        holder = {}

        async def writer_async(dest):
            n = 0
            with open(dest + ".part", "wb") as out:
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    n += len(chunk)
            os.replace(dest + ".part", dest)
            return n

        # store_upload синхронна — заздалегідь читаємо файл у тимчасовий, потім переносимо
        tmp_dir = hub.paths.upload_dir
        os.makedirs(tmp_dir, exist_ok=True)
        tmp = os.path.join(tmp_dir, f"{int(time.time() * 1000)}.bin")
        size = await writer_async(tmp)

        def mover(dest):
            os.replace(tmp, dest)
            return size

        rec = await run_in_threadpool(bridge.store_upload, arena_id, file.filename or "file", mover)
        return {"ok": True, "id": rec["id"], "name": rec["name"], "size": rec["size"], "human": core.human_size(rec["size"])}

    @app.get("/api/ext2/file/{fid}")
    def ext_file(fid: str):
        """Розширенню: файл хаба (напр. зображення тесту зору), щоб прикріпити його до повідомлення на сайті."""
        f = bridge.files.get(fid) if bridge else None
        if not f or not os.path.isfile(f["path"]):
            err(404, "Файл не знайдено")
        return FileResponse(f["path"], filename=f["name"])

    @app.get("/api/ext2/popup")
    def ext_popup():
        """Легкі дані для віконця розширення: папки, останні чати, моделі."""
        recent = []
        for c in sorted(chats.all(include_archived=False), key=lambda x: -(x.get("last_activity_ts") or 0))[:8]:
            recent.append({"id": c["id"], "name": c.get("name"), "health": c.get("health") or "alive",
                           "arena": (c.get("arena") or {}).get("chat_id") or "", "ts": c.get("last_activity_ts") or 0,
                           "state": (c.get("arena") or {}).get("state") or "", "engine": (c.get("engine") or {}).get("provider") or "arena-agent"})
        llm = getattr(hub, "llm", None)
        room = room_state()
        return {"language": hub.config.get("language") or "auto",
                "room_status": room.get("verification", room.get("state", "off")),
                "version": core.VERSION, "folders": chats.selectable_folders(), "recent": recent,
                "providers": llm.available() if llm else [], "arena_models": [m for m in (llm.arena_models if llm else []) if not m.get("image_out") or True][:400],
                "projects": len(crew.projects) if crew else 0, "tunnel": bool(hub.tunnel_url)}

    @app.post("/api/ext2/upload/start")
    async def ext_upload_start(request: Request):
        b = await body_of(request)
        ctx.feature("file_creation", "приймання файлів")
        ctx.guard_disk(hub.paths.received, int(b.get("size") or 0))
        return {"ok": True, "uid": bridge.upload_start(b.get("arena_id") or "", b.get("name") or "file", b.get("size") or 0, b.get("dest") or "", b.get("batch"))}

    @app.post("/api/ext2/upload/{uid}/chunk")
    async def ext_upload_chunk(uid: str, request: Request):
        data = await request.body()
        try:
            got = await run_in_threadpool(bridge.upload_chunk, uid, data)
        except ValueError as e:
            err(404, str(e))
        return {"ok": True, "got": got}

    @app.post("/api/ext2/upload/{uid}/finish")
    async def ext_upload_finish(uid: str):
        try:
            rec = await run_in_threadpool(bridge.upload_finish, uid)
        except ValueError as e:
            err(404, str(e))
        return {"ok": True, "id": rec["id"], "name": rec["name"], "size": rec["size"], "human": core.human_size(rec["size"])}

    @app.post("/api/ext2/upload/{uid}/abort")
    async def ext_upload_abort(uid: str, request: Request):
        b = await body_of(request)
        return {"ok": bridge.upload_abort(uid, b.get("reason") or "Передачу перервано")}

    @app.post("/api/ext2/transfers/progress")
    async def ext_transfer_progress(request: Request):
        b = await body_of(request)
        aid = str(b.get("arena_id") or "")
        tid = str(b.get("transfer_id") or "")[:100]
        status = str(b.get("status") or "running")
        if not aid or not tid or status not in ("queued", "running", "done", "partial", "failed", "cancelled"):
            err(400, "Некоректний стан передачі")
        r = bridge.rec(aid, create=False)
        c = bridge._hub_chat(r) if r else None
        if not c or not getattr(hub, "activity", None):
            err(404, "Чат передачі не знайдено")
        item = hub.activity.transfer(c["id"], tid, b.get("name") or "Завантаження зі сховища Arena",
            b.get("direction") or "download", status, b.get("total") or 0, b.get("done") or 0,
            total_files=b.get("total_files") or 0, done_files=b.get("done_files") or 0,
            current=b.get("current") or "", detail=b.get("detail") or "", error=b.get("error") or "")
        return {"ok": True, "item": item}

    @app.post("/api/ext2/queue")
    async def ext_queue(request: Request):
        b = await body_of(request)
        try:
            item = bridge.enqueue(b.get("arena_id"), b.get("text"), b.get("files"), source=b.get("source") or "site")
        except ValueError as e:
            err(400, str(e))
        # повідомлення з сайту видно і в програмі (якщо чат повʼязаний із чатом хаба)
        r = bridge.rec(b.get("arena_id"), create=False)
        if r and r.get("hub_chat") and chats is not None and b.get("mirror", True):
            try:
                with chats.lock:
                    pass
                chats.add_message(r["hub_chat"], (b.get("text") or "") or "📎 файли", "user", via="site",
                                  attachments=[{"name": bridge.files[f]["name"], "path": bridge.files[f]["path"]} for f in item["files"]])
                # повідомлення вже в черзі мосту — щоб не задублювати, позначаємо як «у черзі»
                msgs = chats.messages(r["hub_chat"])
                if msgs:
                    msgs[-1]["delivery"] = "queued"
                    item["hub_msg"] = msgs[-1]["id"]
            except Exception:
                pass
        return {"ok": True, "item": item}

    @app.post("/api/ext2/queue/{arena_id}/{qid}")
    async def ext_queue_edit(arena_id: str, qid: str, request: Request):
        b = await body_of(request)
        if b.get("delete"):
            return {"ok": bridge.dequeue(arena_id, qid)}
        return {"ok": bool(bridge.edit_queued(arena_id, qid, b.get("text") or ""))}

    @app.post("/api/ext2/organize")
    async def ext_organize(request: Request):
        return await bridge_organize(request)

    @app.post("/api/ext2/folders")
    async def ext_folders(request: Request):
        return await bridge_folders(request)

    @app.get("/api/ext2/crew")
    def ext_crew():
        out = []
        for p in crew.overview() if crew else []:
            out.append({k: p[k] for k in ("id", "name", "goal", "status", "progress", "counts", "agents", "tasks", "questions", "messages", "events", "code")})
        return {"projects": out}

    @app.post("/api/ext2/crew/{pid}/say")
    async def ext_crew_say(pid: str, request: Request):
        b = await body_of(request)
        crew_call(crew.say, pid, "user", b.get("text"), b.get("to"))
        return {"ok": True}

    @app.post("/api/ext2/crew/answer/{qid}")
    async def ext_crew_answer(qid: str, request: Request):
        return await crew_answer(qid, request)

    # ── стан для інтерфейсу одним запитом ───────────────────────────────────
    @app.get("/api/v5/ui/state")
    def ui_state():
        import hub_runtime.api.activity as hub_activity
        ch_list = []
        if chats is not None:
            for c in sorted(chats.all(include_archived=True), key=lambda x: -(x.get("last_activity_ts") or 0)):
                try:
                    ch_list.append(chats.public(c))
                except Exception:
                    continue
        q = getattr(hub, "questions", None)
        return {
            "room_tunnel": room_state(),
            "version": core.VERSION, "profile": hub.profile, "port": hub.port, "accepting": hub.accepting,
            "tunnel": {"url": hub.tunnel_url, "state": hub.tunnel_state, "provider": hub.config.get("tunnel_provider"),
                       "reconnects": getattr(getattr(hub, "_tunnel", None), "reconnects", None)},
            "extension": bridge.status() if bridge else {},
            "bridge": bridge.view() if bridge else {},
            "bridge_settings": bridge.settings if bridge else {},
            "chats": ch_list,
            "crew": crew.overview() if crew else [],
            "llm": {"providers": hub.llm.available(), "arena_models": hub.llm.arena_models,
                    "judge": hub.config.get("judge_provider") or "auto"} if getattr(hub, "llm", None) else {},
            "exec": hub.exec_gate.snapshot(),
            "jobs": hub.jobs.list()[-20:],
            "approvals": hub.approvals.pending(),
            "questions": q.open_items() if q is not None else [],
            "folders": folders.describe(), "folder_roles": folders.folder_notes(), "roles": core.FOLDER_ROLES,
            "selectable_folders": chats.selectable_folders() if chats is not None else [],
            "settings": {k: hub.config.get(k) for k in ("theme", "accent", "language", "icon_variant", "sidebar_groups", "notifications", "sound_message", "sound_question", "sound_approval", "approval_mode",
                                                         "auto_permissions", "tunnel_provider", "exec_parallel", "exec_cpu_limit",
                                                         "chat_auto_clean", "chat_auto_clean_days", "features", "safety", "thermal_unit", "thermal_refresh", "thermal_graph")},
            # 5.2.2: інтерфейс малює перемикачі звуків із цих метаданих, а не з зашитих рядків
            "sounds": [{"id": k, "title": v["title"], "hint": v["hint"], "config": v["config"],
                        "enabled": bool(hub.config.get(v["config"], True))} for k, v in core.SOUNDS.items()],
            "memory": core.memory_info(),
            "access_mode": hub_activity.access_mode(hub),
            "uptime": int(time.time() - hub.started),
            "incident": getattr(hub, "incident", None),
        }


    async def model_check_payload(request: Request, limit=None):
        # Never exposed to tunnels or agents. The owner explicitly saves
        # three sanitized, numeric files using the desktop UI.
        valid_origins={f"http://127.0.0.1:{hub.port}",f"http://localhost:{hub.port}"}
        if (not request.client or request.client.host not in ("127.0.0.1","::1")
                or request.headers.get("origin","") not in valid_origins
                or ("http://"+request.headers.get("host","")) not in valid_origins
                or not hmac.compare_digest(request.headers.get("x-hub-key","").encode("utf8"),
                                           str(hub.config.get("access_key") or "").encode("utf8"))
                or not hub.config.get("access_key")):
            err(403,"Збереження доступне лише у локальному Hub.")
        if request.headers.get("content-type","").split(";")[0]!="application/json":
            err(415,"Потрібен JSON.")
        if limit is None:
            from hub_runtime.services.benchmark import MAX_REQUEST
            limit = MAX_REQUEST
        data=bytearray()
        async for part in request.stream():
            if len(data)+len(part)>limit:
                err(413,"Забагато даних для тесту.")
            data.extend(part)
        try:
            return json.loads(data)
        except (ValueError, UnicodeError, RecursionError):
            err(422, "Неправильний формат числового тесту.")

    @app.post("/api/v5/model-checks/save")
    async def model_checks_save(request: Request):
        payload = await model_check_payload(request)
        from hub_runtime.services.benchmark import save_answers
        try:
            return await run_in_threadpool(save_answers,hub.paths.workspace,payload)
        except (ValueError,UnicodeError,RecursionError) as ex:
            err(422,str(ex)[:84])
        except (OSError,RuntimeError):
            err(409,"Не вдалося зберегти в безпечній теці тестів.")

    @app.post("/api/v5/model-checks/score")
    async def model_checks_score():
        # Kept as a tombstone so cached old clients never return a local ranking.
        err(410,"Use the live manual test at https://lm.ikale.io/.")

    dubias_gate = asyncio.Lock()

    @app.post("/api/v5/dubias/{operation}")
    async def manual_dubias(operation: str, request: Request):
        payload = await model_check_payload(request, limit=72*1024)
        if operation not in ("round","verify") or not isinstance(payload,dict):
            err(404,"Unknown model test")
        from hub_runtime.services import dubias_online as dubias
        if dubias_gate.locked():
            return {"error":"busy"}
        async with dubias_gate:
            try:
                if operation == "round":
                    return await run_in_threadpool(dubias.create_round,payload.get("count"))
                return await run_in_threadpool(dubias.verify,payload.get("round"),payload.get("answers"))
            except dubias.OnlineUnavailable:
                return {"error":"offline"}
            except dubias.SourceIncompatible:
                return {"error":"reference"}
            except dubias.ScorerMissing:
                return {"error":"sdk"}
            except ValueError as e:
                return {"error":"expired" if str(e)=="round" else "invalid"}

    # Older clients still use this endpoint. Never contact an IP geolocation service.
    @app.get("/api/v5/i18n/detect")
    async def i18n_detect(request: Request):
        choices = []
        for item in request.headers.get("accept-language", "").lower().split(","):
            tag, *params = item.strip().split(";")
            lang = tag.strip().split("-", 1)[0]
            if lang not in ("uk", "en"):
                continue
            quality = next((p.strip()[2:] for p in params if p.strip().startswith("q=")), "1")
            try:
                weight = float(quality)
            except ValueError:
                continue
            if 0 < weight <= 1:
                choices.append((weight, lang))
        lang = max(choices, key=lambda choice: choice[0])[1] if choices else "en"
        return {"lang": lang, "country": "", "source": "header" if choices else "default",
                "mode": hub.config.get("language") or "auto"}

    @app.post("/api/v5/approvals/{aid}")
    async def approval_decide(aid: str, request: Request):
        b = await body_of(request)
        if b.get("allow_minutes"):
            hub.approvals.allow_all_for(int(b["allow_minutes"]) * 60)
        rec = hub.approvals.decide(aid, bool(b.get("approve")), by="людина (програма)")
        return {"ok": bool(rec)}

    @app.post("/api/v5/accepting")
    async def set_accepting(request: Request):
        b = await body_of(request)
        hub.set_accepting(bool(b.get("on")))
        return {"ok": True, "accepting": hub.accepting}

    @app.delete("/api/v5/folders/{cid}")
    def folder_remove(cid: str):
        if cid in ("received_files", "chats"):
            err(400, "Системну папку прибрати не можна")
        folders.remove(cid)
        hub.log.add("file", f"Папку {cid} прибрано зі списку (на диску нічого не видалено)")
        return {"ok": True}

    @app.post("/api/v5/folders")
    async def folder_add(request: Request):
        b = await body_of(request)
        path = str(b.get("path") or "").strip().strip('"')
        try:
            cid = folders.add(b.get("name") or os.path.basename(path.rstrip("\\/")), path, role=b.get("role"))
        except core.PathError as e:
            err(e.status, str(e))
        hub.log.add("file", f"Додано папку [{cid}] {path}")
        return {"ok": True, "id": cid}

    def require_local_picker(request):
        origins={f"http://127.0.0.1:{hub.port}",f"http://localhost:{hub.port}"}
        key=str(hub.config.get("access_key") or "")
        if (not request.client or request.client.host not in ("127.0.0.1","::1")
            or request.headers.get("origin","") not in origins or ("http://"+request.headers.get("host","")) not in origins
            or not key or not hmac.compare_digest(request.headers.get("x-hub-key","").encode(),key.encode())):
            err(403,"Desktop action requires the local Hub window.")
        if ctx.ui_bridge is None:err(501,"Desktop window unavailable.")
    @app.post("/api/v5/desktop-action/{kind}")
    async def desktop_action(request:Request,kind:str):
        require_local_picker(request)
        if kind=="settings":
            ctx.ui_bridge.settings_sig.emit()
            return {"ok":True}
        if kind not in ("files","create-folder","draft-references"):err(404,"Unknown desktop action.")
        scope="";fields={}
        if kind in ("files","draft-references"):
            import json
            from hub_draft_refs import SCOPE,resolve
            body=bytearray()
            async for chunk in request.stream():
                if len(body)+len(chunk)>5000:err(413,"Draft request too large.")
                body.extend(chunk)
            try:fields=json.loads(body) if body else {}
            except (ValueError,UnicodeError):err(400,"Invalid draft request.")
            if type(fields) is not dict or set(fields)-({"scope","receipts"} if kind=="draft-references" else {"scope"}):err(400,"Invalid draft fields.")
            scope=fields.get("scope","")
            if not isinstance(scope,str) or (scope and not SCOPE.fullmatch(scope)):err(400,"Invalid draft scope.")
            if scope.startswith("chat:") and not chats.get(scope[5:]):err(404,"Chat not found.")
            if kind=="draft-references":
                if not scope:err(400,"Missing scope.")
                try:items=await run_in_threadpool(resolve,hub,scope,fields.get("receipts"))
                except ValueError:err(400,"Invalid draft receipts.")
                from starlette.responses import JSONResponse
                return JSONResponse({"ok":True,"items":items},headers={"Cache-Control":"no-store, private"})
        return await run_in_threadpool(ctx.ui_bridge.pick_items,kind,scope)

    @app.post("/api/v5/pick-folder")
    async def pick_folder():
        """Нативний діалог вибору папки (його показує вікно програми)."""
        ub = ctx.ui_bridge
        if ub is not None and hasattr(ub, "pick_folder"):
            path = await run_in_threadpool(ub.pick_folder)
            return {"ok": True, "path": path or ""}
        if os.name == "nt":                     # без вікна програми (напр. з розширення) — системний діалог Windows
            def ps_pick():
                import subprocess
                script = ("Add-Type -AssemblyName System.Windows.Forms;"
                          "$f=New-Object System.Windows.Forms.FolderBrowserDialog;$f.Description='AI Sync Hub — виберіть папку';"
                          "$f.ShowNewFolderButton=$true;$w=New-Object System.Windows.Forms.Form;$w.TopMost=$true;"
                          "if($f.ShowDialog($w) -eq 'OK'){[Console]::OutputEncoding=[Text.Encoding]::UTF8;Write-Output $f.SelectedPath}")
                try:
                    r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", script], capture_output=True, timeout=600,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    return r.stdout.decode("utf-8", "replace").strip()
                except Exception:
                    return ""
            return {"ok": True, "path": await run_in_threadpool(ps_pick)}
        err(501, "Вибір папки доступний лише у вікні програми — вставте шлях вручну.")

    @app.post("/api/v5/open-path")
    async def open_path(request: Request):
        b = await body_of(request)
        path = str(b.get("path") or "")
        if not os.path.exists(path):
            err(404, "Шлях не існує")
        try:
            if os.name == "nt":
                os.startfile(path)
        except Exception as e:
            err(500, str(e))
        return {"ok": True}

    @app.get("/api/v5/sounds")
    def sounds_list():
        """Що означає кожен сигнал і чи увімкнений він."""
        return {"sounds": [{"id": k, "title": v["title"], "hint": v["hint"], "config": v["config"],
                            "enabled": bool(hub.config.get(v["config"], True))} for k, v in core.SOUNDS.items()]}

    @app.post("/api/v5/sounds/test")
    async def sound_test(request: Request):
        """Прослухати сигнал — щоб користувач знав, який звук що означає."""
        b = await body_of(request)
        kind = str(b.get("kind") or "").strip()
        if kind not in core.SOUNDS:
            err(400, "Невідомий сигнал. Доступні: " + ", ".join(sorted(core.SOUNDS)))
        played = core.play_sound(kind, True, hub.paths.data, force=True)
        return {"ok": bool(played), "kind": kind, "title": core.SOUNDS[kind]["title"]}

    @app.post("/api/v5/settings")
    async def ui_settings(request: Request):
        b = await body_of(request)
        # Hub-only labels explicitly created by the owner, not filesystem
        # folders or a dump of the extension's historical/hidden group names.
        # Limits are ceilings, never an invitation to exhaust the host.
        for field,high in (("exec_parallel",3),("exec_cpu_limit",92)):
            if field in b and (type(b[field]) is not int or not 1<=b[field]<=high):
                err(422,"Перевірте обмеження черги.")
        if "sidebar_groups" in b:
            names = b["sidebar_groups"]
            if (not isinstance(names, list) or len(names) > 128 or
                    any(not isinstance(n, str) or not 1 <= len(n) <= 60 or
                        n != n.strip() or not n.isprintable() for n in names) or
                    len(set(names)) != len(names)):
                err(422, "Перевірте назви папок у бічній панелі.")
        for pref, choices in (("thermal_unit", ("C", "F")),
                              ("thermal_refresh", ("quick", "balanced", "calm")),
                              ("thermal_graph", ("show", "hide"))):
            if pref in b and b[pref] not in choices:
                err(422, "Неприпустимий параметр відображення датчиків.")
        if "icon_variant" in b and b["icon_variant"] not in ("orbit", "slate", "tide", "paper"):
            err(422, "Невідомий значок Hub.")
        allowed = ("theme", "accent", "language", "icon_variant", "sidebar_groups", "notifications", "sound_message", "sound_question", "sound_approval", "approval_mode", "auto_permissions",
                   "tunnel_provider", "exec_parallel", "exec_cpu_limit", "chat_auto_clean", "chat_auto_clean_days", "features", "safety", "thermal_unit", "thermal_refresh", "thermal_graph")
        for k, v in b.items():
            if k in allowed:
                if k == "language" and v not in ("auto", "uk", "en"):
                    continue
                if k in ("accent", "theme") and not (isinstance(v, str) and re.match(r"^[a-z-]{2,16}$", v)):
                    continue
                hub.config.set(k, v)
        if "icon_variant" in b:
            ub = ctx.ui_bridge
            if ub is not None and hasattr(ub, "icon_sig"):
                ub.icon_sig.emit()
        if "theme" in b or "language" in b:
            appearance=getattr(ctx.ui_bridge,"appearance_sig",None)
            if appearance is not None:appearance.emit()
        if "exec_parallel" in b:
            hub.exec_gate.max_parallel = max(1, int(b["exec_parallel"] or 3))
        if "exec_cpu_limit" in b:
            hub.exec_gate.cpu_limit = int(b["exec_cpu_limit"] or 92)
        return {"ok": True}

    @app.post("/api/v5/chats/{cid}/group")
    async def chat_group(cid: str, request: Request):
        b = await body_of(request)
        c = chats.set_group(cid, b.get("group") or "")
        return {"ok": True, "chat": chats.public(c)}

    @app.post("/api/v5/chats/{cid}/health")
    async def chat_health(cid: str, request: Request):
        b = await body_of(request)
        c = chats.set_health(cid, b.get("health") or "alive")
        aid = (c.get("arena") or {}).get("chat_id")
        if aid and bridge:
            bridge.organize(aid, health=c["health"])
        return {"ok": True}

    @app.post("/api/v5/chats/{cid}/attach")
    async def chat_attach(cid: str, file: UploadFile = File(...)):
        """Вкладення з програми (перетягнули файл у вікно) — кладемо в папку чату."""
        c = chats.get(cid)
        if not c:
            err(404, "Чат не знайдено")
        d = os.path.join(c.get("folder") or hub.paths.received, "файли-від-власника")
        os.makedirs(d, exist_ok=True)
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", os.path.basename(file.filename or "file"))[:120]
        dest, n = await store_upload(d, name, file)
        if getattr(hub, "activity", None):
            hub.activity.transfer(cid, "attach-" + secrets.token_hex(8), name, "upload", "done", n, n,
                                  detail="файли-від-власника")
        return {"ok": True, "name": name, "path": dest, "size": n}

    @app.post("/api/v5/chats/{cid}/launch")
    def chat_launch(cid: str):
        """Одна кнопка: розширення відкриє нову вкладку arena.ai (режим агента) і саме вставить запрошення."""
        c = chats.get(cid)
        if not c:
            err(404, "Чат не знайдено")
        if not bridge.status().get("connected"):
            err(409, "Розширення Arena Bridge не підключене — відкрий Chrome з розширенням або скопіюй запрошення вручну.")
        files = hub.conversation_tools.launch_files(c) if getattr(hub, "conversation_tools", None) else []
        cmd = bridge.command("new_agent", {"text": hub.chat_invite_text(c), "code": c["code"], "url": bridge.settings.get("new_chat_url"), "files": files})   # 6.5: новий короткий промт
        return {"ok": True, "command": cmd["id"]}

    @app.post("/api/v5/arena/open")
    async def arena_open(request: Request):
        b = await body_of(request)
        cmd = bridge.command("open", {"url": b.get("url") or "https://arena.ai/"}, arena_id=b.get("arena_id") or "")
        return {"ok": True, "command": cmd["id"]}

    @app.post("/api/v5/arena/reload")
    async def arena_reload(request: Request):
        """Перезавантажити вкладку arena.ai — лікує «немає відповіді від вкладки» після встановлення розширення."""
        b = await body_of(request)
        aid = b.get("arena_id") or ""
        if not aid:
            err(400, "Не вказано arena_id")
        cmd = bridge.command("reload_tab", {}, arena_id=aid)
        return {"ok": True, "command": cmd["id"]}

    @app.get("/api/v5/chats/{cid}/invite")
    def chat_invite(cid: str):
        c = chats.get(cid)
        if not c:
            err(404, "Чат не знайдено")
        return {"text": chat_invite_text(c)}

    def _directory_urls():
        """Сталі адреси-довідники: за ними агент завжди знайде актуальний тунель."""
        out = []
        for k in ("bin_id",):
            try:
                b = (hub.config.get(k) or "").strip()
            except Exception:
                b = ""
            if b:
                out.append("https://extendsclass.com/api/json-storage/bin/" + b)
        return out

    def chat_invite_text(c):
        """5.3: запрошення = промт доступу (як ДОСТУП-ДЛЯ-ШІ.md) з кодом цього чату й першим завданням."""
        import hub_runtime.api.activity as hub_activity
        extras = []
        if c.get("vision_test") and not c.get("vision_ok"):
            extras.append("## 🧪 Спершу — тест зору\nДо цього повідомлення прикріплено зображення. Після `python3 hub.py start` опиши, що на ньому, "
                          "максимально детально (обʼєкти, кольори, кількість, розташування, текст, фон) у файл `опис.md` — лише опис, без зайвого. "
                          "Якщо зображення не бачиш — так чесно й напиши. Надішли: `python3 hub.py test --file опис.md`. "
                          "Основне завдання отримаєш після тесту через `python3 hub.py next`.")
        elif c.get("goal"):
            extras.append("## Перше завдання\n" + c["goal"])
        prov = (c.get("engine") or {}).get("provider") or ""
        if c.get("plan_mode"):
            extras.append("📋 Режим «за планом»: перед роботою склади план (`plan plan.json`) і відмічай кроки (`step N start|done`)."
                          if prov == "zai" else
                          "📋 Режим «за планом»: перед роботою склади план (`python3 hub.py plan plan.json`) і відмічай кроки `python3 hub.py step N start|done`.")
        return hub_activity.access_prompt(hub, c["code"], c.get("name") or "", extras=extras, provider=prov)

    hub.chat_invite_text = chat_invite_text
    try:
        import hub_runtime.api.conversations as hub_conversations
        hub.conversation_tools = hub_conversations.register_plans(app, hub, ctx, who=who, err=err, body_of=body_of, chat_invite_text=chat_invite_text, broadcast=broadcast)
    except Exception as e:
        import traceback
        hub.log.add("system", f"Маршрути планів не зареєстровано: {e}\n{traceback.format_exc()[-800:]}", "error")
    try:
        import hub_runtime.api.activity as hub_activity
        hub_activity.register_activity(app, hub, ctx, who=who, err=err, body_of=body_of, broadcast=broadcast)
    except Exception as e:
        import traceback
        hub.log.add("system", f"Маршрути активності не зареєстровано: {e}\n{traceback.format_exc()[-800:]}", "error")
    try:
        import hub_runtime.api.conversations as hub_conversations
        hub_conversations.register_launch(app, hub, ctx, who=who, err=err, body_of=body_of, broadcast=broadcast)
    except Exception as e:
        import traceback
        hub.log.add("system", f"Маршрути запуску не зареєстровано: {e}\n{traceback.format_exc()[-800:]}", "error")
    if not getattr(hub.paths, 'public_install', False):
        try:
            import hub_runtime.api.conversations as hub_conversations
            hub_conversations.register_arena(app, hub, ctx, who=who, err=err, body_of=body_of, broadcast=broadcast)
        except Exception as e:
            import traceback
            hub.log.add("system", f"Маршрути Arena не зареєстровано: {e}\n{traceback.format_exc()[-800:]}", "error")
    if not getattr(hub.paths, 'public_install', False):
        try:
            import hub_runtime.api.conversations as hub_conversations
            hub_conversations.register_vision(app, hub, ctx, who=who, err=err, body_of=body_of, broadcast=broadcast)
        except Exception as e:
            import traceback
            hub.log.add("system", f"Маршрути розпізнавання не зареєстровано: {e}\n{traceback.format_exc()[-800:]}", "error")
    try:
        import hub_runtime.api.activity as hub_activity
        hub_activity.register_diagnostics(app, hub, ctx, who=who, err=err, body_of=body_of, broadcast=broadcast)
    except Exception as e:
        import traceback
        hub.log.add("system", f"Діагностика 5.8 недоступна: {e}\n{traceback.format_exc()[-800:]}", "error")
    try:
        import hub_runtime.api.connectors as hub_connectors
        hub_connectors.register_agent(app, hub, err=err, port=int(getattr(hub, "port", 50165) or 50165))
    except Exception as e:
        import traceback
        hub.log.add("system", f"Агентські сервіси не підключено: {e}\n{traceback.format_exc()[-800:]}", "error")
    try:
        import hub_runtime.api.security as hub_security
        sec = hub_security.register_security(app, hub, err=err, port=int(getattr(hub, "port", 50165) or 50165), ctx=ctx)
        hub.security_check_sig = sec["check_sig"]          # 6.3
        hub.security_invite_link = sec["invite_link"]
        hub.security_store = sec["store"]
        import hub_runtime.agents.invitation as hub_agentfile
        # A hand-edited invitation belongs to its owner. Only generate a missing file.
        hub_agentfile.write_agent_file(hub, create_only=True)
    except Exception as e:
        import traceback
        hub.log.add("security", f"Модуль безпеки 6.3 не підключено: {e}\n{traceback.format_exc()[-800:]}", "error")
    try:
        import hub_runtime.api.connectors as hub_connectors
        hub_connectors.register_integrations(app, hub, err=err, body_of=body_of)
    except Exception as e:
        import traceback
        hub.log.add("system", f"Інтеграції не підключено: {e}\n{traceback.format_exc()[-800:]}", "error")
    return broadcast
