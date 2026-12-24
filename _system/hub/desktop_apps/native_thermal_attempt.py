"""One physical sensor-consent attempt per running Hub. Never touches hardware."""
from threading import Lock

_used=False
_lock=Lock()

def available():
    with _lock:
        return not _used

def reserve():
    """Only the checked GUI handoff may consume this process-local latch."""
    global _used
    with _lock:
        if _used:return False
        _used=True
        return True
