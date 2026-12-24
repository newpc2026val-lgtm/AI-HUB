"""Windows x64, side-by-side OpenCode updates. No import-time I/O, credentials or globals changed."""
from __future__ import annotations
import contextlib
import dataclasses
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

API = "https://api.github.com/repos/anomalyco/opencode/releases/latest"
ORIGIN = "https://github.com/anomalyco/opencode/releases"
ASSET = "opencode-windows-x64.zip"
SIGNER = "354498805B7949C2339B21996C618AF6D430FC79"
MAX_ARCHIVE = 400 * 1024**2
MAX_EXE = 900 * 1024**2
SEMVER = re.compile(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}\Z")
HEX = re.compile(r"[0-9a-f]{64}\Z")
GEN = re.compile(r"g-[0-9a-f]{32}\Z")
HOSTS = {"api.github.com", "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}

class UpdateError(Exception):
    """Safe, non-sensitive error code."""
class Busy(UpdateError):
    """Another Hub engine run or switch owns this store."""

def check(condition, code):
    if not condition:
        raise UpdateError(code)

def version(s):
    check(isinstance(s, str) and SEMVER.fullmatch(s), "stable-version")
    return tuple(int(k) for k in s.split("."))

def digest(data):
    return hashlib.sha256(data).hexdigest()

def unique(pairs):
    d = dict(pairs)
    check(len(d) == len(pairs), "duplicate-field")
    return d

def read_json(raw):
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)

def guard(p):
    p = Path(p)
    check(p.is_absolute() and ".." not in p.parts, "unsafe-path")
    for here in (*reversed(p.parents), p):
        try:
            s = here.lstat()
        except FileNotFoundError:
            continue
        check(not stat.S_ISLNK(s.st_mode) and not (getattr(s, "st_file_attributes", 0) & 1024), "linked-path")
        check(stat.S_ISDIR(s.st_mode) or (stat.S_ISREG(s.st_mode) and s.st_nlink == 1), "nonstandard-path")
    return p


def _publish_new_directory(source, target, managed_root, category):
    """Bounded Windows share retry, only for unpublished private stage/profile -> expected store dir."""
    import time
    source, target, managed_root = guard(source), guard(target), guard(managed_root)
    check(category in ("slots","profiles") and target.parent == managed_root/category
          and source.parent.parent == managed_root/"scratch"
          and ((category=="slots" and source.name=="bundle" and source.parent.name.startswith("stage-")
                and SEMVER.fullmatch(target.name))
               or (category=="profiles" and source.name=="profile" and source.parent.name.startswith("migration-")
                   and GEN.fullmatch(target.name))), "invalid-publication-path")
    delays=(.04,.09,.18,.30,.50,.80)
    for attempt in range(len(delays)+1):
        check(guard(source).is_dir() and not guard(target).exists(), "publication-conflict")
        try:
            source.rename(target)
            return
        except OSError as exc:
            if (os.name!="nt" or getattr(exc,"winerror",None) not in (5,32,33)
                or attempt==len(delays) or guard(target).exists() or not guard(source).is_dir()):
                raise
            time.sleep(delays[attempt])

def compact(obj):
    return json.dumps(obj, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":")).encode("ascii")

def load_record(p):
    with guard(p).open("rb") as f:
        raw = f.read(8193)
    check(len(raw) <= 8192, "record-size")
    return read_json(raw)

def atomic(p, data):
    guard(p)
    with tempfile.NamedTemporaryFile(dir=guard(p.parent), prefix=".switch-", delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(guard(tmp), guard(p))
    finally:
        tmp.unlink(missing_ok=True)

def stream(src, dst, expected_size, size_limit):
    check(type(expected_size) is int and 0 < expected_size <= size_limit, "unexpected-size")
    h = hashlib.sha256()
    count = 0
    while True:
        block = src.read(min(1024 * 1024, expected_size + 1 - count))
        if not block:
            break
        count += len(block)
        check(count <= expected_size, "unexpected-size")
        h.update(block)
        if dst is not None:
            dst.write(block)
    check(count == expected_size, "unexpected-size")
    return h.hexdigest()

def file_hash(p, size, limit):
    check(guard(p).stat().st_size == size, "unexpected-size")
    with p.open("rb") as f:
        return stream(f, None, size, limit)

@dataclasses.dataclass(frozen=True)
class Release:
    version: str
    size: int
    sha256: str
    sums_sha256: str
    release_id: int
    def __post_init__(self):
        version(self.version)
        check(type(self.size) is int and 0 < self.size <= MAX_ARCHIVE, "archive-size")
        check(type(self.release_id) is int and self.release_id > 0, "release-id")
        check(all(isinstance(v, str) and HEX.fullmatch(v) for v in (self.sha256, self.sums_sha256)), "release-digest")
    @property
    def url(self):
        return f"{ORIGIN}/download/v{self.version}/{ASSET}"

def _release_parts(meta):
    check(isinstance(meta, dict) and meta.get("draft") is False and meta.get("prerelease") is False
          and meta.get("immutable") is True, "not-immutable-stable")
    tag = meta.get("tag_name", "")
    check(isinstance(tag, str) and tag.startswith("v"), "release-tag")
    version(tag[1:])
    check(meta.get("html_url") == f"{ORIGIN}/tag/{tag}", "wrong-repository")
    assets = meta.get("assets")
    check(isinstance(assets, list) and len(assets) <= 2048, "release-assets")
    def asset(name, limit):
        hits = [a for a in assets if isinstance(a, dict) and a.get("name") == name]
        check(len(hits) == 1, "ambiguous-asset")
        a = hits[0]
        check(a.get("state") == "uploaded" and a.get("browser_download_url") == f"{ORIGIN}/download/{tag}/{name}", "asset-origin")
        h, n = a.get("digest"), a.get("size")
        check(isinstance(h, str) and h.startswith("sha256:") and HEX.fullmatch(h[7:]), "asset-digest")
        check(type(n) is int and 0 < n <= limit, "asset-size")
        return n, h[7:], a["browser_download_url"]
    return tag[1:], asset(ASSET, MAX_ARCHIVE), asset("SHA256SUMS", 1024**2)

def release_manifest(meta, sums):
    """Parse fixed-origin release metadata + byte-exact checksums; not a signer replacement."""
    ver, (size, sha, _), (n, sums_sha, _) = _release_parts(meta)
    check(isinstance(sums, bytes) and len(sums) == n and digest(sums) == sums_sha, "checksum-file")
    entries = []
    for line in sums.decode("utf-8").splitlines():
        m = re.fullmatch(r"([0-9a-fA-F]{64})[ \t]+\*?(.+)", line)
        if m and m[2] == ASSET:
            entries.append(m[1].lower())
    check(entries == [sha], "checksum-entry")
    return Release(ver, size, sha, sums_sha, meta.get("id"))

def allowed_https(url):
    u = urllib.parse.urlsplit(url)
    check(u.scheme == "https" and u.hostname in HOSTS and u.username is None and u.password is None
          and u.port in (None, 443), "non-github-url")
    return url

class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, allowed_https(newurl))

def _remote(url):
    # Public release endpoints only: no environment proxy auth, user agents, cookies or tokens from Hub.
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}), _SafeRedirect())
    req = urllib.request.Request(allowed_https(url), headers={"User-Agent":"AI-Sync-Hub-Core/engine-updates"})
    res = op.open(req, timeout=15)
    try:
        check(res.status == 200, "http-status")
        allowed_https(res.geturl())
    except BaseException:
        res.close()
        raise
    return res

def discover():
    """Optional explicit HTTPS metadata check; never fetches ZIP, runs processes or reads an account."""
    with _remote(API) as res:
        raw = res.read(2*1024**2+1)
    check(len(raw) <= 2*1024**2, "release-metadata-size")
    meta = read_json(raw)
    _, _, (n, _, url) = _release_parts(meta)
    with _remote(url) as res:
        sums = res.read(n+1)
    return release_manifest(meta, sums)

def signed(exe):
    check(os.name == "nt", "windows-required")
    system = Path(os.environ["SystemRoot"]) / "System32"
    ps = system / "WindowsPowerShell/v1.0/powershell.exe"
    cmd = ("$ErrorActionPreference='Stop';$s=Get-AuthenticodeSignature -LiteralPath '.\\opencode.exe';"
           "if($s.Status -ne 'Valid' -or $s.SignatureType -ne 'Authenticode' -or "
           f"$s.SignerCertificate.Thumbprint -ne '{SIGNER}' -or "
           "$s.SignerCertificate.Subject -notlike '*Anomaly Innovations, Inc*'){exit 2}")
    exe = guard(exe)
    check(exe.name == "opencode.exe", "binary-name")
    env = {"SystemRoot":str(system.parent), "WINDIR":str(system.parent), "PATH":str(system),
           "PSModulePath":str(ps.parent/"Modules")}
    cp = subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-Command", cmd], cwd=exe.parent, env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        timeout=45, creationflags=subprocess.CREATE_NO_WINDOW)
    check(cp.returncode == 0, "publisher-not-verified")
    return True

@contextlib.contextmanager
def gate(path):
    """Non-blocking cross-process file lock, released by the OS on normal close / process exit."""
    with guard(path).open("a+b") as f:
        # Windows locks can extend past EOF. No lock record or stale PID to trust.
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as e:
                raise Busy("engine-store-busy") from e
        else:
            import fcntl
            try:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as e:
                raise Busy("engine-store-busy") from e
        try:
            yield
        finally:
            if os.name == "nt":
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)

@dataclasses.dataclass(frozen=True)
class Proof:
    """Evidence from a trusted native canary, never from a renderer/HTTP request."""
    version: str
    adapter: str
    owner_pid_ok: bool
    loopback_only: bool
    auth_enforced: bool
    empty_sessions: bool

@dataclasses.dataclass(frozen=True)
class Launch:
    version: str
    executable: Path
    profile: Path
    revision: int

class UpdateStore:
    """One process-locked engine per managed store. The host must keep lease() for its actual lifetime."""
    def __init__(self, root, canary, *, publisher=signed):
        self.root = guard(Path(root).absolute())
        self.canary = canary
        self.publisher = publisher  # dependency injection is test-only; never renderer configuration.
        check(callable(canary) and callable(publisher), "no-verifier")

    def _dirs(self):
        for d in ("", "slots", "profiles", "scratch"):
            guard(self.root/d).mkdir(parents=True, exist_ok=True)

    def _slot(self, v):
        version(v)
        return guard(self.root/"slots"/v)

    def _attest(self, ver, *, inspect_zip=False):
        slot = self._slot(ver)
        rec = load_record(slot/"receipt.json")
        check(isinstance(rec, dict) and set(rec) == {"format","release","exe_bytes","exe_sha256"} and rec["format"] == 1, "slot-record")
        rel = Release(**rec["release"])
        check(rel.version == ver and isinstance(rec["exe_sha256"], str) and HEX.fullmatch(rec["exe_sha256"]), "slot-version")
        exe = guard(slot/"opencode.exe")
        check(file_hash(exe, rec["exe_bytes"], MAX_EXE) == rec["exe_sha256"], "binary-digest")
        check(self.publisher(exe) is True, "publisher-not-verified")
        if inspect_zip:
            check(file_hash(slot/ASSET, rel.size, MAX_ARCHIVE) == rel.sha256, "archive-digest")
        return rel, exe

    def _probe(self, exe, ver):
        # Canary only receives a fresh empty directory; rollback never opens either production DB here.
        with tempfile.TemporaryDirectory(dir=guard(self.root/"scratch"), prefix="blank-") as tmp:
            proof = self.canary(exe, Path(tmp), ver)
        check(isinstance(proof, Proof) and proof.version == ver and proof.adapter == "1.0" and
              all(x is True for x in (proof.owner_pid_ok, proof.loopback_only, proof.auth_enforced, proof.empty_sessions)),
              "canary-not-compatible")

    def stage(self, rel, src):
        """src is read-only binary stream (local archive or explicit official HTTPS request)."""
        check(isinstance(rel, Release), "release")
        self._dirs()
        with gate(self.root/".stage.lock"):
            dest = self._slot(rel.version)
            if dest.exists():
                old, _ = self._attest(rel.version, inspect_zip=True)
                check(old == rel, "immutable-version-conflict")
                return rel.version
            with tempfile.TemporaryDirectory(dir=guard(self.root/"scratch"), prefix="stage-") as tmp:
                bundle = Path(tmp)/"bundle"
                bundle.mkdir()
                archive = bundle/ASSET
                with archive.open("xb") as dst:
                    check(stream(src, dst, rel.size, MAX_ARCHIVE) == rel.sha256, "archive-digest")
                exe = bundle/"opencode.exe"
                with zipfile.ZipFile(archive) as z:
                    rows = z.infolist()
                    check(len(rows) == 1, "archive-members")
                    zi = rows[0]
                    check(zi.orig_filename == zi.filename == "opencode.exe" and not zi.is_dir()
                          and not zi.flag_bits & 1 and not zi.external_attr & 0x410
                          and stat.S_IFMT(zi.external_attr >> 16) in (0, stat.S_IFREG)
                          and zi.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED), "archive-member")
                    with z.open(zi) as src_exe, exe.open("xb") as dst_exe:
                        exe_sha = stream(src_exe, dst_exe, zi.file_size, MAX_EXE)
                check(self.publisher(exe) is True, "publisher-not-verified")
                receipt = {"format":1, "release":dataclasses.asdict(rel),
                           "exe_bytes":zi.file_size, "exe_sha256":exe_sha}
                # Unpublished receipt enables the same signed launcher to verify its held files.
                atomic(bundle/"receipt.json", compact(receipt))
                self._probe(exe, rel.version)
                check(load_record(bundle/"receipt.json")==receipt and
                      file_hash(exe,zi.file_size,MAX_EXE)==exe_sha and
                      file_hash(archive,rel.size,MAX_ARCHIVE)==rel.sha256,"canary-files-changed")
                # No overwrite: an existing published slot is never rewritten.
                _publish_new_directory(bundle, dest, self.root, "slots")
            return rel.version

    def stage_local(self, rel, archive):
        with guard(Path(archive).absolute()).open("rb") as src:
            return self.stage(rel, src)

    def stage_official(self, rel):
        """Explicit optional download only. Never activated by discover or import."""
        check(isinstance(rel, Release), "release")
        with _remote(rel.url) as src:
            return self.stage(rel, src)

    def _read(self):
        p = guard(self.root/"active.json")
        if not p.exists():
            return {"format":1, "revision":0, "current":None, "previous":None}
        state = load_record(p)
        check(isinstance(state, dict) and set(state) == {"format","revision","current","previous"} and state["format"] == 1 and
              type(state["revision"]) is int and state["revision"] > 0 and state["current"] is not None, "state-record")
        for pick in (state["current"], state["previous"]):
            if pick is not None:
                check(isinstance(pick, dict) and set(pick) == {"version","profile"} and
                      isinstance(pick["profile"], str) and GEN.fullmatch(pick["profile"]), "selection")
                version(pick["version"])
                check(guard(self.root/"profiles"/pick["profile"]).is_dir(), "profile-missing")
        check(state["current"] != state["previous"], "duplicate-pointer")
        return state

    def status(self):
        """Atomic read only; no install, mkdir, startup or network."""
        state = self._read()
        return {"revision":state["revision"],
                "active":None if state["current"] is None else state["current"]["version"],
                "previous":None if state["previous"] is None else state["previous"]["version"]}

    def _quiescent(self):
        # Even if the coordinator died and Windows released its kernel lock, an owned child may survive.
        check(not guard(self.root/"running.json").exists(), "unclean-run-recovery-required")

    def _commit(self, state, pick):
        new = {"format":1, "revision":state["revision"]+1, "current":pick, "previous":state["current"]}
        atomic(self.root/"active.json", compact(new))
        return self.status()

    def activate(self, rel, *, revision, migrate=None, initialize=None):
        """Switch only when idle. A nonempty active profile requires a trusted, version-aware migrator.
        migrate(read_only_source_dir, new_empty_dir, old_version, new_version) must return exactly True
        after independently verifying its snapshot. Old/new profiles are never shared.
        """
        check(isinstance(rel, Release), "release")
        self._dirs()
        with gate(self.root/".engine.lock"):
            self._quiescent()
            s = self._read()
            check(type(revision) is int and revision == s["revision"], "stale-revision")
            prev = s["current"]
            if prev:
                check(version(rel.version) > version(prev["version"]), "not-newer-use-rollback")
            trusted, exe = self._attest(rel.version, inspect_zip=True)
            check(trusted == rel, "different-release")
            self._probe(exe, rel.version)
            old = guard(self.root/"profiles"/prev["profile"]) if prev else None
            needs_migration = old is not None and next(old.iterdir(), None) is not None
            check(not needs_migration or callable(migrate), "profile-migration-required")
            generation = "g-"+secrets.token_hex(16)
            profile = guard(self.root/"profiles"/generation)
            # A failed migration gets removed only from this private scratch dir, never any historic profile.
            with tempfile.TemporaryDirectory(dir=guard(self.root/"scratch"), prefix="migration-") as tmp:
                fresh = Path(tmp)/"profile"
                fresh.mkdir()
                if initialize is not None:
                    check(prev is None and callable(initialize) and initialize(fresh) is True, "initial-profile-not-verified")
                    check(next(fresh.iterdir(),None) is not None,"profile-empty")
                if needs_migration:
                    check(migrate(old, fresh, prev["version"], rel.version) is True, "profile-not-verified")
                    check(next(fresh.iterdir(), None) is not None, "profile-empty")
                if initialize is not None or needs_migration:
                    for parent, directories, files in os.walk(fresh, followlinks=False):
                        for name in [*directories, *files]:
                            guard(Path(parent)/name)
                _publish_new_directory(fresh, profile, self.root, "profiles")
            # A crash at this boundary leaves only an unreferenced, never selected generation.
            return self._commit(s, {"version":rel.version, "profile":generation})

    def rollback(self, *, revision):
        self._dirs()
        with gate(self.root/".engine.lock"):
            self._quiescent()
            s = self._read()
            check(type(revision) is int and revision == s["revision"], "stale-revision")
            prev = s["previous"]
            check(prev is not None, "no-previous-release")
            _, exe = self._attest(prev["version"], inspect_zip=True)
            self._probe(exe, prev["version"])
            # Atomic pair swap, including original profile. Newer sessions remain in their own generation.
            return self._commit(s, prev)

    @contextlib.contextmanager
    def lease(self):
        """Trusted host holds this from BEFORE process start until AFTER confirmed process exit."""
        self._dirs()
        with gate(self.root/".engine.lock"):
            self._quiescent()
            s = self._read()
            cur = s["current"]
            check(cur is not None, "no-active-engine")
            _, exe = self._attest(cur["version"])
            marker = guard(self.root/"running.json")
            atomic(marker, compact({"version":cur["version"], "revision":s["revision"], "owner":os.getpid()}))
            try:
                yield Launch(cur["version"], exe, guard(self.root/"profiles"/cur["profile"]), s["revision"])
            except BaseException:
                # Do not clear the marker unless the host completed its shutdown protocol.
                raise
            else:
                marker.unlink()
