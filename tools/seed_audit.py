"""Create an exact, inspectable source seed. Never discovers credentials or runs git.

Run from a development checkout with Python 3.11+, -I -S -B. This is a
bounded path/content lint, not proof that arbitrary code contains no secrets.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import zipfile

ROOT = Path(__file__).absolute().parents[1]
PATHS = tuple(sorted("""
.gitattributes
.gitignore
README.md
OPENCODE-PILOT.md
Start.cmd
Verify.cmd
pilot.py
requirements.txt
catalog/model-similarity-1.0.0.json
core/similarity.schema.json
core/similarity.py
core/similarity_runtime.py
core/similarity_worker.py
core/similarity-release.json
core/visual/home.js
core/views/model_similarity/appearance.mjs
core/views/model_similarity/card.css
core/views/model_similarity/card.mjs
core/views/model_similarity/host.mjs
core/views/model_similarity/assets/aws.svg
core/views/model_similarity/assets/bytedance.svg
core/views/model_similarity/assets/claude.svg
core/views/model_similarity/assets/deepseek.svg
core/views/model_similarity/assets/gemini.svg
core/views/model_similarity/assets/grok.svg
core/views/model_similarity/assets/hunyuan.svg
core/views/model_similarity/assets/kimi.svg
core/views/model_similarity/assets/meta.svg
core/views/model_similarity/assets/minimax.svg
core/views/model_similarity/assets/openai.svg
core/views/model_similarity/assets/qwen.svg
core/views/model_similarity/assets/stepfun.svg
core/views/model_similarity/assets/xiaomimimo.svg
core/views/model_similarity/assets/zai.svg
core/views/model_similarity/assets/LICENSE.txt
tools/similarity_runtime.py
tests/chat_workspace.browser.js
tests/chat_workspace.py
tests/engine_offline.py
tests/preferences.py
tests/similarity_module.py
tests/visual-render.mjs
catalog/temperatures-1.0.0.json
core/thermal.py
core/thermal.schema.json
core/views/thermal/host.mjs
core/views/thermal/thermal.css
core/chat_drafts.py
core/chat-content.js
core/engine_update_control.py
docs/first-party-modules.md
tests/chat_drafts.py
docs/engine-capabilities.md
tests/test_engine_update_control.py
tests/engine_sessions.py
tests/engine_managed.py
tests/engine_workflows.py
tests/thermal_module.py
catalog/demo-1.json
catalog/demo-2.json
catalog/index.json
core/__init__.py
core/chat.css
core/chat.js
core/chat.py
core/catalog_remote.py
core/catalog_host.py
core/catalog_cache.py
core/chat-connection.js
core/contract.py
core/engine.py
core/engine_updates.py
core/fixture.py
core/font-sources.json
core/hub.css
core/index.html
core/module.schema.json
core/opencode.py
core/pilot.css
core/registry.py
core/ui.js
desktop/HubWindow.cs
desktop/Interop.cs
desktop/README.md
desktop/app.manifest
desktop/runtime.lock.json
desktop/runtime-public.lock.json
docs/legal/Inter-OFL.txt
docs/release-seed.md
docs/engine-update-contract.md
modules/local/AGENTS.md
tests/engine_contract.py
tests/test_engine_updates.py
tests/signed_engine.py
tests/verify.py
tests/window.js
tests/window.py
tests/test_catalog_remote.py
tests/test_catalog_host.py
tests/test_catalog_cache.py
tests/similarity_runtime.py
tests/similarity_window.mjs
tools/build.ps1
tools/bootstrap.ps1
tools/runtime.py
tools/seed_audit.py
tools/source_assets.py
""".split()))
FIXED = {
    "catalog/model-similarity-1.0.0.zip": "e7243ea725874dbacd116c3479a19990e72495406fe8807f50b49c9faa74165b",
    "catalog/pulse-0.zip": "e39a6c924d736a0e3883663caf4df811f11b8186dc2114cf20e8d6a8b7e56a64",
    "catalog/pulse-1.zip": "c03173c6945229ba9a772542cdf67936c3c12c3ec5c4d5b7f9467037b2fc8e4a",
    "core/app-icon.png": "50526100f655cdd5751b46046e756e6880e7d5ef07ff188aec3a32b1f93dc0c6",
    "desktop/hub.ico": "35b657cb37a87b1f4dcbff86766eb5a4eda6649ad78f5c144a273e740f501393",
    "core/fonts/inter-cyr.woff2": "62cc01daef72c3ea76a258445368d2f4ab8d05a91f91c53fd12f7c42e3325942",
    "core/fonts/inter-cyrext.woff2": "c2963dc765a0e80acf26996e9eecae2445f33783d53c615dc014a8be72aac170",
    "core/fonts/inter-lat.woff2": "f052ee44c3728dfd23aba8a4567150bc314d23903026fbb6ad089422c2df56af",
    "core/fonts/inter-latext.woff2": "48f540fb71166bf65a0fe187a71fad500c43143d3e2e42038f527e38c786e90f",
    "docs/legal/Inter-OFL.txt": "5b9321a4298cfeb6b34354164a1c3afc3db114569984c502b9b35d988fd58c57",
}
FIXED.update({
    "core/views/model_similarity/assets/LICENSE.txt": "9a9c9af0c35593dfcc807033b7d6971748f34a2bc7d4bac3917f4541d03f89c1",
    "core/views/model_similarity/assets/aws.svg": "b23f044479fe5c80f7df0a9515f969e5ea710c5f40d26dffa08969a0151731f3",
    "core/views/model_similarity/assets/bytedance.svg": "3d37647be262c79b044e293bb1a4993202537e9f9ffdbd2bbe7e9fc5378d1005",
    "core/views/model_similarity/assets/claude.svg": "a3101f3047a119aa11825ad9369510f0c472428c8c52d420e31bc62db44a8364",
    "core/views/model_similarity/assets/deepseek.svg": "deba5f98a5c1796e20fcac3149bcd7eb8a32f0bdd04d048819400b1f28bd1439",
    "core/views/model_similarity/assets/gemini.svg": "8ab0a9bafec11f7e69bcb9fc4ffd8f1bc927d1ddcbbb6ff36dee5ae8b5a9d602",
    "core/views/model_similarity/assets/grok.svg": "9175fc90c22655160231976c849f25a03b888d7cc0e04c5f1b987b659bb07c95",
    "core/views/model_similarity/assets/hunyuan.svg": "510e7bb438506b5aadfaf8b9551d1606efd5b4171161a64a64204c72a453658a",
    "core/views/model_similarity/assets/kimi.svg": "0bdb95375d7c6e90a1850e91cd36770da2bc98fa33ec2d783f4a8fed027da85f",
    "core/views/model_similarity/assets/meta.svg": "adf9f2c1a646ccd3a37ca8c2e7e5985d64630cd633f4b95fba393d1d44e0578c",
    "core/views/model_similarity/assets/minimax.svg": "7f7187fa6d9b341ac5f22f6c5a970523afb439dc45566d64eb4f4b9b604d6b01",
    "core/views/model_similarity/assets/openai.svg": "a595df6b423920c67a7f8f73c063e4bfb72d415948097b6cac063a2366bb5186",
    "core/views/model_similarity/assets/qwen.svg": "a158a0e3ed5b541e4f91384ece02c3acf0a0d81b7b11a46d77bafb248b09e32c",
    "core/views/model_similarity/assets/stepfun.svg": "f55afc0e6004c8854f76bd5bbcc0fce9fc0ed9316691d54fb02d088c24fab40d",
    "core/views/model_similarity/assets/xiaomimimo.svg": "b04ad7dad52af2212c4567daf0ee6856f2c4625c92c680a27f9880295d558b71",
    "core/views/model_similarity/assets/zai.svg": "e748cb5108ce37b116d7a5ba97d37e0ae97eadf6849b0de11afb248e244a01e1"
})
PATTERNS = {
    "credential-format": re.compile(r"(?:github_pat_[A-Za-z0-9_]{24,}|gh[pousr]_[A-Za-z0-9]{25,}|sk-(?:proj-|ant-)?[A-Za-z0-9_-]{24,}|AIza[A-Za-z0-9_-]{35}|AKIA[0-9A-Z]{16}|xox[baprs]-[0-9A-Za-z-]{20,})"),
    "private-key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----"),
    "bearer-literal": re.compile(r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9+/=_\-.]{24,}"),
    "inline-credential": re.compile(r"(?i)(?:api[_-]?key|auth[_-]?token|secret[_-]?key|access[_-]?token|password)\s*['\"]?\s*[:=]\s*(?:b|r)?['\"][A-Za-z0-9_+/.=-]{20,}['\"]"),
    "personal-path": re.compile(r"(?i)\b[A-Z]:[\\/]+Users[\\/]+(?!Public\b|Default\b)[^%$\s\\/<>{}]+[\\/]+"),
    "credentials-in-url": re.compile(r"(?i)https?://[^\s/@:]+:[^\s/@]+@"),
    "unexpected-email": re.compile(r"(?i)\b[A-Za-z0-9.!#$%&'*+/=?^_\x60{|}~-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+\b"),
}
MAX_BYTES = 2 * 1024 * 1024
TEXT_EXT = {".md",".txt",".cmd",".json",".py",".css",".js",".mjs",".html",".cs",".manifest",".ps1",".svg"}
ALLOWED_EMAILS = {"tests/engine_workflows.py": {"github.com"+"@"+"untrusted.invalid","name"+"@"+"github.com"}, "tests/test_engine_updates.py": {"demo"+"@"+"github.com"}}  # known synthetic URI username; contains no password

class AuditError(ValueError):
    pass

def sha(data):
    return hashlib.sha256(data).hexdigest()

def reject_path(name):
    p = PurePosixPath(name)
    blocked = {".git","bin","out","runtime","engines","installed","__pycache__","node_modules","dist","build"}
    if (not name or "\\" in name or ":" in name or p.is_absolute() or ".." in p.parts
        or name != p.as_posix() or name.endswith((".", " ")) or any(x.casefold() in blocked for x in p.parts)
        or (name.startswith("modules/local/") and name != "modules/local/AGENTS.md")
        or any(x.startswith(".") and x not in {".gitignore",".gitattributes"} for x in p.parts)):
        raise AuditError("unsafe path: "+name)

def guard(path):
    # lstat every existing segment, including the checkout itself. Do not
    # traverse NTFS junctions, mount-point reparse tags, symlinks or hardlinks.
    for p in (path,) + tuple(path.parents):
        st = p.lstat()
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes",0) & 0x400:
            raise AuditError("refused link/reparse path: "+p.name)
        if stat.S_ISREG(st.st_mode) and st.st_nlink != 1:
            raise AuditError("refused multiply linked file: "+p.name)

def scan_text(label, data):
    try:
        text=data.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise AuditError("non-UTF-8 source: "+label) from e
    if "\x00" in text:
        raise AuditError("embedded NUL: "+label)
    for kind,pat in PATTERNS.items():
        for match in pat.finditer(text):
            if kind == "unexpected-email" and match.group(0).lower() in ALLOWED_EMAILS.get(label,set()):
                continue
            raise AuditError(f"{kind}, {label}:{text.count(chr(10),0,match.start())+1} (value not logged)")

def read_checked(root, name):
    reject_path(name)
    p=root.joinpath(*PurePosixPath(name).parts)
    guard(p)
    st=p.stat()
    if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_BYTES:
        raise AuditError("unexpected type/size: "+name)
    data=p.read_bytes()
    if len(data) != st.st_size:
        raise AuditError("changed during read: "+name)
    digest=sha(data)
    if name in FIXED and digest != FIXED[name]:
        raise AuditError("asset/notice fingerprint mismatch: "+name)
    if p.suffix in TEXT_EXT or name==".gitignore" or name==".gitattributes":
        scan_text(name,data)
    elif name not in FIXED:
        raise AuditError("undeclared binary: "+name)
    if p.suffix == ".zip":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if z.namelist() != ["module.json"] or z.getinfo("module.json").file_size > 64*1024:
                raise AuditError("unexpected declarative package: "+name)
            scan_text(name+":module.json", z.read("module.json"))
    return data

def snapshot(root):
    if len(PATHS)!=len(set(p.casefold() for p in PATHS)): raise AuditError("name collision")
    result={p:read_checked(root,p) for p in PATHS}
    # Compare a second pass, rejecting edits to captured files mid-snapshot.
    for p,b in result.items():
        if read_checked(root,p)!=b: raise AuditError("changed during audit: "+p)
    return result

def manifest(result):
    rows={p:{"size":len(b),"sha256":sha(b)} for p,b in sorted(result.items())}
    raw=(json.dumps({"schema":1,"files":rows},ensure_ascii=True,sort_keys=True,indent=2)+"\n").encode("ascii")
    return raw,sha(raw)

def extras(root, expected_paths):
    seen=set()
    for directory,dirs,files in os.walk(root,followlinks=False):
        guard(Path(directory))
        for child in dirs: guard(Path(directory)/child)
        for child in files:
            p=Path(directory)/child
            guard(p)
            seen.add(p.relative_to(root).as_posix())
    if seen!=set(expected_paths):
        raise AuditError("frozen source file list differs from allowlist")

def freeze(result,raw,digest):
    out=ROOT/"out"
    if not out.exists(): out.mkdir()
    guard(out)
    dest=out/("seed-"+digest[:16])
    if dest.exists():
        verify_frozen(dest,digest)
        return dest
    dest.mkdir()
    guard(dest)
    source=dest/"source"; source.mkdir()
    for name,data in result.items():
        target=source.joinpath(*PurePosixPath(name).parts)
        target.parent.mkdir(parents=True,exist_ok=True)
        guard(target.parent)
        with target.open("xb") as f: f.write(data)
    with (dest/"manifest.json").open("xb") as f: f.write(raw)
    verify_frozen(dest,digest)
    return dest

def verify_frozen(dest,expected):
    if not re.fullmatch(r"[0-9a-f]{64}",expected) or dest!=ROOT/"out"/("seed-"+expected[:16]):
        raise AuditError("invalid snapshot identifier")
    guard(dest)
    src=dest/"source"; guard(src)
    receipt=dest/"manifest.json"; guard(receipt)
    if receipt.stat().st_size > 512*1024: raise AuditError("oversized receipt")
    raw=receipt.read_bytes()
    if sha(raw)!=expected: raise AuditError("frozen manifest mismatch")
    record=json.loads(raw)
    if not isinstance(record,dict) or set(record)!={"schema","files"} or record["schema"]!=1:
        raise AuditError("unknown receipt schema")
    rows=record["files"]
    if not isinstance(rows,dict) or not 1<=len(rows)<=2048:
        raise AuditError("invalid frozen inventory")
    # A later source release may have a different allowlist. Verify against the
    # original, caller-pinned complete receipt, not today's working tree.
    extras(src,rows)
    for name,row in sorted(rows.items()):
        reject_path(name)
        if not isinstance(row,dict) or set(row)!={"size","sha256"} or type(row["size"]) is not int or not 0<=row["size"]<=MAX_BYTES:
            raise AuditError("invalid frozen file metadata")
        path=src.joinpath(*PurePosixPath(name).parts); guard(path)
        if not path.is_file() or path.stat().st_size!=row["size"] or sha(path.read_bytes())!=row["sha256"]:
            raise AuditError("frozen file mismatch: "+name)

def main():
    a=argparse.ArgumentParser(description=__doc__)
    g=a.add_mutually_exclusive_group()
    g.add_argument("--freeze",action="store_true",help="Create only an out/seed-*/source copy; no Git or network.")
    g.add_argument("--verify-frozen",metavar="MANIFEST_SHA256")
    g.add_argument("--list",action="store_true",help="Show only reviewed file names and fingerprints.")
    args=a.parse_args()
    if args.verify_frozen:
        v=args.verify_frozen
        verify_frozen(ROOT/"out"/("seed-"+v[:16]),v)
        print("Frozen snapshot OK:",v)
        return
    result=snapshot(ROOT)
    raw,digest=manifest(result)
    if args.list:
        print(raw.decode("ascii"),end="")
    else:
        print(f"Audited {len(result)} files / {sum(map(len,result.values()))} bytes; manifest SHA-256 {digest}")
    if args.freeze:
        dest=freeze(result,raw,digest)
        print("Verified separate source snapshot:",dest.relative_to(ROOT))
if __name__=="__main__":
    try: main()
    except (AuditError,OSError,ValueError,zipfile.BadZipFile) as ex:
        print(f"Audit stopped: {ex}",file=sys.stderr); sys.exit(1)
