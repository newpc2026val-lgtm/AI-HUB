"""Small, owned Markdown vault. Opening a tab does not create any files."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import os, re, stat, uuid, hashlib
from .engine import Problem, clean, SECRET

MARKER=b'<!-- AI Sync Hub: Compass v1 -->\n'
BLOCK=re.compile(r'[\x00-\x1f\\/:*?"<>|#\[\]^{}%]|[ .]$')
LIMIT=180
MAX=48*1024

@dataclass(frozen=True)
class Note:
    title:str
    content:str
    rev:str

def valid(raw):
    name=clean(raw,64)
    if (name.startswith('.') or name.startswith('~') or BLOCK.search(name) or
        SECRET.search(name) or name.casefold().endswith('.md') or getattr(os.path,'isreserved',lambda s:Path(s).is_reserved())(name+'.md') or name in ('.','..')):
        raise Problem('name')
    return name

def _ordinary(p,directory=False):
    s=p.lstat()
    if (getattr(s,'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT or p.is_symlink()
        or (not directory and (s.st_nlink!=1 or not stat.S_ISREG(s.st_mode)))
        or (directory and not stat.S_ISDIR(s.st_mode))):
        raise Problem('unsafe')

def links(notes):
    by={n.title.casefold():n.title for n in notes}
    edges=set()
    for note in notes:
        for k in re.findall(r'\[\[([^\]\n#|/\\]{1,64})(?:[|#][^]\n]*)?\]\]',note.content):
            title=by.get(k.strip().casefold())
            if title and title!=note.title:edges.add(tuple(sorted((title,note.title))))
    return sorted(edges)

def recall(notes,task,limit=4):
    words={w.casefold() for w in re.findall(r'[\w’-]{2,}',task)}
    scores=[]
    for n in notes:
        title=n.title.casefold()
        body=n.content.casefold()
        s=sum(4*(w in title)+(w in body) for w in words)
        if s:scores.append((-s,n.title))
    return [n for _,n in sorted(scores)[:limit]]

class Vault:
    def __init__(self,private_data,profile=''):
        self.base=Path(private_data).absolute()
        self.path=self.base/('Compass'+('-'+hashlib.sha256(profile.encode()).hexdigest()[:12] if profile else ''))
    def _guard(self,create=False):
        if self.base.resolve()!=self.base or str(self.base).startswith('\\\\'):raise Problem('unsafe')
        for p in [*reversed(self.base.parents),self.base]:
            _ordinary(p,True)
        if not self.path.exists():
            if not create:return False
            self.path.mkdir(exist_ok=False)
        _ordinary(self.path,True)
        if self.path.resolve()!=self.path:raise Problem('unsafe')
        return True

    def _read(self,p):
        _ordinary(p)
        if p.parent!=self.path or p.suffix!='.md' or p.resolve()!=p or p.stat().st_size>MAX:raise Problem('unsafe')
        with p.open('rb') as f:
            if os.name=='nt':
                import msvcrt, ctypes
                buf=ctypes.create_unicode_buffer(32768)
                n=ctypes.windll.kernel32.GetFinalPathNameByHandleW(ctypes.c_void_p(msvcrt.get_osfhandle(f.fileno())),buf,32768,0)
                if not 0<n<32768 or Path(buf.value.removeprefix('\\\\?\\'))!=p:raise Problem('unsafe')
            if f.read(len(MARKER))!=MARKER:raise Problem('foreign')
            b=MARKER+f.read(MAX-len(MARKER)+1)
        if len(b)>MAX or not b.startswith(MARKER):raise Problem('foreign')
        return Note(valid(p.stem),b[len(MARKER):].decode('utf-8'),hashlib.sha256(b).hexdigest())

    def list(self):
        if not self._guard():return []
        notes=[]
        for i,p in enumerate(self.path.iterdir()):
            if i>=LIMIT*3 or len(notes)>=LIMIT:break
            if p.suffix!='.md':continue
            try:notes.append(self._read(p))
            except (Problem,UnicodeError,OSError):continue
        return sorted(notes,key=lambda n:n.title.casefold())

    def save(self,title,body,rev=None):
        name=valid(title)
        if not isinstance(body,str) or not body.strip() or '\x00' in body:raise Problem('body')
        if SECRET.search(body):raise Problem('sensitive')
        raw=MARKER+body.strip().replace('\r\n','\n').encode('utf8')+b'\n'
        if len(raw)>MAX:raise Problem('long')
        self._guard(True)
        p=self.path/(name+'.md')
        if rev is None and (p.exists() or p.is_symlink()):raise Problem('duplicate')
        if rev is None and len(self.list())>=LIMIT:raise Problem('long')
        tmp=self.path/('.hub-'+uuid.uuid4().hex+'.part')
        with tmp.open('xb') as f:
            f.write(raw);f.flush();os.fsync(f.fileno())
        try:
            self._guard()
            _ordinary(tmp)
            if rev is not None:
                if not p.exists() or self._read(p).rev!=rev:raise Problem('conflict')
                os.replace(tmp,p)
            elif os.name=='nt':
                os.rename(tmp,p) # Windows fails closed if a file already exists
            else:
                os.link(tmp,p);tmp.unlink()
        finally:
            if tmp.exists() and not tmp.is_symlink() and tmp.parent.resolve()==self.path:tmp.unlink()
        return self._read(p)


class ReadOnlyFolder:
    """One explicitly chosen local folder, bounded Markdown, no recursion.
    No plugins, attachment resolution, remote requests or writes."""
    def __init__(self,directory):
        self.path=Path(directory).absolute()
        if str(self.path).startswith(chr(92)*2) or not self.path.parent.name:raise Problem('unsafe')
        if os.name=='nt':
            import ctypes
            if ctypes.windll.kernel32.GetDriveTypeW(str(self.path.anchor))!=3:raise Problem('unsafe')
        self.guard()
    def guard(self):
        for p in (*reversed(self.path.parents),self.path):_ordinary(p,True)
        if self.path.resolve()!=self.path:raise Problem('unsafe')
    def list(self):
        self.guard()
        notes=[]
        for i,p in enumerate(self.path.iterdir()):
            if i>=LIMIT*3 or len(notes)>=LIMIT:break
            if p.suffix.lower()!='.md' or p.name.startswith(('.','~')):continue
            try:
                title=valid(p.stem)
                _ordinary(p)
                if p.stat().st_size>MAX or p.resolve()!=p:continue
                with p.open('rb') as f:
                    if os.name=='nt':
                        import ctypes,msvcrt
                        buf=ctypes.create_unicode_buffer(32768)
                        n=ctypes.windll.kernel32.GetFinalPathNameByHandleW(ctypes.c_void_p(msvcrt.get_osfhandle(f.fileno())),buf,32768,0)
                        if not 0<n<32768 or Path(buf.value[4:])!=p:continue
                    raw=f.read(MAX+1)
                if len(raw)>MAX:continue
                s=raw.decode('utf-8-sig')
                if SECRET.search(s) or chr(0) in s:continue
                notes.append(Note(title,s,hashlib.sha256(raw).hexdigest()))
            except (OSError,UnicodeError,Problem):continue
        return sorted(notes,key=lambda n:n.title.casefold())
    def save(self,*args,**kwargs):raise Problem('unsafe')
