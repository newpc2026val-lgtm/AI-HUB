# -*- coding: utf-8 -*-
"""hub.py — простий помічник ШІ-агента для AI Sync Hub 5.

Головне правило: виконуй `python3 hub.py next` і роби РІВНО те, що там написано.

Команди:
  start                      підключитись (виконується один раз)
  next                       що мені робити зараз? (сама чекає до ~45 с)
  reply "текст" | --file f   (чат) надіслати відповідь користувачу
  reply --to 12 "текст"      (чат) відповідь на конкретне повідомлення [#12]
  progress "що роблю" [відсоток]   показати прогрес у програмі
  ask "питання" -o "А" -o "Б"      спитати людину з варіантами
  say "текст" [--to Імʼя]    (команда) написати команді
  done "що зроблено" --files a,b [--test "як перевірити"]   (команда) здати задачу
  review pass|fail "що перевірив"  (команда) вердикт рецензії
  plan plan.json             (лідер) подати план задач
  task "назва" --desc "…" --files a,b   (команда) додати задачу
  finish "підсумок"          (лідер) завершити проєкт
  ls [папка]                 файли на ПК користувача
  read <шлях> [--out файл]   прочитати файл з ПК
  write <шлях> --from <файл> | --text "…"   записати файл на ПК
  run "<команда>" [--timeout 120] [--shell powershell]   виконати команду на ПК (через чергу хаба)
  get <F-id> [--out файл]    завантажити файл, який дав користувач
  pull <token> [--out файл]  забрати великий файл, який не вклався у відповідь (>512 КБ)
  send <файл>                передати файл користувачу (з'явиться в програмі)
  status                     хто я, що зараз роблю
  test "опис" | --file опис.md     відповідь на тест зору
  plan plan.json             (чат) план кроків · (лідер команди) план задач
  step N start|done|skip ["примітка"]   відмітити крок плану
  search "запит"             пошук Google AI Mode (через браузер користувача)
  ask-ai "питання" [--provider deepseek|qwen|zai|aistudio|arena|google] [--model назва]   спитати іншу модель
         (з --provider arena чат зʼявиться в програмі; --mode direct|side-by-side|battle, --modality chat|search|image|video|webdev)
  arena-archive S-xxxx        архівувати додатковий чат arena.ai
  ask "питання" -o "А" -o "Б" --timeout 300   (скільки секунд людина має на відповідь)
"""
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request

CONFIG = json.loads(r'''__HUB_CONFIG__''')
STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".hub_state.json")
UA = "AI-Sync-Hub-CLI/5"


def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(st):
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


STATE = load_state()


def help_text():
    """Show only the workflow selected by this invitation, even before start."""
    crew = str(CONFIG.get("code") or "").startswith("CREW-") or STATE.get("mode") == "crew"
    common = [line for line in __doc__.splitlines()[2:]
              if not any(tag in line for tag in ("(чат)", "(команда)", "(лідер)", "(лідер команди)"))]
    workflow = ([
        '  say "текст" [--to Імʼя]    повідомлення команді',
        '  done "підсумок" --files a,b [--test "як перевірити"]   здати задачу',
        '  review pass|fail "що перевірив"   рецензія',
        '  plan plan.json             план задач (лідер)',
        '  task "назва" --desc "опис" --files a,b   додати задачу',
        '  finish "підсумок"          завершити проєкт (лідер)',
    ] if crew else [
        '  reply "текст" | --file f [--attach файл]   відповідь користувачу',
        '  reply --to 12 "текст"      відповідь на повідомлення [#12]',
        '  plan plan.json             особистий план кроків',
    ])
    return "\n".join(["AI Sync Hub — " + ("команда агентів" if crew else "особистий агент"), *common, *workflow])


def bases():
    out = []
    for u in [STATE.get("base"), CONFIG.get("base")] + list(CONFIG.get("spare") or []):
        if u and u not in out:
            out.append(u.rstrip("/"))
    return out


def _alive(base, timeout=6):
    """Чи відповідає хаб за цією адресою."""
    try:
        req = urllib.request.Request(base + "/api/ping",
                                     headers={"User-Agent": UA, "bypass-tunnel-reminder": "true"})
        return urllib.request.urlopen(req, timeout=timeout).getcode() == 200
    except Exception:
        return False


def _dir_open(doc):
    """6.3: довідник адрес може бути зашифрований (поле blob). Розшифровуємо локально, без мережі."""
    if not isinstance(doc, dict) or not doc.get("enc") or not doc.get("blob"):
        return doc
    try:
        import base64 as _b, hashlib as _h, hmac as _m
        raw = _b.b64decode(doc["blob"])
        nonce, body = raw[:16], raw[16:]
        key = _h.sha256(("hub-directory|" + str(CONFIG.get("dir_key") or "")).encode("utf-8")).digest()
        out, prev = bytearray(), b""
        for i in range(0, len(body), 32):
            prev = _m.new(key, nonce + prev, _h.sha256).digest()
            out.extend(bytes(a ^ b for a, b in zip(body[i:i + 32], prev)))
        return json.loads(bytes(out).decode("utf-8"))
    except Exception:
        return {}


def discover_all(limit=4):
    """Кандидати з усіх довідників, живі першими.

    Довідник іноді відстає від тунелю: основний може лишатися з мертвою адресою,
    поки запасний уже оновився. Тому адресу замало прочитати — її треба перевірити.
    """
    cands = []
    for boot in CONFIG.get("boot") or []:
        try:
            req = urllib.request.Request(f"{boot}?_={int(time.time())}", headers={"User-Agent": UA})
            d = _dir_open(json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8")))
        except Exception:
            continue
        for u in [d.get("url")] + list(d.get("urls") or []):
            if u:
                u = u.rstrip("/")
                if u not in cands:
                    cands.append(u)
        if len(cands) >= limit:
            break
    cands = cands[:limit]
    live = [u for u in cands if _alive(u)]
    return live + [u for u in cands if u not in live]


def discover():
    """Тунель міг змінитись — шукаємо актуальну адресу через сталий довідник."""
    cands = discover_all()
    return cands[0] if cands else ""


def call(method, path, body=None, timeout=70, raw=False, query=None):
    headers = {"X-Hub-Key": CONFIG.get("key", ""), "bypass-tunnel-reminder": "true", "User-Agent": UA}
    if STATE.get("secret"):
        headers["X-Agent-Secret"] = STATE["secret"]
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    if query:
        from urllib.parse import urlencode
        path = path + ("&" if "?" in path else "?") + urlencode(query)
    last_err = None
    tried = bases()
    for attempt in range(3):
        if attempt == 2:
            found = discover_all()
            if not found:
                break
            tried = found
        for base in tried:
            try:
                req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
                resp = urllib.request.urlopen(req, timeout=timeout)
                payload = resp.read()
                if base != STATE.get("base"):
                    STATE["base"] = base
                    save_state(STATE)
                if raw:
                    return payload
                return json.loads(payload.decode("utf-8")) if payload else {}
            except urllib.error.HTTPError as e:
                txt = e.read().decode("utf-8", "replace")
                try:
                    detail = json.loads(txt).get("detail")
                except Exception:
                    detail = txt[:500]
                if e.code in (502, 503, 504, 404) and "detail" not in (txt or ""):
                    last_err = f"HTTP {e.code}"
                    continue
                if isinstance(detail, dict):
                    detail = detail.get("error") or json.dumps(detail, ensure_ascii=False)
                die(f"ПОМИЛКА ({e.code}): {detail}")
            except Exception as e:
                last_err = str(e)
                continue
        time.sleep(2)
    die(f"Не вдалося звʼязатися з AI Sync Hub ({last_err}). Можливо, ПК користувача вимкнений або програма закрита. "
        "Спробуй ще раз за хвилину; якщо знову ні — заверши хід повідомленням «Хаб недоступний».")


def die(msg):
    print(msg)
    sys.exit(1)


def arg_value(args, *names, default=None):
    for n in names:
        if n in args:
            i = args.index(n)
            if i + 1 < len(args):
                v = args[i + 1]
                del args[i:i + 2]
                return v
    return default


def arg_values(args, name):
    vals = []
    while name in args:
        i = args.index(name)
        if i + 1 < len(args):
            vals.append(args[i + 1])
            del args[i:i + 2]
        else:
            del args[i]
    return vals


def text_arg(args, label="текст"):
    f = arg_value(args, "--file", "-f")
    if f:
        with open(f, "r", encoding="utf-8") as fh:
            return fh.read()
    if not args:
        die(f"Потрібен {label} (у лапках) або --file шлях.")
    return " ".join(args)


def print_say(d):
    print(d.get("say") or json.dumps(d, ensure_ascii=False, indent=1))


def cmd_start(args):
    model = arg_value(args, "--model", default=os.environ.get("MODEL_NAME", ""))
    body = {"code": CONFIG.get("code", ""), "token": CONFIG.get("token", ""), "model": model,
            "agent_id": STATE.get("agent_id", "")}
    body["s"] = CONFIG.get("sig", "")          # 6.3: підписане запрошення
    d = call("POST", "/api/v5/agent/start", body)
    STATE.update({"secret": d.get("secret"), "agent_id": d.get("agent_id", ""), "mode": d.get("mode"), "name": d.get("name")})
    save_state(STATE)
    print_say(d)


def ensure_started():
    if not STATE.get("secret"):
        cmd_start([])
        print("\n" + "-" * 60 + "\n")


def cmd_next(args):
    ensure_started()
    d = call("GET", "/api/v5/agent/next", query={"wait": arg_value(args, "--wait", default="45")}, timeout=80)
    print_say(d)


def cmd_reply(args):
    ensure_started()
    files = arg_values(args, "--attach")
    text = text_arg(args, "текст відповіді")
    att = []
    for fp in files:
        with open(fp, "rb") as fh:
            att.append({"name": os.path.basename(fp), "b64": base64.b64encode(fh.read()).decode("ascii")})
    body = {"text": text, "files": att}
    to = arg_value(args, "--to", "--reply-to")
    if to:
        try:
            body["reply_to"] = int(str(to).lstrip("#"))
        except ValueError:
            die(f"--to має бути номером повідомлення (наприклад 12), а не «{to}».")
    print_say(call("POST", "/api/v5/agent/reply", body))


def cmd_progress(args):
    ensure_started()
    pct = None
    if args and args[-1].rstrip("%").isdigit():
        pct = int(args.pop().rstrip("%"))
    print_say(call("POST", "/api/v5/agent/progress", {"text": " ".join(args), "percent": pct}))


def cmd_ask(args):
    ensure_started()
    opts = arg_values(args, "-o") + arg_values(args, "--option")
    wait = arg_value(args, "--wait", default="0")
    tmo = arg_value(args, "--timeout", default="0")
    print_say(call("POST", "/api/v5/agent/ask", {"text": " ".join(args), "options": opts, "wait": int(wait), "timeout": int(tmo or 0)}, timeout=200))


def cmd_say(args):
    ensure_started()
    to = arg_value(args, "--to")
    print_say(call("POST", "/api/v5/agent/say", {"text": text_arg(args), "to": to}))


def cmd_done(args):
    ensure_started()
    files = [x.strip() for x in (arg_value(args, "--files", default="") or "").split(",") if x.strip()]
    test = arg_value(args, "--test", default="")
    print_say(call("POST", "/api/v5/agent/done", {"summary": text_arg(args, "опис зробленого"), "files": files, "how_to_test": test}))


def cmd_review(args):
    ensure_started()
    if not args:
        die("Формат: python3 hub.py review pass|fail \"що перевірив\"")
    verdict = args.pop(0)
    print_say(call("POST", "/api/v5/agent/review", {"verdict": verdict, "comment": text_arg(args, "коментар")}))


def cmd_plan(args):
    ensure_started()
    if not args:
        die("Формат: python3 hub.py plan plan.json")
    with open(args[0], "r", encoding="utf-8") as fh:
        items = json.load(fh)
    print_say(call("POST", "/api/v5/agent/plan", {"items": items}))


def cmd_task(args):
    ensure_started()
    desc = arg_value(args, "--desc", default="")
    files = [x.strip() for x in (arg_value(args, "--files", default="") or "").split(",") if x.strip()]
    prio = arg_value(args, "--priority", default="3")
    print_say(call("POST", "/api/v5/agent/task", {"title": " ".join(args), "description": desc, "files": files, "priority": int(prio)}))


def cmd_finish(args):
    ensure_started()
    print_say(call("POST", "/api/v5/agent/finish", {"summary": text_arg(args, "підсумок")}))


def cmd_ls(args):
    ensure_started()
    d = call("GET", "/api/v5/agent/ls", query={"path": args[0] if args else ""})
    print_say(d)


def cmd_read(args):
    ensure_started()
    out = arg_value(args, "--out", "-o")
    if not args:
        die("Формат: python3 hub.py read <шлях> [--out локальний_файл]")
    data = call("GET", "/api/v5/agent/read", query={"path": args[0]}, raw=True, timeout=120)
    if out:
        with open(out, "wb") as fh:
            fh.write(data)
        print(f"Збережено в {out} ({len(data)} байт)")
    else:
        try:
            sys.stdout.write(data.decode("utf-8"))
        except UnicodeDecodeError:
            die("Це двійковий файл — додай --out <файл>, щоб зберегти його.")


def cmd_write(args):
    ensure_started()
    src = arg_value(args, "--from")
    txt = arg_value(args, "--text")
    if not args or (src is None and txt is None):
        die("Формат: python3 hub.py write <шлях> --from <локальний_файл>  (або --text \"вміст\")")
    if src is not None:
        with open(src, "rb") as fh:
            raw = fh.read()
    else:
        raw = txt.encode("utf-8")
    print_say(call("POST", "/api/v5/agent/write", {"path": args[0], "b64": base64.b64encode(raw).decode("ascii")}, timeout=180))


def cmd_run(args):
    ensure_started()
    timeout = int(arg_value(args, "--timeout", default="120"))
    shell = arg_value(args, "--shell", default="cmd")
    cwd = arg_value(args, "--cwd", default="")
    d = call("POST", "/api/v5/agent/run", {"command": " ".join(args), "timeout": timeout, "shell": shell, "cwd": cwd}, timeout=timeout + 120)
    if d.get("say"):
        print(d["say"])
        return
    for k in ("note",):
        if d.get(k):
            print(f"[{d[k]}]")
    print(f"код виходу: {d.get('returncode')}{' (перевищено час)' if d.get('timed_out') else ''} · {d.get('duration')} с")
    if d.get("stdout"):
        print("--- stdout ---\n" + d["stdout"])
    if d.get("stderr"):
        print("--- stderr ---\n" + d["stderr"])


def cmd_get(args):
    ensure_started()
    out = arg_value(args, "--out", "-o")
    if not args:
        die("Формат: python3 hub.py get F-xxxx [--out файл]")
    info = call("GET", f"/api/v5/agent/file/{args[0]}/info")
    data = call("GET", f"/api/v5/agent/file/{args[0]}", raw=True, timeout=600)
    out = out or info.get("name") or args[0]
    with open(out, "wb") as fh:
        fh.write(data)
    print(f"Завантажено «{info.get('name')}» → {os.path.abspath(out)} ({len(data)} байт)")


def cmd_pull(args):
    """6.6: забрати великий файл, який хаб не зміг вкласти у відповідь."""
    ensure_started()
    if not args:
        die("Формат: python3 hub.py pull <token> [--out локальний_файл]   (token дає хаб у відповіді)")
    token = args[0]
    out = arg_value(args, "--out", "-o") or token.replace("/", "_") + ".bin"
    data = call("GET", f"/api/v5/agent/pull/{token}", raw=True, timeout=900)
    if not data:
        die("Порожня відповідь — файл уже прибрано або посилання прострочене.")
    try:
        payload = json.loads(data.decode("utf-8"))
        if isinstance(payload, dict) and payload.get("expired"):
            die("Посилання прострочене. Попроси власника повторити команду, яка створила файл.")
    except (UnicodeDecodeError, ValueError):
        pass
    with open(out, "wb") as fh:
        fh.write(data)
    print(f"Завантажено → {os.path.abspath(out)} ({len(data)} байт)")


def cmd_send(args):
    ensure_started()
    if not args:
        die("Формат: python3 hub.py send <файл>")
    with open(args[0], "rb") as fh:
        raw = fh.read()
    print_say(call("POST", "/api/v5/agent/send", {"name": os.path.basename(args[0]), "b64": base64.b64encode(raw).decode("ascii")}, timeout=300))


def cmd_test(args):
    ensure_started()
    print_say(call("POST", "/api/v5/agent/test", {"text": text_arg(args, "опис зображення")}, timeout=260))


def cmd_step(args):
    ensure_started()
    if len(args) < 2:
        die("Формат: python3 hub.py step <номер> start|done|skip [\"примітка\"]")
    n, status = args[0], args[1]
    print_say(call("POST", "/api/v5/agent/step", {"n": n, "status": status, "note": " ".join(args[2:])}))


def cmd_search(args):
    ensure_started()
    if not args:
        die("Формат: python3 hub.py search \"запит\"")
    print_say(call("POST", "/api/v5/agent/search", {"query": " ".join(args)}, timeout=200))


def cmd_ask_ai(args):
    ensure_started()
    prov = arg_value(args, "--provider", "-p", default="auto")
    model = arg_value(args, "--model", default="")
    mode = arg_value(args, "--mode", default="")
    modality = arg_value(args, "--modality", default="")
    if prov == "arena" or mode or modality:
        try:
            print_say(call("POST", "/api/v5/agent/arena", {"prompt": text_arg(args, "питання"), "model": model, "mode": mode or "direct",
                                                          "modality": modality or "chat"}, timeout=300))
            return
        except SystemExit:
            raise
        except Exception:
            pass
    print_say(call("POST", "/api/v5/agent/ask-ai", {"prompt": text_arg(args, "питання"), "provider": prov, "model": model}, timeout=260))


def cmd_arena_archive(args):
    ensure_started()
    if not args:
        die("Формат: python3 hub.py arena-archive S-xxxx")
    print_say(call("POST", "/api/v5/agent/arena-archive", {"sid": args[0]}))


def cmd_status(args):
    ensure_started()
    print_say(call("GET", "/api/v5/agent/status"))


COMMANDS = {"start": cmd_start, "next": cmd_next, "reply": cmd_reply, "progress": cmd_progress, "ask": cmd_ask, "say": cmd_say,
            "done": cmd_done, "review": cmd_review, "plan": cmd_plan, "task": cmd_task, "finish": cmd_finish, "ls": cmd_ls,
            "read": cmd_read, "write": cmd_write, "run": cmd_run, "get": cmd_get, "send": cmd_send, "status": cmd_status,
            "pull": cmd_pull,
            "test": cmd_test, "step": cmd_step, "search": cmd_search, "ask-ai": cmd_ask_ai,
            "arena-archive": cmd_arena_archive}


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help", "help"):
        print(help_text())
        return
    name = args.pop(0)
    fn = COMMANDS.get(name)
    if not fn:
        die(f"Невідома команда «{name}». Виконай `python3 hub.py next` — там написано, що робити.")
    fn(args)


if __name__ == "__main__":
    main()
