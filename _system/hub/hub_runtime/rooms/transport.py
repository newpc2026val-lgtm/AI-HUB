"""Opt-in localhost.run transport for the isolated room listener.

No access to a user's SSH profile, identity, agent, Hub port or saved Hub grants.
The directory is URL discovery, never authorization. All remote I/O is confined
to the two explicit opt-ins in room_startup, away from the GUI thread.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from urllib.parse import urlsplit

PROVIDER = "localhost.run"
# Published pin: https://localhost.run/docs/security. Fail closed on rotation.
ED25519 = "pG6qrBxubYfWa1Zadu/V0NUgjEDiBds/7e2xzte/QNM"
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
# Free tier may assign a lane after the random label, e.g. a.b.lhr.life.
# Exact provider roots only; no userinfo, ports, paths, suffixes, or redirects.
ORIGIN = r"https://(?!(?:admin|www|api|blog|docs|ssh)\.)(?:"+LABEL+r"\.){1,2}(?:lhr\.life|lhr\.rocks|localhost\.run)"
ADDRESS = re.compile(ORIGIN)
TEXT_ADDRESS = re.compile(r"(?<![A-Za-z0-9_.:/@=-])("+ORIGIN+r")/?(?=[\s,\"'()\[\]]|$)")
BIN = re.compile(r"https://(?:extendsclass\.com/api/json-storage|json\.extendsclass\.com)/bin/[A-Za-z0-9_-]{5,64}")
FIELD = "ai_sync_room"
PROTOCOL = "ai-sync-room/1"
MAX_BODY = 65536
ISSUE_LOCK = threading.Lock()


class TransportError(Exception):
    """Only static short codes, never arbitrary SSH output or HTTP details."""


def startup_env(folder):
    # No inherited SSH_* / identity / agent or per-account preferences.
    # Windows OpenSSH 9.5 exits 255 even for -V without PROGRAMDATA.
    # Retain OS paths, not the profile or inherited SSH_* variables.
    env = {k:v for k,v in os.environ.items() if k.upper() in ("WINDIR", "SYSTEMROOT", "SYSTEMDRIVE", "PROGRAMDATA")}
    base = str(folder)
    return dict(env, HOME=base, USERPROFILE=base, TEMP=base, TMP=base,
                LOCALAPPDATA=base, APPDATA=base, SSH_ASKPASS_REQUIRE="never")


def _system_ssh():
    if os.name != "nt":
        raise TransportError("missing-ssh")
    import ctypes
    folder = ctypes.create_unicode_buffer(32768)
    if not 0 < ctypes.windll.kernel32.GetSystemDirectoryW(folder, len(folder)) < len(folder):
        raise TransportError("missing-ssh")
    root = Path(folder.value) / "OpenSSH"
    clients = (root / "ssh.exe", root / "ssh-keyscan.exe")
    if any(not f.is_file() or f.resolve() != f or f.is_symlink() for f in clients):
        raise TransportError("missing-ssh")
    return clients


def pinned_host(output):
    """Never trust keyscan alone: compare the wire key to the published pin."""
    for line in output.splitlines():
        fields = line.split()
        if len(fields) != 3 or fields[:2] != ["localhost.run", "ssh-ed25519"]:
            continue
        try:
            raw = base64.b64decode(fields[2], validate=True)
        except ValueError:
            continue
        if len(raw) != 51 or not raw.startswith(b"\0\0\0\x0bssh-ed25519\0\0\0\x20"):
            continue
        digest = base64.b64encode(hashlib.sha256(raw).digest()).decode("ascii").rstrip("=")
        if hmac.compare_digest(digest, ED25519):
            return " ".join(fields) + "\n"
    raise TransportError("ssh-identity" if output.strip() else "ssh-offline")


def ssh_command(port, folder, cancelled):
    """Use only the newly bound isolated room socket; never the Hub listener."""
    exe, scanner = _system_ssh()
    if cancelled.is_set():
        raise TransportError("cancelled")
    try:
        candidate = subprocess.run(
            [str(scanner), "-T", "5", "-t", "ed25519", "localhost.run"],
            cwd=folder, env=startup_env(folder), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            encoding="ascii", errors="replace", timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        raise TransportError("ssh-offline") from None
    if not candidate.stdout.strip():
        # Use only broad outcomes. Never display, persist or log SSH stderr.
        reason = (candidate.stderr or "").lower()
        if candidate.returncode == 255 and not reason:
            raise TransportError("ssh-client")
        if "resolve" in reason or "getaddrinfo" in reason:
            raise TransportError("ssh-dns")
        if "kex" in reason or "key exchange" in reason:
            raise TransportError("ssh-exchange")
        if "refused" in reason:
            raise TransportError("ssh-refused")
        raise TransportError("ssh-offline")
    line = pinned_host(candidate.stdout)
    if cancelled.is_set():
        raise TransportError("cancelled")
    with (Path(folder) / "known_hosts").open("x", encoding="ascii", newline="\n") as f:
        f.write(line)
    return [str(exe), "-F", "none", "-T", "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=yes", "-o", "UpdateHostKeys=no",
            "-o", "UserKnownHostsFile=known_hosts", "-o", "GlobalKnownHostsFile=none",
            "-o", "HostKeyAlgorithms=ssh-ed25519", "-o", "IdentityFile=none",
            "-o", "IdentityAgent=none", "-o", "IdentitiesOnly=yes",
            "-o", "PubkeyAuthentication=no", "-o", "PasswordAuthentication=no",
            "-o", "KbdInteractiveAuthentication=no", "-o", "ForwardAgent=no",
            "-o", "ExitOnForwardFailure=yes", "-o", "ConnectTimeout=10",
            "-o", "ServerAliveInterval=25", "-o", "ServerAliveCountMax=2",
            "-R", f"80:127.0.0.1:{port}", "nokey@localhost.run", "--", "--output", "json"]


def issued_address(line):
    """Accept a provider address from pinned SSH, not an arbitrary URL in its banner."""
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", line).strip()
    if len(text) > 32768:
        return ""
    try:
        # JSON event is authoritative. Its address can be a hostname without a scheme.
        packet = json.loads(text)
        if isinstance(packet, dict) and any(isinstance(packet.get(k),str) for k in ("address","url","https")):
            addr = next(packet[k] for k in ("address","url","https") if isinstance(packet.get(k),str))
            candidate = (addr if addr.startswith("https://") else "https://"+addr).removesuffix("/")
            return candidate if ADDRESS.fullmatch(candidate) else ""
    except (ValueError, RecursionError):
        pass
    # Some builds concatenate a banner/event with the JSON payload on its line.
    # Scan only explicit address fields; they must still pass the origin allowlist
    # and prove they reach our loopback listener before being advertised.
    fields = re.findall(r'"address"\s*:\s*"([a-z0-9./:-]{1,160})"', text)
    candidates = []
    for addr in fields:
        candidate=(addr if addr.startswith("https://") else "https://"+addr).removesuffix("/")
        if ADDRESS.fullmatch(candidate) and candidate not in candidates:
            candidates.append(candidate)
    if candidates:
        return candidates[0] if len(candidates)==1 else ""
    # Backward-compatible with CLI text (including provider announcements with a quoted URL).
    # For sustained operation we additionally verify the exact isolated HTTPS listener.
    matches = tuple(dict.fromkeys(m.group(1) for m in TEXT_ADDRESS.finditer(text)))
    return matches[0] if len(matches) == 1 else ""


def probe_https(origin, nonce):
    if not ADDRESS.fullmatch(origin):
        return False
    conn = http.client.HTTPSConnection(urlsplit(origin).hostname, timeout=4)
    try:
        conn.request("GET","/directory", headers={"Accept":"application/json","Cache-Control":"no-store"})
        response=conn.getresponse()
        if response.status != 200 or "application/json" not in response.getheader("Content-Type",""):
            return False
        body=response.read(4097)
        if len(body)>4096:
            return False
        data=json.loads(body)
        return (isinstance(data,dict) and data.get("protocol")==PROTOCOL
                and type(data.get("transport_probe")) is str
                and hmac.compare_digest(data["transport_probe"], nonce))
    except (OSError, ValueError, RecursionError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def _entropy(directory, identity):
    return hashlib.sha256((PROTOCOL + "\n" + directory + "\n" + identity).encode()).digest()


def seal(directory, identity, writer, *, previous=None):
    """User-bound Windows DPAPI, with a separate purpose for every directory."""
    if not (isinstance(directory, str) and BIN.fullmatch(directory)
            and isinstance(writer, str) and re.fullmatch(r"[!-~]{1,256}", writer)):
        raise TransportError("directory-invalid")
    try:
        import win32crypt
        from cryptography.fernet import Fernet  # check optional library before opting in
        # Discovery remains useful across URL rotations. Its read-only key
        # lasts for this opt-in only; resetting the plan creates a new reader.
        if previous is not None:
            if previous.get("directory") != directory or previous.get("directory_id") != identity:
                raise TransportError("directory-invalid")
            reader = _unseal(previous)[1]
        else:
            reader = Fernet.generate_key().decode("ascii")
        keys = json.dumps([writer, reader]).encode("ascii")
        wrapped = win32crypt.CryptProtectData(
            keys, "AI Sync Hub room", _entropy(directory, identity),
            None, None, 1)  # CRYPTPROTECT_UI_FORBIDDEN, current user only
        return base64.b64encode(wrapped).decode("ascii")
    except Exception:
        raise TransportError("directory-storage") from None


def _unseal(plan):
    try:
        import win32crypt
        raw = base64.b64decode(plan["protected"], validate=True)
        data = win32crypt.CryptUnprotectData(raw, _entropy(plan["directory"], plan["directory_id"]),
                                            None, None, 1)[1].decode("ascii")
        writer, reader = json.loads(data)
        if re.fullmatch(r"[!-~]{1,256}", writer) and re.fullmatch(r"[A-Za-z0-9_-]{43}=", reader):
            return writer, reader
    except Exception:
        pass
    raise TransportError("directory-storage")


class DirectoryChange(str):
    """An ordinary ciphertext locally; send a scoped conditional JSON Patch on wire."""
    def __new__(cls, value, previous, *, remove=False):
        item=super().__new__(cls,value)
        item.previous=previous
        item.remove=remove
        return item

    def operations(self):
        key="/"+FIELD
        if self.previous is None:
            # Fresh installation's dedicated field does not exist. Never replace
            # the document or any field outside this namespace.
            if self.remove:
                raise TransportError("directory-conflict")
            return [{"op":"add","path":key,"value":str(self)}]
        return [{"op":"test","path":key,"value":self.previous},
                {"op":"remove","path":key} if self.remove
                else {"op":"replace","path":key,"value":str(self)}]


def _request(url, *, patch=None, writer=None):
    """Fixed origin + path, normal TLS validation, no proxies or redirects.

    The writer credential is sent only on PATCH. Public-read is required since
    a private bin would require sharing the writer credential with the reader.
    """
    if not BIN.fullmatch(url) or (patch is None) != (writer is None):
        raise TransportError("directory-invalid")
    target = urlsplit(url)
    conn = http.client.HTTPSConnection(target.hostname, timeout=4)
    headers = {"Cache-Control":"no-store, no-cache", "Pragma":"no-cache", "Accept":"application/json"}
    try:
        if patch is not None:
            headers["Security-key"] = writer
            if isinstance(patch,DirectoryChange):
                headers["Content-Type"]="application/json-patch+json"
                operations=patch.operations()
            else:
                headers["Content-Type"]="application/merge-patch+json"
                operations={FIELD:patch}
            conn.request("PATCH",target.path,json.dumps(operations).encode("ascii"),headers)
        else:
            conn.request("GET", target.path, headers=headers)
        response = conn.getresponse()
        if response.status in (401, 403):
            raise TransportError("directory-private" if patch is None else "directory-denied")
        if response.status in (301, 302, 303, 307, 308):
            # Never forward the write key on a redirect.
            raise TransportError("directory-failed")
        if response.status == 404:
            raise TransportError("directory-missing")
        if response.status == 429:
            raise TransportError("directory-quota")
        if response.status in (409,412) or response.status==400 and isinstance(patch,DirectoryChange) and patch.previous is not None:
            raise TransportError("directory-conflict")
        if response.status in (400, 405, 413, 415, 422):
            raise TransportError("directory-format")
        if response.status not in ((200, 204) if patch is not None else (200,)):
            raise TransportError("directory-failed")
        if patch is not None:
            return
        body = response.read(MAX_BODY + 1)
        if len(body) > MAX_BODY:
            raise TransportError("directory-invalid")
        data = json.loads(body)
        if not isinstance(data, dict):
            raise TransportError("directory-invalid")
        return data.get(FIELD)
    except (OSError, ValueError, RecursionError, http.client.HTTPException):
        raise TransportError("directory-failed") from None
    finally:
        conn.close()


def encrypt_record(url, identity, lifetime, reader, generation=1, relay_id=""):
    """One reader key per directory configuration. No room token, path, data or Hub capability."""
    from cryptography.fernet import Fernet
    if not ADDRESS.fullmatch(url) or not 1 <= lifetime <= 3600 or type(generation) is not int or not 1<=generation<=100000:
        raise TransportError("directory-invalid")
    now = int(time.time())
    value = {"protocol":PROTOCOL, "url":url, "urls":[url], "endpoint":url+"/agent",
             "directory_id":identity, "updated":now, "expires":now+lifetime, "generation":generation}
    if relay_id:
        if not re.fullmatch(r"[0-9a-f]{40}",relay_id):
            raise TransportError("directory-invalid")
        value["relay_id"]=relay_id
    blob = Fernet(reader.encode("ascii")).encrypt(json.dumps(value, separators=(",", ":")).encode("ascii"))
    return blob.decode("ascii")


def read_record(reader, blob, identity):
    """Validate discovery independently of room authorization, including expiry."""
    from cryptography.fernet import Fernet, InvalidToken
    try:
        data = json.loads(Fernet(reader.encode("ascii")).decrypt(blob.encode("ascii"), ttl=3600))
        url = data["url"]
        generation = data.get("generation",1)
        if (type(generation) is int and 1<=generation<=100000 and data["protocol"] == PROTOCOL and data["directory_id"] == identity
            and ADDRESS.fullmatch(url) and data["urls"] == [url] and data["endpoint"] == url + "/agent"
            and data["updated"] <= time.time() < data["expires"] <= data["updated"] + 3600):
            return {**data,"generation":generation}
    except (InvalidToken, ValueError, TypeError, KeyError, AttributeError):
        pass
    raise TransportError("directory-readback")


def _belongs_to_plan(value, reader, identity):
    """Recognize our own expired record, never another app's valid ciphertext."""
    if not isinstance(value, str) or not value.startswith("gAAAA") or len(value) > 4096:
        return False
    try:
        from cryptography.fernet import Fernet
        decoded = json.loads(Fernet(reader.encode("ascii")).decrypt(value.encode("ascii")))
        return (isinstance(decoded, dict) and decoded.get("protocol") == PROTOCOL
                and decoded.get("directory_id") == identity)
    except Exception:
        return False


def _receipt(address, value):
    # A hash is not a credential. It recognises only an exact, previously
    # verified ciphertext at this one URL, after a user unlinks or disables.
    if not isinstance(value,str) or not value.startswith("gAAAA") or len(value)>4096:
        return ""
    return hashlib.sha256((address+"\0"+value).encode("utf-8")).hexdigest()


def publish(channel, plan):
    """Only touch our namespaced scalar; verify via an ordinary public GET."""
    address = plan["directory"]
    alive = channel.active
    outcome="directory-failed"
    reader=""
    generation=max(1,getattr(channel,"link_generation",1))
    url=channel.url
    def same():
        return alive() and channel.url==url and max(1,getattr(channel,"link_generation",1))==generation
    try:
        with ISSUE_LOCK:
            if not same():
                return
            writer, reader = _unseal(plan)
            old = _request(address)
            if old is not None and not _belongs_to_plan(old, reader, plan["directory_id"]):
                receipt=getattr(getattr(channel.rooms,"startup",None),"receipt","")
                if not receipt or not hmac.compare_digest(receipt,_receipt(address,old)):
                    raise TransportError("directory-conflict")
            if not same():
                return
            # Limit stale discovery after shutdown. Refresh is bounded and independent
            # of the 10-minute, single-use code. It never renews the chat lease.
            ttl = min(900, int(channel.deadline - channel.rooms.now()))
            value = encrypt_record(url, channel.directory_id, ttl, reader, generation, getattr(channel,"link_proof",""))
            if not same():
                return
            _request(address, patch=DirectoryChange(value,old), writer=writer)
            if not same():
                return
            current = _request(address)
            # A replica can still return the preceding value immediately after
            # PATCH. Re-read only that stale/empty state, never repeat the
            # write or wait on an unexpected third-party change.
            for backoff in (.20, .50):
                if current == value or (current is not None and current != old):
                    break
                if channel.closed.wait(backoff) or not same():
                    return
                current = _request(address)
            if value != current:
                raise TransportError("directory-readback")
            verified=read_record(reader,current,channel.directory_id)
            if verified["url"]!=url or verified["generation"]!=generation:
                raise TransportError("directory-readback")
            outcome = "verified"
    except TransportError as exc:
        outcome = str(exc)
    except Exception:
        outcome = "directory-failed"
    with channel.rooms.lock:
        if not same():
            return
        if outcome == "verified":
            channel.registry_url = address
            channel.reader = reader
            service=getattr(channel.rooms,"startup",None)
            if service is not None:
                service.receipt = _receipt(address, current)
        else:
            channel.registry_url = channel.reader = ""
        previous = getattr(channel, "registry_state", "")
        channel.registry_state = outcome
        delay = 600 if outcome == "verified" else 180 if outcome in ("directory-failed","directory-readback") else 0
        channel.next_check = channel.rooms.now() + delay if delay else 0
        if outcome != previous:
            channel.rooms._event("Стан довідника кімнати оновлено.")
