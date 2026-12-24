"""Private native profile state. Never exported by Flask, local tunnel, or WebChannel."""
import os, json, stat, tempfile
from pathlib import Path

def checked(path):
    p=Path(path).absolute()
    for node in [p,*p.parents]:
        try: attrs=node.lstat().st_file_attributes
        except FileNotFoundError: continue
        if attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT: raise ValueError("unsafe-profile")
    return p

class Vault:
    def __init__(self,directory):
        self.path=checked(Path(directory)/"telegram-moderation"/"state.dpapi")
    def load(self):
        import win32crypt
        p=checked(self.path)
        if not p.exists():return {}
        if p.stat().st_size>160000:raise ValueError("vault")
        val=win32crypt.CryptUnprotectData(p.read_bytes(),b"Hub/Telegram/1",None,None,1)[1]
        result=json.loads(val)
        if not isinstance(result,dict): raise ValueError("vault")
        return result
    def save(self,data):
        import win32crypt
        p=checked(self.path)
        b=json.dumps(data,ensure_ascii=False,separators=(",",":")).encode()
        if len(b)>120000:raise ValueError("vault-size")
        sealed=win32crypt.CryptProtectData(b,"Hub Telegram",b"Hub/Telegram/1",None,None,1)
        p.parent.mkdir(parents=True,exist_ok=True);checked(p.parent)
        fd,tmp=tempfile.mkstemp(dir=p.parent,prefix=".new-")
        try:
            with os.fdopen(fd,"wb") as f:f.write(sealed);f.flush();os.fsync(f.fileno())
            os.replace(tmp,p)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
