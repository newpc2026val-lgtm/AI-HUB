"""Single-instance activation and exclusive loopback ownership for the desktop app.

No port probes with authentication material, no system-wide process search or
termination.  The process holding the profile lock also owns the activation pipe
and the socket given to Uvicorn, from startup until shutdown.
"""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import re
import socket
import threading
import time

from PySide6.QtCore import QLockFile
from PySide6.QtNetwork import QLocalServer, QLocalSocket

DEFAULT_PORT = 50165


def valid_port(raw):
    port = int(raw)
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("Порт має бути в діапазоні 1–65535.")
    return port


def valid_profile(raw):
    if raw and not re.fullmatch(r"[\w-][\w.-]{0,63}", raw):
        raise argparse.ArgumentTypeError("Недопустиме ім’я профілю.")
    if raw.endswith("."):
        raise argparse.ArgumentTypeError("Ім’я профілю не може закінчуватися крапкою.")
    return raw


def instance_id(root, profile):
    """Two ports must never give concurrent writers access to the same profile."""
    canonical = os.path.normcase(os.path.realpath(root))
    identity = canonical + "\x00" + os.path.normcase(valid_profile(profile))
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32]


def instance_scope(root, profile):
    """All public installs for this user share the same per-profile writer gate."""
    from hub_data_locations import is_public_install, UserLocations
    if is_public_install(root):
        locations = UserLocations.discover(install_dir=root)
        locations.ensure_layout()
        return instance_id(locations.private, profile), locations.locks
    return instance_id(root, profile), Path(root) / "_system" / "data" / "locks"


class InstanceGate:
    """One writer per installation/profile; a second click only requests focus."""

    def __init__(self, root, profile):
        key, locks = instance_scope(root, profile)
        locks.mkdir(parents=True, exist_ok=True)
        self.lock = QLockFile(str(locks / f"{key}.lock"))
        self.lock.setStaleLockTime(0)  # Age alone never invalidates a live owner.
        self.name = "ai-sync-hub-" + key
        self.listener = QLocalServer()
        self.listener.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.listener.newConnection.connect(self._accept)
        self.activate = None
        self.pending = False

    def claim(self, wait=3.0):
        deadline = time.monotonic() + wait
        while not self.lock.tryLock(0):
            if self.lock.error() != QLockFile.LockError.LockFailedError:
                raise RuntimeError("Не вдалося створити блокування профілю AI Sync Hub.")
            # Another process may have taken the lock but not yet opened its pipe.
            client = QLocalSocket()
            client.connectToServer(self.name)
            if client.waitForConnected(120):
                # This pipe has exactly one operation: show the existing window.
                # Keep the connection alive for the owner, even during startup.
                client.waitForReadyRead(2000)
                client.disconnectFromServer()
                return False
            if time.monotonic() >= deadline:
                raise RuntimeError("Цей профіль AI Sync Hub уже запускається або завершує роботу. Спробуйте ще раз.")
            time.sleep(0.05)
        if os.name != "nt":
            # Unix-domain sockets can outlive a crash. Only the lock owner may unlink.
            QLocalServer.removeServer(self.name)
        if not self.listener.listen(self.name):
            self.lock.unlock()
            raise RuntimeError("Не вдалося відкрити локальний канал активації AI Sync Hub.")
        return True

    def _accept(self):
        while self.listener.hasPendingConnections():
            conn = self.listener.nextPendingConnection()
            if conn is not None:
                conn.write(b"ok\n")
                conn.flush()
                conn.disconnectFromServer()
                conn.deleteLater()
        if self.activate:
            self.activate()
        else:
            self.pending = True

    def on_ready(self, fn):
        self.activate = fn
        if self.pending:
            self.pending = False
            fn()

    def close(self):
        self.activate = None
        self.listener.close()
        if self.lock.isLocked():
            self.lock.unlock()


def reserve_loopback(port):
    """Bind before touching profile data; hand this same socket to Uvicorn."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", valid_port(port)))
        sock.listen(socket.SOMAXCONN)
        sock.setblocking(False)
        return sock
    except OSError as exc:
        sock.close()
        raise RuntimeError(
            f"Не вдалося відкрити 127.0.0.1:{port}. Порт зайнятий або недоступний. "
            "Закрийте іншу програму самостійно або вкажіть інший порт через --port."
        ) from exc
    except Exception:
        sock.close()
        raise


class ApiRunner:
    """Run a bounded, supervised Uvicorn thread with an already bound socket."""

    def __init__(self, server, sock):
        self.server = server
        self.sock = sock
        self.done = threading.Event()
        self.error = None
        self.thread = threading.Thread(target=self._serve, name="hub-api", daemon=True)
        self.server.config.timeout_graceful_shutdown = 3

    def _serve(self):
        try:
            self.server.run(sockets=[self.sock])
        except (Exception, SystemExit) as exc:
            self.error = exc
        finally:
            self.done.set()

    def start(self, timeout=15.0):
        deadline = time.monotonic() + timeout
        self.thread.start()
        while not self.server.started:
            if self.done.wait(0.020):
                raise RuntimeError("Не вдалося запустити локальний API AI Sync Hub.") from self.error
            if time.monotonic() >= deadline:
                self.server.should_exit = True
                raise RuntimeError("Локальний API не запустився вчасно.")

    def stop(self):
        self.server.should_exit = True
        if self.thread.ident is not None:
            self.thread.join(timeout=5)
        return not self.thread.is_alive()
