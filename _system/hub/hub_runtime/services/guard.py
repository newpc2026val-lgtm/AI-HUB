# -*- coding: utf-8 -*-
"""AI Sync Hub 6.6 — захист від перебору ключа.

Хаб слухає публічний тунель, тому кожен запит без ключа — це спроба входу.
Досі такі спроби лише писались у журнал: необмежено й без наслідків.

Тут — простий ковзний ліміт на адресу клієнта:

* `fail(ip)` рахує невдалу спробу й повертає їх кількість за вікно;
* після `max_fails` спроб адреса блокується на `block_seconds`;
* `ok(ip)` скидає лічильник (успішний вхід);
* `snapshot()` віддає стан для вікна програми (Налаштування → Безпека).

Стан тримається лише в памʼяті: перезапуск хаба скидає ліміти, і це навмисно —
інакше власник міг би заблокувати сам себе після зміни ключа.
"""
import threading
import time

# Заголовки, якими тунель (cloudflared / localhost.run / loca.lt) повідомляє
# справжню адресу клієнта. Хаб слухає лише 127.0.0.1, тому наявність такого
# заголовка означає: запит прийшов ЗЗОВНІ, а не з цього компʼютера.
FORWARD_HEADERS = ("cf-connecting-ip", "x-forwarded-for", "x-real-ip", "x-client-ip")


def forwarded_ip(headers):
    """Справжня адреса клієнта з заголовків тунелю ('' — заголовків немає)."""
    try:
        for h in FORWARD_HEADERS:
            v = (headers.get(h) or "").strip()
            if v:
                return v.split(",")[0].strip()
    except Exception:
        pass
    return ""


def ip_of(request):
    """Адреса клієнта з урахуванням тунелю."""
    return forwarded_ip(request.headers) or (request.client.host if request.client else "?")


def is_extension(request):
    """Чи це запит від нашого розширення Chrome (розширення завжди шле Origin)."""
    try:
        origin = (request.headers.get("origin") or "").lower()
    except Exception:
        return False
    return origin.startswith("chrome-extension://")


def is_local_request(request):
    """Чи запит справді з цього компʼютера.

    6.6: раніше «локально» означало `request.client.host` у (127.0.0.1, ::1).
    Але тунель теж приходить із 127.0.0.1 — тому ВСІ зовнішні запити вважалися
    локальними, і разом із ними мовчки вимикалися ліміт спроб і замок
    віддаленого керування. Тепер локальність = loopback БЕЗ заголовків тунелю.
    """
    if forwarded_ip(request.headers):
        return False
    host = (request.client.host if request.client else "") or ""
    # "testclient" — клієнт FastAPI/Starlette у тестах (реальний loopback).
    return host in ("127.0.0.1", "::1", "localhost", "testclient") or host.startswith("127.")

DEFAULT_MAX_FAILS = 12          # невдалих спроб за вікно
DEFAULT_WINDOW = 60.0           # вікно, секунд
DEFAULT_BLOCK = 120.0           # тривалість блокування, секунд
MAX_TRACKED = 4096              # захист від розростання памʼяті при флуді


class AuthGuard:
    def __init__(self, max_fails=DEFAULT_MAX_FAILS, window=DEFAULT_WINDOW, block_seconds=DEFAULT_BLOCK):
        self.max_fails = int(max_fails)
        self.window = float(window)
        self.block_seconds = float(block_seconds)
        self._lock = threading.Lock()
        self._fails = {}            # ip -> [timestamps]
        self._blocked = {}          # ip -> until_ts
        self.stats = {"denied": 0, "blocked": 0, "passed": 0}

    # ── службове ────────────────────────────────────────────────────────────
    def _prune(self, now):
        for ip, hits in list(self._fails.items()):
            alive = [t for t in hits if now - t < self.window]
            if alive:
                self._fails[ip] = alive
            else:
                self._fails.pop(ip, None)
        for ip, until in list(self._blocked.items()):
            if until <= now:
                self._blocked.pop(ip, None)
        if len(self._fails) > MAX_TRACKED:          # флуд з безлічі адрес
            for ip in list(self._fails)[: len(self._fails) - MAX_TRACKED]:
                self._fails.pop(ip, None)

    def blocked_for(self, ip):
        """Скільки секунд ще лишилось блокування (0 — не заблоковано)."""
        now = time.time()
        with self._lock:
            until = self._blocked.get(ip)
            return max(0.0, until - now) if until else 0.0

    def fail(self, ip):
        """Записати невдалу спробу. Повертає кількість спроб у вікні."""
        now = time.time()
        ip = ip or "?"
        with self._lock:
            self._prune(now)
            if self._blocked.get(ip, 0) > now:
                self.stats["denied"] += 1
                return self.max_fails
            hits = self._fails.setdefault(ip, [])
            hits.append(now)
            n = len(hits)
            if n >= self.max_fails:
                self._blocked[ip] = now + self.block_seconds
                self.stats["blocked"] += 1
            self.stats["denied"] += 1
            return n

    def add_locked(self, ip):
        """Одразу заблокувати адресу (наприклад, ключ у query-параметрі)."""
        now = time.time()
        with self._lock:
            self._blocked[ip or "?"] = max(self._blocked.get(ip or "?", 0), now + self.block_seconds)
            self.stats["blocked"] += 1

    def ok(self, ip):
        now = time.time()
        with self._lock:
            self._fails.pop(ip or "?", None)
            self._blocked.pop(ip or "?", None)
            self.stats["passed"] += 1
        return True

    def snapshot(self):
        now = time.time()
        with self._lock:
            self._prune(now)
            return {
                "tracked": len(self._fails),
                "blocked": len(self._blocked),
                "max_fails": self.max_fails,
                "window": self.window,
                "block_seconds": self.block_seconds,
                "top": sorted(((ip, len(h)) for ip, h in self._fails.items()), key=lambda x: -x[1])[:5],
                "stats": dict(self.stats),
            }

    def reset(self):
        with self._lock:
            self._fails.clear()
            self._blocked.clear()
            self.stats = {"denied": 0, "blocked": 0, "passed": 0}

