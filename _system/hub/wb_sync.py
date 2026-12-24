# -*- coding: utf-8 -*-
"""Синхронізація чатів WorkBuddy ↔ Hub.

Hydrate: свіжий чат WorkBuddy створює в Hub повноцінний чат (ті самі повідомлення,
модель, папка), і далі з ним можна працювати як зі звичайним — з хмарною або
кастомною моделлю.

Write-back (явний, за кнопкою): нові повідомлення з Hub дописуються в кінець
JSONL-сесії WorkBuddy (`projects/<тека>/<session>.jsonl`) у тому самому форматі,
що й сам застосунок (`{"type":"message","role":...,"content":[{"type":"input_text",
"text":...}]}`), а запис у `workbuddy.db` оновлює `updated_at`/`last_activity_at`,
щоб сесія піднялася нагору списку. Працюємо лише коли WorkBuddy закрито (інакше
він тримає WAL і перезаписує кеш) — інакше чесно відмовляємо.
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import uuid
import re
import stat
import csv
from pathlib import Path

MARK = "hub-sync"


def _now_ms():
    import time
    return int(time.time() * 1000)


def _wb_running():
    """Чи запущений застосунок WorkBuddy (тоді писати в його БД небезпечно)."""
    if os.name != "nt":
        return False
    try:
        for name in ("WorkBuddyAI.exe","WorkBuddyAI-app.exe","WorkBuddy.exe"):
            out = subprocess.run(["tasklist","/FI","IMAGENAME eq "+name,"/FO","CSV","/NH"],
                capture_output=True, text=True, errors="replace", timeout=6, creationflags=0x08000000)
            if out.returncode != 0: return True
            if any(row and row[0].casefold()==name.casefold() for row in csv.reader(out.stdout.splitlines())): return True
        return False
    except (OSError,subprocess.SubprocessError):
        return True


def _safe_target(base, sid):
    root = Path(base) / "projects"
    if not root.is_absolute() or root.resolve()!=root or not root.is_dir(): raise RuntimeError("Папка сесій не перевірена")
    found=[]
    for here, dirs, files in os.walk(root,followlinks=False):
        d=Path(here)
        dirs[:]=[n for n in dirs if (d/n).resolve()==d/n and not ((d/n).stat(follow_symlinks=False).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)]
        if sid+".jsonl" in files:
            p=d/(sid+".jsonl")
            if p.resolve()!=p or not p.is_file() or p.stat().st_nlink!=1: raise RuntimeError("Файл сесії не перевірено")
            found.append(p)
    if len(found)!=1: raise RuntimeError("Очікувався один файл сесії")
    return found[0]


def _line(kind, **kw):
    rec = {"id": str(uuid.uuid4()), "timestamp": _now_ms(), "type": kind}
    rec.update(kw)
    return json.dumps(rec, ensure_ascii=False)


def write_back(base, sid, session_id, pairs):
    """Дописати пари (user, assistant) у JSONL сесії WorkBuddy.

    pairs — список {"user": текст, "assistant": текст (може бути "")}.
    Повертає {"ok": True, "appended": n} або кидає RuntimeError з причиною.
    """
    if _wb_running():
        raise RuntimeError("WorkBuddy запущено — закрийте його (трей → Вийти) і повторіть, інакше сесія перезапишеться.")
    if (not isinstance(sid,str) or sid != session_id or not re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}",sid)):
        raise RuntimeError("Невідповідна прив’язка сесії")
    base = Path(base)
    target = _safe_target(base, sid)
    db = base / "workbuddy.db"
    if db.resolve()!=db or not db.is_file() or db.stat().st_nlink!=1: raise RuntimeError("Базу сесії не перевірено")
    if _wb_running(): raise RuntimeError("WorkBuddy відкрито, файл не змінено")
    # Stage one batch. Validate the original database row before touching its transcript.
    rows=[]
    for pair in pairs or []:
        prev = None
        for role, field in (("user","user"),("assistant","assistant")):
            text = str(pair.get(field) or "").strip()
            if not text: continue
            record = {"id":str(uuid.uuid4()),"timestamp":_now_ms(),"type":"message","role":role,
                      "sessionId":session_id,"cwd":str(target.parent),
                      "content":[{"type":"input_text" if role=="user" else "output_text","text":text}],
                      "providerData":{"source":MARK}}
            if role=="assistant":
                record["status"]="completed"
                if prev: record["parentId"]=prev
                record["providerData"]["model"]=pair.get("model") or ""
            rows.append(record);prev=record["id"]
    if not rows: return {"ok":True,"appended":0,"path":str(target)}
    data=("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in rows)).encode("utf-8")
    con=sqlite3.connect(db.resolve().as_uri()+"?mode=rw",uri=True,timeout=4)
    try:
        con.execute("BEGIN IMMEDIATE")
        if con.execute("select id from sessions where id=?",(sid,)).fetchone() is None:
            raise RuntimeError("Ідентифікатор сесії не знайдено в базі; файл не змінено")
        if _wb_running(): raise RuntimeError("WorkBuddy відкрито, файл не змінено")
        with target.open("r+b") as fh:
            fh.seek(0,os.SEEK_END);before=fh.tell()
            if before:
                fh.seek(-1,os.SEEK_END)
                if fh.read(1)!=b"\n": data=b"\n"+data
            try:
                fh.write(data); fh.flush(); os.fsync(fh.fileno())
                ts=str(_now_ms());cur=con.execute("update sessions set updated_at=?,last_activity_at=? where id=?",(ts,ts,sid))
                if cur.rowcount!=1: raise RuntimeError("Невідповідна сесія")
                con.commit()
            except (OSError,sqlite3.Error,RuntimeError):
                # Roll back only our own exact appended bytes. Never truncate someone else's new data.
                end=fh.seek(0,os.SEEK_END); fh.seek(before)
                if end==before+len(data) and fh.read(len(data))==data:
                    fh.truncate(before); fh.flush(); os.fsync(fh.fileno())
                raise
    except sqlite3.Error as exc:
        raise RuntimeError("Сесію не оновлено: база недоступна або має несумісний формат.") from exc
    finally:
        con.close()
    return {"ok":True,"appended":len(rows),"path":str(target)}


def auto_sync(hub, cid):
    """Автоматично дописати нові повідомлення чату Hub у сесію WorkBuddy.

    Працює лише для чатів із привʼязкою `wb_session` і лише коли WorkBuddy закрито
    (інакше його WAL перезапише зміни). Помилки не валять чат Hub.
    """
    try:
        with hub.chats.lock:
            c = hub.chats.items.get(cid)
            if not c:
                return {"ok": False, "skipped": "no-chat"}
            sid = str(c.get("wb_session") or "").strip()
            if not sid:
                return {"ok": False, "skipped": "unlinked"}
            upto = int(c.get("wb_sync_upto") or 0)
            msgs = hub.chats.messages(cid) or []
            new = [m for m in msgs if int(m.get("id") or 0) > upto]
            if not new:
                return {"ok": True, "appended": 0, "pending": 0}
            if _wb_running():
                return {"ok": False, "skipped": "workbuddy-running",
                        "pending": len([m for m in new if m.get("sender") == "ai"])}
            pairs = []
            pending = None
            paired_last = 0
            for m in new:
                if m.get("sender") == "user":
                    if pending:
                        pairs.append(pending)
                    pending = {"user": m.get("text") or "", "assistant": "", "model": ""}
                elif m.get("sender") == "ai" and pending is not None:
                    pending["assistant"] = m.get("text") or ""
                    pending["model"] = (c.get("provider_opts") or {}).get("model") or ""
                    pairs.append(pending)
                    paired_last = int(m.get("id") or 0)
                    pending = None
            # останній user без відповіді ще не пишемо — WorkBuddy покаже його після відповіді Hub
            if not pairs:
                return {"ok": True, "appended": 0, "pending": 1}
        base = Path(__import__("wb_bridge").data_dir() or "")
        if not base or not base.is_dir():
            return {"ok": False, "skipped": "no-data"}
        res = write_back(base, sid, sid, pairs)
        with hub.chats.lock:
            c = hub.chats.items.get(cid)
            if c is not None and int(c.get("wb_sync_upto") or 0) < paired_last:
                c["wb_sync_upto"] = paired_last
                hub.chats._save()
        return {"ok": True, "appended": res.get("appended", 0), "pending": int(bool(pending))}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:240]}


def seeded_pairs(chat_messages):
    """Пари user→assistant із повідомлень Hub (для запису в WorkBuddy)."""
    out, pending = [], None
    for m in chat_messages or []:
        if m.get("sender") == "user":
            if pending:
                out.append(pending)
            pending = {"user": m.get("text") or "", "assistant": "", "model": ""}
        elif m.get("sender") == "ai" and pending is not None:
            pending["assistant"] = m.get("text") or ""
            out.append(pending)
            pending = None
    if pending:
        out.append(pending)
    return out
