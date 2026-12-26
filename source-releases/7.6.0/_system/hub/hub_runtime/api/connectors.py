"""Agent hand-off, attachments, connectors and provider integrations."""

import base64
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time

from fastapi import Request


# Agent and connector routes
# ──────────────────────────────────────────────────────────────────────
from hub_runtime import CODE_DIR as HERE
CLI_FILE = os.path.join(HERE, "agent_cli.py")
FILE_FLAGS = ("--file", "-f", "--attach", "--from")
OUT_FLAGS = ("--out", "-o")

INLINE_LIMIT = 512 * 1024       # більше цього — не в JSON, а посиланням
PULL_TTL = 1800.0               # 30 хвилин на завантаження
_pull = {}                      # token -> {path, name, size, expires}
_pull_lock = threading.Lock()

HELPER = r'''import json, os, sys, base64, hashlib, hmac, urllib.request as U
K = __KEY__; C = __CODE__; B = __BOOT__; S = __SIG__; D = __DIR_KEY__; A = __BASE__; T = __TOKEN__
ST = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".hub_state.json")
def state():
    try: return json.load(open(ST, encoding="utf-8"))
    except Exception: return {}
def bases(s):
    out = []
    for b in B:
        try:
            d = json.load(U.urlopen(U.Request(b + "?_=" + str(__import__("time").time_ns()), headers={"User-Agent": "hub-helper", "Cache-Control": "no-cache"}), timeout=12))
            if d.get("enc"):
                raw = base64.b64decode(d["blob"]); nonce, body = raw[:16], raw[16:]
                key = hashlib.sha256(("hub-directory|" + D).encode()).digest(); clear, prev = bytearray(), b""
                for i in range(0, len(body), 32):
                    prev = hmac.new(key, nonce + prev, hashlib.sha256).digest()
                    clear.extend(x ^ y for x, y in zip(body[i:i + 32], prev))
                if d.get("h") and hashlib.sha256(clear).hexdigest()[:16] != d["h"]: continue
                d = json.loads(clear.decode("utf-8"))
            out += [d.get("url")] + list(d.get("urls") or [])
        except Exception: pass
    if not any(out): out = [s.get("base"), A]
    return [u for i, u in enumerate(out) if u and u not in out[:i]]
def main():
    a, s, files, err = sys.argv[1:], state(), {}, ""
    for i, x in enumerate(a):
        if ((i and a[i - 1] in ("--file", "-f", "--attach", "--from")) or (i == 1 and a[0] in ("plan", "send"))) and os.path.isfile(x):
            files[str(i)] = {"name": os.path.basename(x), "b64": base64.b64encode(open(x, "rb").read()).decode()}
    body = json.dumps({"argv": a, "files": files, "code": C, "s": S}).encode()
    h = {"X-Hub-Key": K, "X-Agent-Secret": s.get("secret") or T, "bypass-tunnel-reminder": "true", "Content-Type": "application/json", "User-Agent": "hub-helper"}
    for rnd in range(3):  # after a PC restart the tunnel address changes: drop the cached one and re-read it
        if rnd: s.pop("base", None); __import__("time").sleep(20)
        for u in bases(s)[:6]:
            try: r = json.load(U.urlopen(U.Request(u.rstrip("/") + "/api/v5/agent/cmd", data=body, headers=h), timeout=170))
            except Exception as e: err = e; continue
            s["base"] = u; s.update(r.get("state") or {}); json.dump(s, open(ST, "w", encoding="utf-8"))
            for p, b64 in (r.get("save") or {}).items(): open(p, "wb").write(base64.b64decode(b64))
            # 6.6: великі файли хаб віддає посиланням, а не вмістом — забираємо самі,
            # щоб агенту не доводилось робити це окремою командою
            for path, info in (r.get("links") or {}).items():
                try:
                    data = U.urlopen(U.Request(u.rstrip("/") + info["url"], headers={k: v for k, v in h.items() if k != "Content-Type"}), timeout=600).read()
                    d = os.path.dirname(os.path.abspath(path))
                    if d: os.makedirs(d, exist_ok=True)
                    open(path, "wb").write(data)
                    print("Завантажено великий файл → %s (%d байт)" % (path, len(data)))
                except Exception as e:
                    print("Не вдалося завантажити %s: %s. Спробуй: python3 hub.py pull %s --out %s" % (path, e, info.get("token", ""), path))
            print(r.get("out", "")); sys.exit(r.get("code", 0))
    print("AI Sync Hub недоступний (%s). Спробуй ще раз за хвилину; якщо знову ні — коротко напиши користувачу «Хаб недоступний» і заверши хід." % err)
    sys.exit(1)
main()
'''


def helper_source(hub, code, token=""):
    import hub_core
    bins = hub_core.directory_ids(hub.config)
    boot = [f"https://extendsclass.com/api/json-storage/bin/{b}" for b in bins]
    values = {"__KEY__": (hub.config.get("access_key") or "") if not token and hub.config.get("invite_show_key", True) else "",
              "__CODE__": code or "", "__BOOT__": boot,
              "__SIG__": hub.security_sign(code) if getattr(hub, "security_sign", None) else "",
              "__DIR_KEY__": hub.config.get("bin_read_key") or "",
              "__BASE__": hub.bridge.public_base() if getattr(hub, "bridge", None) else "", "__TOKEN__": token or ""}
    src = HELPER
    for name, value in values.items():
        src = src.replace(name, json.dumps(value, ensure_ascii=False))
    return src


def _python():
    exe = sys.executable or "python"
    if os.path.basename(exe).lower() == "pythonw.exe":
        alt = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.exists(alt):
            exe = alt
    return exe


def register_agent(app, hub, err=None, port=50165):
    root = os.path.join(hub.paths.agent_data, "_agentcmd")

    @app.post("/api/v5/agent/cmd")
    async def agent_cmd(request: Request):
        b = await request.json()
        argv = [str(x) for x in (b.get("argv") or [])][:60]
        if not argv:
            argv = ["help"]
        code = str(b.get("code") or "").strip().upper()
        secret = request.headers.get("x-agent-secret") or ""
        # 6.5: загальний AI_SYNC_HUB_AGENT.md (секрет «лобі») — перша команда створює агенту власний чат у програмі
        lobby = hub.config.get("agent_lobby_token") or ""
        if lobby and secret and secrets.compare_digest(secret, lobby):
            name = " ".join(argv[1:]).strip() if argv[0] == "register" else ""
            name = (name or "Агент arena.ai " + time.strftime("%d.%m %H:%M"))[:60]
            try:
                import hub_runtime.agents.invitation as hub_agentfile
                src = hub.chats.get(hub.config.get("lobby_folders_from") or "") or {}
                folders = list(src.get("folders") or [])
                if not folders:
                    folders = [f["category"] for f in hub.chats.selectable_folders() if not f.get("system")][:1]
                c = hub.chats.create(name, folders, goal="")
                with hub.chats.lock:
                    c["engine"] = {"provider": "arena-agent"}
                    c["access"] = hub.config.get("access_mode") or "safe"
                    c["self_registered"] = True
                hub.chats._save()
                c = hub.chats.bind(c["code"], agent_name="Arena Agent")
                hub_agentfile.write_chat_file(hub, c)
            except Exception as e:
                return {"out": f"Не вдалося створити чат у програмі: {e}", "code": 1, "state": {}, "save": {}}
            hub.log.add("chat", f"Агент сам створив чат «{c['name']}» через загальний AI_SYNC_HUB_AGENT.md", "ok")
            secret = c["token"]
            if argv[0] == "register":
                fl = hub.chats.folder_names(c)
                lines = [f"✅ Створено твій чат «{c['name']}» у програмі AI Sync Hub (код {c['code']}). Власник бачить його.",
                         f"Папка чату на ПК: {c.get('folder')}"]
                if fl:
                    lines.append("Дозволені папки: " + ", ".join(f"{f['category']}: → {f['path']}" for f in fl))
                lines.append("Далі: python3 hub.py status, потім виконуй задачу власника; відповіді — python3 hub.py reply \"…\"")
                return {"out": "\n".join(lines), "code": 0, "state": {"secret": secret, "chat": c["id"]}, "save": {}}
        work = os.path.join(root, time.strftime("%H%M%S") + "-" + secrets.token_hex(3))
        os.makedirs(work, exist_ok=True)
        saves = {}
        try:
            # файли агента (його локальні) — кладемо тут і підміняємо шлях у команді
            for k, f in (b.get("files") or {}).items():
                try:
                    i = int(k)
                    name = os.path.basename(str(f.get("name") or "file")) or "file"
                    dst = os.path.join(work, f"in{i}-{name}")
                    with open(dst, "wb") as fh:
                        fh.write(base64.b64decode(f.get("b64") or ""))
                    if 0 <= i < len(argv):
                        argv[i] = dst
                except Exception:
                    continue
            # куди агент хоче зберегти результат (read/get --out) — пишемо тут, повертаємо вмістом
            for i, x in enumerate(list(argv)):
                if i and argv[i - 1] in OUT_FLAGS:
                    dst = os.path.join(work, f"out{i}-" + (os.path.basename(x) or "file"))
                    saves[dst] = x
                    argv[i] = dst
            cfg = {"base": f"http://127.0.0.1:{port}", "spare": [], "boot": [], "key": "", "code": code, "token": "",
                   "sig": str(b.get("s") or b.get("signature") or "")}
            if hub.check_key(request.headers.get("x-hub-key") or "") and not secret:
                cfg["key"] = hub.config.get("access_key") or ""
            with open(CLI_FILE, encoding="utf-8") as source:
                src = source.read().replace("__HUB_CONFIG__", json.dumps(cfg, ensure_ascii=False))
            script = os.path.join(work, "hub.py")
            with open(script, "w", encoding="utf-8") as fh:
                fh.write(src)
            st = {"base": cfg["base"]}
            if secret:
                st["secret"] = secret
            with open(os.path.join(work, ".hub_state.json"), "w", encoding="utf-8") as fh:
                json.dump(st, fh)
            env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0

            def run():
                return subprocess.run([_python(), script, *argv], cwd=work, capture_output=True, timeout=200, env=env, creationflags=flags)
            from starlette.concurrency import run_in_threadpool
            try:
                p = await run_in_threadpool(run)
                out = (p.stdout or b"").decode("utf-8", "replace") + (p.stderr or b"").decode("utf-8", "replace")
                rc = p.returncode
            except subprocess.TimeoutExpired:
                out, rc = "Команда виконувалась занадто довго — спробуй ще раз.", 1
            state = {}
            try:
                with open(os.path.join(work, ".hub_state.json"), encoding="utf-8") as state_file:
                    s2 = json.load(state_file)
                state = {k: v for k, v in s2.items() if k in ("secret", "agent_id", "mode", "name", "chat")}
            except Exception:
                pass
            save = {}
            # 6.6: великий файл у base64 усередині JSON не доходив — відповідь обривалась
            # на таймауті (2 МБ → ~2.7 МБ base64 + обгортка). Тепер усе, що більше
            # INLINE_LIMIT, віддається стрімінговим посиланням, а не вмістом.
            links = {}
            for dst, theirs in saves.items():
                if not os.path.isfile(dst):
                    continue
                size = os.path.getsize(dst)
                if size <= INLINE_LIMIT:
                    with open(dst, "rb") as fh:
                        save[theirs] = base64.b64encode(fh.read()).decode("ascii")
                else:
                    token = secrets.token_urlsafe(18)
                    with _pull_lock:
                        _pull[token] = {"path": dst, "name": os.path.basename(dst), "size": size,
                                        "expires": time.time() + PULL_TTL}
                    links[theirs] = {"url": f"/api/v5/agent/pull/{token}", "size": size,
                                     "token": token}
                out = out.replace(dst, theirs)
            if links:
                out = out.rstrip() + "\n\n" + "\n".join(
                    f"Великий файл не вкладено у відповідь — завантаж його окремо: "
                    f"`python3 hub.py pull {v['token']}` → збереже як «{k}» ({v['size'] // 1024} КБ, посилання живе "
                    f"{int(PULL_TTL // 60)} хв)" for k, v in links.items())
            out = out.replace(work + os.sep, "").replace(work, ".")
            # 7.0: власник дописав, поки агент працює, — підказка в кожній відповіді, доки агент не прочитає `next`
            try:
                c = hub.chats.by_token(secret) if (secret and argv[0] not in ("next", "help", "-h", "--help")) else None
                if c is not None:
                    seen = int(c.get("cli_seen_id") or 0)
                    if any(m.get("sender") == "user" and int(m.get("id") or 0) > seen for m in hub.chats._load_messages(c["id"])[-30:]):
                        out = out.rstrip() + "\n\n📨 Власник написав нове повідомлення — виконай: python3 hub.py next"
            except Exception:
                pass
            return {"out": out.strip(), "code": rc, "state": state, "save": save,
                    "links": links, "base": hub.bridge.public_base() if getattr(hub, "bridge", None) else ""}
        finally:
            shutil.rmtree(work, ignore_errors=True)

    @app.get("/api/v5/agent/pull/{token}")
    def agent_pull(token: str):
        """6.6: стрімінгове завантаження великого файлу за одноразовим посиланням.

        Раніше вміст пакувався в base64 усередині JSON-відповіді — на файлах
        понад ~1 МБ відповідь не доходила (таймаут). Тепер файл іде потоком
        (FileResponse підтримує Range), а посилання живе PULL_TTL і не дає
        доступу до інших шляхів.
        """
        from fastapi.responses import FileResponse as _FR
        now = time.time()
        with _pull_lock:
            for k, v in list(_pull.items()):
                if v["expires"] <= now:
                    _pull.pop(k, None)
            item = _pull.get(token)
        if not item:
            return {"detail": "Посилання недійсне або термін дії минув.", "expired": True}
        if not os.path.isfile(item["path"]):
            return {"detail": "Файл уже прибрано."}
        return _FR(item["path"], filename=item["name"])

    @app.get("/api/v5/agent/helper")
    def agent_helper(code: str = ""):
        return {"source": helper_source(hub, code)}

    hub.helper_source = lambda code: helper_source(hub, code)
    register_connectors(app, hub, err)
    # 6.0: у списку робочих папок — лише системні й ті, які людина додала заново (сховані раніше доданими не показуємо)
    try:
        orig_sel = hub.chats.selectable_folders
        def selectable_folders():
            hidden = {f.get("id") for f in (hub.config.get("custom_folders") or []) if f.get("hidden")}
            return [f for f in orig_sel() if f.get("category") not in hidden]
        hub.chats.selectable_folders = selectable_folders
    except Exception:
        pass
    return True


# ── 6.0: конектори ─────────────────────────────────────────────────────────────
# arena.ai має власні конектори (GitHub, Drive, Gmail, Notion…) — їх розширення читає з сайту (/api/connectors).
# No local connector catalogue or installation files. Arena site integrations are separate.
def register_connectors(app, hub, err):
    bridge = hub.bridge
    chats = hub.chats

    @app.get("/api/v5/chats/{cid}/connectors")
    def chat_connectors(cid: str):
        c = chats.get(cid)
        if not c:
            err(404, "Чат не знайдено")
        aid = (c.get("arena") or {}).get("chat_id") or ""
        site = (getattr(bridge, "connectors_by", {}) or {}).get(aid) or getattr(bridge, "connectors", None) or {}
        return {"arena": site.get("items") or [], "github": site.get("github") or "", "github_icon": site.get("github_icon") or "", "arena_at": site.get("at") or 0,
                "per_chat": bool(aid and aid in (getattr(bridge, "connectors_by", {}) or {})),
                "extra": []}

    @app.post("/api/v5/connectors/refresh")
    async def connectors_refresh(request: Request):
        try:
            b = await request.json()
        except Exception:
            b = {}
        c = chats.get(str(b.get("chat") or "")) if b.get("chat") else None
        aid = ((c or {}).get("arena") or {}).get("chat_id") or ""
        cmd = bridge.command("arena_connectors", {"arena_id": aid}, arena_id=aid)
        return {"ok": True, "command": cmd["id"]}

    @app.post("/api/ext2/connectors")
    async def ext_connectors(request: Request):
        b = await request.json()
        rec = {"items": [x for x in (b.get("connectors") or []) if isinstance(x, dict)][:60],
               "github": str(b.get("github") or ""), "github_icon": str(b.get("github_icon") or "")[:20000], "at": time.time()}
        bridge.connectors = rec
        if b.get("arena_id"):          # 6.5: стан конекторів — свій у кожній розмові arena.ai
            by = getattr(bridge, "connectors_by", None)
            if by is None:
                by = bridge.connectors_by = {}
            by[str(b["arena_id"])] = rec
        try:
            bridge._emit("connectors")
        except Exception:
            pass
        return {"ok": True}

    @app.post("/api/v5/chats/{cid}/connectors/open-site")
    async def connectors_open_site(cid: str, request: Request):
        c = chats.get(cid)
        if not c:
            err(404, "Чат не знайдено")
        aid = (c.get("arena") or {}).get("chat_id") or ""
        try:
            b = await request.json()
        except Exception:
            b = {}
        cmd = bridge.command("arena_connectors_open", {"arena_id": aid, "slug": str(b.get("slug") or ""), "name": str(b.get("name") or "")}, arena_id=aid)
        return {"ok": True, "command": cmd["id"]}

    @app.post("/api/v5/chats/{cid}/connectors/toggle")
    async def connectors_toggle(cid: str, request: Request):
        """6.5: увімкнути/вимкнути вже підключений конектор для чату на arena.ai (повзунок, як на сайті)."""
        c = chats.get(cid)
        if not c:
            err(404, "Чат не знайдено")
        aid = (c.get("arena") or {}).get("chat_id") or ""
        b = await request.json()
        slug, on = str(b.get("slug") or ""), bool(b.get("on", True))
        cmd = bridge.command("arena_connector_toggle", {"arena_id": aid, "slug": slug, "name": str(b.get("name") or ""), "on": on}, arena_id=aid)
        from starlette.concurrency import run_in_threadpool
        res = await run_in_threadpool(bridge.wait_result, cmd["id"], 20)
        if res and res.get("ok"):
            site = getattr(bridge, "connectors", None) or {}
            for x in site.get("items") or []:
                if x.get("slug") == slug:
                    x["enabled"] = on
            return {"ok": True}
        return {"ok": False, "error": (res or {}).get("error") or "Розширення не відповіло — відкрийте arena.ai"}

    @app.post("/api/v5/chats/{cid}/connectors")
    async def chat_connector_set(cid: str, request: Request):
        return err(410, "Додаткові підключення вимкнено")
    return True


# Permissions, launch and integrations
# ──────────────────────────────────────────────────────────────────────
def _agent_busy(hub, c):
    try:
        aid = ((c.get("arena") or {}).get("chat_id")) or ""
        br = getattr(hub, "bridge", None)
        if aid and br is not None and hasattr(br, "mirror") and br.mirror(aid).get("running"):
            return True
    except Exception:
        pass
    return bool((c.get("progress") or {}).get("active"))


def add_note(hub, cid, note):
    """Повідомити агента про зміну прав (зараз, якщо працює; інакше — з наступним повідомленням)."""
    chats = hub.chats
    c = chats.get(cid)
    if not c or not note:
        return "none"
    if _agent_busy(hub, c):
        chats.add_message(cid, note, sender="user", via="hub-notice")
        return "queued"
    with chats.lock:
        notes = list(c.get("pending_notes") or [])
        notes.append(note)
        c["pending_notes"] = notes[-10:]
    chats._save()
    return "pending"


def take_notes(c):
    """Викликається з add_message: забрати примітки, що чекали на наступне повідомлення."""
    notes = c.pop("pending_notes", None) or []
    return "\n".join(notes)


def register_integrations(app, hub, err=None, body_of=None):
    chats = hub.chats

    def folder_label(cat):
        try:
            for f in chats.selectable_folders():
                if f["category"] == cat:
                    return f'{f["name"]} (`{cat}:` → {f["path"]})'
        except Exception:
            pass
        return f"`{cat}:`"

    @app.post("/api/v5/chats/{cid}/permissions")
    async def chat_permissions(cid: str, request: Request):
        b = await body_of(request)
        c = chats.get(cid)
        if not c:
            err(404, "Чат не знайдено")
        old = list(c.get("folders") or [])
        new = [str(x) for x in (b.get("folders") or [])]
        c = chats.set_folders(cid, new)
        cur = list(c.get("folders") or [])
        added = [x for x in cur if x not in old]
        removed = [x for x in old if x not in cur]
        lines = []
        for x in added:
            lines.append(f"📁 Власник дав доступ до ще однієї папки: {folder_label(x)}. Можеш нею користуватися.")
        for x in removed:
            lines.append(f"🚫 Власник скасував доступ до папки {folder_label(x)}. Більше не читай і не змінюй її.")
        how = add_note(hub, cid, "\n".join(lines)) if lines else "none"
        hub.log.add("chat", f"Права чату {c.get('name')}: +{len(added)} / −{len(removed)} папок", "ok")
        return {"ok": True, "added": added, "removed": removed, "notice": how}

    register_retired_connections(app, err)
    if not getattr(hub.paths, "public_install", False):
        install_launch(hub)
        install_vision_select(hub)
        start_vision_watch(hub)

    # запуск задачі: ваше повідомлення одразу видно в чаті програми (навіть без файлів)
    # 6.6: більше НЕ перереєстровуємо /api/v5/launch. Модуль лише додає хук,
    # який бачить тіло запиту ДО запуску й результат ПІСЛЯ — без видалення
    # маршруту з роутера (раніше так робили conversation_tools → v54 → v55 → v65, і кожен
    # наступний міг тихо зламати ланцюг, якщо попередній не зареєструвався).
    def strip_legacy_tools(hub_, body_):
        # Stale browser tabs may still submit tool IDs. Never replay them.
        if isinstance(body_, dict) and ("connections" in body_ or "connectors_extra" in body_):
            return {k:v for k,v in body_.items() if k not in {"connections", "connectors_extra"}}
        return body_

    def launch65_after(hub_, body_, res):
        try:
            if isinstance(res, dict) and res.get("kind") == "chat":
                c = chats.get(res.get("id"))
                if c and not any(m.get("sender") == "user" for m in chats._load_messages(c["id"])) and c.get("goal"):
                    chats.add_message(c["id"], c["goal"], "user", via="launch")
        except Exception:
            pass
        return res

    hooks = getattr(hub, "launch_hooks", None)
    if hooks is not None:
        hooks.add_before(strip_legacy_tools, "6.5-retired-tools")
        hooks.add_after(launch65_after, "6.5-first-message")

    llm = getattr(hub, "llm", None)

    def items():
        sel = set(hub.config.get("vision_selected") or [])
        out = []
        for it in (llm.test_items() if llm else []):
            try:
                with open(it["desc"], encoding="utf-8-sig", errors="replace") as fh:
                    text = fh.read().strip()
            except OSError:
                text = ""
            out.append({"name": it["name"], "text": text, "selected": it["name"] in sel,
                        "mtime": int(os.path.getmtime(it["image"])) if os.path.exists(it["image"]) else 0, "fixture": it.get("source") == "fixture"})
        return out

    def item(name):
        it = next((x for x in (llm.test_items() if llm else []) if x["name"] == name), None)
        if not it:
            err(404, "Немає такого тесту")
        return it

    @app.get("/api/v5/vision/items")
    def vision_items():
        return {"items": items(), "selected": list(hub.config.get("vision_selected") or [])}

    @app.post("/api/v5/vision/select")
    async def vision_select(request: Request):
        b = await body_of(request)
        names = {x["name"] for x in items()}
        hub.config.set("vision_selected", [str(n) for n in (b.get("names") or []) if str(n) in names])
        return {"ok": True, "selected": hub.config.get("vision_selected")}

    @app.post("/api/v5/vision/items/{name}/text")
    async def vision_text(name: str, request: Request):
        b = await body_of(request)
        text = str(b.get("text") or "").strip()
        if len(text) < 40:
            err(400, "Опис закороткий — хоча б кілька речень")
        it = item(name)
        if it.get("source") == "fixture":
            err(409, "Зразок із tests/vision доступний лише для читання.")
        with open(it["desc"], "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        return {"ok": True}

    @app.post("/api/v5/vision/items/{name}/image")
    async def vision_image(name: str, request: Request):
        form = await request.form()
        f = form.get("file")
        if f is None:
            err(400, "Немає файла")
        ext = os.path.splitext(getattr(f, "filename", "") or "")[1].lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
            err(400, "Потрібне зображення: png, jpg, webp або gif")
        it = item(name)
        if it.get("source") == "fixture":
            err(409, "Зразок із tests/vision доступний лише для читання.")
        data = await f.read()
        new_path = os.path.join(os.path.dirname(it["image"]), name + ext)
        try:
            if os.path.abspath(new_path) != os.path.abspath(it["image"]):
                os.replace(it["image"], it["image"] + ".old")
        except OSError:
            pass
        with open(new_path, "wb") as fh:
            fh.write(data)
        try:
            if os.path.exists(it["image"] + ".old"):
                os.remove(it["image"] + ".old")
        except OSError:
            pass
        return {"ok": True}

    @app.delete("/api/v5/vision/items/{name}")
    def vision_delete(name: str):
        it = item(name)
        if it.get("source") == "fixture":
            err(409, "Зразок із tests/vision доступний лише для читання.")
        trash = os.path.join(os.path.dirname(it["image"]), "_видалені")
        os.makedirs(trash, exist_ok=True)
        import time as _t
        for p in (it["image"], it["desc"]):
            try:
                os.replace(p, os.path.join(trash, f"{int(_t.time())}-{os.path.basename(p)}"))
            except OSError:
                pass
        hub.config.set("vision_selected", [n for n in (hub.config.get("vision_selected") or []) if n != name])
        return {"ok": True}

    # ── 6.5: меню «⋯» біля чату в панелі AI Sync Hub на arena.ai: Rename / Archive ─────────────────────────────
    @app.post("/api/ext2/arena-archive")
    async def ext_arena_archive(request: Request):
        """Archive на сайті = чат у програмі видаляється назавжди (разом із папкою)."""
        b = await body_of(request)
        aid = str(b.get("arena_id") or "")
        br = hub.bridge
        c = chats.by_arena(aid) if aid else None
        if c:
            if b.get("site_done"):        # на сайті вже заархівовано рідним меню — вдруге не просимо
                with chats.lock:
                    (c.get("arena") or {})["chat_id"] = ""
                with br.lock:
                    br.arena.pop(aid, None)
                br._save()
            chats.delete(c["id"], remove_files=True)          # інакше сам заархівує чат на arena.ai (purge_sites_for_chat)
        else:
            br.command("arena_session", {"action": "archive", "session": aid, "arena_id": aid})
            with br.lock:
                br.arena.pop(aid, None)
            br._save()
        hub.log.add("bridge", f"Чат arena.ai {aid[:8]}… заархівовано" + (f"; чат «{c.get('name')}» видалено з програми" if c else ""), "ok")
        return {"ok": True, "deleted_chat": c["id"] if c else ""}

    @app.post("/api/ext2/arena-rename")
    async def ext_arena_rename(request: Request):
        b = await body_of(request)
        aid, title = str(b.get("arena_id") or ""), str(b.get("title") or "").strip()[:120]
        if not aid or not title:
            err(400, "Потрібна назва")
        hub.bridge.organize(aid, title=title)
        c = chats.by_arena(aid)
        if c:
            chats.rename(c["id"], title)
        return {"ok": True}

    # ── 6.5: перегляд файла з Workspace агента (як на arena.ai: клік по файлу — відкривається на місці чату) ──────
    @app.get("/api/v5/chats/{cid}/storage/file")
    async def storage_file(cid: str, path: str = ""):
        import base64 as _b64
        from starlette.concurrency import run_in_threadpool
        c = chats.get(cid)
        if not c:
            err(404, "Чат не знайдено")
        aid = (c.get("arena") or {}).get("chat_id") or ""
        st = hub.conversation_tools.storage(c)
        node = st.get("root") or {}
        for part in [p for p in path.split("/") if p]:
            node = ((node or {}).get("entries") or {}).get(part)
        if not node or node.get("type") == "dir":
            err(404, "Файл не знайдено")
        name = path.split("/")[-1]
        if node.get("inlineText") is not None:
            return {"ok": True, "name": name, "text": node.get("inlineText"), "size": node.get("size") or 0}
        if not node.get("hash"):
            err(404, "У файла немає вмісту")
        cmd = hub.bridge.command("ws_file", {"hash": node["hash"], "arena_id": aid}, arena_id=aid)
        res = await run_in_threadpool(hub.bridge.wait_result, cmd["id"], 40)
        if not res or not res.get("ok"):
            err(504, (res or {}).get("error") or "Розширення не відповіло — відкрийте чат на arena.ai")
        data = res.get("data") or {}
        raw = data.get("b64") or ""
        mime = data.get("mime") or ""
        if mime.startswith("image/"):
            return {"ok": True, "name": name, "image": f"data:{mime};base64,{raw}", "size": node.get("size") or 0}
        try:
            text = _b64.b64decode(raw).decode("utf-8")
            return {"ok": True, "name": name, "text": text, "size": node.get("size") or 0}
        except Exception:
            return {"ok": True, "name": name, "binary": True, "size": node.get("size") or 0}

    @app.post("/api/v5/chats/{cid}/auto")
    async def chat_auto(cid: str, request: Request):
        """«Авто»: завжди натискати «Продовжити роботу», коли arena.ai питає, чи задача виконана."""
        b = await body_of(request)
        c = chats.get(cid)
        if not c:
            err(404, "Чат не знайдено")
        with chats.lock:
            c["auto_continue"] = bool(b.get("on"))
        chats._save()
        on = c["auto_continue"]
        if on:      # якщо панель уже висить — натиснути одразу
            try:
                aid = (c.get("arena") or {}).get("chat_id") or ""
                m = hub.bridge.mirror(aid) if aid else {}
                opts = [str(o) for o in ((m.get("actions") or {}).get("options") or [])]
                import re
                cont = next((o for o in opts if re.search(r"продолж|продовж|continue", o, re.I)), "")
                if cont:
                    m["actions"] = None
                    hub.bridge.command("arena_click", {"label": cont}, arena_id=aid)
                    hub.bridge._emit("arena", arena=aid, chat=cid, event="actions", running=m.get("running"), live=None, actions=None)
            except Exception:
                pass
        return {"ok": True, "auto_continue": on}


# ── 6.5: перше повідомлення агенту arena.ai — короткий промт + файл AI_SYNC_HUB_AGENT.md + задача ─────────────────
def launch_prompt(hub, c):
    lines = ["Прочитай прикріплений файл AI_SYNC_HUB_AGENT.md і підключися до мого ПК — там уся інструкція."]
    t = ""
    if c.get("vision_test") and not c.get("vision_ok"):
        try:
            t = hub.conversation_tools.chat_test(c).get("image") or ""
        except Exception:
            t = ""
    if t:
        lines += ["",
                  f"🧪 Тест зору: до повідомлення також прикріплено тестове зображення «{os.path.basename(t)}». "
                  "Спершу уважно роздивись його й опиши максимально детально: що на ньому, усі обʼєкти, кольори, кількість, "
                  "розташування, фон, текст, стиль. Не вигадуй того, чого не бачиш; якщо зображення не видно — так і напиши. "
                  "Запиши лише опис у файл `тест-зору.txt` у папці свого чату на моєму ПК: "
                  "`python3 hub.py write \"чат:тест-зору.txt\" --from тест-зору.txt` — його оцінить суддя. Потім виконуй задачу."]
    goal = (c.get("goal") or "").strip()
    if goal:
        lines += ["", "Задача: " + goal]
    return "\n".join(lines)


def launch_files(hub, c, orig):
    """Файли до першого повідомлення: AI_SYNC_HUB_AGENT.md цього чату, зображення тесту зору, ваші вкладення."""
    import hub_runtime.agents.invitation as hub_agentfile
    out = []
    try:
        p = hub_agentfile.write_chat_file(hub, c)
        if p:
            out.append(hub.bridge.register_local_file(p)["id"])
    except Exception as e:
        hub.log.add("chat", f"AI_SYNC_HUB_AGENT.md для чату не створено: {e}", "warn")
    if c.get("vision_test") and not c.get("vision_ok"):
        try:
            t = hub.conversation_tools.chat_test(c)
            out.append(t["fid"])
        except Exception as e:
            hub.log.add("llm", f"Тест зору не підготовлено: {e}", "warn")
    last = next((m for m in reversed(hub.chats._load_messages(c["id"])) if m.get("sender") == "user"), {})
    seen = set()
    for item in last.get("attachments") or []:
        path = item.get("stored") or item.get("path") or ""
        if path and os.path.isfile(path) and path not in seen:
            seen.add(path)
            out.append(hub.bridge.register_local_file(path)["id"])
    return out


def install_launch(hub):
    """Підміняємо текст і файли першого повідомлення для агента arena.ai (решта логіки запуску — без змін)."""
    conversation_tools = getattr(hub, "conversation_tools", None)
    old_text = getattr(hub, "chat_invite_text", None)
    if conversation_tools is None or old_text is None or getattr(hub, "_launch_hooks_installed", False):
        return
    old_files = conversation_tools.launch_files

    def files(c):
        if ((c.get("engine") or {}).get("provider") or "arena-agent") == "arena-agent":
            return launch_files(hub, c, old_files)
        return old_files(c)

    def text(c):
        if ((c.get("engine") or {}).get("provider") or "arena-agent") == "arena-agent":
            return launch_prompt(hub, c)
        return old_text(c)
    conversation_tools.launch_files = files
    hub.chat_invite_text = text
    hub._launch_hooks_installed = True


# ── 6.5: тест зору — агент кладе опис у `тест-зору.txt` у папці чату, хаб сам віддає його судді ──────────────────
VISION_FILE = "тест-зору.txt"


def vision_tick(hub):
    chats, llm = hub.chats, getattr(hub, "llm", None)
    if llm is None:
        return
    for c in list(chats.all(include_archived=False)):
        if not c.get("vision_test") or c.get("vision_ok") or c.get("vision_failed"):
            continue
        tid = c.get("vision_test_id")
        t = llm.tests.get(tid) if tid else None
        if not t or t.get("status") not in ("sent",):
            continue
        fp = os.path.join(c.get("folder") or "", VISION_FILE)
        try:
            if not os.path.isfile(fp) or os.path.getmtime(fp) < float(t.get("created_ts") or 0) - 5:
                continue
            with open(fp, encoding="utf-8-sig", errors="replace") as fh:
                answer = fh.read().strip()
        except OSError:
            continue
        if len(answer) < 20:
            continue
        hub.log.add("llm", f"Тест зору: агент чату «{c.get('name')}» записав опис — віддаю судді", "ok")
        res = llm.grade(tid, answer)
        if res.get("verdict") == "fail":
            with chats.lock:
                c["vision_failed"] = True
            chats._save()
            add_note(hub, c["id"], f"❌ Тест зору не пройдено ({res.get('score')}/100): {res.get('reason') or ''}\n"
                                   "Зупини роботу й коротко напиши власнику через reply, що тест зору не пройдено.")
        elif res.get("verdict") == "pass":
            chats._emit("updated", c["id"])


def start_vision_watch(hub):
    import threading
    import time

    def loop():
        while True:
            time.sleep(4)
            try:
                vision_tick(hub)
            except Exception as e:
                try:
                    hub.log.add("llm", f"Перевірка тесту зору: {e}", "warn")
                except Exception:
                    pass
    threading.Thread(target=loop, daemon=True, name="vision65").start()


# ── 6.5: які тести зору використовувати + редагування пар «зображення + опис» ─────────────────────────────────────
def install_vision_select(hub):
    llm = getattr(hub, "llm", None)
    if llm is None or getattr(llm, "_sel65", False):
        return
    import random
    orig_items = llm.test_items

    def pick_items():
        items = orig_items()
        sel = set(hub.config.get("vision_selected") or [])
        chosen = [x for x in items if x["name"] in sel]
        return chosen or items
    orig_new = llm.new_test

    def new_test(owner_kind, owner_id, arena_id=""):
        real = llm.test_items
        llm.test_items = pick_items
        try:
            return orig_new(owner_kind, owner_id, arena_id)
        finally:
            llm.test_items = real
    llm.new_test = new_test
    llm._sel65 = True


def register_retired_connections(app, err):
    """Let older clients fail closed. Never enumerate, mutate, install or grant older tools."""
    @app.get("/api/v5/connections")
    def connections_list():
        return {"items": [], "root": ""}

    @app.post("/api/v5/connections")
    @app.post("/api/v5/connections/{cid}/file")
    @app.delete("/api/v5/connections/{cid}/file/{name}")
    @app.delete("/api/v5/connections/{cid}")
    @app.post("/api/v5/connections/{cid}/install")
    @app.post("/api/v5/chats/{cid}/connections")
    def retired_connections():
        return err(410, "Додаткові підключення вимкнено")
