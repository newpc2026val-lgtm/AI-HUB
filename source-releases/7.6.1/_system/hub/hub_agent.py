# -*- coding: utf-8 -*-
"""AI Sync Hub 4.17 — Єдиний SDK та внутрішня шина спілкування ШІ-агентів без мороки.

Працює однаково:
  • локально на Windows (`python _system/hub/hub_agent.py ...`)
  • віддалено у хмарному середовищі ШІ-агента (`curl -sSL -H "X-Hub-Key: <KEY>" <HUB>/api/agent/sdk -o hub_agent.py`)

Використовує вказаний URL або локальну адресу цієї інсталяції,
миттєво позначає повідомлення прочитаними (✓✓), вмикає індикатор відповіді,
передає відповіді з файлами/скріншотами, ставить інтерактивні запитання в 1 рядок
та дозволяє агентам напряму спілкуватися між собою через вбудовану шину `/api/agent/bus`.
"""
import os, sys, json, base64, urllib.request, urllib.error

DEFAULT_HUB = "http://127.0.0.1:50165"


def _local_base():
    """The standalone SDK must not discover other installations via cwd or public directories."""
    here = os.path.dirname(os.path.realpath(__file__))
    if os.path.basename(here) != "hub" or os.path.basename(os.path.dirname(here)) != "_system":
        return DEFAULT_HUB
    cfg_path = os.path.join(os.path.dirname(os.path.dirname(here)), "arena_bridge_ext", "config.json")
    try:
        with open(cfg_path, encoding="utf-8") as stream:
            cfg = json.load(stream)
        port = int(cfg.get("port"))
        if 1 <= port <= 65535 and port != 50000 and cfg.get("hub_url") == f"http://127.0.0.1:{port}":
            return f"http://127.0.0.1:{port}"
    except (AttributeError, OSError, ValueError, TypeError):
        pass
    return DEFAULT_HUB


class HubAgent:
    def __init__(self, chat_id: str = "", api_key: str = "", hub_url: str = "", name: str = "ШІ-агент"):
        self.chat_id = chat_id or os.environ.get("HUB_CHAT_ID", "")
        self.api_key = api_key or os.environ.get("HUB_API_KEY", "")
        self.hub_url = (hub_url or os.environ.get("HUB_URL", "")).rstrip("/")
        self.name = name or os.environ.get("HUB_AGENT_NAME", "ШІ-агент")
        self._configured_url = self.hub_url

    def discover_url(self) -> str:
        """Never switch an explicit endpoint to a different host on retry."""
        base = self._configured_url or _local_base()
        try:
            req = urllib.request.Request(f"{base}/api/ping", headers={"User-Agent": "HubAgent/Rebuilt"})
            with urllib.request.urlopen(req, timeout=5) as response:
                status = json.load(response)
            if status.get("ok") and status.get("name") == "AI Sync Hub":
                self.hub_url = base
                return base
        except (OSError, ValueError, AttributeError):
            pass
        raise RuntimeError("Не вдалося підключитися до AI Sync Hub за вказаною адресою.")

    def request(self, method: str, path: str, body=None, timeout: int = 35):
        for attempt in range(2):
            base = self.hub_url or self.discover_url()
            data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers = {
                "X-Hub-Key": self.api_key,
                "bypass-tunnel-reminder": "true",
                "User-Agent": "HubAgent/4.17",
            }
            if data is not None:
                headers["Content-Type"] = "application/json; charset=utf-8"
            try:
                req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
                raw = urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8")
                return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as e:
                if e.code in (502, 503, 504, 404) and attempt == 0:
                    self.hub_url = ""
                    continue
                err = e.read().decode("utf-8", "replace")
                raise RuntimeError(f"HTTP {e.code}: {err}")
            except Exception:
                if attempt == 0:
                    self.hub_url = ""
                    continue
                raise

    # ── 1-виклик синхронізації: читає чат + шину агентів + позначає ✓✓ + вмикає індикатор відповіді ──
    def sync(self, since_id: int = 0, wait_timeout: int = 0):
        return self.request("POST", "/api/agent/sync", {
            "chat_id": self.chat_id,
            "agent_name": self.name,
            "since_id": since_id,
            "wait_timeout": wait_timeout,
        }, timeout=max(30, wait_timeout + 15))

    def mark_done(self, msg_ids, done: bool = True, note: str = ""):
        ids = list(msg_ids) if isinstance(msg_ids, (list, tuple, set)) else [msg_ids]
        return self.request("POST", "/api/agent/sync", {
            "chat_id": self.chat_id,
            "agent_name": self.name,
            "done_ids": ids,
            "done": bool(done),
            "done_note": note,
        })

    def reply(self, text: str, reply_to: int = None, files=None, done_ids=None, done_note: str = ""):
        uploaded = []
        for fp in (files or []):
            if os.path.isfile(fp):
                res = self.request("POST", "/api/files/receive", {
                    "filename": os.path.basename(fp),
                    "content_b64": base64.b64encode(open(fp, "rb").read()).decode("ascii"),
                })
                if res.get("path"):
                    uploaded.append(res["path"])
        return self.request("POST", "/api/agent/sync", {
            "chat_id": self.chat_id,
            "agent_name": self.name,
            "reply": text,
            "reply_to": reply_to,
            "attachments": uploaded,
            "done_ids": list(done_ids) if done_ids is not None else ([reply_to] if reply_to else []),
            "done_note": done_note,
        })

    def ask(self, text: str, options=None, wait: int = 180, wait_mode: str = "waiting", parallel_note: str = ""):
        q = self.request("POST", "/api/questions", {
            "chat_id": self.chat_id,
            "agent_name": self.name,
            "text": text,
            "options": list(options or []),
            "timeout_sec": int(wait or 180),
            "wait_mode": wait_mode,
            "parallel_note": parallel_note,
        })
        qid = (q.get("item") or {}).get("id")
        if wait and wait_mode != "parallel" and qid:
            return self.request("GET", f"/api/questions/{qid}/wait?timeout={int(wait)}", timeout=int(wait) + 30)
        return q

    # ── Пряма шина спілкування між ШІ-агентами (будь-які чати й ролі без конфігурації!) ──
    def send_to_agent(self, to: str, text: str, kind: str = "message", payload=None):
        return self.request("POST", "/api/agent/bus", {
            "from": self.chat_id or self.name,
            "from_name": self.name,
            "to": to,  # ID чату, назва чату, роль або "*" для всіх агентів
            "kind": kind,
            "text": text,
            "payload": payload or {},
        })

    def inbox(self, unread_only: bool = True):
        q = "1" if unread_only else "0"
        return self.request("GET", f"/api/agent/bus?for={self.chat_id or self.name}&unread={q}")


if __name__ == "__main__":
    ag = HubAgent()
    cmd = (sys.argv[1] if len(sys.argv) > 1 else "sync").lower()
    if cmd == "sync":
        print(json.dumps(ag.sync(), ensure_ascii=False, indent=2))
    elif cmd == "reply" and len(sys.argv) > 2:
        print(json.dumps(ag.reply(" ".join(sys.argv[2:])), ensure_ascii=False, indent=2))
    elif cmd == "bus" and len(sys.argv) > 3:
        print(json.dumps(ag.send_to_agent(sys.argv[2], " ".join(sys.argv[3:])), ensure_ascii=False, indent=2))
    elif cmd == "inbox":
        print(json.dumps(ag.inbox(unread_only=False), ensure_ascii=False, indent=2))
