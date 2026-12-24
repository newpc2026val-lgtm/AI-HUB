"""Assemble a pinned, relocatable Windows runtime using only local source files."""
from pathlib import Path
import hashlib
import json
import os
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "bin"
SOURCE = Path(sys.base_prefix)
PUBLIC = sys.argv[1:2] == ["--public"]
if PUBLIC: sys.argv.pop(1)
LOCK = ROOT / "desktop" / ("runtime-public.lock.json" if PUBLIC else "runtime.lock.json")
LOADER = "462b36fd1be6ca9f7563466a89e57c41ef4a4def3e0a84fa885d203aea4a3aaf"
if sys.version_info[:3] != (3,11,15) or sys.maxsize < 2**32 or not sys.flags.no_site:
    raise SystemExit("Use x64 CPython 3.11.15 with -I -S -B")

def sha(data):
    return hashlib.sha256(data).hexdigest()

def files():
    for name in ["LICENSE.txt","python.exe","python311.dll","python3.dll","vcruntime140.dll","vcruntime140_1.dll"]:
        yield name, (SOURCE/name).read_bytes()
    for name in ["_bz2.pyd","_lzma.pyd","_hashlib.pyd","_ssl.pyd","_socket.pyd","_queue.pyd",
                 "_overlapped.pyd","_multiprocessing.pyd","_decimal.pyd","select.pyd","unicodedata.pyd",
                 "libcrypto-3-x64.dll","libssl-3-x64.dll","pyexpat.pyd"]:
        yield name, (SOURCE/"DLLs"/name).read_bytes()
    yield "python311._pth", b"python311.zip\r\n.\r\n"
    import io
    data = io.BytesIO()
    lib = SOURCE / "Lib"
    excluded = {"site-packages","__pycache__","test","tests","tkinter","turtledemo","ensurepip",
                "venv","idlelib","lib2to3","distutils","pydoc_data"}
    # Walk only the standard library. Avoid enumerating installed packages.
    with zipfile.ZipFile(data,"w") as z:
        for folder, dirs, names in os.walk(lib):
            dirs[:] = sorted(set(dirs)-excluded)
            for name in sorted(names):
                if not name.endswith(".py"):
                    continue
                path = Path(folder)/name
                z.writestr(zipfile.ZipInfo(path.relative_to(lib).as_posix()),path.read_bytes())
    yield "python311.zip",data.getvalue()
    path = Path(sys.argv[1]) if len(sys.argv)>1 else BIN/"WebView2Loader.dll"
    dll = path.read_bytes()
    if sha(dll) != LOADER:
        raise SystemExit("Unexpected Microsoft WebView2 loader")
    yield "WebView2Loader.dll",dll

parts = dict(files())
inventory = {k:sha(v) for k,v in parts.items()}
if LOCK.exists():
    if json.loads(LOCK.read_text()) != inventory:
        raise SystemExit("Input does not match the pinned runtime")
else:
    raise SystemExit("Required pinned runtime lock missing; never generate a trust root at build time")
BIN.mkdir(exist_ok=True)
for name,data in parts.items():
    path = BIN/name
    if path.exists():
        if sha(path.read_bytes()) != inventory[name]:
            raise SystemExit("Refusing to replace " + name)
        continue
    with path.open("xb") as f:
        f.write(data)
print("Runtime matches",len(parts),"pinned files")

