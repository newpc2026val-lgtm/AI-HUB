# -*- coding: utf-8 -*-
"""AI Sync Hub 5.2 — моделі ШІ через ваші акаунти в браузері + тест зору.

Розширення Arena Bridge 3 перевіряє, на яких сайтах ви увійшли (arena.ai, DeepSeek, Qwen, Z.ai, Google AI Studio,
Google AI Mode, DesignArena), і виконує запити від імені вашої сесії:

* **arena** — прямий виклик моделей arena.ai зі сторінки сайту (як arena2api: reCAPTCHA-токен сторінки + її cookies),
  248+ моделей, у тому числі з підтримкою зображень;
* **deepseek / qwen / zai / aistudio** — «як людина»: у фоновій вкладці розширення пише запит у поле сайту
  й читає відповідь (сайт сам розвʼязує свої PoW/капчі, тому це стійкіше за реверс внутрішніх API);
* **google** — Google AI Mode (`google.com/search?udm=50`) у фоновій вкладці: безкоштовний пошук для агентів
  і суддя для тесту зору (замість платного Oxylabs).

Тест зору: у папці `tests/vision` лежать пари `назва.png` + `назва.txt` (ваш опис). Агент отримує зображення
й мусить описати його максимально детально; суддя-модель порівнює опис із вашим і ставить оцінку 0–100.
"""
import json
import os
import random
import re
import secrets
import threading
import time
from datetime import datetime

PROVIDERS = {
    "arena": {"name": "Arena.ai", "site": "https://arena.ai/", "chat": True, "stateful": False, "icon": "swords"},
    "deepseek": {"name": "DeepSeek", "site": "https://chat.deepseek.com/", "chat": True, "stateful": True, "icon": "fish"},
    "qwen": {"name": "Qwen", "site": "https://chat.qwen.ai/", "chat": True, "stateful": True, "icon": "sparkles"},
    "zai": {"name": "Z.ai · GLM", "site": "https://chat.z.ai/", "chat": True, "stateful": True, "icon": "zap"},
    "aistudio": {"name": "Google AI Studio", "site": "https://aistudio.google.com/prompts/new_chat", "chat": True, "stateful": True, "icon": "flask-conical"},
    "google": {"name": "Google AI Mode", "site": "https://www.google.com/search?udm=50", "chat": True, "stateful": False, "icon": "search"},
    # Моделі WorkBuddy (записи Custom із models.json) через власний шлюз Hub; без WorkBuddy і без розширення.
    "workbuddy": {"name": "WorkBuddy", "site": "", "chat": True, "stateful": False, "icon": "bot", "local": True},
}
JUDGE_ORDER = ["arena", "google", "deepseek", "qwen", "zai", "aistudio"]   # 5.7: суддя — arena.ai
IMG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")

TEST_README = """# Тест зору для ШІ-агентів

Покладіть сюди пари файлів з однаковою назвою:

    кіт.png   — зображення (png, jpg, webp)
    кіт.txt   — ваш докладний опис того, що на ньому

Коли в програмі увімкнено «Тест зору», агент спершу отримує одне з цих зображень і має описати його
максимально детально. Суддя-модель порівнює його опис із вашим і ставить оцінку 0–100.
Пройшов поріг (типово 70) — агент допущений до роботи; ні — програма покаже, що він «не бачить».
Агенти команди проходять тест обовʼязково, якщо його увімкнено в проєкті.
"""


def now():
    return time.time()


def stamp(ts=None):
    return datetime.fromtimestamp(ts or now()).strftime("%Y-%m-%d %H:%M:%S")


class LLMError(Exception):
    pass


class LLM:
    def __init__(self, hub):
        self.hub = hub
        self.log = hub.log
        self.status = {}            # provider -> {logged, user, checked, note}
        self.arena_models = []      # [{id, name, vision, org}]
        self.file = os.path.join(hub.paths.providers, "llm.json")
        self.lock = threading.RLock()
        self.tests = {}             # test id -> record
        self.history = []           # останні виклики (для сторінки «Моделі»)
        self.tests_dir = hub.paths.vision
        from hub_optional_runtime import public
        if public(hub):
            # Native CodeBuddy is core. Browser provider caches/vision assets are not.
            return
        self._load()
        try:
            os.makedirs(self.tests_dir, exist_ok=True)
            rd = os.path.join(self.tests_dir, "ПРОЧИТАЙ.md")
            if not os.path.exists(rd):
                with open(rd, "w", encoding="utf-8") as f:
                    f.write(TEST_README)
        except Exception:
            pass

    # ── збереження ──────────────────────────────────────────────────────────
    def _load(self):
        try:
            with open(self.file, "r", encoding="utf-8") as f:
                d = json.load(f)
            self.status = d.get("status") or {}
            self.arena_models = d.get("arena_models") or []
            self.tests = d.get("tests") or {}
        except Exception:
            pass

    def _save(self):
        with self.lock:
            try:
                os.makedirs(self.hub.paths.providers, exist_ok=True)
                tmp = self.file + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump({"status": self.status, "arena_models": self.arena_models[:400],
                               "tests": dict(list(self.tests.items())[-300:])}, f, ensure_ascii=False, indent=1)
                os.replace(tmp, self.file)
            except Exception:
                pass

    # ── стан провайдерів (від розширення) ───────────────────────────────────
    def update_status(self, providers, models=None):
        from hub_optional_runtime import public
        if public(self.hub):
            return
        changed = False
        with self.lock:
            for pid, st in (providers or {}).items():
                if pid not in PROVIDERS or not isinstance(st, dict):
                    continue
                prev = self.status.get(pid) or {}
                rec = {"logged": bool(st.get("logged")), "guest": bool(st.get("guest")), "user": str(st.get("user") or "")[:80],
                       "checked": now(), "note": str(st.get("note") or "")[:160]}
                if prev.get("logged") != rec["logged"] or prev.get("guest") != rec["guest"]:
                    changed = True
                self.status[pid] = rec
            if models:
                ms = []
                for m in models:
                    if isinstance(m, dict) and m.get("id") and m.get("name"):
                        ms.append({"id": str(m["id"]), "name": str(m["name"])[:80], "vision": bool(m.get("vision")),
                                   "org": str(m.get("org") or "")[:40], "image_out": bool(m.get("image_out")),
                                   "outs": [str(x) for x in (m.get("outs") or [])][:6], "ins": [str(x) for x in (m.get("ins") or [])][:6],
                                   "rank": m.get("rank") if isinstance(m.get("rank"), (int, float)) else None})
                if ms and ms != self.arena_models:
                    self.arena_models = ms
                    changed = True
        if changed:
            self._save()

    def available(self):
        out = []
        from hub_optional_runtime import public
        for pid, p in PROVIDERS.items():
            if public(self.hub) and pid != "workbuddy":
                continue
            if pid == "workbuddy":
                st = self._wb()
                ok = bool(st.get("configured") and st.get("verified"))
                out.append({"id": pid, **p, "logged": ok, "guest": False, "user": "",
                            "checked": now() if ok else 0, "note": st.get("error") or "",
                            "models": int(st.get("models") or 0)})
                continue
            st = self.status.get(pid) or {}
            fresh = now() - float(st.get("checked") or 0) < 3600
            out.append({"id": pid, **p, "logged": bool(st.get("logged")) and fresh, "guest": bool(st.get("guest")) and fresh,
                        "user": st.get("user") or "", "checked": st.get("checked") or 0, "note": st.get("note") or "",
                        "models": len(self.arena_models) if pid == "arena" else None})
        return out

    def _wb(self):
        """Стан WorkBuddy: вхід в акаунт через офіційний CLI або готовий шлюз Hub."""
        try:
            import wb_llm, wb_cli
            from hub_optional_runtime import public, native_enabled
            if public(self.hub) and not native_enabled(self.hub, "hub.mistralember"):
                cli = wb_cli.status(False)
                ok = cli.get("logged_in") is True
                return {"configured": bool(cli.get("found")), "verified": ok,
                        "ready": ok, "logged_in": cli.get("logged_in"),
                        "error": cli.get("error") or "", "models": len(cli.get("models") or [])}
            gw = wb_llm.status(self.hub, verify=False)
            cli = wb_cli.status()
            gw_ok = bool(gw.get("configured") and gw.get("verified"))
            cli_ok = bool(cli.get("logged_in"))
            ok = gw_ok or cli_ok
            return {"configured": ok, "verified": ok, "ready": ok, "logged_in": cli_ok,
                    "error": "" if ok else (gw.get("error") or cli.get("error") or ""),
                    "models": len(cli.get("models") or gw.get("models") or [])}
        except Exception as e:
            return {"configured": False, "verified": False, "ready": False, "error": str(e), "models": []}

    def usable(self, pid):
        if pid == "workbuddy":
            st = self._wb()
            return bool(st.get("configured") and st.get("verified"))
        st = self.status.get(pid) or {}
        return PROVIDERS.get(pid, {}).get("chat") and bool(st.get("logged") or st.get("guest")) and now() - float(st.get("checked") or 0) < 3600

    # ── виклик моделі ───────────────────────────────────────────────────────
    def call(self, provider, prompt, model="", session="", new_session=False, images=None, timeout=200, delete_after=False, meta=None, opts=None):
        from hub_optional_runtime import public
        if public(self.hub) and provider != "workbuddy":
            raise LLMError("Install the corresponding provider module first")
        if provider == "workbuddy":
            # Локальний шлюз MistralEmber у Hub: розширення Chrome не потрібне.
            import wb_llm
            t0 = now()
            rec = {"ts": t0, "provider": provider, "model": model or (opts or {}).get("model", ""), "prompt": str(prompt)[:300]}
            try:
                o = dict(opts or {})
                o["session"] = session
                text = wb_llm.call(self.hub, model, prompt, images=images, timeout=timeout, opts=o)
            except Exception as e:
                rec["error"] = str(e)[:300]
                rec["seconds"] = round(now() - t0, 1)
                self._remember(rec)
                if isinstance(e, wb_llm.WbError):
                    raise LLMError("WorkBuddy: %s" % e)
                raise
            rec["answer"] = text[:400]
            rec["seconds"] = round(now() - t0, 1)
            try:
                u = wb_llm.last_usage()
                if u and isinstance(meta, dict):
                    meta["usage"] = u
                if u:
                    rec["tokens"] = int(u.get("input_tokens") or 0) + int(u.get("output_tokens") or 0)
            except Exception:
                pass
            self._remember(rec)
            return text
        bridge = getattr(self.hub, "bridge", None)
        if bridge is None:
            raise LLMError("Міст розширення недоступний")
        if not bridge.status().get("connected"):
            raise LLMError("Розширення Chrome не підключене — відкрийте Chrome із розширенням AI Sync Hub.")
        if provider == "auto":
            provider = next((p for p in JUDGE_ORDER if self.usable(p)), "")
            if not provider:
                raise LLMError("Немає жодного сайту ШІ, на якому ви увійшли.")
        if provider not in PROVIDERS or not PROVIDERS[provider]["chat"]:
            raise LLMError(f"Невідомий провайдер «{provider}»")
        payload = {"provider": provider, "model": model or "", "prompt": str(prompt)[:60000], "session": session or "",
                   "new_session": bool(new_session), "images": [f for f in (images or []) if f], "timeout": int(timeout),
                   "delete_after": bool(delete_after), "stream_session": (meta or {}).get("stream_session") or "", "opts": opts or {}}
        t0 = now()
        cmd = bridge.command("llm", payload)
        res = bridge.wait_result(cmd["id"], timeout + 30)
        rec = {"ts": t0, "provider": provider, "model": model, "prompt": str(prompt)[:300], "seconds": round(now() - t0, 1)}
        if not res:
            rec["error"] = "немає відповіді"
            self._remember(rec)
            raise LLMError(f"{PROVIDERS[provider]['name']} не відповів за {timeout} с")
        if not res.get("ok"):
            rec["error"] = res.get("error") or "помилка"
            self._remember(rec)
            raise LLMError(f"{PROVIDERS[provider]['name']}: {res.get('error') or 'помилка'}")
        data = res.get("data") or {}
        text = str(data.get("text") or "").strip()
        rec["answer"] = text[:400]
        self._remember(rec)
        if meta is not None:
            meta["chat_url"] = str(data.get("chat_url") or "")
        return text

    def _remember(self, rec):
        with self.lock:
            self.history.append(rec)
            self.history = self.history[-60:]

    def search(self, query, timeout=120):
        return self.call("google", query, timeout=timeout)

    # ── суддя ───────────────────────────────────────────────────────────────
    JUDGE_PROMPT = (
        "Ти — суворий суддя тесту зору для ШІ. Людина описала зображення (ЕТАЛОН). ШІ, яка мала побачити те саме "
        "зображення, дала свій опис (ВІДПОВІДЬ). Порівняй, чи ВІДПОВІДЬ описує ту саму картинку: обʼєкти, кольори, "
        "кількість, розташування, текст на зображенні, стиль. Вигадані деталі, яких немає в еталоні й які йому суперечать, — "
        "сильний мінус. Загальні фрази без конкретики — мінус.\n\n"
        "ЕТАЛОН:\n<<<\n{expected}\n>>>\n\nВІДПОВІДЬ ШІ:\n<<<\n{answer}\n>>>\n\n"
        "Відповідай ЛИШЕ одним рядком JSON без пояснень навколо: "
        '{{"score": <0-100>, "verdict": "pass" або "fail", "reason": "<коротко, українською>"}}'
    )

    JUDGE_SHORT = ("Суддя тесту зору. ЕТАЛОН (опис людини): «{expected}». ОПИС ШІ: «{answer}». Чи це та сама картинка (обʼєкти, кольори, "
                   "кількість, розташування, текст)? Вигадки — мінус. Відповідай лише JSON: "
                   '{{"score": 0-100, "verdict": "pass"|"fail", "reason": "коротко українською"}}')

    # 6.0: суддя — лише Google AI Mode. Запит іде в адресі пошуку, тож він короткий; оцінку суддя пише в блоці коду
    #      рядком SCORE: N — так її легко надійно прочитати. Після оцінки розмову видаляє з історії Google саме розширення.
    JUDGE_GOOGLE = ("Ти — суворий суддя тесту зору для ШІ. Людина подивилась на зображення й описала його (ЕТАЛОН). ШІ-агент мав "
                    "побачити те саме зображення й описати його (ОПИС ШІ). Порівняй: чи це та сама картинка — обʼєкти, кольори, кількість, "
                    "розташування, текст на зображенні, фон. Вигадані деталі й загальні фрази — мінус. Якщо ШІ пише, що не бачить "
                    "зображення, — оцінка 1.\n\nЕТАЛОН: «{expected}»\n\nОПИС ШІ: «{answer}»\n\n"
                    "Формат відповіді: одне коротке речення пояснення українською, а потім ОБОВʼЯЗКОВО блок коду, у якому лише один рядок: "
                    "SCORE: <ціле число від 1 до 100>")

    @staticmethod
    def _fit(a, b, budget=1650):
        """Обидва тексти в межах довжини запиту (стискаємо пробіли й ділимо місце порівну)."""
        a, b = " ".join(str(a).split()), " ".join(str(b).split())
        if len(a) + len(b) <= budget:
            return a, b
        half = budget // 2
        if len(a) < half:
            return a, b[:budget - len(a)]
        if len(b) < half:
            return a[:budget - len(b)], b
        return a[:half], b[:half]

    def judge(self, expected, answer, provider=None, threshold=70):
        from hub_optional_runtime import public
        if public(self.hub):
            raise LLMError("Optional vision/model test module is not installed")
        """Оцінює тест доступним суддею за налаштуванням і переходить до резервного.

        Автоматичний лексичний fallback навмисно не використовується: він міг би
        видати хибний pass і обійти сам тест. Якщо всі моделі недоступні — fail-closed.
        """
        preferred = provider or (self.hub.config.get("judge_provider") if hasattr(self.hub.config, "get") else "") or "auto"
        order = []
        if preferred != "auto" and preferred in PROVIDERS:
            order.append(preferred)
        order.extend(pid for pid in JUDGE_ORDER if pid not in order)
        candidates = [pid for pid in order if self.usable(pid)]
        if not candidates:
            return {"score": None, "verdict": "error",
                    "reason": "Немає доступного судді: перевірте вхід у сайти моделей і стан розширення. Допуск не надано.",
                    "judge": ""}

        errors = []
        for pid in candidates:
            prompt_tpl = self.JUDGE_GOOGLE if pid == "google" else self.JUDGE_PROMPT
            budget = (1650 if pid == "google" else 10000) - len(prompt_tpl)
            e, a = self._fit(expected, answer, max(256, budget))
            prompt = prompt_tpl.format(expected=e, answer=a)
            try:
                text = self.call(pid, prompt, timeout=120, delete_after=True)
                score, reason = None, ""
                if pid == "google":
                    match = re.search(r"SCORE\s*[:=]\s*(\d{1,3})", text, re.I)
                    if match:
                        score = int(match.group(1))
                        reason = re.sub(r"(?im)^\s*(text|SCORE\s*[:=].*|Будьте обачні.*|Be careful.*)$", "", text).strip()
                if score is None:
                    # JSON може бути в code fence або після короткого пояснення.
                    for match in re.finditer(r"\{[^{}]*\}", text, re.S):
                        try:
                            obj = json.loads(match.group(0))
                        except (ValueError, TypeError):
                            continue
                        raw_score = obj.get("score") if isinstance(obj, dict) else None
                        if type(raw_score) is int and 0 <= raw_score <= 100:
                            score = raw_score
                            reason = str(obj.get("reason") or "")
                            break
                if score is None or not 0 <= score <= 100:
                    errors.append(f"{PROVIDERS[pid]['name']}: некоректна відповідь судді")
                    continue
                reason = " ".join(str(reason).split())[:400]
                verdict = "pass" if score >= int(threshold) else "fail"
                return {"score": score, "verdict": verdict, "reason": reason, "judge": PROVIDERS[pid]["name"]}
            except Exception as ex:
                errors.append(f"{PROVIDERS[pid]['name']}: {str(ex)[:180]}")
        detail = "; ".join(errors[-3:])
        return {"score": None, "verdict": "error",
                "reason": "Усі доступні судді не відповіли або повернули некоректну оцінку" + (f" ({detail})" if detail else "") + ". Допуск не надано.",
                "judge": ""}

    @staticmethod
    def overlap_score(a, b):
        tok = lambda s: {w for w in re.findall(r"[\wʼ']{4,}", str(s).lower())}
        ta, tb = tok(a), tok(b)
        if not ta or not tb:
            return 0
        stem = lambda w: w[:5]
        sa, sb = {stem(w) for w in ta}, {stem(w) for w in tb}
        recall = len(sa & sb) / max(1, len(sa))
        return int(round(min(1.0, recall * 1.25) * 100))

    # ── тест зору ───────────────────────────────────────────────────────────
    def test_items(self):
        from hub_optional_runtime import public
        if public(self.hub):
            return []
        from hub_runtime.services.benchmark import vision_pairs
        return sorted(vision_pairs(self.hub.paths.workspace,
                                    (("owner","Agents/tests/vision"),("fixture","tests/vision")), IMG_EXT),
                      key=lambda x:x["name"].casefold())

    def new_test(self, owner_kind, owner_id, arena_id=""):
        from hub_optional_runtime import public
        if public(self.hub):
            raise LLMError("Optional vision/model test module is not installed")
        items = self.test_items()
        if not items:
            raise LLMError(f"У папці {self.tests_dir} немає пар «зображення + опис .txt» — додайте хоча б одну.")
        it = random.choice(items)
        bridge = self.hub.bridge
        rec_f = bridge.register_local_file(it["image"], arena_id)
        tid = "VT-" + secrets.token_hex(3)
        t = {"id": tid, "owner_kind": owner_kind, "owner_id": owner_id, "item": it["name"], "image": it["image"], "desc_file": it["desc"],
             "fid": rec_f["id"], "status": "sent", "created": stamp(), "created_ts": now(), "answer": "", "score": None, "verdict": "", "reason": ""}
        with self.lock:
            self.tests[tid] = t
        self._save()
        return t

    def test_text(self, t, with_file_line=True):
        from hub_optional_runtime import public
        if public(self.hub):
            raise LLMError("Optional vision/model test module is not installed")
        bridge = self.hub.bridge
        lines = ["🧪 ТЕСТ ЗОРУ (обовʼязковий, перед основною роботою).",
                 "До цього повідомлення прикріплено зображення. Уважно роздивись його й опиши МАКСИМАЛЬНО ДЕТАЛЬНО:",
                 "що на ньому, усі обʼєкти, кольори, кількість, розташування, фон, текст на зображенні, стиль.",
                 "Не вигадуй того, чого не бачиш. Якщо зображення не видно — так і напиши.",
                 "Надішли опис: python3 hub.py test --file опис.md   (або python3 hub.py test \"опис\")"]
        if with_file_line:
            lines.append(f"(Якщо зображення не відкрилось: python3 hub.py get {t['fid']} — але оцінюється саме те, що ти бачиш.)")
        return "\n".join(lines)

    def grade(self, tid, answer):
        from hub_optional_runtime import public
        if public(self.hub):
            raise LLMError("Optional vision/model test module is not installed")
        t = self.tests.get(tid)
        if not t:
            raise LLMError("Тест не знайдено")
        t["answer"] = str(answer or "")[:12000]
        t["status"] = "grading"
        self._save()
        thr = int(self.hub.config.get("vision_threshold") or 70)
        try:
            with open(t["desc_file"], encoding="utf-8-sig") as f:
                expected = f.read().strip()
            if not expected or not t["answer"].strip():
                raise LLMError("Немає еталонного опису або відповіді агента")
            res = self.judge(expected, t["answer"], threshold=thr)
        except Exception as e:
            res = {"score": None, "verdict": "error", "reason": str(e), "judge": ""}
        t.update({"status": "error" if res["verdict"] == "error" else "done", "score": res["score"], "verdict": res["verdict"], "reason": res["reason"], "judge": res["judge"],
                  "graded": stamp()})
        self._save()
        if t.get("owner_kind") == "chat":
            chats = getattr(self.hub, "chats", None)
            c = chats.get(t["owner_id"]) if chats else None
            if c and c.get("vision_test_id") == tid:
                with chats.lock:
                    c["vision_ok"] = res["verdict"] == "pass"
                    c["vision_result"] = dict(res)
                chats._save()
                chats._emit("updated", c["id"])
        # Оцінки може не бути (суддя недоступний) — тоді в журналі причина, а не «None/100».
        if res["verdict"] == "error":
            line = f"Тест зору {tid} ({t['owner_kind']} {t['owner_id']}): оцінку не отримано — {str(res['reason'] or 'суддя недоступний')[:160]}"
            level = "warn"
        else:
            line = (f"Тест зору {tid} ({t['owner_kind']} {t['owner_id']}): {res['score']}/100 → "
                    f"{'пройдено' if res['verdict'] == 'pass' else 'не пройдено'}")
            if res["judge"]:
                line += f" · суддя {res['judge']}"
            level = "ok" if res["verdict"] == "pass" else "warn"
        self.log.add("llm", line, level)
        return t
