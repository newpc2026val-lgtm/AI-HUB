# -*- coding: utf-8 -*-
"""Кредити й план WorkBuddy — **без доступу до токенів**.

Hub принципово не читає файли входу WorkBuddy і не робить запитів від імені
клієнта: усе, що потребує авторизації, робить сам WorkBuddy або офіційний CLI.
Тут лише те, що видно локально:
  * план і пошта — зі знімка акаунта застосунку (`storage/skeleton/account-snapshot.json`);
  * денний чекін — із журналів WorkBuddy (`[Checkin] fetchCheckinStatus`);
  * посилання на сторінку оплати/плану — відкриваються в браузері, де вже є ваш вхід.
"""
from __future__ import annotations

import re
from pathlib import Path

BILLING_URL = "https://www.codebuddy.ai/profile/plan"
PRICING_URL = "https://www.workbuddy.ai/pricing/"


class BillingError(Exception):
    pass


def _base(base=None):
    if base is not None:
        return Path(base)
    import wb_bridge
    return wb_bridge.data_dir()


def _checkin_from_logs(base):
    """Денний бонус із журналів: чи отримано сьогодні, серія, останній отриманий день."""
    try:
        import wb_bridge
        days = (wb_bridge.checkins(base) or {}).get("days") or [] if base is not None else []
    except Exception:
        return {}
    today = _today()
    today_rec = next((d for d in days if d.get("date") == today), None)
    # за день у журналі може бути кілька записів (вікно перезапускалось) — беремо будь-який з чекіном
    claimed_today = any(d.get("date") == today and d.get("checked") for d in days)
    claimed = [d for d in days if d.get("checked")]
    last = claimed[-1] if claimed else None
    return {"checked_in": bool(claimed_today),
            "available": bool(today_rec and today_rec.get("credit") is not None),
            "streak": int((last or {}).get("streak") or (today_rec or {}).get("streak") or 0),
            "credit": (last or {}).get("credit") if last else (today_rec or {}).get("credit"),
            "date": (last or {}).get("date", "")}


def _today():
    import time
    return time.strftime("%Y-%m-%d")


def billing(refresh=False, base=None):
    """Локальний стан акаунта: план, пошта, денний бонус, посилання на оплату. Без токенів."""
    base = _base(base)
    acc = {}
    try:
        import wb_bridge
        acc = wb_bridge.account(base)
    except Exception:
        acc = {}
    ck = _checkin_from_logs(base) if base is not None else {}
    return {"account": acc, "checkin": ck, "billing_url": acc.get("billing_url") or BILLING_URL,
            "pricing_url": acc.get("pricing_url") or PRICING_URL,
            "note": "Баланс кредитів показує сама WorkBuddy — Hub відкриває сторінку акаунта у браузері."}
