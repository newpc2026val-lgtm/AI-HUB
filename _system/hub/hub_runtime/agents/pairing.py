# -*- coding: utf-8 -*-
"""AI Sync Hub 6.6 — безпечне підключення розширення Chrome.

Раніше ключ хаба лежав у `arena_bridge_ext/config.json` відкритим текстом.
Папка розширення — це файли проєкту: її копіюють, архівують, бекаплять,
іноді показують комусь «як зробити таку програму». Ключ у ній = ключ до всього API.

Тепер так:

1. Програма пише в `config.json` лише адресу й версію.
2. Розширення бере ключ із `chrome.storage.local` (там він уже є з минулих версій).
3. Якщо ключа немає, розширення просить `POST /api/v5/pair/request` — хаб створює
   ОДНОРАЗОВИЙ код і показує його у вікні програми.
4. Власник натискає «Підключити» в програмі → код стає `approved`.
5. Розширення забирає ключ `POST /api/v5/pair/claim` і кладе його в `chrome.storage`.

Коди одноразові, живуть 10 хвилин, обмінюються один раз і не потрапляють у файли.
"""
import secrets
import threading
import time

CODE_TTL = 600.0            # 10 хвилин на підтвердження у вікні програми
CLAIM_TTL = 300.0           # 5 хвилин після підтвердження, щоб забрати ключ
MAX_PENDING = 5             # більше одночасних запитів — це вже флуд


class Pairing:
    """Одноразові запити розширення на підключення."""

    def __init__(self, log=None):
        self._lock = threading.Lock()
        self._items = {}            # code -> {code, created, expires, state, ip, ua, claimed}
        self.log = log
        self.stats = {"requested": 0, "approved": 0, "denied": 0, "claimed": 0}

    # ── службове ────────────────────────────────────────────────────────────
    def _prune(self, now):
        for code, it in list(self._items.items()):
            if it["expires"] <= now or it.get("claimed"):
                self._items.pop(code, None)
        return now

    def _note(self, level, text):
        try:
            if self.log is not None:
                self.log.add("security", text, level)
        except Exception:
            pass

    # ── API для маршрутів ───────────────────────────────────────────────────
    def request(self, ip="", ua=""):
        """Розширення просить код. Повертає {code, expires_in}."""
        now = time.time()
        with self._lock:
            self._prune(now)
            pending = [c for c in self._items.values() if c["state"] == "pending"]
            if len(pending) >= MAX_PENDING:
                raise ValueError("Забагато запитів на підключення — підтвердіть або відхиліть "
                                 "наявні у вікні AI Sync Hub.")
            code = "-".join(secrets.token_hex(2).upper() for _ in range(3))     # 12-12-12 біт
            item = {"code": code, "created": now, "expires": now + CODE_TTL, "state": "pending",
                    "ip": ip or "", "ua": str(ua or "")[:160], "claimed": False, "approved_ts": 0}
            self._items[code] = item
            self.stats["requested"] += 1
        self._note("warn", f"Розширення просить підключення — код {code} (підтвердьте у вікні програми)")
        return {"code": code, "expires_in": int(CODE_TTL)}

    def approve(self, code):
        """Власник натиснув «Підключити» у вікні програми."""
        now = time.time()
        with self._lock:
            self._prune(now)
            it = self._items.get(str(code or "").strip().upper())
            if not it:
                raise KeyError("Код не знайдено або термін дії минув.")
            if it["state"] == "approved":
                return dict(it)
            it["state"] = "approved"
            it["approved_ts"] = now
            it["expires"] = now + CLAIM_TTL
            self.stats["approved"] += 1
        self._note("ok", f"Підключення розширення підтверджено ({code})")
        return dict(it)

    def deny(self, code):
        now = time.time()
        with self._lock:
            it = self._items.get(str(code or "").strip().upper())
            if not it:
                raise KeyError("Код не знайдено.")
            it["state"] = "denied"
            it["expires"] = now + 5
            self.stats["denied"] += 1
        self._note("warn", f"Підключення розширення відхилено ({code})")
        return True

    def claim(self, code):
        """Розширення забирає ключ. Працює рівно один раз."""
        now = time.time()
        with self._lock:
            self._prune(now)
            it = self._items.get(str(code or "").strip().upper())
            if not it:
                raise KeyError("Код не знайдено або термін дії минув.")
            if it["state"] != "approved":
                raise PermissionError("Підключення ще не підтверджене у вікні програми.")
            it["claimed"] = True
            self.stats["claimed"] += 1
        self._note("ok", f"Розширення отримало ключ (код {code})")
        return True

    def pending(self):
        """Для вікна програми: що зараз чекає на рішення власника."""
        now = time.time()
        with self._lock:
            self._prune(now)
            return [{"code": it["code"], "ip": it["ip"], "ua": it["ua"],
                     "state": it["state"], "seconds_left": int(it["expires"] - now)}
                    for it in self._items.values() if it["state"] in ("pending", "approved")]

    def snapshot(self):
        with self._lock:
            return {"open": len(self._items), "stats": dict(self.stats)}
