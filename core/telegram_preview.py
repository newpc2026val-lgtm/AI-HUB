"""Host-owned static Telegram preview. No network, bot credentials or real chats."""
from core.registry import ROOT, bounded
ASSETS={"host.mjs":"text/javascript; charset=utf-8","telegram.css":"text/css; charset=utf-8"}
PREFIX="/telegram-preview/"
def asset(path):
    if type(path) is not str or not path.startswith(PREFIX): return None
    name=path[len(PREFIX):]
    if name not in ASSETS: return None
    try:return bounded(ROOT/"core"/"views"/"telegram_preview"/name, 64*1024),ASSETS[name]
    except (ValueError,OSError):return None
