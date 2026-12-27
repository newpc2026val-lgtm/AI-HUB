"""Internal print-mode child launch gate. Parent assigns a kill-on-close Windows job before sending input."""
from pathlib import Path
import json,os,re,subprocess,sys
def main():
 if os.name!="nt" or len(sys.argv)!=2:return 2
 exe=Path(sys.argv[1])
 if not exe.is_absolute() or exe.name.lower() not in ("codebuddy.exe","node.exe") or exe.is_symlink() or not exe.is_file():return 2
 raw=sys.stdin.buffer.readline(720000)
 if not (raw.endswith(b"\n") and len(raw)<720000):return 2
 body=json.loads(raw)
 if type(body) is not dict or set(body)!={"args"} or type(body["args"]) is not list:return 2
 a=body["args"]
 if not (3<=len(a)<=110 and all(type(s) is str and "\0" not in s for s in a) and a[-3:-1]==["-p","--"]):return 2
 if exe.name.lower()=="node.exe":
  e=Path(a[0])
  if not e.is_absolute() or e.name not in ("codebuddy","cli.js","index.js") or e.is_symlink() or not e.is_file():return 2
 # Only Hub's normal, prevalidated session dispatch. Never a shell, service, silent
 # permission bypass, remote-control worker, arbitrary plugin command, or arbitrary CLI mode.
 opts=a[(1 if exe.name.lower()=="node.exe" else 0):-3]
 if any(x in opts for x in ("-y","--dangerously-skip-permissions","--exec","--bg","--background","--serve","--acp","--remote-control","--plugin-dir","--mcp-config","--header","-H","--system-prompt-file","--worktree")):return 2
 if "--permission-mode" not in opts or opts[opts.index("--permission-mode")+1] not in ("default","plan"):return 2
 proc=subprocess.Popen([str(exe),*a],stdin=subprocess.DEVNULL,stdout=sys.stdout.buffer,stderr=sys.stderr.buffer,shell=False,creationflags=subprocess.CREATE_NO_WINDOW)
 return proc.wait()
if __name__=="__main__":
 try:sys.exit(main())
 except Exception:sys.exit(3)

