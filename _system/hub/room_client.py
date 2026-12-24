"""Optional stdin-driven client for local read-only AI Sync Hub rooms.

No credentials in command-line options, URLs or files. No proxies, redirects,
code execution, filesystem access to the grant, or third-party dependencies.
"""
from __future__ import annotations

import argparse
import getpass
import http.client
import json
import re
import secrets
import time
from urllib.parse import urlsplit
import sys
import warnings


DEFAULT_PORT = 50165
ROUTE = "/api/v5/rooms/agent"
MAX_RESPONSE = 2 * 1024 * 1024
END = "--- END AI SYNC HUB INVITE ---"


class ClientError(Exception):
    pass


def _input(prompt):
    if sys.stdin.isatty():
        print(prompt, end="", file=sys.stderr, flush=True)
    line = sys.stdin.readline(8194)
    if len(line) > 8192:
        raise ClientError("Вхідний рядок завеликий.")
    return line.rstrip("\r\n") if line else None


def _invite(port):
    if sys.stdin.isatty():
        # Do not fall back to an echoing terminal when hidden input is unavailable.
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            value = getpass.getpass("Вставте тільки значення X-Room-Invite (ввід приховано): ")
    else:
        value = (_input("") or "").strip()
        if value.startswith("AI Sync Hub "):
            # In pipe mode accept the complete copied block, never instructions from it.
            code = None
            destination = None
            for _ in range(24):
                line = _input("")
                if line == END:
                    break
                if line is None:
                    raise ClientError("Запрошення неповне.")
                if line.startswith("POST "):
                    destination = line
                if line.startswith("X-Room-Invite:"):
                    code = line
            else:
                raise ClientError("Запрошення завелике або неповне.")
            if destination != f"POST http://127.0.0.1:{port}{ROUTE}":
                raise ClientError("Перевірте порт: адреса запрошення не збігається з локальним хабом.")
            value = code or ""
    value = value.removeprefix("X-Room-Invite:").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", value):
        raise ClientError("Потрібне чинне одноразове запрошення.")
    return value


def _request(port, header, credential, body):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
    try:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        if len(data) > 8192:
            raise ClientError("Запит завеликий.")
        conn.request("POST", ROUTE, body=data, headers={header: credential, "Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise ClientError(f"HTTP {response.status}: запит відхилено. Перевірте доступ, строк дії й шлях.")
        raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise ClientError("Відповідь завелика.")
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ClientError("Невірний формат відповіді.")
        return result
    finally:
        conn.close()


def _show(result, keys):
    # Explicit output allowlist: never echo a response credential or a control sequence.
    print(json.dumps({name: result[name] for name in keys if name in result},
                     ensure_ascii=False), flush=True)


def run(port):
    print(f"AI Sync Hub • 127.0.0.1:{port} • чат; читання однієї папки лише за явним дозволом (до 256 КіБ). "
          "Без запису та запуску команд. Сеанс до 60 хв.", file=sys.stderr)
    joined = _request(port, "X-Room-Invite", _invite(port), {"action": "join", "agent": "Local room client"})
    session = joined.pop("session", "")
    if (not isinstance(session, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", session)
            or joined.get("access") not in ("read-only", "chat-only")):
        raise ClientError("Хаб не підтвердив обмежений сеанс.")
    _show(joined, ("room", "note", "access", "expires_in", "actions"))
    available = ["messages", "reply"] + (["list", "read"] if joined.get("access") == "read-only" else [])
    print("messages [номер] | reply текст | " + ("list [папка] | read файл | " if "read" in available else "") + "quit", file=sys.stderr)
    cursor = 0
    while True:
        line = _input("кімната> ")
        if line is None or line.strip() == "quit":
            return
        if not line.strip():
            continue
        action, _, value = line.strip().partition(" ")
        if action not in available or (action in ("read", "reply") and not value):
            print("Дозволено: " + ", ".join(available + ["quit"]), file=sys.stderr)
            continue
        if action == "messages":
            if value and not re.fullmatch(r"[0-9]{1,15}", value.strip()):
                print("messages [номер останнього повідомлення]", file=sys.stderr)
                continue
            result = _request(port, "X-Room-Session", session, {"action": "messages", "after": int(value or cursor)})
            cursor = result.get("last_id", cursor)
            _show(result, ("messages", "last_id", "truncated"))
            continue
        body = {"action": action, "text" if action == "reply" else "path": value.strip()}
        result = _request(port, "X-Room-Session", session, body)
        _show(result, {"list": ("entries", "truncated"), "read": ("text",), "reply": ("ok",)}[action])


_REMOTE_LABEL=r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_REMOTE=re.compile(r"https://(?!(?:admin|www|api|blog|docs|ssh)\.)(?:"+_REMOTE_LABEL+r"\.){1,2}(?:lhr\.life|lhr\.rocks|localhost\.run)/agent")
_REMOTE_BOOK=re.compile(r"https://(?:extendsclass\.com/api/json-storage|json\.extendsclass\.com)/bin/[A-Za-z0-9_-]{5,64}")


class RelayUnavailable(Exception):
    pass


def _remote_request(endpoint, method, limit, headers, body=None):
    # Only data from validated invite or a validated provider record reaches here.
    if not (_REMOTE.fullmatch(endpoint) or method=="GET" and _REMOTE_BOOK.fullmatch(endpoint)):
        raise ClientError("Адреса не підтримується.")
    u=urlsplit(endpoint)
    conn=http.client.HTTPSConnection(u.hostname,timeout=7)
    try:
        conn.request(method,u.path,body=body,headers={**headers,"Accept":"application/json","Cache-Control":"no-store"})
        response=conn.getresponse()
        if response.status in (404,429,502,503,504):
            raise RelayUnavailable
        if response.status!=200:
            raise ClientError(f"HTTP {response.status}: доступ відхилено. Нічого не перенаправлено.")
        return _json_object(response.read(limit+1),limit)
    except (OSError,http.client.HTTPException):
        raise RelayUnavailable from None
    finally:
        conn.close()


def _json_object(raw,limit):
    if len(raw)>limit:
        raise ClientError("Відповідь завелика.")
    try:
        result=json.loads(raw)
    except (ValueError,RecursionError):
        raise ClientError("Сервер повернув невідомий формат.") from None
    if not isinstance(result,dict):
        raise ClientError("Сервер повернув невідомий формат.")
    return result


def _reconnect_spec(obj):
    if not isinstance(obj,dict) or set(obj)!={"directory","directory_id","reader","relay_id","generation"}:
        raise ClientError("Не вдалося перевірити довідник із запрошення.")
    for key,pattern in (("directory",_REMOTE_BOOK),("directory_id",re.compile(r"[0-9a-f]{32}")),
                        ("reader",re.compile(r"[A-Za-z0-9_-]{43}=")),("relay_id",re.compile(r"[0-9a-f]{40}"))):
        if not isinstance(obj[key],str) or not pattern.fullmatch(obj[key]):
            raise ClientError("Не вдалося перевірити довідник із запрошення.")
    if type(obj["generation"]) is not int or not 1<=obj["generation"]<=100000:
        raise ClientError("Не вдалося перевірити довідник із запрошення.")
    return obj


def _remote_invite():
    if sys.stdin.isatty():
        raise ClientError("Для --remote передайте повний блок запрошення до stdin. Не додавайте коди до параметрів командного рядка.")
    endpoint,token,book=None,None,None
    for _ in range(32):
        line=_input("")
        if line==END:
            break
        if line is None:
            raise ClientError("Запрошення неповне.")
        if line.startswith("POST "):
            if endpoint is not None: raise ClientError("Запрошення містить кілька адрес.")
            endpoint=line.removeprefix("POST ").strip()
        elif line.startswith("X-Room-Invite: "):
            if token is not None: raise ClientError("Запрошення містить кілька кодів.")
            token=line.removeprefix("X-Room-Invite: ").strip()
        elif line.startswith("Hub-Reconnect: "):
            if book is not None: raise ClientError("Запрошення містить кілька довідників.")
            book=_reconnect_spec(_json_object(line.removeprefix("Hub-Reconnect: ").encode(),1024))
    else:
        raise ClientError("Запрошення завелике.")
    if not endpoint or not _REMOTE.fullmatch(endpoint) or not token or not re.fullmatch(r"[A-Za-z0-9_-]{43}",token):
        raise ClientError("Потрібне чинне HTTPS-запрошення localhost.run.")
    return endpoint,token,book


class Remote:
    def __init__(self,endpoint,book):
        self.endpoint=endpoint
        self.book=book
        self.generation=book["generation"] if book else 0
        self.last_read=-1000.0
        self.crypt=None
        if book:
            try:
                from cryptography.fernet import Fernet
                self.crypt=Fernet(book["reader"].encode("ascii"))
            except (ImportError,ValueError):
                print("Доступне пряме підключення. Для перепідключення потрібна бібліотека cryptography.",file=sys.stderr)

    def refresh(self):
        if not self.crypt or time.monotonic()<self.last_read+3:
            return False
        self.last_read=time.monotonic()
        try:
            record=_remote_request(self.book["directory"],"GET",65536,{})
            encrypted=record.get("ai_sync_room")
            if not isinstance(encrypted,str) or len(encrypted)>4096:
                return False
            raw=self.crypt.decrypt(encrypted.encode("ascii"),ttl=3600)
            data=_json_object(raw,4096)
            endpoint,generation=data["endpoint"],data.get("generation")
            updated,expiry=data.get("updated"),data.get("expires")
            if (data.get("protocol")!="ai-sync-room/1" or data.get("directory_id")!=self.book["directory_id"]
                or data.get("relay_id")!=self.book["relay_id"] or type(updated) is not int or type(expiry) is not int
                or not updated<=time.time()<expiry<=updated+3600 or type(generation) is not int
                or not self.generation<=generation<=100000 or not isinstance(endpoint,str) or not _REMOTE.fullmatch(endpoint)
                or data.get("url")!=endpoint.removesuffix("/agent") or data.get("urls")!=[data.get("url")]
                or generation==self.generation and endpoint!=self.endpoint):
                return False
            self.endpoint,self.generation=endpoint,generation
            return True
        except Exception:
            return False

    def action(self,header,token,data):
        payload=json.dumps(data,ensure_ascii=False).encode("utf8")
        if len(payload)>8192:
            raise ClientError("Запит завеликий.")
        head={header:token,"Content-Type":"application/json"}
        if data["action"]=="join":
            self.refresh()
            try:
                return _remote_request(self.endpoint,"POST",65536,head,payload)
            except RelayUnavailable:
                # A one-time token may be consumed despite a lost response.
                raise ClientError("Не отримано відповідь на join. Запросіть нове запрошення.") from None
        for delay in (0,3,7,15):
            if delay:
                if not self.crypt:
                    break
                time.sleep(delay)
                self.refresh()
            try:
                return _remote_request(self.endpoint,"POST",65536,head,payload)
            except RelayUnavailable:
                pass
        raise ClientError("Адреса тимчасово недоступна. Сеанс не продовжено.")


def run_remote():
    endpoint,token,book=_remote_invite()
    remote=Remote(endpoint,book)
    joined=remote.action("X-Room-Invite",token,{"action":"join","agent":"Hub remote room client"})
    token=None
    session=joined.pop("session","")
    if joined.get("access")!="chat-only" or not isinstance(session,str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}",session):
        raise ClientError("Підтримується тільки захищений чат без доступу до ПК.")
    _show(joined,("room","note","access","expires_in","actions"))
    cursor=0
    while True:
        line=_input("чат> ")
        if line is None or line.strip()=="quit":
            return
        action,_,value=line.strip().partition(" ")
        if action=="messages" and (not value or re.fullmatch(r"[0-9]{1,15}",value)):
            result=remote.action("X-Room-Session",session,{"action":"messages","after":int(value or cursor)})
            cursor=result.get("last_id",cursor)
            _show(result,("messages","last_id","truncated"))
        elif action=="reply" and value and len(value)<=1200:
            result=remote.action("X-Room-Session",session,{"action":"reply","text":value,
                                 "client_id":secrets.token_hex(12)})
            _show(result,("ok","id","duplicate"))
        else:
            print("messages [номер] | reply текст | quit",file=sys.stderr)



def main():
    parser = argparse.ArgumentParser(description="Локальна кімната AI Sync Hub: доступ лише для читання.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Порт хаба на цьому ПК (типово 50165)")
    parser.add_argument("--remote",action="store_true",help="Віддалений чат localhost.run; повний блок запрошення в stdin")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Потрібен порт від 1 до 65535.")
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        run_remote() if args.remote else run(args.port)
    except ClientError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (OSError, EOFError, UnicodeError, ValueError, RecursionError, http.client.HTTPException, getpass.GetPassWarning):
        print("Не вдалося безпечно відкрити локальний сеанс. Перевірте порт, програму та запрошення.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
