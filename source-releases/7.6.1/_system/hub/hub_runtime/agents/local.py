# -*- coding: utf-8 -*-
"""AI Sync Hub 5.2 — локальний агент: будь-яка модель (DeepSeek, Qwen, Z.ai, AI Studio, Arena) працює з папками ПК.

Модель не має власного терміналу, тому інструменти дає хаб. Модель просить їх простими блоками коду:

    ```tool
    read src/app.js
    ```

    ```tool
    write src/app.js
    ```
    ```js
    …повний новий вміст файлу…
    ```

Інструменти: `ls [шлях]`, `read <шлях>`, `write <шлях>` (+ наступний блок коду = вміст), `run <команда>`,
`search <запит>` (Google AI Mode). Відповідь без блоків `tool` — це фінальна відповідь користувачу.
Команди проходять ту саму чергу ПК й ті самі дозволи, що й в агентів arena.ai.
"""
import os
import re
import threading
import time

import hub_core as core

SYSTEM = """Ти — ШІ-агент програми AI Sync Hub на ПК користувача. У тебе немає власного терміналу: дії на ПК ти виконуєш через ІНСТРУМЕНТИ.
Щоб викликати інструмент, напиши ОКРЕМИЙ блок коду з мовою tool. Один рядок = одна дія:

```tool
ls .
```
```tool
read src/main.py
```
```tool
run python --version
```
```tool
search як налаштувати vite proxy
```
Щоб записати файл — блок tool із `write <шлях>`, а ОДРАЗУ ПІСЛЯ нього блок коду з ПОВНИМ вмістом файлу:
```tool
write src/hello.py
```
```python
print("привіт")
```

Правила:
- За один хід — не більше 3 інструментів. Після них зупинись і чекай результатів (я надішлю їх наступним повідомленням).
- Шляхи — відносно папки проєкту. Доступні папки: {folders}
- Не керуй мишкою чи клавіатурою користувача, не запускай нескінченних чи важких процесів, нічого не видаляй без потреби.
- Коли все зроблено — напиши фінальну відповідь українською БЕЗ блоків tool: що зроблено й як перевірити.
"""
TOOL_RE = re.compile(r"```[ \t]*([\w+-]*)[^\n]*\n(.*?)```", re.S)
VERBS = ("ls", "read", "write", "run", "search")


class LocalAgents:
    def __init__(self, hub, conversation_tools):
        self.hub = hub
        self.v = conversation_tools
        self.lock = threading.RLock()
        self.runs = {}      # cid -> state

    # ── стан ────────────────────────────────────────────────────────────────
    def state(self, cid):
        s = self.runs.get(cid)
        if not s:
            return None
        return {"running": s["running"], "iter": s["iter"], "provider": s.get("provider"), "error": s.get("error", ""), "started": s.get("started")}

    def steps(self, cid):
        s = self.runs.get(cid)
        return {"ts": time.time(), "items": list((s or {}).get("steps") or [])[-80:]} if s else {}

    def _step(self, s, kind, title, detail=""):
        s["steps"].append({"k": kind, "t": str(title)[:200], "d": str(detail)[:1500], "ts": time.time()})
        s["steps"] = s["steps"][-200:]
        try:
            self.hub.chats._emit("steps", s["cid"])
        except Exception:
            pass

    # ── запуск ──────────────────────────────────────────────────────────────
    def on_chat_event(self, payload):
        pl = payload or {}
        m = pl.get("message") or {}
        if pl.get("event") != "message" or not pl.get("is_new") or m.get("sender") != "user":
            return
        c = self.hub.chats.get(pl.get("chat"))
        if c and self.v.engine(c):
            self.kick(c["id"])

    def kick(self, cid):
        with self.lock:
            s = self.runs.get(cid)
            if s and s["running"]:
                s["pending"] = True
                return
            if not s:
                history = self.hub.chats._load_messages(cid)
                last_reply = max((i for i, m in enumerate(history) if m.get("sender") == "ai" and not str(m.get("text") or "").startswith("⚠ Локальний агент зупинився:")), default=-1)
                completed = [m for m in history[:last_reply + 1] if not str(m.get("text") or "").startswith("⚠ Локальний агент зупинився:")]
                s = {"cid": cid, "steps": [], "session_started": False,
                     "seen": max((int(m.get("id") or 0) for m in completed if m.get("sender") == "user"), default=0),
                     "transcript": [("Користувач: " if m.get("sender") == "user" else "Асистент: ") + str(m.get("text") or "")[:6000] for m in completed]}
            s.update({"running": True, "iter": 0, "stop": False, "pending": False, "error": "", "started": time.time()})
            self.runs[cid] = s
        threading.Thread(target=self._run, args=(s,), daemon=True, name=f"local-{cid}").start()

    def stop(self, cid):
        s = self.runs.get(cid)
        if s:
            s["stop"] = True
            if getattr(self.hub.paths,"public_install",False):
                import wb_runs
                wb_runs.interrupt_chat(cid)

    def retry(self, cid):
        with self.lock:
            if (self.runs.get(cid) or {}).get("running"):
                raise ValueError("Модель уже відповідає — дочекайтеся завершення")
            messages = self.hub.chats._load_messages(cid)
            if not messages or messages[-1].get("sender") != "ai" or not str(messages[-1].get("text") or "").startswith("⚠ Локальний агент зупинився:"):
                raise ValueError("Немає останнього невдалого запиту для повторення")
            self.runs.pop(cid, None)
        self.kick(cid)

    def _remember_site(self, c, url):
        if not url:
            return
        with self.hub.chats.lock:
            urls = c.setdefault("site_chats", [])
            if url in urls:
                return
            urls.append(url)
        self.hub.chats._save()

    # ── головний цикл ───────────────────────────────────────────────────────
    def _run(self, s):
        hub, chats = self.hub, self.hub.chats
        cid = s["cid"]
        try:
            while True:
                c = chats.get(cid)
                eng = self.v.engine(c) if c else None
                if not eng:
                    break
                import hub_runtime.agents.models as hub_llm
                provider, model = eng.get("provider"), eng.get("model") or ""
                opts = c.get("provider_opts") or {}
                engine_key = (provider, model, opts.get("model_id") or opts.get("model") or "")
                if s.get("engine_key") != engine_key:
                    s["session_started"] = False
                    s["engine_key"] = engine_key
                s["provider"] = hub_llm.PROVIDERS.get(provider, {}).get("name", provider)
                stateful = hub_llm.PROVIDERS.get(provider, {}).get("stateful", False)
                if s["stop"] or not chats.get(cid):
                    break
                new = [m for m in chats.messages(cid, since_id=s["seen"]) if m.get("sender") == "user"]
                if not new:
                    break
                s["seen"] = max(int(m["id"]) for m in new)
                ask = "\n\n".join(m.get("text") or "" for m in new)
                fids = []
                for m in new:
                    for a in m.get("attachments") or []:
                        if provider == "workbuddy":
                            continue  # Text-only bridge: never register or send an arbitrary local attachment path.
                        src = a.get("stored") or a.get("path") or ""
                        ask += f"\n[Файл на ПК: {src}]"
                        try:
                            if src and os.path.isfile(src) and hub.bridge is not None:
                                fids.append(hub.bridge.register_local_file(src)["id"])     # 5.3: файл іде прямо в чат сайту
                        except Exception:
                            pass
                roots = self._roots(c)
                folders = ", ".join(f"{name} ({path})" for name, path, _w in roots) or "немає"
                popts = dict(c.get("provider_opts") or {})
                if provider=="workbuddy":
                    if getattr(hub.paths,"public_install",False):
                        for k in ("cwd","cli_session_id","resume_cli_session","session_key","session","simple","_gateway_isolation","_chat_plan"):popts.pop(k,None)
                        popts["_chat_plan"]=bool(c.get("plan_mode"))
                        if c.get("agent_mode") is False:
                            popts["simple"]=True
                        elif roots:popts["cwd"]=roots[0][1]
                    elif roots and not popts.get("cwd"):popts["cwd"]=roots[0][1]
                if c.get("agent_mode") is False:
                    # 5.4: звичайний чат з моделлю — без інструментів і папок
                    prompt = ask
                    if (not stateful or not s["session_started"] or popts.get("simple")) and s["transcript"] and provider not in ("google", "designarena"):
                        prompt = "Історія розмови:\n" + "\n\n".join(s["transcript"])[-40000:] + "\n\nНове повідомлення користувача:\n" + ask
                    s["transcript"].append("Користувач: " + ask[:4000])
                    chats.set_progress(cid, f"{s['provider']} думає…", None, active=True)
                    meta = {"stream_session": cid}
                    reply = hub.llm.call(provider, prompt, model, session=cid, new_session=not s["session_started"], timeout=1500 if provider == "designarena" else 300,
                                         images=fids, meta=meta, opts=popts)
                    s["session_started"] = True
                    self._remember_site(c, meta.get("chat_url"))
                    if s["stop"] or not chats.get(cid):
                        break
                    s["transcript"].append("Асистент: " + reply[:6000])
                    um = meta.get("usage") if isinstance(meta.get("usage"), dict) else None
                    chats.add_message(cid, reply.strip() or "(порожня відповідь)", "ai", via="local", agent_name=s["provider"],
                                      meta=({"usage": um} if um else None))
                    if not s.get("pending"):
                        break
                    s["pending"] = False
                    continue
                if provider == "workbuddy":
                    # WorkBuddy: повний штатний набір інструментів CLI (файли, пошук, MCP/конектори)
                    # і стабільна CLI-сесія на цей чат — діалог памʼятається між повідомленнями.
                    prompt = ask
                    if getattr(hub.paths,"public_install",False):
                        import wb_preferences
                        pref=wb_preferences.effective(popts)
                        if (not pref["persist_session"] or not pref["resume_session"]) and s["transcript"]:
                            prompt="Історія розмови:\n"+"\n\n".join(s["transcript"])[-40000:]+"\n\nНове повідомлення:\n"+ask
                    s["transcript"].append("Користувач: " + ask[:4000])
                    self._step(s, "user", "Запит", ask[:300])
                    chats.set_progress(cid, f"{s['provider']} працює…", None, active=True)
                    meta = {"stream_session": cid}
                    reply = hub.llm.call(provider, prompt, model, session=cid,
                                         new_session=not s["session_started"], images=fids, timeout=1200,
                                         meta=meta, opts=popts)
                    s["session_started"] = True
                    s["transcript"].append("Асистент: " + (reply or "")[:6000])
                    um = meta.get("usage") if isinstance(meta.get("usage"), dict) else None
                    chats.add_message(cid, (reply or "").strip() or "(порожня відповідь)", "ai", via="local",
                                      agent_name=s["provider"], meta=({"usage": um} if um else None))
                    if provider == "workbuddy":
                        import wb_sync
                        wb_sync.auto_sync(hub, cid)
                    if not s.get("pending"):
                        break
                    s["pending"] = False
                    continue
                prompt = ""
                if not s["session_started"] or not stateful:
                    prompt = SYSTEM.format(folders=folders) + "\n\n"
                if (not stateful or not s["session_started"]) and s["transcript"]:
                    prompt += "ІСТОРІЯ:\n" + "\n\n".join(s["transcript"])[-40000:] + "\n\n"
                prompt += "ЗАПИТ КОРИСТУВАЧА:\n" + ask
                s["transcript"].append("Користувач: " + ask[:4000])
                self._step(s, "user", "Запит", ask[:300])
                chats.set_progress(cid, f"{s['provider']} думає…", None, active=True)
                final = None
                for i in range(30):
                    if s["stop"]:
                        final = "⏹ Зупинено користувачем."
                        break
                    s["iter"] = i + 1
                    meta = {"stream_session": cid}
                    reply = hub.llm.call(provider, prompt, model, session=cid, new_session=not s["session_started"], timeout=240,
                                         images=fids if i == 0 else None, meta=meta, opts=popts)
                    if meta.get("chat_url"):
                        self._remember_site(c, meta["chat_url"])
                    s["session_started"] = True
                    if s["stop"] or not chats.get(cid):
                        break
                    calls, rest = self._parse(reply)
                    s["transcript"].append("Агент: " + reply[:6000])
                    if rest.strip() and calls:
                        self._step(s, "think", rest.strip().split("\n")[0][:160], rest.strip()[:1200])
                    if not calls:
                        final = reply.strip()
                        break
                    results = []
                    for call in calls[:3]:
                        chats.set_progress(cid, f"{call['verb']} {call['arg'][:60]}", None, active=True)
                        out = self._exec(c, call)
                        self._step(s, "tool", f"{call['verb']} {call['arg'][:120]}", out[:1500])
                        results.append(f"### {call['verb']} {call['arg']}\n{out[:12000]}")
                    prompt = ("РЕЗУЛЬТАТИ ІНСТРУМЕНТІВ:\n\n" + "\n\n".join(results) +
                              "\n\nПродовжуй. Коли все готово — фінальна відповідь без блоків tool.")
                    if not stateful:
                        s["transcript"].append("Результати: " + "\n".join(results)[:8000])
                        prompt = SYSTEM.format(folders=folders) + "\n\nІСТОРІЯ:\n" + "\n\n".join(s["transcript"])[-40000:] + "\n\nПродовжуй."
                if final is None:
                    final = "Досягнуто межі кроків (30). Напишіть, чи продовжувати."
                if s["stop"] or not chats.get(cid):
                    break
                chats.add_message(cid, final, "ai", via="local", agent_name=s["provider"])
                if not s.get("pending"):
                    break
                s["pending"] = False
        except Exception as e:
            s["error"] = str(e)
            self._step(s, "error", "Помилка", str(e))
            try:
                chats.add_message(cid, f"⚠ Локальний агент зупинився: {e}", "ai", via="local", agent_name=s.get("provider") or "Агент")
            except Exception:
                pass
        finally:
            s["running"] = False
            live = getattr(hub, "live", None)
            if live is not None:
                with live.lock:
                    if cid in live.sessions:
                        live.sessions[cid]["generating"] = False
            try:
                chats.set_progress(cid, "", None, active=False)
            except Exception:
                pass

    # ── інструменти ─────────────────────────────────────────────────────────
    def _parse(self, text):
        blocks = list(TOOL_RE.finditer(text or ""))
        calls, used = [], []
        i = 0
        while i < len(blocks):
            b = blocks[i]
            lang, body = b.group(1).lower(), b.group(2).strip()
            first = body.split("\n", 1)[0].strip()
            verb = first.split(" ", 1)[0].lower()
            if (lang == "tool" or (not lang and verb in VERBS)) and verb in VERBS:
                arg = first[len(verb):].strip()
                call = {"verb": verb, "arg": arg, "content": None}
                used.append(b.span())
                if verb == "write":
                    inline = body.split("\n", 1)[1] if "\n" in body else ""
                    if inline.strip():
                        call["content"] = inline
                    elif i + 1 < len(blocks):
                        call["content"] = blocks[i + 1].group(2)
                        used.append(blocks[i + 1].span())
                        i += 1
                calls.append(call)
            i += 1
        rest = text or ""
        for a, z in sorted(used, reverse=True):
            rest = rest[:a] + rest[z:]
        return calls, rest

    def _roots(self, c):
        out = []
        fm = self.hub.folders
        for cat in c.get("folders") or []:
            if cat in fm.mapping and fm.role(cat) != "hidden":
                out.append((cat, os.path.abspath(fm.mapping[cat]), fm.writable(cat)))
        if c.get("folder"):
            out.append(("чат", os.path.abspath(c["folder"]), True))
        return out

    def _path(self, c, p):
        roots = self._roots(c)
        if not roots:
            raise ValueError("немає дозволених папок")
        p = str(p or ".").strip().strip('"').replace("\\", "/")
        name, root, w = roots[0]
        m = re.match(r"^([\w\-.а-яіїєґ]+):(?!/)(.*)$", p, re.I)
        if m and len(m.group(1)) > 1:
            hit = next((r for r in roots if r[0].lower() == m.group(1).lower()), None)
            if hit:
                name, root, w = hit
                p = m.group(2)
        full = os.path.abspath(os.path.join(root, p.lstrip("/")))
        if not (full == root or full.startswith(root + os.sep)):
            raise ValueError("шлях поза дозволеною папкою")
        return full, w

    def _exec(self, c, call):
        hub = self.hub
        verb, arg = call["verb"], call["arg"]
        acc = hub.chat_access("chat", c) if hasattr(hub, "chat_access") else ""
        if acc == "readonly" and verb in ("write", "run"):
            return "Доступ цього чату — «лише читання»: змінювати файли й запускати команди не можна."
        if acc == "ask" and verb == "write" and not hub.wait_approval("write", f"запис {arg}", f"локальний агент · {c.get('name')}"):
            return "Людина не дозволила цей запис."
        tok = hub.access_ctx.set(acc) if hasattr(hub, "access_ctx") else None
        try:
            return self._exec2(c, call)
        finally:
            if tok is not None:
                hub.access_ctx.reset(tok)

    def _exec2(self, c, call):
        hub = self.hub
        verb, arg = call["verb"], call["arg"]
        try:
            if verb == "ls":
                full, _ = self._path(c, arg or ".")
                if not os.path.isdir(full):
                    return "Папки не існує"
                rows = []
                for n in sorted(os.listdir(full))[:300]:
                    fp = os.path.join(full, n)
                    rows.append(n + "/" if os.path.isdir(fp) else f"{n} ({core.human_size(os.path.getsize(fp))})")
                return "\n".join(rows) or "(порожньо)"
            if verb == "read":
                full, _ = self._path(c, arg)
                if not os.path.isfile(full):
                    return "Файл не знайдено"
                with open(full, "rb") as f:
                    data = f.read(200_000)
                return data.decode("utf-8", "replace")
            if verb == "write":
                full, w = self._path(c, arg)
                if not w:
                    return "Папка лише для читання — запис заборонено"
                if call.get("content") is None:
                    return "Немає вмісту: після блоку `write` має йти блок коду з вмістом файлу"
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "w", encoding="utf-8", newline="") as f:
                    f.write(call["content"])
                hub.exec_gate.invalidate()
                hub.log.add("file", f"Локальний агент: записано {full}")
                return f"Записано {arg} ({len(call['content'])} символів)"
            if verb == "run":
                if not hub.config.feature("shell_access"):
                    return "Виконання команд вимкнено в налаштуваннях"
                roots = self._roots(c)
                cwd = roots[0][1] if roots else hub.paths.workspace
                needed, reason = hub.approvals.needs_approval("shell", arg)
                runner = lambda: hub.exec_gate.run(f"локальний:{c.get('name')}", arg,
                                                   lambda: core.run_command(arg, True, 180, cwd, None, 200_000, output_dir=hub.paths.output_dir), cwd=cwd, label=arg)
                if needed:
                    rec = hub.approvals.create("shell", arg, f"локальний агент · {reason}", runner=runner)
                    t_end = time.time() + 150
                    while time.time() < t_end and rec["state"] in ("pending", "approved"):
                        time.sleep(1)
                    if rec["state"] != "done":
                        return "Людина не дозволила цю команду" if rec["state"] == "denied" else "Команда чекає дозволу людини — зроби інакше"
                    res = rec.get("result") or {}
                else:
                    res = runner()
                return f"код {res.get('returncode')}\n{(res.get('stdout') or '')[-8000:]}\n{(res.get('stderr') or '')[-3000:]}".strip()
            if verb == "search":
                return hub.llm.search(arg)
        except Exception as e:
            return f"Помилка: {e}"
        return "Невідомий інструмент"
