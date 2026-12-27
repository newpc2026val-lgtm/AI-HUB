"""Compatibility endpoint for static native help. No screen capture or interactive input."""
from pathlib import Path
import hashlib,threading
CMDS=()
KEYS=()
LOCK=threading.RLock()
VERIFIED_NATIVE={}
def verified_native(cli):
 import wb_cli
 if not wb_cli.public_host():raise RuntimeError("Installed public Hub required")
 exe=wb_cli._sdk_launcher(cli)
 if exe is None:raise RuntimeError("Qualified standalone CLI required")
 exe=Path(exe);loc=wb_cli._public_context()[0]
 stamp=wb_cli._file_identity(exe,loc)
 if not exe.is_absolute() or exe.resolve()!=exe or not stamp:raise RuntimeError("CLI identity unavailable")
 with LOCK:
  if VERIFIED_NATIVE.get(str(exe))!=stamp:
   if exe.stat().st_size!=196594688:raise RuntimeError("Native CLI version not qualified")
   with exe.open("rb") as f:digest=hashlib.file_digest(f,"sha256").hexdigest()
   if digest!="21d2fb553888440679dd04e12d08d5c0732113376a1c611f943d49d98e4cb8fb" or wb_cli._file_identity(exe,loc)!=stamp:raise RuntimeError("Native CLI version not qualified")
   VERIFIED_NATIVE[str(exe)]=stamp
 return exe
def close_all():
 # There is deliberately no persistent console, screen buffer, process or owner.
 pass
def run(body):
 if type(body) is not dict or set(body)!={"op","confirm"} or body["op"]!="start" or body["confirm"] is not True:raise ValueError("Interactive terminal is manual only")
 import wb_cli
 try:
  help_text=wb_cli.official_reference("main")
 except wb_cli.WbCliError as exc:raise RuntimeError("Official reference unavailable") from exc
 return {"ok":True,"alive":False,"lines":help_text.splitlines()[:42],"commands":[],"keys":[],"notice":"manual-navigation","mode":"reference-only"}
