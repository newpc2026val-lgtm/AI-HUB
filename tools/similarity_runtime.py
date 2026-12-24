"""Reproduce the isolated, signed CPython + pinned wheels for the similarity worker.
Never installed globally. Source downloads are immutable, HTTPS and digest-checked.
Without --resolve, use the checked-in release manifest without trusting new PyPI metadata.
"""
import argparse, hashlib, io, json, os, re, ssl, stat, subprocess, sys, tempfile, urllib.request, zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath
from urllib.parse import urlsplit
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from core.registry import guard
LOCK=ROOT/"core/similarity-release.json"
PLACE=ROOT/"engines/similarity"
SLOT="worker-31411-r1"
PLAN={
 "lmfpd":"0.3.0","numpy":"2.5.5","wasmtime":"51.0.0","zstandard":"0.26.0","requests":"2.33.0",
 "httpx":"0.28.1","httpcore":"1.0.9","anyio":"4.12.1","h11":"0.16.0","socksio":"1.0.0",
 "certifi":"2026.2.25","urllib3":"2.7.0","idna":"3.15","charset-normalizer":"3.4.4",
 "typing-extensions":"4.15.0","sniffio":"1.3.1"}
EMBED="python-3.14.11-embed-amd64.zip"
EMBED_SHA="52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
EMBED_SIZE=12663205
TAG=["cp314-cp314-win_amd64","py3-none-win_amd64","py3-none-any","py2.py3-none-any","py2-none-any"]
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**k):return None
def get(url,host,cap):
    u=urlsplit(url)
    if u.scheme!="https" or u.netloc!=host or u.query or u.fragment:raise ValueError("unexpected release origin")
    req=urllib.request.Request(url,headers={"Accept-Encoding":"identity","User-Agent":"AI-Sync-Hub-release/1"})
    op=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect)
    with op.open(req,timeout=30) as r:
        if r.status!=200:raise ValueError("bad release status")
        b=r.read(cap+1)
        if len(b)>cap:raise ValueError("oversized release")
        return b
def resolve():
    rows=[dict(name="cpython-embed",version="3.14.11",file=EMBED,url="https://www.python.org/ftp/python/3.14.11/"+EMBED,
               bytes=EMBED_SIZE,sha256=EMBED_SHA)]
    for name,ver in PLAN.items():
        data=json.loads(get(f"https://pypi.org/pypi/{name}/{ver}/json","pypi.org",4_000_000))
        eligible=[(i,x) for x in data["urls"] for i,tag in enumerate(TAG) if x.get("packagetype")=="bdist_wheel"
                  and not x.get("yanked") and x["filename"].endswith("-"+tag+".whl")]
        if not eligible:raise RuntimeError("Missing official wheel: "+name)
        _,x=min(eligible,key=lambda t:t[0])
        if not re.fullmatch("[a-f0-9]{64}",x["digests"]["sha256"]) or x["size"]>20_000_000:raise ValueError("wheel size or digest")
        if urlsplit(x["url"]).netloc!="files.pythonhosted.org" or Path(urlsplit(x["url"]).path).name!=x["filename"]:raise ValueError("wheel origin")
        rows.append(dict(name=name,version=ver,file=x["filename"],url=x["url"],bytes=x["size"],sha256=x["digests"]["sha256"]))
    return {"format":1,"slot":SLOT,"sources":rows}
def inventory(folder):
    lines=[]
    for p in sorted(folder.rglob("*"),key=lambda x:x.relative_to(folder).as_posix()):
        guard(p)
        if p.is_file():
            chunk=p.read_bytes()
            lines.append(p.relative_to(folder).as_posix()+"\0"+str(len(chunk))+"\0"+hashlib.sha256(chunk).hexdigest()+"\n")
    return {"files":len(lines),"sha256":hashlib.sha256("".join(lines).encode()).hexdigest()}
def unpack(blob,base,wheel):
    seen=set();unpacked=0
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        if len(z.infolist())>3200:raise ValueError("too many members")
        for i in z.infolist():
            full=i.orig_filename; name=full.rstrip("/")
            parts=name.split("/")
            if (not name or i.filename!=full or i.flag_bits&1 or any(p in ("",".","..") for p in parts) or
                "\\" in name or ":" in name or any(PureWindowsPath(p).is_reserved() or p.endswith(("."," ")) for p in parts)
                or name.casefold() in seen or stat.S_IFMT(i.external_attr>>16) not in (0,stat.S_IFREG,stat.S_IFDIR)):
                raise ValueError("noncanonical archive member")
            seen.add(name.casefold());unpacked+=i.file_size
            if unpacked>220_000_000 or i.file_size>75_000_000:raise ValueError("oversize member")
            if i.is_dir():continue
            # Wheel data directories or .pth could install scripts/config outside plain imports.
            if wheel and (parts[0].endswith(".data") or name.lower().endswith((".pth",".exe",".bat",".cmd",".ps1",".lnk"))):
                raise ValueError("wheel has installer entry: "+name)
            target=guard(base.joinpath(*parts))
            target.parent.mkdir(parents=True,exist_ok=True)
            b=z.read(i)
            if target.exists():
                if target.read_bytes()!=b:raise ValueError("wheel member collision")
            else:target.write_bytes(b)
def signer(path):
    windir=Path(os.environ["SystemRoot"])
    ps=windir/"System32/WindowsPowerShell/v1.0/powershell.exe"
    trusted=windir/"System32/WindowsPowerShell/v1.0/Modules"
    env={"SystemRoot":str(windir),"SYSTEMDRIVE":windir.drive,"PATH":str(windir/"System32"),"PSModulePath":str(trusted),
         "HUB_SIGN_FILE":str(path)}
    args=[str(ps),"-NoLogo","-NoProfile","-NonInteractive","-Command",
      "$ErrorActionPreference='Stop'; $s=Get-AuthenticodeSignature -LiteralPath $env:HUB_SIGN_FILE; "+
      "if($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notmatch '(^|, )CN=Python Software Foundation(,|$)'){exit 3}; "+
      "Write-Output $s.SignerCertificate.Thumbprint"]
    r=subprocess.run(args,env=env,capture_output=True,timeout=45,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    result=r.stdout.decode("ascii",errors="ignore").strip()
    if r.returncode or not re.fullmatch("[A-Fa-f0-9]{40}",result):raise ValueError("CPython signer not verified")
    return result.upper()
def run(lock):
    if os.name!="nt" or lock["slot"]!=SLOT:raise RuntimeError("Windows x64 release only")
    if [(x["name"],x["version"]) for x in lock["sources"]] != [("cpython-embed","3.14.11"),*PLAN.items()]:
        raise RuntimeError("release inventory changed")
    allowed=guard(PLACE);allowed.mkdir(parents=True,exist_ok=True)
    final=guard(allowed/SLOT)
    if final.exists():
        if inventory(final)!=lock.get("tree"):raise RuntimeError("installed slot differs; never overwrite")
        print("Existing identical slot verified");return
    # Only this tool's new empty temporary subtree can be cleaned on failure.
    with tempfile.TemporaryDirectory(dir=allowed,prefix=".verify-") as td:
        temp=Path(td).resolve()
        if temp.parent!=allowed.resolve() or not temp.name.startswith(".verify-"):raise RuntimeError("bad staging directory")
        stage=guard(temp/"runtime");stage.mkdir()
        for row in lock["sources"]:
            ispy=row["name"]=="cpython-embed";host="www.python.org" if ispy else "files.pythonhosted.org"
            b=get(row["url"],host,row["bytes"])
            if len(b)!=row["bytes"] or hashlib.sha256(b).hexdigest()!=row["sha256"]:raise ValueError("release digest mismatch")
            base=stage if ispy else stage/"site"
            base.mkdir(exist_ok=True)
            unpack(b,base,not ispy)
            print("verified",row["file"],row["bytes"],flush=True)
        pth=stage/"python314._pth"
        pth.write_text("python314.zip\n.\nsite\n",encoding="ascii")
        sigs={f:signer(stage/f) for f in ("python.exe","python314.dll")}
        tree=inventory(stage)
        if lock.get("tree") and lock["tree"]!=tree:raise ValueError("tree mismatch")
        if lock.get("signers") and lock["signers"]!=sigs:raise ValueError("signers changed")
        lock.update(tree=tree,signers=sigs)
        if final.exists():raise RuntimeError("new slot already exists")
        os.rename(stage,final)
    print("Final tree",lock["tree"],flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--resolve",action="store_true");a=p.parse_args()
    if a.resolve and LOCK.exists():raise SystemExit("Release lock already exists; review before refresh")
    lock=resolve() if a.resolve else json.loads(LOCK.read_bytes())
    run(lock)
    if a.resolve:
        with LOCK.open("x",encoding="utf8",newline="\n") as out:out.write(json.dumps(lock,indent=2,sort_keys=True)+"\n")
