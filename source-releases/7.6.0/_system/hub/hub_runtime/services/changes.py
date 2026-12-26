# -*- coding: utf-8 -*-
"""AI Sync Hub 5.3 — «Зміни файлів»: що агенти створили, змінили й видалили сьогодні в папках, до яких мають доступ.

Два джерела:
* записи через хаб (`hub.py write`) — точні: хто, що було до і що стало після (повний diff);
* сканер папок (раз на ~20 с) — бачить і зміни від команд агентів (`hub.py run …`): нові, змінені, видалені файли.
  Для текстових файлів, які вже змінювались, теж показує diff.
"""
import difflib
import json
import os
import secrets
import threading
import time
from datetime import datetime

SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "env", ".idea", ".vs", "dist", "build", ".next", ".cache",
             "сховище-агента", "_НА_ВИДАЛЕННЯ", "_updates", "Agents", "webui", "cloudflared", "_stage",
             "backups", "runtime", "obs-engine", "obs-instances", "chrome-studio-wv2", "_image_cache", "logs", "splice_cache", "Unselected files", "tmp", "temp"}
TEXT_EXT = {".txt", ".md", ".py", ".pyw", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".json", ".html", ".htm", ".css", ".scss", ".less",
            ".xml", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".conf", ".bat", ".cmd", ".ps1", ".sh", ".java", ".kt", ".cs", ".cpp", ".c",
            ".h", ".hpp", ".rs", ".go", ".php", ".rb", ".lua", ".sql", ".csv", ".svg", ".vue", ".svelte", ".gd", ".mcfunction", ".lang"}
MAX_TEXT = 300 * 1024
MAX_FILES = 25000


def now():
    return time.time()


def day_of(ts=None):
    return datetime.fromtimestamp(ts or now()).strftime("%Y-%m-%d")


def is_text(path):
    return os.path.splitext(path)[1].lower() in TEXT_EXT


def read_text(path):
    try:
        if os.path.getsize(path) > MAX_TEXT:
            return None
        with open(path, "rb") as f:
            raw = f.read()
        if b"\x00" in raw[:4096]:
            return None
        return raw.decode("utf-8", "replace")
    except Exception:
        return None


class Changes:
    def __init__(self, hub):
        self.hub = hub
        self.dir = os.path.join(hub.paths.agent_data, "changes")
        self.diff_dir = os.path.join(self.dir, "diffs")
        self.lock = threading.RLock()
        self.index = {}          # шлях -> (mtime, size)
        self.texts = {}          # шлях -> останній відомий текст (лише для файлів, які вже змінювались)
        self.text_bytes = 0
        self.items = []          # сьогоднішні записи
        self.day = day_of()
        self.recent_hub = {}     # шлях -> ts (щоб сканер не дублював записи через хаб)
        self.listeners = []
        self._load_day(self.day)
        self._stop = threading.Event()
        threading.Thread(target=self._loop, daemon=True, name="changes").start()

    # ── збереження ──────────────────────────────────────────────────────────
    def _file(self, day):
        return os.path.join(self.dir, f"{day}.jsonl")

    def _load_day(self, day):
        out = []
        try:
            with open(self._file(day), encoding="utf-8") as f:
                for line in f:
                    try:
                        out.append(json.loads(line))
                    except Exception:
                        pass
        except Exception:
            pass
        if day == self.day:
            self.items = out
        return out

    def days(self):
        try:
            return sorted((f[:-6] for f in os.listdir(self.dir) if f.endswith(".jsonl")), reverse=True)[:30]
        except Exception:
            return []

    def _add(self, rec):
        d = day_of(rec["ts"])
        with self.lock:
            if d != self.day:
                self.day, self.items = d, []
            self.items.append(rec)
            try:
                os.makedirs(self.dir, exist_ok=True)
                with open(self._file(d), "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            except Exception:
                pass
        for fn in self.listeners:
            try:
                fn(rec)
            except Exception:
                pass

    def _remember_text(self, path, txt):
        if txt is None:
            return
        with self.lock:
            old = self.texts.get(path)
            self.text_bytes += len(txt) - (len(old) if old else 0)
            self.texts[path] = txt
            while self.text_bytes > 40 * 1024 * 1024 and self.texts:      # не більше ~40 МБ у памʼяті
                k = next(iter(self.texts))
                self.text_bytes -= len(self.texts.pop(k))

    # ── корені ──────────────────────────────────────────────────────────────
    def roots(self):
        out = []
        fo = self.hub.folders
        for cat, path in list(fo.mapping.items()):
            if cat in ("received_files", "chats", "agent_workspace"):
                continue
            try:
                if fo.role(cat) == "hidden":
                    continue
            except Exception:
                pass
            if path and os.path.isdir(path):
                out.append((cat, os.path.abspath(path)))
        return out

    def folder_of(self, path):
        best = None
        for cat, root in self.roots():
            if path == root or path.startswith(root + os.sep):
                if not best or len(root) > len(best[1]):
                    best = (cat, root)
        return best

    # ── запис через хаб ─────────────────────────────────────────────────────
    def snapshot(self, path):
        try:
            if not os.path.isfile(path):
                return {"exists": False}
            return {"exists": True, "size": os.path.getsize(path), "text": read_text(path) if is_text(path) else None}
        except Exception:
            return {"exists": False}

    def record(self, path, before, actor, kind=None):
        path = os.path.abspath(path)
        before = before or {"exists": False}
        after = self.snapshot(path)
        k = kind or ("deleted" if not after["exists"] else "modified" if before.get("exists") else "created")
        self._emit_change(path, k, actor, before.get("text"), after.get("text"), exact=True,
                          size=after.get("size") if after["exists"] else before.get("size"))
        try:
            st = os.stat(path)
            self.index[path] = (st.st_mtime, st.st_size)
        except Exception:
            self.index.pop(path, None)
        self.recent_hub[path] = now()

    def _emit_change(self, path, kind, actor, old, new, exact=False, size=None):
        f = self.folder_of(path)
        rel = os.path.relpath(path, f[1]).replace(os.sep, "/") if f else os.path.basename(path)
        rid = "CH-" + secrets.token_hex(4)
        added = removed = 0
        has_diff = False
        if kind != "created" or new is not None:
            a = (old or "").splitlines() if old is not None else None
            b = (new or "").splitlines() if new is not None else None
            if a is not None or b is not None:
                diff = list(difflib.unified_diff(a or [], b or [], fromfile="до", tofile="після", lineterm="", n=3))
                if diff:
                    added = sum(1 for x in diff if x.startswith("+") and not x.startswith("+++"))
                    removed = sum(1 for x in diff if x.startswith("-") and not x.startswith("---"))
                    try:
                        os.makedirs(self.diff_dir, exist_ok=True)
                        with open(os.path.join(self.diff_dir, rid + ".diff"), "w", encoding="utf-8") as fh:
                            fh.write("\n".join(diff[:6000]))
                        has_diff = True
                    except Exception:
                        pass
        if kind == "deleted" and old is not None:
            try:
                os.makedirs(self.diff_dir, exist_ok=True)
                with open(os.path.join(self.diff_dir, rid + ".before"), "w", encoding="utf-8") as fh:
                    fh.write(old)
            except Exception:
                pass
        rec = {"id": rid, "ts": now(), "path": path, "rel": rel, "folder": f[0] if f else "", "root": f[1] if f else "",
               "kind": kind, "actor": actor or "", "exact": exact, "added": added, "removed": removed, "has_diff": has_diff,
               "size": size}
        self._add(rec)
        if new is not None:
            self._remember_text(path, new)
        elif kind == "deleted":
            with self.lock:
                old_t = self.texts.pop(path, None)
                if old_t:
                    self.text_bytes -= len(old_t)

    # ── сканер ──────────────────────────────────────────────────────────────
    def _scan_root(self, root):
        out = {}
        stack = [(root, 0)]
        while stack and len(out) < MAX_FILES:
            d, depth = stack.pop()
            skip_path = getattr(self, "skip_path", None)
            if skip_path and skip_path(d):
                continue
            try:
                with os.scandir(d) as it:
                    for e in it:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                if e.name not in SKIP_DIRS and not e.name.startswith(".") and depth < 14:
                                    stack.append((e.path, depth + 1))
                            elif e.is_file(follow_symlinks=False):
                                if e.name.endswith((".hub-tmp", ".part", ".tmp", "~")):
                                    continue
                                st = e.stat()
                                out[os.path.abspath(e.path)] = (st.st_mtime, st.st_size)
                        except OSError:
                            continue
            except OSError:
                continue
        return out

    def guess_actor(self, path):
        act = getattr(self.hub, "activity", None)
        if act is None:
            return "зміна на диску"
        t0 = now() - 180
        best = None
        with act.lock:
            for key, lst in act.items.items():
                for s in reversed(lst):
                    if s["ts"] < t0:
                        break
                    if s["kind"] == "run" and s.get("detail") and path.startswith(os.path.abspath(s["detail"])):
                        best = key
                        break
        if not best:
            return "зміна на диску"
        if best.startswith("crew:") and getattr(self.hub, "crew", None) is not None:
            a = self.hub.crew.agents.get(best[5:]) or {}
            return a.get("name") or "агент команди"
        c = self.hub.chats.get(best) if self.hub.chats else None
        return (c or {}).get("agent_name") or (c or {}).get("name") or "агент"

    def scan_once(self, baseline=False):
        seen = {}
        for cat, root in self.roots():
            seen.update(self._scan_root(root))
        if baseline or not self.index:
            self.index = seen
            return
        old = self.index
        t = now()
        for p, (mt, sz) in seen.items():
            if t - self.recent_hub.get(p, 0) < 60:
                continue
            o = old.get(p)
            if o is None:
                txt = read_text(p) if is_text(p) else None
                self._emit_change(p, "created", self.guess_actor(p), None, txt, size=sz)
            elif o != (mt, sz):
                txt = read_text(p) if is_text(p) else None
                prev = self.texts.get(p)
                self._emit_change(p, "modified", self.guess_actor(p), prev, txt if prev is not None else None, size=sz)
                if prev is None and txt is not None:
                    self._remember_text(p, txt)
        roots = [r for _, r in self.roots()]
        for p in old:
            if p not in seen and any(p.startswith(r + os.sep) for r in roots) and t - self.recent_hub.get(p, 0) > 60:
                if not os.path.exists(p):
                    self._emit_change(p, "deleted", self.guess_actor(p), self.texts.get(p), None, size=old[p][1])
        self.index = seen

    def _loop(self):
        time.sleep(8)
        try:
            self.scan_once(baseline=True)
        except Exception:
            pass
        while not self._stop.wait(20):
            try:
                self.scan_once()
            except Exception as e:
                try:
                    self.hub.log.add("file", f"Сканер змін: {e}", "warn")
                except Exception:
                    pass

    # ── для інтерфейсу ──────────────────────────────────────────────────────
    def list(self, day=None):
        day = day or day_of()
        items = list(self.items) if day == self.day else self._load_day(day)
        return items

    def diff(self, rid):
        out = {"diff": "", "before": ""}
        for ext, k in ((".diff", "diff"), (".before", "before")):
            try:
                with open(os.path.join(self.diff_dir, rid + ext), encoding="utf-8") as f:
                    out[k] = f.read()
            except Exception:
                pass
        return out

    def stop(self):
        self._stop.set()


def register(app, hub, err, broadcast):
    ch = Changes(hub)
    hub.changes = ch
    ch.listeners.append(lambda rec: broadcast("change", {k: rec[k] for k in ("id", "rel", "folder", "kind", "actor")}))

    @app.get("/api/v5/changes")
    def changes_list(day: str = ""):
        items = ch.list(day or None)
        return {"day": day or day_of(), "days": ch.days() or [day_of()], "items": items[-3000:],
                "roots": [{"category": c, "path": p} for c, p in ch.roots()]}

    @app.get("/api/v5/changes/diff/{rid}")
    def changes_diff(rid: str):
        if not rid.startswith("CH-"):
            err(400, "Невірний id")
        return ch.diff(rid)

    @app.post("/api/v5/changes/rescan")
    def changes_rescan():
        threading.Thread(target=ch.scan_once, daemon=True).start()
        return {"ok": True}
    return ch
