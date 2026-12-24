"""Windows per-user DPAPI + fresh in-memory Bridge lifecycle; synthetic strings and files only."""
import base64
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from core.chat_drafts import handle_draft, _loc
from core.opencode import EngineError

def eq(x,y):
    assert x==y,(x,y)
def rejects(fn):
    try: fn()
    except (EngineError,ValueError):return
    raise AssertionError("invalid operation accepted")

if len(sys.argv)>1:
    assert sys.argv[1]=="--reopen" and len(sys.argv)==3
    sand=Path(sys.argv[2]).resolve()
    assert sand.parent==(ROOT/"tests").resolve() and sand.name.startswith("session-chat-drafts-")
    b=SimpleNamespace(root=sand,connected=True,engine="opencode-workspace",_workspace_path=sand/"isolated-project",
                      workspace={"id":"reopened-window"},sessions={"session-A":{}})
    query={"op":"readDraft","workspaceId":"reopened-window"}
    assert handle_draft(b,query)=={"selected":"session-A"}
    d=handle_draft(b,{**query,"sid":"session-A"})
    assert d["text"]=="SYNTHETIC-TEST-ONLY-86732" and "copy64" not in d and d["files"][0]["stored"]
    assert handle_draft(b,{**query,"sid":"session-A","fileId":"file-1"})["copy64"]==base64.b64encode(b"hello world").decode()
    assert handle_draft(b,{"op":"readHomeDraft"})=={"text":"SYNTHETIC HOME"}
    print("New OS process: original project, selected session, saved draft, reviewed attachment and Home draft restored")
    raise SystemExit(0)

sandbox=Path(tempfile.mkdtemp(prefix="session-chat-drafts-",dir=ROOT/"tests"))
try:
    project=sandbox/"isolated-project";project.mkdir()
    def bridge(tok="opaque1",folder=project):
        return SimpleNamespace(root=sandbox,connected=True,engine="opencode-workspace",_workspace_path=folder,
                               workspace={"id":tok},sessions={"session-A":{},"another":{}})
    b=bridge();sid="session-A"
    eq(handle_draft(b,{"op":"readHomeDraft"}),{"text":""})
    descriptor={"id":"file-1","name":"fixture.md","size":11}
    plain="SYNTHETIC-TEST-ONLY-86732"
    body=base64.b64encode(b"hello world").decode("ascii")
    def call(b,op,**args):
        return handle_draft(b,{"op":op,"workspaceId":b.workspace["id"],**args})
    eq(call(b,"readDraft"),{"selected":None})
    assert not list((sandbox/"runtime").glob("**/*"))
    handle_draft(b,{"op":"saveHomeDraft","text":"SYNTHETIC HOME"})
    eq(handle_draft(bridge("new-home"),{"op":"readHomeDraft"}),{"text":"SYNTHETIC HOME"})
    assert b"SYNTHETIC HOME" not in (sandbox/"runtime/chat-drafts/home.bin").read_bytes()
    rejects(lambda:handle_draft(b,{"op":"saveHomeDraft","text":"X"*1601}))
    call(b,"rememberSession",sid=sid)
    call(b,"saveDraft",sid=sid,kind="state",text=plain,files=[descriptor])
    eq(call(b,"readDraft",sid=sid)["files"][0]["stored"],False)
    rejects(lambda:call(b,"saveDraft",sid=sid,kind="copy",fileId="file-1",copy64=body,confirm=False))
    rejects(lambda:call(b,"readDraft",sid=sid,fileId="file-1"))
    call(b,"saveDraft",sid=sid,kind="copy",fileId="file-1",copy64=body,confirm=True)
    disk=_loc(b);data=disk.read_bytes()
    assert plain.encode() not in data and b"fixture.md" not in data and b"hello world" not in data
    subprocess.run([sys.executable,"-I","-S","-B",str(Path(__file__).resolve()),"--reopen",str(sandbox)],check=True,timeout=25)
    new=bridge("new-window")
    eq(call(new,"readDraft"),{"selected":sid})
    eq(call(new,"readDraft",sid=sid),{"text":plain,"files":[{**descriptor,"stored":True}]})
    eq(call(new,"readDraft",sid=sid,fileId="file-1"),{"copy64":body})
    # Old picker token, unowned SID, offline fixture, or another project must not restore these.
    rejects(lambda:handle_draft(new,{"op":"readDraft","workspaceId":"opaque1","sid":sid}))
    rejects(lambda:call(new,"readDraft",sid="other-user-session"))
    fresh=bridge(folder=sandbox/"unrelated-project")
    eq(call(fresh,"readDraft",sid=sid),{"text":"","files":[]})
    fake=bridge();fake.engine="synthetic";rejects(lambda:call(fake,"readDraft"))
    # No relative or alternate-stream names can enter disk metadata; no file path is accepted.
    for n in ("../file.txt","C:\\\\profile.txt","file.txt:alt.txt","bad\u202efile.txt"):
        rejects(lambda:call(new,"saveDraft",sid=sid,kind="state",text="",files=[dict(descriptor,name=n)]))
    rejects(lambda:call(new,"saveDraft",sid=sid,kind="state",text="a"*1601,files=[]))
    rejects(lambda:call(new,"saveDraft",sid=sid,kind="copy",fileId="file-1",copy64="/w==",confirm=True))
    # Removing a file also removes retained bytes. Renaming/reusing its ID must not restore the old copy.
    call(new,"saveDraft",sid=sid,kind="state",text=plain,files=[dict(descriptor,name="new.txt")])
    rejects(lambda:call(new,"readDraft",sid=sid,fileId="file-1"))
    call(new,"dropDraft",sid=sid)
    eq(call(bridge("third-window"),"readDraft"),{"selected":None})
    eq(call(bridge("fourth-window"),"readDraft",sid=sid),{"text":"","files":[]})
    assert list(project.iterdir())==[]
    # Corrupt-store preservation: never overwrite unknown ciphertext, never fall back to plaintext.
    disk.write_bytes(b"synthetic-invalid-dpapi-envelope")
    rejects(lambda:call(bridge("fifth-window"),"saveDraft",sid=sid,kind="state",text="new",files=[]))
    eq(disk.read_bytes(),b"synthetic-invalid-dpapi-envelope")
    print("PASS: CurrentUser DPAPI ciphertext; fresh-process restore; scoped workspace+session; explicit copy; no source reads; remove; corrupt file preserved.")
finally:
    assert sandbox.resolve().parent==(ROOT/"tests").resolve() and sandbox.name.startswith("session-chat-drafts-")
    shutil.rmtree(sandbox)

