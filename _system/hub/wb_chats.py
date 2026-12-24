# -*- coding: utf-8 -*-
"""Чати WorkBuddy ↔ Hub: імпорт сесії у звичайний чат Hub.

Чат із Hub виглядає й поводиться як створений у Hub (повідомлення, модель, папка),
але памʼятає `wb_session`, щоб можна було дописати розмову назад у WorkBuddy
(`wb_sync.write_back`, явна кнопка).
"""
from __future__ import annotations

import re

_TAG_RX = re.compile(r"<system-reminder[\s\S]*?</system-reminder>", re.I)


def _clean_user_text(text):
    """Прибрати службові блоки WorkBuddy (system-reminder із контекстом, теги зображень)."""
    t = _TAG_RX.sub("", text or "")
    t = re.sub(r"\[Image[^\]]*\]", "", t)
    return t.strip()


def _model_for(base, model):
    """Модель WorkBuddy → engine/opts Hub: хмарна або кастомна через шлюз."""
    m = str(model or "").strip()
    if not m:
        return None
    try:
        import wb_bridge
        cloud = {x["id"]: x for x in wb_bridge.cloud_models(base) if not x.get("custom")}
        custom = {x["id"]: x for x in wb_bridge.cloud_models(base) if x.get("custom")}
    except Exception:
        cloud, custom = {}, {}
    if m in cloud:
        return {"provider": "workbuddy", "opts": {"model": m, "model_id": m, "model_source": "cli"}}
    if m in custom:
        return {"provider": "workbuddy", "opts": {"model": m, "model_id": m, "model_source": "hub-api"}}
    low = m.lower()
    for k in custom:
        tail = k.split(":", 1)[-1]
        if low == tail or low.endswith(tail) or tail in low:
            return {"provider": "workbuddy", "opts": {"model": k, "model_id": k, "model_source": "hub-api"}}
    for key, val in {"deepseek": "custom-local:deepseek-v4-1-flash-1017", "glm": "custom-local:zai-glm-5-4",
                     "mistral": "custom-local:mistral-large-4"}.items():
        if key in low:
            return {"provider": "workbuddy", "opts": {"model": val, "model_id": val, "model_source": "hub-api"}}
    return None


def import_chat(hub, base, info):
    """Створити чат Hub із прочитаної сесії WorkBuddy (`read_chat`)."""
    sid = info.get("id") or ""
    title = (info.get("title") or "").strip() or ("WorkBuddy " + sid[:8])
    msgs = [m for m in (info.get("messages") or []) if m.get("role") in ("user", "assistant")]
    # перше справжнє повідомлення людини — ним і назвемо чат, якщо ai-title порожній
    first_user = ""
    for m in msgs:
        if m.get("role") == "user":
            t = _clean_user_text(m.get("text"))
            if t:
                first_user = re.sub(r"\s+", " ", t)[:60]
                break
    name = title if title and not title.startswith("WorkBuddy ") else (first_user or title)
    if not name:
        name = "WorkBuddy " + sid[:8]
    engine = _model_for(base, info.get("model"))
    # Один чат WorkBuddy = один звʼязаний чат Hub. Повторний імпорт не плодить копії,
    # а підтягує нові повідомлення, які зʼявилися у WorkBuddy.
    incoming = []
    for m in msgs:
        text = _clean_user_text(m.get("text")) if m.get("role") == "user" else (m.get("text") or "").strip()
        if text:
            incoming.append(("user" if m.get("role") == "user" else "ai", text))
    with hub.chats.lock:
        existing = next((x.get("id") for x in hub.chats.items.values()
                         if str(x.get("wb_session") or "") == sid), None)
    if existing:
        cur = [("user" if m.get("sender") == "user" else "ai", (m.get("text") or "").strip())
               for m in (hub.chats.messages(existing) or []) if m.get("sender") in ("user", "ai")]
        k = 0
        while k < len(cur) and k < len(incoming) and cur[k] == incoming[k]:
            k += 1
        added = 0
        if k == len(cur) and k < len(incoming):
            for sender, text in incoming[k:]:
                hub.chats.add_message(existing, text, sender, via="wb-import",
                                      agent_name=("WorkBuddy" if sender == "ai" else ""))
                added += 1
            all_msgs = hub.chats.messages(existing) or []
            last = max((int(m.get("id") or 0) for m in all_msgs), default=0)
            with hub.chats.lock:
                c = hub.chats.items.get(existing)
                if c is not None:
                    c["wb_sync_upto"] = last
                    hub.chats._save()
        return {"id": existing, "name": name, "messages": added, "wb_session": sid, "existing": True,
                "model": (engine or {}).get("opts", {}).get("model", "")}
    folders = []
    cwd = str(info.get("cwd") or "").strip()
    chat = hub.chats.create(name=name, folders=folders, goal="", agent_name="WorkBuddy")
    cid = chat["id"]
    # привʼязка до сесії WorkBuddy + вибрана модель
    with hub.chats.lock:
        c = hub.chats.items.get(cid)
        if c is not None:
            c["wb_session"] = sid
            c["wb_title"] = title
            if cwd:
                c["wb_cwd"] = cwd
            if engine:
                c["engine"] = {"provider": engine["provider"]}
                c["provider_opts"] = dict(engine["opts"])
            c["agent_mode"] = True
        hub.chats._save()
    if cwd:
        try:
            import os
            if os.path.isdir(cwd):
                hub.chats.set_folders(cid, [cwd])
        except Exception:
            pass
    added = 0
    for m in msgs:
        text = _clean_user_text(m.get("text")) if m.get("role") == "user" else (m.get("text") or "").strip()
        if not text:
            continue
        sender = "user" if m.get("role") == "user" else "ai"
        hub.chats.add_message(cid, text, sender, via="wb-import",
                                    agent_name=("WorkBuddy" if sender == "ai" else ""))
        added += 1
    # Імпортована історія вже є у WorkBuddy — повторно її не пишемо; синхронізуємо лише нові повідомлення.
    all_msgs = hub.chats.messages(cid) or []
    last_id = max((int(m.get("id") or 0) for m in all_msgs), default=0)
    with hub.chats.lock:
        c = hub.chats.items.get(cid)
        if c is not None:
            c["wb_sync_upto"] = last_id
        hub.chats._save()
    return {"id": cid, "name": name, "messages": added, "wb_session": sid, "model": (engine or {}).get("opts", {}).get("model", "")}
