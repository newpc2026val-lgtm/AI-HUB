"""Exercise the actual Windows EXE. No desktop capture or real module data."""
import json
import sys
import hashlib
import subprocess
import time
import tempfile
import shutil
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BIN=ROOT/"bin"
profiles=[json.loads((ROOT/"desktop"/name).read_text()) for name in ("runtime.lock.json","runtime-public.lock.json")]
assert all(len(pins)==23 for pins in profiles)
actual={name:hashlib.sha256((BIN/name).read_bytes()).hexdigest() for name in profiles[0]}
assert any(pins==actual for pins in profiles),"Installed runtime is not one of the reviewed complete pin sets"
pins=actual
assert Path(sys.executable).resolve().parent==BIN
assert all(Path(p).resolve().is_relative_to(BIN) for p in sys.path)
print("Private CPython, %d pinned runtime files OK"%len(pins),flush=True)
sandbox=Path(tempfile.mkdtemp(prefix="session-window-",dir=ROOT/"tests"))
session=sandbox.name[8:]
try:
    proc=subprocess.run([str(BIN/"AI Sync Hub Core.exe"),"--smoke",session],
                        cwd=ROOT,capture_output=True,text=True,timeout=65)
    print(proc.stdout,proc.stderr,flush=True)
    assert proc.returncode==0, proc.returncode
    assert "SMOKE COMPACT" in proc.stdout and "SMOKE RESTORE" in proc.stdout
    assert "SMOKE PASS" in proc.stdout and "Host exit 0" in proc.stdout and "READY" in proc.stdout
    state=json.loads((sandbox/"runtime/state.json").read_bytes())
    assert state["values"]=={"demo.pulse":1}
    assert state["modules"]["demo.pulse"]["enabled"] is False
    assert state["modules"]["demo.pulse"]["version"]=="1.0.0"
    assert "Listener closed" in proc.stdout
finally:
    assert sandbox.resolve().parent==(ROOT/"tests").resolve() and sandbox.name.startswith("session-window-")
    for _ in range(40):
        try:
            shutil.rmtree(sandbox)
            break
        except PermissionError:
            time.sleep(.25)
    assert not sandbox.exists(), "Synthetic WebView2 folder still in use"
print("Windows UI lifecycle, host shutdown and profile release OK")

