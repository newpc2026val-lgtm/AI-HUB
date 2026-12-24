# -*- coding: utf-8 -*-
"""Хмарні моделі WorkBuddy через офіційний CodeBuddy CLI (headless, `-p`).

Джерела CLI (у порядку переваги):
1. Публічний `@tencent-ai/codebuddy-code`, встановлений у теку Hub
   `_system/data/wbcli` (керується Hub, у систему нічого не ставиться).
   Він має повний TUI із власним входом `/login` (браузерний OAuth).
2. Вбудований у WorkBuddy `resources/app.asar.unpacked/cli` — це headless-lite
   збірка БЕЗ TUI: `/login` у ній неможливий, тому для входу не годиться.

Hub не читає й не зберігає жодних токенів: він лише запускає офіційний CLI, а
той сам користується своїм збереженим входом. Якщо входу немає — CLI відповідає
«Authentication required. Please use /login command...».
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

CLI_REL = Path("resources") / "app.asar.unpacked" / "cli"
PUBLIC_PKG = Path("node_modules") / "@tencent-ai" / "codebuddy-code"
# Лише справжні ознаки відсутнього входу (не "unauthorized" у списку MCP-серверів у JSON-потоці!)
AUTH_RX = re.compile(r"authentication required|please use /login|not logged in|authentication failed|please login|run /login", re.I)
MAX_PROMPT = 20000
_lock = threading.RLock()
_state = {"at": 0.0, "found": None, "logged_in": None, "version": "", "error": "", "entry": "", "node": "",
          "models": [], "kind": "", "tui": False}


class WbCliError(Exception):
    pass


def _exe(name):
    return name + ".exe" if os.name == "nt" else name


def _node():
    """Вузол, який використовує сам WorkBuddy; інакше node із PATH."""
    base = Path.home() / ".workbuddy-ai" / "binaries" / "node" / "versions"
    try:
        dirs = [d for d in base.iterdir() if (d / _exe("node")).is_file()]
        dirs.sort(key=lambda d: d.stat().st_mtime, reverse=True)
        if dirs:
            return str(dirs[0] / _exe("node"))
    except OSError:
        pass
    return shutil.which("node") or ""


def _hub_data():
    return Path(__file__).resolve().parent.parent / "data"


def _public_cli():
    """Публічний CodeBuddy CLI, встановлений у теку Hub (має TUI та /login)."""
    root = _hub_data() / "wbcli" / PUBLIC_PKG
    entry = root / "bin" / "codebuddy"
    product = root / "product.json"
    pkg = root / "package.json"
    if not entry.is_file() or not product.is_file():
        return None
    version = ""
    try:
        version = str(json.loads(pkg.read_text(encoding="utf-8")).get("version") or "")
    except (OSError, ValueError):
        pass
    return {"version": version, "cli": root, "entry": entry, "product": product, "kind": "public", "tui": True}


def _bundled_cli():
    """CLI у складі WorkBuddy (headless-lite, без TUI)."""
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    root = Path(local) / "Programs" / "WorkBuddyAI" / "versions"
    try:
        dirs = [d for d in root.iterdir() if (d / CLI_REL / "bin" / "codebuddy").is_file()]
        dirs.sort(key=lambda d: d.stat().st_mtime, reverse=True)
    except OSError:
        dirs = []
    if not dirs:
        return None
    d = dirs[0]
    cli = d / CLI_REL
    return {"version": d.name, "cli": cli, "entry": cli / "bin" / "codebuddy", "product": cli / "product.json",
            "kind": "lite", "tui": False}


def locate():
    """Найкращий доступний CLI: публічний (з TUI) або вбудований headless."""
    node = _node()
    if not node:
        return None
    found = _public_cli() or _bundled_cli()
    if not found:
        return None
    found["node"] = node
    return found


def _clean_env(headless):
    """Оточення без змінних WorkBuddy/CodeBuddy, щоб TUI не вважався headless."""
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("CODEBUDDY_", "WORKBUDDY_"))
           and k.upper() not in ("CLIENT_INFO_PRODUCT_NAME", "NODE_OPTIONS", "NODE_EXTRA_CA_CERTS")}
    env["NO_COLOR"] = "1"
    if headless:
        env["CI"] = "1"
    return env


_models = {"path": "", "mtime": 0.0, "ids": set()}


def supported_ids(cli=None):
    """ID моделей, які знає сам CLI (його product.json)."""
    cli = cli or locate()
    if not cli:
        return set()
    path = Path(cli.get("product") or "")
    try:
        st = path.stat()
        if _models["path"] == str(path) and _models["mtime"] == st.st_mtime and _models["ids"]:
            return set(_models["ids"])
        data = json.loads(path.read_text(encoding="utf-8"))
        ids = {m["id"] for m in (data.get("models") or []) if isinstance(m, dict) and isinstance(m.get("id"), str)}
        _models.update({"path": str(path), "mtime": st.st_mtime, "ids": ids})
        return set(ids)
    except (OSError, ValueError, TypeError):
        return set()


def _workdir():
    work = Path(tempfile.gettempdir()) / "hub-wbcli"
    try:
        work.mkdir(parents=True, exist_ok=True)
    except OSError:
        return tempfile.gettempdir()
    return str(work)


def _run(cli, args, timeout, cwd=None, extra_env=None):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    work = cwd if cwd and os.path.isdir(str(cwd)) else _workdir()
    env = _clean_env(True)
    if "HUB_WB_LOOPBACK_KEY" in (extra_env or {}):
        # Custom models are local to this invocation. Do not pass provider keys, cloud logins,
        # agent hooks, shell configuration, global proxies or credentials from the parent process.
        permitted = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "CI", "NO_COLOR",
                     "LANG", "LANGUAGE", "LC_ALL", "PROCESSOR_ARCHITECTURE", "SYSTEMDRIVE",
                     "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP"}
        env = {k: v for k, v in env.items() if k.upper() in permitted}
    # Проксі лишаємо (він може бути потрібен для хмари), але localhost завжди напряму:
    # інакше проксі перехоплює звернення до шлюзу Hub.
    no_proxy = ",".join(x for x in (env.get("NO_PROXY") or env.get("no_proxy") or "", "127.0.0.1", "localhost", "::1") if x)
    env["NO_PROXY"] = no_proxy
    env["no_proxy"] = no_proxy
    if isinstance(extra_env, dict):
        env.update({k: str(v) for k, v in extra_env.items() if isinstance(k, str) and k})
    proc = subprocess.Popen(
        [cli["node"], str(cli["entry"]), *args], cwd=str(work), env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", creationflags=flags,
    )
    try:
        out, err = proc.communicate(timeout=max(10, int(timeout or 300)))
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
            out, err = proc.communicate(timeout=5)
        except Exception:
            out, err = "", ""
        raise WbCliError("CLI CodeBuddy не відповів за %s с" % timeout)
    return out or "", err or ""


def _from_obj(obj, depth=0):
    if depth > 4:
        return ""
    if isinstance(obj, str):
        return obj.strip()
    if isinstance(obj, dict):
        for key in ("result", "text", "content", "message", "answer", "output"):
            if key in obj:
                text = _from_obj(obj[key], depth + 1)
                if text:
                    return text
        return ""
    if isinstance(obj, list):
        parts = []
        for item in obj:
            if isinstance(item, dict) and item.get("type") in ("thinking", "reasoning", "tool_use", "tool_result"):
                continue
            text = _from_obj(item, depth + 1)
            if text:
                parts.append(text)
        return "\n".join(parts).strip()
    return ""


_account = {"ids": set()}


def _account_path():
    return _hub_data() / "wbcli" / "account_models.json"


def parse_account_models(text):
    """Моделі, які реально підтримує акаунт (з повідомлення CLI «Currently supported models for your account»)."""
    m = re.search(r"Currently supported models for your account:(.*?)(?:Please use|$)", text or "", re.S)
    if not m:
        return set()
    import wb_catalog
    return {mid for mid in re.findall(r"(?:^|\s)[-*•][ \t]+([^\s,;]+)",m.group(1)) if wb_catalog.native_id(mid)}


def account_ids():
    with _lock:
        if _account["ids"]:
            return set(_account["ids"])
    try:
        data = json.loads(_account_path().read_text(encoding="utf-8"))
        ids = {x for x in data.get("models", []) if isinstance(x, str)}
    except (OSError, ValueError):
        ids = set()
    with _lock:
        if ids:
            _account["ids"] = ids
        return set(ids)


def _save_account(ids):
    if not ids:
        return
    with _lock:
        _account["ids"] = set(ids)
    try:
        path = _account_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"models": sorted(ids), "at": time.time()}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _error_text(blob):
    """Прибрати технічний trace-id у дужках із повідомлення CLI."""
    return re.sub(r"\s*\([0-9a-f]{16,}/[0-9a-f-]+\)\s*", " ", blob or "").strip()


def _result_item(out):
    out = (out or "").strip()
    if not out:
        return None
    try:
        obj = json.loads(out)
    except ValueError:
        return None
    if isinstance(obj, list):
        for item in reversed(obj):
            if isinstance(item, dict) and item.get("type") == "result":
                return item
    if isinstance(obj, dict) and obj.get("type") == "result":
        return obj
    return None


_STREAM_TYPES = ("system", "assistant", "result", "stream_event", "user", "credit-usage")


def _result_item_stream(out):
    """Фінальний {"type":"result"} у потоці stream-json."""
    for line in reversed((out or "").splitlines()):
        line = line.strip()
        if not line.startswith("{") or '"result"' not in line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("type") == "result":
            return obj
    return None


def _extract_stream_text(out):
    """Текст відповіді з stream-json: останній result, інакше — тексти assistant."""
    res = _result_item_stream(out)
    if isinstance(res, dict):
        txt = res.get("result")
        if isinstance(txt, str) and txt.strip():
            return txt.strip()
    parts = []
    for line in (out or "").splitlines():
        line = line.strip()
        if not line.startswith("{") or '"assistant"' not in line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        msg = obj.get("message") if isinstance(obj, dict) else None
        if isinstance(msg, dict) and msg.get("role") == "assistant":
            text = _from_obj(msg.get("content"))
            if text:
                parts.append(text)
    return parts[-1] if parts else ""


def _extract_text(out):
    """Текст відповіді з `--output-format json`: масив транскрипту з фінальним {"type":"result"}; інакше — plain."""
    out = (out or "").strip()
    if not out:
        return ""
    obj = None
    try:
        obj = json.loads(out)
    except ValueError:
        for line in reversed(out.splitlines()):
            line = line.strip()
            if line.startswith("{") or line.startswith("["):
                try:
                    obj = json.loads(line)
                    break
                except ValueError:
                    continue
    if obj is not None:
        if isinstance(obj, list):
            for item in reversed(obj):
                if isinstance(item, dict) and item.get("type") == "result":
                    res = item.get("result")
                    if isinstance(res, str) and res.strip():
                        return res.strip()
                    text = _from_obj(res) if res is not None else ""
                    if text:
                        return text
            for item in reversed(obj):
                if isinstance(item, dict) and item.get("role") == "assistant":
                    text = _from_obj(item.get("content"))
                    if text:
                        return text
            parts = []
            for item in obj:
                if isinstance(item, dict):
                    t = item.get("type")
                    if t in ("thinking", "reasoning", "tool_use", "tool_result"):
                        continue
                    if t in ("text", "output_text") and isinstance(item.get("text"), str):
                        parts.append(item["text"].strip())
                elif isinstance(item, str) and item.strip():
                    parts.append(item.strip())
            return "\n".join(p for p in parts if p).strip()
        if isinstance(obj, dict) and obj.get("type") == "result":
            res = obj.get("result")
            if isinstance(res, str) and res.strip():
                return res.strip()
        return _from_obj(obj)
    if not out.lstrip().startswith(("{", "[")):
        return out
    return _extract_stream_text(out)


def _state_path():
    return _hub_data() / "wbcli" / "auth_state.json"


def _load_auth():
    try:
        data = json.loads(_state_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _save_auth(logged_in, models=None):
    """Кеш стану входу на диску: Hub не робить пробних запитів до ШІ при кожному старті."""
    try:
        path = _state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        ids = sorted(models) if models else sorted(account_ids() or set())
        path.write_text(json.dumps({"schema": 2, "logged_in": logged_in if type(logged_in) is bool else None, "at": time.time(), "models": ids, "cli_version": _state.get("version", "")}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _mark(logged_in, error=""):
    if logged_in is False:_forget_catalog()
    with _lock:
        _state.update({"at": time.time(), "logged_in": logged_in, "error": error})
    _save_auth(logged_in)


def _passive_auth(cli):
    saved = _load_auth() or {}
    if (saved.get("schema") == 2 and type(saved.get("logged_in")) is bool
        and saved.get("cli_version") == cli.get("version") and isinstance(saved.get("at"), (int,float))
        and 0 <= time.time() - saved["at"] < 15 * 60):
        return saved["logged_in"]
    return None


_sdk_lock=threading.Lock()
_SDK_STATES={"verified","needs_login","waiting","unknown","unavailable","cancelled"}
def _sdk_root():return Path(__file__).resolve().parent.parent/"vendor"/"workbuddy-sdk-0.3.314"


def _sdk_run(cli,mode,notify=lambda state:None,cancel=None,catalog_output=None):
    """One helper process; SDK and all child processes stay inside a private Windows job."""
    import sys,queue
    if not cli or cli.get("kind")!="public" or not cli.get("tui") or not _sdk_lock.acquire(blocking=False):
        return "unknown"
    job=proc=None
    try:
        launcher=Path(cli["cli"]).parent.parent/".bin"/"codebuddy.cmd"
        helper=Path(__file__).with_name("wb_auth_worker.py")
        target=_sdk_root()
        if not target.is_dir() or not launcher.is_file() or not helper.is_file():
            return "unavailable"
        if launcher.resolve()!=launcher or helper.resolve()!=helper or target.resolve()!=target or any(p.stat().st_nlink!=1 for p in (launcher,helper)):
            return "unavailable"
        py=Path(sys.executable)
        if py.name.lower()=="pythonw.exe":py=py.with_name("python.exe")
        if not py.is_file():return "unavailable"
        import win32api,win32job,win32con
        job=win32job.CreateJobObject(None,"")
        limits=win32job.QueryInformationJobObject(job,win32job.JobObjectExtendedLimitInformation)
        limits["BasicLimitInformation"]["LimitFlags"]|=win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(job,win32job.JobObjectExtendedLimitInformation,limits)
        env=_clean_env(True)
        env.pop("PYTHONPATH",None);env.pop("PYTHONHOME",None)
        env["PATH"]=str(Path(cli["node"]).parent)+os.pathsep+env.get("PATH","")
        proc=subprocess.Popen([str(py),"-I","-B","-X","utf8",str(helper),str(target),str(launcher),mode],
                              cwd=_workdir(),env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,text=True,encoding="utf8",errors="replace",creationflags=subprocess.CREATE_NO_WINDOW)
        ph=win32api.OpenProcess(win32con.PROCESS_SET_QUOTA|win32con.PROCESS_TERMINATE,False,proc.pid)
        try:win32job.AssignProcessToJobObject(job,ph)
        finally:ph.Close()
        proc.stdin.write("go\n");proc.stdin.flush()
        messages=queue.Queue()
        def reader():
            try:
                for line in proc.stdout:
                    try:data=json.loads(line)
                    except ValueError:continue
                    if mode=="catalog" and isinstance(data,dict) and set(data)=={"models"} and isinstance(data["models"],list):
                        import wb_catalog
                        messages.put(("catalog",wb_catalog.clean_entries(data["models"])))
                    elif isinstance(data,dict) and set(data)=={"state"} and data["state"] in _SDK_STATES:
                        messages.put(data["state"])
            finally:messages.put(None)
        threading.Thread(target=reader,daemon=True).start()
        deadline=time.monotonic()+(25 if mode in ("check","catalog") else 210);state="unknown";sent_cancel=False
        while time.monotonic()<deadline:
            if cancel is not None and cancel.is_set() and not sent_cancel:
                try:proc.stdin.write("cancel\n");proc.stdin.flush()
                except OSError:pass
                sent_cancel=True;deadline=min(deadline,time.monotonic()+5)
            try:st=messages.get(timeout=.15)
            except queue.Empty:continue
            if st is None:break
            if mode=="catalog" and isinstance(st,tuple) and st[0]=="catalog":
                if catalog_output is not None:catalog_output[:]=st[1]
                state="catalog-read";continue
            state=st;notify(st)
        if sent_cancel:return "cancelled"
        try:proc.wait(timeout=2)
        except subprocess.TimeoutExpired:return "unknown"
        return state if proc.returncode==0 and state!="waiting" else "unknown"
    except Exception:
        # Intentionally omit exception text; SDK/CLI internals may contain credentials.
        return "unknown"
    finally:
        if job is not None:job.Close()
        if proc is not None:
            try:
                if proc.poll() is None:proc.kill()
                proc.wait(timeout=4)
                for stream in (proc.stdin,proc.stdout):
                    if stream:stream.close()
            except (OSError,subprocess.SubprocessError):pass
        _sdk_lock.release()

# Official CLI discovery is explicit, bounded, and never persisted as account entitlement.
_catalog_lock=threading.RLock()
_recent_catalog={}
_denied={}
_catalog_epoch=0

def _catalog_key(cli):
    return str((cli or {}).get("cli","")),str((cli or {}).get("version",""))

def _forget_catalog():
    global _catalog_epoch
    with _catalog_lock:
        _catalog_epoch+=1;_recent_catalog.clear();_denied.clear()

def _catalog_view(cli):
    import wb_catalog
    key=_catalog_key(cli);now=time.monotonic()
    with _catalog_lock:
        rec=_recent_catalog.get(key,{})
        valid=0<=now-rec.get("at",-1e15)<(300 if rec.get("entries") else 45)
        entries=list(rec.get("entries",[])) if valid else []
        blocked={mid for (k,mid),at in _denied.items() if k==key and 0<=now-at<300}
        return {"entries":entries,"bundled":sorted(i for i in (supported_ids(cli) if cli else ()) if wb_catalog.native_id(i)),
                "denied":sorted(blocked),"state":rec.get("state","unread") if valid else "unread","needs_refresh":not valid}

def catalog_refresh():
    cli=locate();auth=_passive_auth(cli) if cli else None
    if not cli or not cli.get("tui") or auth is False:return _catalog_view(cli)
    current=_catalog_view(cli)
    if not current["needs_refresh"]:return current
    with _catalog_lock:epoch=_catalog_epoch
    out=[];result=_sdk_run(cli,"catalog",catalog_output=out)
    # Busy auth never invalidates a valid catalog; use the package/desktop references meanwhile.
    if result in ("catalog-read","unavailable"):
        with _catalog_lock:
            if epoch==_catalog_epoch:_recent_catalog[_catalog_key(cli)]={"at":time.monotonic(),"entries":out,
                "state":"reported" if out else ("no-native-ids" if result=="catalog-read" else "unavailable")}
    return _catalog_view(cli)

def _remember_reported_ids(cli,ids):
    import wb_catalog
    items=wb_catalog.clean_entries([{"id":mid,"name":mid} for mid in sorted(ids)])
    if not items:return
    key=_catalog_key(cli)
    with _catalog_lock:
        _recent_catalog[key]={"at":time.monotonic(),"entries":items,"state":"reported"}
        for m in items:_denied.pop((key,m["id"]),None)

def _note_denial(cli,mid):
    import wb_catalog
    if wb_catalog.native_id(mid):
        with _catalog_lock:_denied[(_catalog_key(cli),mid)]=time.monotonic()

def _official_status(cli):
    state=_sdk_run(cli,"check")
    return True if state=="verified" else False if state=="needs_login" else None

def status(refresh=False):
    cli = locate()
    catalog = _catalog_view(cli)
    known = {m["id"] for m in catalog["entries"]} or set(catalog["bundled"])
    result = {"found": bool(cli), "version": (cli or {}).get("version",""), "entry": "",
              "kind": (cli or {}).get("kind",""), "tui": bool((cli or {}).get("tui")),
              "models": sorted(known), "catalog":catalog, "logged_in": None, "at": time.time(), "error": ""}
    if cli:
        result["logged_in"] = _official_status(cli) if refresh else _passive_auth(cli)
    if result["logged_in"] is False:_forget_catalog();result["catalog"]=_catalog_view(cli);result["models"]=result["catalog"]["bundled"]
    with _lock: _state.update(result)
    if refresh:
        _save_auth(result["logged_in"],known)
    return result


# Режим агента: повний штатний набір інструментів CLI (файли, пошук, MCP/конектори),
# як у WorkBuddy. simple=True лише для службових одноразових запитів без інструментів.
AGENT_TOOLS = ""
AGENT_TURNS = 40
AGENT_MIN_TIMEOUT = 480


def _cli_session_id(key):
    """Стабільний UUID сесії CLI для чату Hub (формат, який приймає --session-id)."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "ai-sync-hub-workbuddy:" + str(key)))


def _cli_session_exists(sid):
    """Чи вже є така сесія у сховищі офіційного CLI (~/.codebuddy/projects)."""
    root = Path.home() / ".codebuddy" / "projects"
    try:
        if not root.is_dir():
            return False
        for p in root.glob("*/" + sid + ".jsonl"):
            if p.is_file():
                return True
    except OSError:
        pass
    return False


def hub_gateway_env():
    """Оточення для CLI: кастомні моделі йдуть через власний шлюз Hub (ключ LLM користувача).

    CLI звертається до `CODEBUDDY_BASE_URL` тими самими шляхами, що й до хмари
    (`/chat/completions`, `/models`), тож шлюз виступає провайдером для кастомних моделей.
    Повертає None, якщо шлюз не готовий — тоді кастомні моделі йдуть старим шляхом.
    """
    try:
        import wb_llm
        eng = wb_llm.ensure_ready(None, strict=False)
        port = int(eng.SERVER.get("port") or 0)
        token = eng.local_token()
        if not port or not token:
            return None
        base = "http://127.0.0.1:%d" % port
        return {"CODEBUDDY_BASE_URL": base, "CODEBUDDY_API_KEY": token, "CODEBUDDY_AUTH_TOKEN": token}
    except Exception:
        return None


def build_args(model, prompt, opts=None):
    """Аргументи CLI: агентний режим (інструменти + сесія) або simple без інструментів."""
    opts = opts if isinstance(opts, dict) else {}
    mid = str(model or "").strip()
    import wb_catalog
    if mid.startswith("custom-local:"):
        valid = len(mid)<=160 and wb_catalog.native_id(mid[len("custom-local:"):])
    else:
        valid = wb_catalog.native_id(mid)  # Picker and dispatch accept exactly the same native ID grammar
    if not valid:
        raise WbCliError("Некоректний ідентифікатор моделі")
    if opts.get("simple"):
        args = ["--output-format","json","--model",mid,"--permission-mode","default","--strict-mcp-config",
                "--tools","","--max-turns","1"]
    else:
        args = ["--output-format","json","--model",mid,"--permission-mode","default"]
        if AGENT_TOOLS.strip():
            args += ["--tools", AGENT_TOOLS]
        args += ["-y","--max-turns",str(AGENT_TURNS)]
        if opts.get("resume_cli_session") and opts.get("cli_session_id"):
            args += ["--resume", str(opts["cli_session_id"])]
        elif opts.get("cli_session_id"):
            args += ["--session-id", str(opts["cli_session_id"])]
    persona = opts.get("persona")
    if isinstance(persona,str) and persona.strip(): args.extend(["--append-system-prompt",persona[:12000]])
    # A prompt can begin with command-line switches. Pass it after the option terminator.
    return [*args,"-p","--",str(prompt or "")[:MAX_PROMPT]]


_last = {}


def last_usage():
    """Останній usage: токени, розбивка контексту, кредити запиту (з CLI), модель, тривалість."""
    with _lock:
        return dict(_last)


def _usage_update(out):
    """Розбивка контексту й кредити запиту з `--output-format stream-json` (usage_update CLI)."""
    cat, cost, ctx, window = {}, {}, 0, 0
    for line in (out or "").splitlines():
        line = line.strip()
        if not line.startswith("{") or "usage_update" not in line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        meta = obj.get("_meta") or {}
        c = meta.get("codebuddy.ai/usageByCategory")
        if isinstance(c, dict) and c.get("version"):
            cat = {k: int(v or 0) for k, v in c.items() if isinstance(v, (int, float)) and k != "version"}
        if isinstance(meta.get("codebuddy.ai/contextUsed"), (int, float)):
            ctx = int(meta["codebuddy.ai/contextUsed"])
        if isinstance(meta.get("codebuddy.ai/contextWindow"), (int, float)):
            window = int(meta["codebuddy.ai/contextWindow"])
        sc = meta.get("codebuddy.ai/sessionCost")
        if isinstance(sc, dict) and isinstance(sc.get("total"), dict):
            cost = sc["total"]
    credits = float(cost.get("credits") or 0) if cost else 0.0
    return {"categories": cat, "context_used": ctx, "context_window": window,
            "credits": credits, "has_credits": bool(cost.get("hasCredits")) if cost else None}


def call(model, prompt, timeout=300, opts=None, *, gateway_engine=None):
    """Один запит до хмарної моделі WorkBuddy через офіційний CLI (режим агента)."""
    cli = locate()
    if not cli:
        raise WbCliError("CLI CodeBuddy не знайдено.")
    mid = str(model or "").strip()
    if not mid:
        raise WbCliError("Не вибрано хмарну модель WorkBuddy.")
    opts = dict(opts) if isinstance(opts, dict) else {}
    via_gateway = gateway_engine is not None
    if not opts.get("simple") and not via_gateway:
        key = opts.get("session") or opts.get("session_key") or ""
        if key:
            sid = str(opts.get("cli_session_id") or _cli_session_id(key))
            opts["cli_session_id"] = sid
            opts["resume_cli_session"] = bool(opts.get("resume_cli_session") or _cli_session_exists(sid))
    args = build_args(mid, prompt, opts)
    if not opts.get("simple"):
        timeout = max(int(timeout or 300), AGENT_MIN_TIMEOUT)
    cwd = opts.get("cwd") if isinstance(opts.get("cwd"), str) else None
    # stream-json дає розбивку контексту й кредити запиту — беремо її, а текст складаємо з результату
    idx = args.index("json") if "json" in args else -1
    if idx > 0 and args[idx - 1] == "--output-format":
        args[idx] = "stream-json"
        args.insert(args.index("-p"), "--verbose")
    try:
        if via_gateway:
            pos=args.index("-p")
            args[pos:pos]=["--setting-sources","project","--no-session-persistence"]
            from wb_models_sync import require_scoped_cli, request_workspace
            try:
                require_scoped_cli(cli)
            except ValueError as exc:
                raise WbCliError("Ця версія CLI не гарантує окремий локальний маршрут API-моделі.") from exc
            with request_workspace(gateway_engine, mid) as (work, env, receipt):
                args[args.index("--model")+1] = receipt["selector"]
                out, err = _run(cli, args, timeout=timeout, cwd=work, extra_env=env)
                if not receipt["seen"]:
                    raise WbCliError("CodeBuddy CLI не звернувся до шлюзу вибраної моделі. Перевірте вхід в офіційному CLI і підтримку локальних моделей.")
        else:
            out, err = _run(cli, args, timeout=timeout, cwd=cwd)
    except WbCliError:
        raise
    except (ValueError, OSError, RuntimeError) as exc:
        raise WbCliError("Не вдалося підготувати запит CodeBuddy CLI.") from exc
    blob = (out or "") + "\n" + (err or "")
    # шукаємо ознаки входу лише в stderr та в тексті помилки результату — не в усьому JSON-потоці
    _res0 = _result_item(out) or _result_item_stream(out)
    _auth_text = (err or "")
    if isinstance(_res0, dict) and _res0.get("is_error") and _res0.get("result"):
        _auth_text += "\n" + str(_res0.get("result"))
    if via_gateway and AUTH_RX.search(_auth_text):
        raise WbCliError("CodeBuddy CLI просить підтвердити свій вхід. Відкрийте офіційний CLI; API-ключ окремий.")
    if AUTH_RX.search(_auth_text) and not via_gateway:
        _mark(False, "Потрібен вхід у CLI CodeBuddy (/login)")
        raise WbCliError("Потрібно увійти в акаунт WorkBuddy: виберіть WorkBuddy на Головній і увійдіть у вікні входу.")
    found = set() if via_gateway else parse_account_models(_auth_text)
    if found and not via_gateway:
        _remember_reported_ids(cli,found)
        if mid not in found:_note_denial(cli,mid)
        _save_account(found)
        raise WbCliError("Модель «%s» не підтримується вашим акаунтом. Доступні: %s" % (mid, ", ".join(sorted(found)[:12]) + "…"))
    res = _result_item(out) or _result_item_stream(out)
    if res is not None and res.get("is_error"):
        if via_gateway:
            raise WbCliError("CodeBuddy CLI не завершив запит через ваш API. Перевірте каталог і ліміти постачальника.")
        msg = res.get("result")
        if msg is None:
            # у result немає тексту — справжня причина в останньому assistant-повідомленні
            msg = _extract_stream_text(out) or ""
        detail = _error_text(str(msg) if msg else (err or "")) or "невідома помилка CLI"
        if "usage exceeds frequency limit" in detail or detail.startswith("429"):
            raise WbCliError("Ліміт частоти вичерпано для цієї моделі: %s" % detail[:260])
        raise WbCliError("CLI CodeBuddy: %s" % detail[:300])
    reply = _extract_text(out)
    if reply:
        if not via_gateway and isinstance(res,dict) and res.get("type")=="result" and not res.get("is_error"): _mark(True, "")
        if not str(reply).strip() and (err or "").strip():
            reply = ""
        usage = res.get("usage") if isinstance(res, dict) and isinstance(res.get("usage"), dict) else {}
        extra = _usage_update(out)
        with _lock:
            _last.clear()
            _last.update({"input_tokens": int(usage.get("input_tokens") or 0), "output_tokens": int(usage.get("output_tokens") or 0),
                          "cache_read": int(usage.get("cache_read_input_tokens") or 0), "cache_write": int(usage.get("cache_creation_input_tokens") or 0),
                          "model": mid, "duration_ms": int((res or {}).get("duration_ms") or 0), "at": time.time(),
                          "categories": extra["categories"], "context_used": extra["context_used"],
                          "context_window": extra["context_window"], "credits": extra["credits"]})
        return reply
    if via_gateway:
        raise WbCliError("Від вашої API-моделі не отримано відповіді через CodeBuddy CLI.")
    detail = _error_text((err or "").strip() or (out or "").strip() or "порожньо")
    if "usage exceeds frequency limit" in detail or detail.startswith("429"):
        raise WbCliError("Ліміт частоти вичерпано для цієї моделі: %s" % detail[:260])
    raise WbCliError("CLI CodeBuddy не повернув відповіді: %s" % detail[:300])


def _open_interactive(extra=()):
    cli=locate()
    if not cli: raise WbCliError("CLI CodeBuddy не знайдено.")
    if cli.get("kind")!="public" or not cli.get("tui"):
        raise WbCliError("Потрібен повний офіційний CodeBuddy CLI із TUI.")
    if os.name!="nt": raise WbCliError("Інтерактивний CLI доступний лише у Windows.")
    try:
        subprocess.Popen([cli["node"],str(cli["entry"]),*extra],cwd=_workdir(),env=_clean_env(False),
                         creationflags=subprocess.CREATE_NEW_CONSOLE)
    except OSError as exc: raise WbCliError("Не вдалося відкрити офіційний CLI.") from exc
    return True

def open_login_console():
    """Open the first-party interactive CLI. No prompt, tools or trust decisions are automated."""
    return _open_interactive()

def open_resume_console(session_id):
    """Request the documented CLI --resume <session-id>, never a copied transcript or new prompt."""
    if not isinstance(session_id,str) or not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}",session_id):
        raise WbCliError("Некоректний ідентифікатор сесії.")
    # Do not pass a working directory supplied by a transcript or caller. The official
    # CLI decides whether this exact session exists; Hub doesn't rewrite its files.
    return _open_interactive(("--resume",session_id))

def resume_text(session_id,prompt,timeout=300):
    """One explicit text turn on the original official CLI session.
    No model override, no account import, no local files, no tools or MCP.
    Require a successful official ResultMessage that attests to the exact requested session ID.
    """
    if not isinstance(session_id,str) or not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}",session_id):
        raise WbCliError("Некоректний ідентифікатор сесії.")
    if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>MAX_PROMPT:
        raise WbCliError("Введіть повідомлення до 20 000 символів.")
    cli=locate()
    if not cli or cli.get("kind")!="public" or not cli.get("tui"):
        raise WbCliError("Потрібен повний офіційний CLI для відновлення сесії.")
    args=["--resume",session_id,"--output-format","stream-json","--verbose","--permission-mode","default",
          "--strict-mcp-config","--tools","","--max-turns","1","-p","--",prompt]
    try:out,err=_run(cli,args,timeout=max(10,min(int(timeout),300)))
    except Exception as exc:raise WbCliError("CLI не підтвердив продовження цієї сесії. Перевірте її в офіційному CLI перед повторним надсиланням.") from exc
    events=[]
    try:
        decoded=json.loads(out)
        events=decoded if isinstance(decoded,list) else [decoded]
    except (ValueError,TypeError):
        for line in (out or "").splitlines():
            try:event=json.loads(line)
            except ValueError:continue
            if isinstance(event,dict):events.append(event)
    # Compare only official structured top-level fields, not model-authored text or nested JSON.
    events=[event for event in events if isinstance(event,dict)]
    results=[event for event in events if event.get("type")=="result"]
    bad=any(e.get("session_id") not in (None,session_id) for e in events if e.get("type") in ("system","result","assistant","user"))
    result=results[-1] if len(results)==1 else {}
    if bad or result.get("session_id")!=session_id or result.get("subtype")!="success" or result.get("is_error") is not False or not isinstance(result.get("result"),str) or not result["result"].strip():
        raise WbCliError("CLI не підтвердив відповідь саме цієї сесії. Можливо, ID належить іншому сховищу або потрібен вхід. Перевірте в офіційному CLI; Hub не створюватиме копію й не повторюватиме запит самостійно.")
    return {"session_id":session_id,"reply":result["result"],"resumed":True}

# The original first-party terminal handles login. Hub never inspects its screen,
# automates consent or guesses login success from disappearance/timeouts.
_login = {"state":"idle","error":"","running":False,"started":0.0}
_auth_cancel=threading.Event()

def selection_login():
    """Call only from an explicit local-owner selection, never from a mount or GET."""
    with _lock:
        if _login["running"]:return dict(_login)
        c=locate()
        if not c or not c.get("tui"):
            _login.update(state="unavailable",error="",running=False,started=time.time())
            return dict(_login)
        _forget_catalog()
        event=threading.Event()
        global _auth_cancel
        _auth_cancel=event
        _login.update(state="checking",error="",running=True,started=time.time())
        def worker():
            def report(state):
                if state=="waiting":
                    with _lock:
                        if not event.is_set():_login.update(state="waiting")
            result=_sdk_run(c,"auto",report,event)
            with _lock:
                if event.is_set():result="cancelled"
                _login.update(state=result,running=False,error="")
                _state["version"]=c.get("version","")
                if result in ("verified","needs_login"):
                    _mark(result=="verified","")
                elif result not in ("cancelled",):
                    _state["logged_in"]=None
                    _save_auth(None)
        threading.Thread(target=worker,daemon=True,name="wb-auth-selection").start()
        return dict(_login)


def login_state():
    with _lock: return dict(_login)

def login_start():
    if login_state()["running"]:raise WbCliError("Дочекайтеся завершення або скасуйте перевірку входу.")
    open_login_console()
    # Clear previous account hints only in the Hub-owned cache. No other app's state is touched.
    with _lock:
        _login.update(state="console",started=time.time())
        _state.update(logged_in=None,error="")
        _account["ids"]=set()
    for p, data in ((_account_path(),{"models":[],"at":time.time()}),
                    (_state_path(),{"schema":2,"logged_in":None,"at":time.time(),"models":[]})):
        try:
            p.parent.mkdir(parents=True,exist_ok=True)
            if p.resolve()==p and (not p.exists() or p.stat().st_nlink==1):
                p.write_text(json.dumps(data),encoding="utf-8")
        except OSError: pass
    return login_state()

def login_cancel():
    # Dismissing Hub's hint must never close the user's official CLI.
    _auth_cancel.set()
    with _lock:
        if not _login["running"]: _login.update(state="idle",running=False)
    return login_state()

def install_public():
    """Встановити публічний @tencent-ai/codebuddy-code у _system/data/wbcli (лише теку Hub)."""
    node = _node()
    if not node:
        raise WbCliError("Не знайдено node.exe (потрібен вузол WorkBuddy або node у PATH).")
    node_dir = Path(node).parent
    npm_cli = node_dir / "node_modules" / "npm" / "bin" / "npm-cli.js"
    if not npm_cli.is_file():
        npm_cli = Path(shutil.which("npm") or "")
        if not str(npm_cli) or not npm_cli.is_file():
            raise WbCliError("Не знайдено npm для встановлення CLI.")
    prefix = _hub_data() / "wbcli"
    try:
        prefix.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise WbCliError("Не вдалося створити теку для CLI: %s" % e)
    cmd = [node, str(npm_cli), "install", "--prefix", str(prefix), "@tencent-ai/codebuddy-code@2.191.3", "--ignore-scripts",
           "--no-audit", "--no-fund", "--loglevel=error"]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=600, creationflags=flags, cwd=str(prefix))
    except subprocess.TimeoutExpired:
        raise WbCliError("Встановлення CLI триває понад 10 хвилин — скасовано.")
    except OSError as e:
        raise WbCliError("Не вдалося запустити npm: %s" % e)
    if res.returncode != 0:
        detail = (res.stderr or res.stdout or "").strip()[-300:]
        raise WbCliError("npm install завершився з кодом %s: %s" % (res.returncode, detail))
    with _lock:
        _state.update({"found": None, "logged_in": None, "at": 0.0})
    return status(refresh=True)
