# -*- coding: utf-8 -*-
"""Моделі WorkBuddy для чатів Hub — через власний шлюз MistralEmber.

WorkBuddy бере свої «кастомні» моделі з локального шлюзу (записи Custom у
models.json вказують на 127.0.0.1:8788). Hub має власну реалізацію цього
шлюзу, тож тут ми просто викликаємо її OpenAI-сумісний
`/v1/chat/completions` із локальним токеном. WorkBuddy при цьому не
запускається; ключ читається лише з виділеної теки Desktop\\Mistral Gateway.

Хмарні моделі WorkBuddy (акаунт workbuddy.ai) сюди не входять: їх обслуговує
хмара за сеансом застосунку, і Hub його не використовує.
"""
from __future__ import annotations

import base64
import json
import mimetypes
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

_lock = threading.RLock()
_verify = {"at": 0.0, "msg": ""}
MAX_IMAGES = 4
MAX_IMAGE_BYTES = 8 * 1024 * 1024


class WbError(Exception):
    pass


def _engine(hub=None):
    import wb_cli
    from hub_optional_runtime import public, native_enabled
    if (public(hub) or wb_cli.public_host()) and (hub is None or not native_enabled(hub, "hub.mistralember")):
        raise WbError("MistralEmber module is not enabled")
    try:
        from ember import engine
    except Exception as e:  # pragma: no cover - залежність від збірки
        raise WbError("Модуль MistralEmber недоступний: %s" % e)
    return engine


def _profile_dir(hub):
    raw = str(getattr(hub, "profile", "") or "main")
    if not raw or raw in (".", "..") or not all(c.isalnum() or c in "_-." for c in raw):
        raise WbError("Некоректний профіль Hub")
    return raw


def configure(hub):
    """П'єднати модуль шлюзу до теки цього профілю (без мережі)."""
    if hub is None:
        import wb_cli
        if wb_cli.public_host():
            raise WbError("A trusted host must select the MistralEmber module")
        hub = active_hub() or _LocalHub()
    eng = _engine(hub)
    fallback = isinstance(hub, _LocalHub)
    if fallback:
        import tempfile
        hub = _LocalHub()
    profile = _profile_dir(hub)
    primary = not getattr(hub, "profile", "")
    from hub_optional_runtime import public
    desktop = Path.home() / "Desktop" if primary and not public(hub) else None
    try:
        directory = Path(hub.paths.data) / "mistralember" / profile
        eng.configure(directory, gateway_desktop=desktop, fallback=fallback)
    except RuntimeError as e:
        raise WbError(str(e))
    except (AttributeError, TypeError, OSError) as e:
        raise WbError("Не вдалося налаштувати шлюз MistralEmber: %s" % e)
    return eng


def _try_verify(eng):
    # Explicit POST or submitted message only: no cooldown after a failed request.
    state, _ = eng.refresh_gateway_catalog()
    return state == "verified"


def status(hub, verify=False):
    """Passive snapshots do not contact any provider or start the local listener."""
    try:
        eng = configure(hub)
    except WbError:
        return {"configured": False, "verified": False, "ready": False, "listening": False,
                "status": "profile-error", "error": "", "port": 0, "models": [], "entries": []}
    configured = bool(eng.CFG.get("api_key"))
    if verify and configured:
        with _lock:
            _try_verify(eng)
    state = eng.state_get() or {}
    verified = bool(configured and state.get("key_ok") is True and
                    (state.get("gateway_catalog") == "verified" or state.get("models")))
    status_code = "missing" if not configured else "verified" if verified else state.get("gateway_catalog", "unchecked")
    if not verified and status_code == "verified":
        status_code = "unchecked"
    if configured and state.get("key_ok") is False and status_code == "unchecked":
        status_code = "denied"
    permitted, entries = [], []
    for item in eng.MODEL_DEFS:
        mid = item["id"]
        allowed = verified and eng.available_model(mid)
        # Never present a fabricated Vibe identity or a different paid route.
        if item.get("vibe") and not allowed:
            continue
        if allowed:
            permitted.append(mid)
        entries.append({"id": mid, "selection_id": "custom-local:" + mid, "name": item.get("label") or item["name"],
                        "vendor": "Mistral", "context": item.get("context") or 0, "vision": False, "tools": False,
                        "gateway": True, "usable": bool(allowed), "source": "hub-api",
                        "disabled_by_user": mid in (eng.CFG.get("disabled_models") or ())})
    listening = eng.SERVER.get("obj") is not None
    return {"configured": configured, "verified": verified, "ready": bool(permitted), "listening": listening,
            "status": "no-matches" if verified and not permitted else status_code,
            "error": "", "port": int(eng.SERVER.get("port") or 0), "models": permitted, "entries": entries}


def active_hub():
    """Активний об'єкт Hub цього процесу (для викликів без явного hub)."""
    try:
        import gc
        for obj in gc.get_objects():
            if obj is None or not hasattr(obj, "paths") or not hasattr(obj, "profile"):
                continue
            if obj.__class__.__name__ in ("Hub", "FakeHub") or hasattr(obj, "llm"):
                return obj
    except Exception:
        pass
    return None


class _LocalHub:
    """Мінімальний hub для шлюзу, коли виклик іде без явного об'єкта (CLI, тести).

    Тимчасова тека — щоб службовий виклик не читав і не змінював ключ справжнього профілю.
    """
    profile = ""

    class paths:
        import tempfile as _tf
        data = str(Path(_tf.gettempdir()) / "hub-gateway-fallback")


def ensure_ready(hub, strict=True, *, project_scoped=False):
    """Ключ підтверджено й локальний шлюз слухає. Мережа — лише для перевірки ключа.

    strict=False — для службових викликів: якщо справжній профіль зайнятий іншим Hub,
    беремо вже налаштований двигун, а не тимчасовий.
    """
    if hub is None:
        hub = active_hub()
        if hub is None and not strict:
            eng = _engine()
            if eng.DATA_DIR is not None:
                return eng
        if hub is None:
            hub = _LocalHub()
    with _lock:
        eng = configure(hub)
        if not eng.CFG.get("api_key"):
            raise WbError("Немає ключа Mistral: тека Desktop\\Mistral Gateway\\config.json порожня або відсутня.")
        state = eng.state_get() or {}
        if state.get("key_ok") is not True or not (state.get("gateway_catalog") == "verified" or state.get("models")):
            if not _try_verify(eng):
                raise WbError("Не підтверджено доступ до каталогу API. Перевірте моделі в меню WorkBuddy.")
        if eng.SERVER.get("obj") is None:
            if not eng.start_server_auto():
                raise WbError(eng.SERVER.get("error") or "Не вдалося запустити локальний шлюз MistralEmber.")
        if not eng.local_token() or not eng.SERVER.get("port"):
            raise WbError("Локальний шлюз не повернув адресу.")
        # A request issued from the Hub picker must not read or rewrite the global CLI model list.
        # Preserve the existing explicit standalone CLI registration path for its other caller.
        if not project_scoped:
            # моделі Hub стають власними моделями CLI (models.json) — тоді працює CLI-пошук
            import wb_models_sync
            reg = wb_models_sync.sync(eng)
            if reg.get("error"):
                raise WbError("Не вдалося зареєструвати API-моделі для CLI: %s" % reg["error"])
        return eng


def available_ids(hub):
    st = status(hub, verify=False)
    return st.get("models") or []


def _image_part(path):
    p = Path(str(path))
    try:
        if not p.is_file() or p.stat().st_size > MAX_IMAGE_BYTES:
            return None
        mime = mimetypes.guess_type(p.name)[0] or "image/png"
        if not mime.startswith("image/"):
            return None
        data = base64.b64encode(p.read_bytes()).decode("ascii")
    except OSError:
        return None
    return {"type": "image_url", "image_url": {"url": "data:%s;base64,%s" % (mime, data)}}


_cloud = {"at": 0.0, "ids": set()}


def _cloud_ids():
    """Exact native CLI candidates only; the official CLI enforces account access on send."""
    try:
        import wb_cli,wb_bridge,wb_catalog
        state=wb_cli.status(False)
        return {m["id"] for m in wb_catalog.rows(state,wb_bridge.cloud_models(wb_bridge.data_dir()))
                if m.get("catalog_source")!="rejected"}
    except Exception:
        return set()


_last = {}


def last_usage():
    with _lock_usage:
        return dict(_last)


_lock_usage = threading.Lock()


def _context_for(mid):
    """Вікно контексту моделі: каталог WorkBuddy (хмарні), інакше — моделі шлюзу Hub."""
    ctx = None
    if time.time() - _cloud["at"] < 60 and isinstance(_cloud.get("ctx"), dict):
        ctx = _cloud["ctx"]
    if ctx is None:
        try:
            import wb_bridge
            models = wb_bridge.cloud_models(wb_bridge.data_dir())
            ctx = {m["id"]: int(m.get("context") or 0) for m in models if not m.get("custom")}
        except Exception:
            ctx = {}
        _cloud["ctx"] = ctx
    hit = ctx.get(mid, 0)
    if hit:
        return hit
    try:
        import wb_bridge
        for m in wb_bridge.local_models(wb_bridge.data_dir()):
            if ("custom-local:" + str(m.get("id") or "")) == mid:
                return int(m.get("context") or 0)
    except Exception:
        pass
    return 0


def _persona_prefix(opts):
    """Інструкції експерта/скіла WorkBuddy як системна роль (для моделей WorkBuddy)."""
    parts = []
    try:
        import wb_bridge
        base = wb_bridge.data_dir()
        ex = opts.get("expert")
        if isinstance(ex, dict) and ex.get("id"):
            prof = ex.get("name") or ex["id"]
            person = ex.get("person") or ""
            text = ex.get("prompt") or ""
            if text:
                parts.append("Ти — експерт «%s» (%s). Поводься та відповідай як цей експерт, дотримуйся його інструкцій:\n\n%s"
                             % (prof, person, text))
            else:
                try:
                    import wb_experts
                    full = wb_experts.persona_for_cli(str(ex["id"]))
                except Exception:
                    full = ""
                if full:
                    parts.append(full)
                else:
                    fb = wb_bridge.expert_prompt(base, str(ex["id"]))
                    if fb and fb.get("prompt"):
                        parts.append("Ти — експерт «%s» (%s). Поводься та відповідай як цей експерт, дотримуйся його інструкцій:\n\n%s"
                                     % (fb.get("profession") or fb.get("name") or ex["id"], fb.get("name") or "", fb["prompt"]))
        sk = opts.get("skill")
        if isinstance(sk, dict) and sk.get("name"):
            info = wb_bridge.skill_content(base, str(sk["name"]))
            if info and info.get("prompt"):
                parts.append("Застосуй скіл WorkBuddy «%s». Інструкції скіла:\n\n%s" % (info.get("display") or sk["name"], info["prompt"]))
    except Exception:
        pass
    return "\n\n---\n\n".join(parts)


def call(hub, model, prompt, images=None, timeout=300, opts=None):
    """Один запит: хмарна модель WorkBuddy — через офіційний CLI, локальна — через шлюз Hub."""
    opts = opts if isinstance(opts, dict) else {}
    mid = str(model or opts.get("model") or opts.get("model_id") or "").strip()
    if not mid:
        raise WbError("Не вибрано модель WorkBuddy.")
    # The persisted selection records its route. Never send an unresolved CLI ID to a paid API.
    # Explicitly sending a message can refresh safe metadata that expired since the
    # model was chosen. Never mistake stale/unknown auth for entitlement.
    if opts.get("model_source")=="cli":
        import wb_cli
        if wb_cli.public_host():
            native=wb_cli.status(False)
            if native.get("logged_in") is None:native=wb_cli.status(True)
            if native.get("logged_in") is not True:raise WbError("Не вдалося підтвердити вхід через офіційний CLI. Акаунт не змінено.")
            if (native.get("catalog") or {}).get("needs_refresh"):wb_cli.catalog_refresh()
    cli_custom = mid.startswith("custom-local:") and opts.get("model_source")=="cli"
    api_route = mid.startswith("custom-local:") and not cli_custom
    if cli_custom:
        import wb_cli,wb_catalog
        cli_state=wb_cli.status(False)
        reported={entry["id"] for entry in wb_catalog.clean_entries((cli_state.get("catalog") or {}).get("entries") or [])}
        if not wb_catalog.reported_cli_id(mid) or mid not in reported or cli_state.get("logged_in") is not True:
            raise WbError("Цю модель має знову підтвердити офіційний каталог CLI. Оновіть вибір моделі.")
    if opts.get("model_source") == "hub-api" and not api_route:
        raise WbError("Повторно виберіть API-модель у меню WorkBuddy.")
    from hub_optional_runtime import public, native_enabled
    if public(hub) and api_route and not native_enabled(hub, "hub.mistralember"):
        raise WbError("MistralEmber module is not enabled")
    if not api_route and opts.get("model_source") != "cli" and not public(hub):
        if any(d["id"] == mid for d in _engine().MODEL_DEFS):
            raise WbError("У старому виборі не вказано джерело. Виберіть модель API або CLI у меню WorkBuddy.")
    # Хмарні моделі WorkBuddy потребують входу в акаунт. Кастомні моделі йдуть через
    # власний шлюз Hub (ключ LLM користувача) — для них вхід у WorkBuddy не потрібен.
    if not api_route:
        try:
            import wb_cli
            if wb_cli.status().get("logged_in") is False:
                raise WbError("Увійдіть в акаунт WorkBuddy, щоб користуватися хмарними моделями WorkBuddy.")
        except WbError:
            raise
        except Exception:
            pass
    prefix = "" if opts.get("simple") else _persona_prefix(opts)
    if prefix:
        opts = dict(opts)
        opts["persona"] = prefix            # для CLI-шляху: --append-system-prompt
    if api_route:
        import wb_cli
        try:
            raw_id = mid.partition(":")[2]
            if not any(d["id"] == raw_id for d in _engine(hub).MODEL_DEFS):
                raise WbError("Невідома API-модель Hub.")
            eng = ensure_ready(hub, project_scoped=True)
            if not eng.available_model(raw_id):
                raise WbError("Постачальник не підтвердив доступ до цієї моделі для вашого API-ключа.")
            # The chosen provider receives only this prompt via CodeBuddy's documented
            # project config. Do not inherit native agent tools/session/auto-approval.
            text = wb_cli.call(raw_id, prompt, timeout=timeout, opts={**opts, "simple": True}, gateway_engine=eng)
        except wb_cli.WbCliError as exc:
            raise WbError(str(exc)) from exc
        except (OSError, ValueError) as exc:
            raise WbError("Не вдалося підготувати локальний шлюз для CodeBuddy CLI.") from exc
        u = wb_cli.last_usage()
        if u:
            u["context"] = int(u.get("context_window") or 0) or next((int(m.get("context") or 0) for m in eng.MODEL_DEFS if m.get("id") == raw_id), 0)
            u["source"] = "cli-gateway"
            with _lock_usage:
                _last.clear(); _last.update(u)
        return text
    if mid in _cloud_ids():
        import wb_cli
        # Конектори підключаються через офіційний CLI (`codebuddy mcp add-json`), його конфіг CLI
        # читає сам — Hub не передає жодних заголовків авторизації.
        opts2 = dict(opts)
        try:
            text = wb_cli.call(mid, prompt, timeout=timeout, opts=opts2)
        except wb_cli.WbCliError as e:
            raise WbError(str(e))
        u = wb_cli.last_usage()
        if u:
            ctx = _context_for(mid)
            u["context"] = ctx or int(u.get("context_window") or 0)
            u["source"] = "cli"
            with _lock_usage:
                _last.clear(); _last.update(u)
        return text
    raise WbError("Ця модель не підтверджена для CLI. Оновіть список моделей і виберіть джерело ще раз.")
