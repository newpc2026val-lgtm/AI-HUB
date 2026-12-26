"""Public core capability boundary. No optional module imports or external I/O."""
import re
import threading


def public(hub):
    return bool(getattr(getattr(hub, "paths", None), "public_install", False))


def native_enabled(hub, mid):
    if not public(hub):
        return True
    registry = getattr(hub, "module_registry", None)
    if not registry or not getattr(registry, "public_install", False):
        return False
    if not (getattr(hub, "module_requested", {}).get(mid) and
            getattr(hub, "module_at_start", {}).get(mid)):
        return False
    try:
        return bool(registry.enabled(mid))
    except (OSError, ValueError, RuntimeError):
        return False


class ModuleUnavailable(RuntimeError):
    pass


class DisabledBridge:
    """Disconnected core compatibility facade; never connects, loads or queues."""
    def __init__(self, port=None):
        self._local_port = port if type(port) is int and 0 < port <= 65535 else None
        self.lock = threading.RLock()
        self.listeners = []
        self.settings = {}
        self.arena = {}
        self.folders = []
        self.files = {}
        self.tabs = []
        self.steps = {}
        self.commands = []
        self.delivery = {}
        self.deletions = {}
        self.results = {}

    def public_base(self):
        # Compatibility for the core's locally generated helper. This is only
        # the bound loopback API, never a tunnel, extension or public address.
        return f"http://127.0.0.1:{self._local_port}" if self._local_port else ""

    def status(self):
        return {"connected": False, "available": False, "installed": False,
                "state": "module-disabled", "last_sync_ago": None, "version": "",
                "expected": "", "tabs": 0, "working": 0, "errors": [],
                "queued": 0, "dead": 0, "pending_deletions": 0, "deletion_errors": []}

    def view(self):
        return {"arena": {}, "folders": [], "files": {}, "installed": False}

    def command(self, *args, **kwargs):
        raise ModuleUnavailable("Browser bridge module is not installed")

    def rec(self, *args, **kwargs):
        return None

    def _save(self):
        # Public facade never persists optional bridge state.
        return None


class DisabledSide:
    def __init__(self):
        self.items = {}
    def for_chat(self, cid):
        return []
    def delete_for_chat(self, cid):
        return None


class RoomProtocol:
    # Security header names remain reserved even without the optional server.
    BASE = "/api/v5/rooms"
    PEER = BASE + "/agent"
    ROOM_HEADERS = ("x-room-invite", "x-room-session")
    NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache",
                "Referrer-Policy": "no-referrer"}


def disabled_route(hub, path, method):
    """Do not let stale UI/extension requests reach retired optional handlers.

    These legacy integrations do not yet have trusted public-module adapters.
    They stay unavailable even if an untrusted module manifest marks itself
    installed. Dedicated verified loaders may later expose new endpoints.
    """
    if not public(hub):
        return False
    if method == "GET" and path == "/api/v5/bridge":
        return False  # disconnected status only
    denied = ("/api/v5/rooms", "/api/ext2", "/api/v5/arena", "/api/v5/crew",
              "/api/team", "/api/v5/bridge", "/api/v5/vision", "/api/v5/tests",
              "/api/v5/side", "/api/v5/agent/arena", "/api/v5/agent/arena-archive",
              "/api/v5/agent/test", "/api/v5/agent/search", "/api/v5/launch/side",
              "/api/v5/invite/quick", "/api/v5/models/refresh",
              "/api/v5/models/judge", "/api/v5/models/settings",
              "/api/v5/security/invite", "/api/wb/connectors/open-workbuddy",
              "/api/wb/connectors/open-console")
    if any(path == p or path.startswith(p + "/") for p in denied):
        return True
    if path.startswith("/api/v5/providers/"):
        return True  # older browser providers, not official CodeBuddy CLI APIs
    if re.match(r"^/api/(?:v5/)?chats/[^/]+/(?:arena|side|primary|invite)(?:/|$)", path):
        return True
    if re.match(r"^/api/v5/chats/[^/]+/connectors/(?:open-site|toggle)(?:/|$)", path):
        return True
    if path == "/api/wb/gateway/check" and not native_enabled(hub, "hub.mistralember"):
        return True
    if (path == "/api/v5/model-checks" or path.startswith("/api/v5/model-checks/") or
            path == "/api/v5/dubias" or path.startswith("/api/v5/dubias/")):
        # A real model similarity package needs its own verified backend adapter.
        return True
    return False
