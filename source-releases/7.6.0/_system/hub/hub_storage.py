"""Local Hub-owned agent storage; no profile imports, links, network or copies.

A move is an in-volume, non-replacing rename of a whole legacy entry. Each
entry has exactly one expected origin and target. Interruption between renames
is recoverable by rerunning in the same or opposite direction. The marker
doubles as an OS lock shared by all Hub profiles. Ordinary startups only probe
the allowlist, not personal messages, projects or other applications.
"""
from __future__ import annotations
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import threading
import time

MARK = b"AI Sync Hub / Agents 1\n"
LEGACY = "_system/data"
PROFILE = r"[\w-][\w.-]{0,63}"
SUFFIX = rf"(?:\.{PROFILE})?"
# Exact known leaves only. Shared multi-provider files stay shared to avoid
# duplicate messages or splitting threads across providers.
FIXED = {
    "chats": "Agents/chats",
    "received_files": "Agents/received_files",
    "projects": "Agents/projects",
    "тести-ШІ/зір": "tests/vision",
    LEGACY + "/chat_attachments": "Agents/attachments",
    LEGACY + "/відповіді-агентів": "Agents/replies",
    LEGACY + "/arena": "Agents/providers/arena/history",
    LEGACY + "/llm.json": "Agents/providers/llm.json",
    LEGACY + "/provider_options.json": "Agents/providers/provider_options.json",
    LEGACY + "/upload-tmp": "Agents/temporary/uploads",
    LEGACY + "/logs/jobs": "Agents/temporary/jobs",
}
for leaf in ("transfer-history.json", "side_chats.json", "messages.sequence.json",
             "chat_turns", "changes", "_agentcmd"):
    FIXED[LEGACY + "/" + leaf] = "Agents/state/" + leaf

FAMILIES = (
    ("", "Agents", rf"(?:chats|projects)_{PROFILE}"),
    (LEGACY, "Agents/state", rf"(?:chats|team|crew){SUFFIX}"),
    (LEGACY, "Agents/state", rf"(?:chats|questions|agent_bus|messages){SUFFIX}\.json"),
    (LEGACY, "Agents/providers/arena", rf"bridge{SUFFIX}\.json"),
)
GUARD = threading.RLock()


def ensure(condition, why="Unsafe local storage path"):
    if not condition:
        raise RuntimeError(why)


def plain(path, deep=False):
    """Reject junctions, symlinks, reparse points, hardlinked or special files."""
    path = Path(path)
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
        raise RuntimeError("Hub storage cannot use a link or junction")
    if stat.S_ISDIR(info.st_mode):
        if deep:
            for child in path.iterdir():
                plain(child, deep=True)
    else:
        ensure(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    return info


def checked(root, relative):
    """Bound every component to this installation, including broken links."""
    path = root
    rel = Path(relative)
    ensure(not rel.is_absolute() and not rel.drive and ".." not in rel.parts)
    for part in rel.parts:
        ensure(not any(ch in part for ch in (":", "/", "\\", "\0"))
               and not part.endswith((".", " ")) and not getattr(os.path, "isreserved", lambda _: False)(part))
        path /= part
        if os.path.lexists(path):
            plain(path)
    return path


def valid_root(path):
    root = Path(os.path.abspath(path))
    for part in (*reversed(root.parents), root):
        plain(part)
    ensure(root.resolve(strict=True) == root and root.is_dir())
    return root


def folder(path):
    """Make a private parent only if needed. Refuse existing link ancestors."""
    path = Path(path).absolute()
    for d in (*reversed(path.parents), path):
        if not os.path.lexists(d):
            d.mkdir(mode=0o700, exist_ok=True)
        plain(d)
        ensure(d.is_dir())
    return path


def pairs(root, reverse=False):
    """Enumerate recognized nodes without recursing into chats or arbitrary data."""
    out = dict(FIXED)
    for old, new, pattern in FAMILIES:
        parent = checked(root, new if reverse else old)
        if not parent.is_dir():
            continue
        for child in parent.iterdir():
            if re.fullmatch(pattern, child.name) and not child.name.endswith("."):
                source = str(Path(old) / child.name).replace("\\", "/")
                # chats.<profile>.json also matches the directory pattern.
                if source in FIXED:
                    continue
                out[source] = new + "/" + child.name
    # Very old flat installations: adopt only demonstrably Hub-owned
    # state. Never merge unrelated assets, project directories or existing
    # configuration files. Rollback to 6.9.0 uses its canonical layout.
    if not reverse:
        for child in root.iterdir():
            name = child.name
            if re.fullmatch(rf"(?:tunnel_config{SUFFIX}\.json|tunnel_url{SUFFIX}\.txt)", name):
                out[name] = LEGACY + "/" + name
            if re.fullmatch(rf"(?:messages{SUFFIX}\.json|team{SUFFIX})", name):
                out[name] = "Agents/state/" + name
            if name == "chat_attachments":
                out[name] = "Agents/attachments"
    return out


def _move(source, target):
    ensure(not os.path.lexists(target), "Both old and new Hub data exist; nothing will be overwritten")
    ensure(source.stat().st_dev == target.parent.stat().st_dev, "Hub migration requires one volume")
    if os.name == "nt":
        os.rename(source, target)  # Windows refuses an existing destination
        return
    import ctypes
    lib = ctypes.CDLL(None, use_errno=True)
    if sys.platform.startswith("linux") and hasattr(lib, "renameat2"):
        result = lib.renameat2(-100, os.fsencode(source), -100, os.fsencode(target), 1)
    elif sys.platform == "darwin" and hasattr(lib, "renamex_np"):
        result = lib.renamex_np(os.fsencode(source), os.fsencode(target), 4)
    else:
        raise RuntimeError("Atomic non-replacing rename unavailable; no files copied")
    if result:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


@contextmanager
def lease(root):
    flag = checked(root, LEGACY + "/agent-layout.v1")
    home = checked(root, "Agents")
    if not flag.exists() and home.exists():
        ensure(home.is_dir() and not any(home.iterdir()), "Agents already belongs to another folder; no data moved")
    folder(flag.parent)
    with GUARD, open(flag, "a+b") as f:
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            f.seek(0)
            value = f.read(len(MARK) + 1)
            if not value:
                ensure(not home.exists() or not any(home.iterdir()), "Unknown non-empty Agents folder")
                f.write(MARK)
                f.flush()
                os.fsync(f.fileno())
            else:
                ensure(value == MARK, "Unrecognized storage marker; no files moved")
            yield
        finally:
            if os.name == "nt":
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def plan(root, reverse=False):
    todo = []
    for old, new in pairs(root, reverse).items():
        a, b = (new, old) if reverse else (old, new)
        src = checked(root, a)
        if not src.exists():
            continue
        dst = checked(root, b)
        ensure(not dst.exists(), "Both versions of " + old + " exist; no data overwritten")
        ensure(src.is_file() == old.endswith((".json", ".txt")), "Unexpected folder or file type: " + old)
        plain(src, deep=True)
        todo.append((src, dst))
    ensure(len({str(b).casefold() for _, b in todo}) == len(todo), "Ambiguous storage layout")
    return todo


def snapshot(todo, at_end=False):
    """Same-volume digest and object identity check. No message content is logged."""
    records = []
    for i, pair in enumerate(todo):
        bases = [pair[int(at_end)]]
        while bases:
            path = bases.pop()
            info = plain(path)
            relative = path.relative_to(pair[int(at_end)]).as_posix()
            if path.is_dir():
                bases.extend(path.iterdir())
                records.append((i, relative, info.st_dev, info.st_ino, -1, ""))
            else:
                with path.open("rb") as f:
                    digest = hashlib.file_digest(f, "sha256").hexdigest()
                records.append((i, relative, info.st_dev, info.st_ino, info.st_size, digest))
    packed = json.dumps(sorted(records), ensure_ascii=True, separators=(",", ":")).encode()
    return {"files": sum(x[4] >= 0 for x in records), "dirs": sum(x[4] < 0 for x in records),
            "bytes": sum(max(x[4], 0) for x in records), "sha256": hashlib.sha256(packed).hexdigest()}


def migrate(location, reverse=False, *, verify=False, fail_at=None):
    """Prepare everything first, then rename. Never merge, follow links or replace."""
    root = valid_root(location)
    with lease(root):
        todo = plan(root, reverse)
        before = snapshot(todo) if verify else None
        done = []
        created = []
        try:
            for src, dst in todo:
                for parent in (dst.parent, *dst.parent.parents):
                    if parent == root or parent.exists():
                        break
                    created.append(parent)
                folder(dst.parent)
                checked(root, src.relative_to(root))
                checked(root, dst.relative_to(root))
                _move(src, dst)
                done.append((src, dst))
                if fail_at == len(done):
                    raise RuntimeError("Simulated interruption")
            if verify:
                ensure(snapshot(todo, at_end=True) == before, "Migration integrity check failed")
            if not reverse:
                for d in ("Agents/state", "Agents/providers/arena", "Agents/temporary"):
                    checked(root, d)
                folder(root / "Agents/state")
        except BaseException:
            for src, dst in reversed(done):
                _move(dst, src)
            for directory in sorted(set(created), key=lambda p: -len(p.parts)):
                if directory.exists() and not any(directory.iterdir()):
                    directory.rmdir()
            raise
    return done, before


# Only typed, absolute metadata paths are remapped. User text, commands,
# prompts, tokens, provider settings and unrelated project paths are opaque.
PATH_KEYS = frozenset(("folder", "path", "stored", "local_path", "local_dir", "file_path",
                       "abs_path", "saved_path", "messages_file", "agent_workspace"))


def remap(paths, value, exporting=False):
    """Store metadata in legacy logical coordinates for lossless rollback."""
    if not hasattr(paths, "_logical_paths"):
        return value
    root = Path(paths.workspace)
    # Prefix map, not a search/replace. No probing individual attachments.
    roots = paths._logical_paths

    def convert(item, key=None):
        if isinstance(item, dict):
            return {k: convert(v, k) for k, v in item.items()}
        if isinstance(item, (list, tuple)):
            return [convert(v) for v in item]
        if key not in PATH_KEYS or not isinstance(item, str) or not os.path.isabs(item):
            return item
        path = Path(item)
        if ".." in path.parts or not path.is_relative_to(root):
            return item
        for old, new in roots:
            origin, dest = (new, old) if exporting else (old, new)
            if path.is_relative_to(origin):
                return str(dest / path.relative_to(origin))
        return item

    return convert(value)


def configure(paths, root, profile):
    ensure(not profile or re.fullmatch(PROFILE, profile) and not profile.endswith("."),
           "Invalid Hub profile")
    root = valid_root(root)
    moved, _ = migrate(root)
    paths.migrated = [(str(a), str(b)) for a, b in moved]
    sfx = "." + profile if profile else ""
    public_suffix = "_" + profile if profile else ""
    paths.agents = str(root / "Agents")
    paths.agent_data = str(root / "Agents/state")
    paths.providers = str(root / "Agents/providers")
    paths.temporary = str(root / "Agents/temporary")
    paths.jobs_dir = str(root / "Agents/temporary/jobs")
    paths.output_dir = str(root / "Agents/temporary/output")
    paths.upload_dir = str(root / "Agents/temporary/uploads")
    paths.replies = str(root / "Agents/replies")
    paths.messages = str(root / "Agents/state" / ("messages" + sfx + ".json"))
    paths.attachments = str(root / "Agents/attachments")
    paths.team_dir = str(root / "Agents/state" / ("team" + sfx))
    paths.received = str(root / "Agents/received_files")
    paths.projects = str(root / "Agents" / ("projects" + public_suffix))
    paths.chats_root = str(root / "Agents" / ("chats" + public_suffix))
    paths.vision = str(folder(checked(root,"Agents/tests/vision")))
    mapping = [(root / k, root / v) for k, v in FIXED.items()]
    mapping.extend((root / folder, root / target) for folder, target in (
        ("chats" + public_suffix, "Agents/chats" + public_suffix),
        ("projects" + public_suffix, "Agents/projects" + public_suffix),
        (LEGACY + "/chats" + sfx, "Agents/state/chats" + sfx),
        (LEGACY + "/team" + sfx, "Agents/state/team" + sfx),
        (LEGACY + "/crew" + sfx, "Agents/state/crew" + sfx)))
    paths._logical_paths = sorted(mapping, key=lambda pair: -len(pair[0].parts))
    # Revalidate fixed path components even when no legacy migration was needed.
    for rel in set(pairs(root, reverse=True).values()):
        checked(root, rel)
    for d in (paths.chats_root, paths.received):
        folder(d)


def configure_public(paths, locations, profile):
    """Installed Hub layout. No legacy enumeration, migration or import.

    The trusted install path remains separately held by Paths. All write
    locations are under validated current-user locations. Identity is selected
    by the package marker before invoking this function.
    """
    ensure(isinstance(profile, str) and (not profile or
           re.fullmatch(PROFILE, profile) and not profile.endswith(".")), "Invalid Hub profile")
    token = "profile-" + profile if profile else "main"
    private = locations.private
    root = locations.state / "profiles" / token
    runtime = locations.runtime / token
    logs = locations.logs / token
    settings = locations.settings / token
    temporary = locations.temporary / token
    workspace = locations.public / "Workspace" / token
    chats = locations.chat_profile(profile)
    paths.workspace = str(workspace)
    paths.data = str(root)
    paths.config = str(settings / "hub.json")
    paths.legacy_config = paths.config  # never import or fall back to another profile
    paths.url_file = str(runtime / "tunnel_url.txt")
    paths.logs = str(logs)
    paths.log_file = str(logs / "hub.log.jsonl")
    paths.ext_dir = str(runtime / "arena_bridge_ext")
    paths.agents = str(root / "agents")
    paths.agent_data = str(root / "agents" / "state")
    paths.providers = str(root / "agents" / "providers")
    paths.temporary = str(temporary)
    paths.jobs_dir = str(temporary / "jobs")
    paths.output_dir = str(temporary / "output")
    paths.upload_dir = str(temporary / "uploads")
    paths.replies = str(root / "agents" / "replies")
    paths.messages = str(root / "agents" / "state" / "messages.json")
    paths.attachments = str(root / "agents" / "attachments")
    paths.team_dir = str(root / "agents" / "state" / "team")
    paths.received = str(chats / "received_files")
    paths.projects = str(workspace / "Projects")
    paths.chats_root = str(chats)
    paths.vision = str(root / "vision")
    paths.migrated = []
    paths._logical_paths = []
    # All descendants were selected by the host; validate every directory
    # without traversing or copying old data. Private directories are separate.
    for d in (root, runtime, logs, settings, temporary, workspace, chats,
              paths.agents, paths.agent_data, paths.providers, paths.jobs_dir,
              paths.output_dir, paths.upload_dir, paths.replies, paths.attachments,
              paths.team_dir, paths.received, paths.projects):
        p = Path(d)
        ensure(p.is_relative_to(private) or p.is_relative_to(locations.public))
        folder(p)


def protected(paths, path):
    """Only the normal chat exchange folders may be visible via folder grants."""
    if not hasattr(paths, "agents"):
        return False
    x = Path(os.path.realpath(path))
    if getattr(paths, "public_install", False):
        loc = paths.locations
        if any(x.is_relative_to(p) for p in (loc.install, loc.private, loc.modules)):
            return True
        if not paths.profile and x.is_relative_to(loc.chats / "profiles"):
            return True
        if x.is_relative_to(loc.public):
            return not any(x.is_relative_to(Path(p)) for p in
                           (paths.workspace, paths.chats_root, paths.received, paths.projects))
        return False
    if not x.is_relative_to(Path(paths.agents)):
        return False
    return not any(x.is_relative_to(Path(base)) for base in
                   (paths.received, paths.chats_root, paths.projects))


def diagnostics():
    return os.getenv("HUB_DIAGNOSTICS", "") == "1"


def append(path, data, *, limit=1024 * 1024):
    """No diagnostic activity on disk without opt-in. One hard-capped stream."""
    if not diagnostics():
        return
    try:
        with GUARD:
            path = Path(path)
            folder(path.parent)
            raw = data.encode("utf-8", "replace")[-limit:]
            if os.path.lexists(path):
                plain(path)
            truncate = path.exists() and path.stat().st_size + len(raw) > limit
            with open(path, "wb" if truncate else "ab") as out:
                out.write(raw)
    except (OSError, RuntimeError, ValueError):
        pass  # Diagnostics must not interrupt the user or a chat.


def record(path, item):
    if diagnostics():
        append(path, json.dumps(item, ensure_ascii=False, default=str) + "\n")


class ErrorStream(io.TextIOBase):
    """A bounded, explicitly enabled diagnostic sink for pythonw."""
    def __init__(self, filename):
        self.filename = filename

    @property
    def encoding(self):
        return "utf-8"

    def writable(self):
        return True

    def write(self, text):
        if diagnostics():
            append(self.filename, text, limit=256 * 1024)
        return len(text)


JOB_FILES = re.compile(r"[0-9a-f]{10}\.(out|err)\Z")
CMD_FILES = re.compile(r"cmd-[0-9]{6}-[0-9a-f]{6}\.log\Z")
DIAG_FILES = re.compile(r"diag-[0-9]{4}-[0-9]{2}-[0-9]{2}\.jsonl\Z")


def prune(directory, pattern, *, ttl=86400, budget=16 * 1024 * 1024, active=()):
    """Only temporary Hub files of a known kind, never personal/workspace files."""
    directory = Path(directory)
    try:
        if not directory.is_dir():
            return
        # Directory may be a user-supplied symlink; never follow it.
        valid_root(directory)
        entries = []
        for path in directory.iterdir():
            if not pattern.fullmatch(path.name) or path.stem in active:
                continue
            try:
                info = plain(path)
            except (RuntimeError, OSError):
                continue
            if stat.S_ISREG(info.st_mode):
                entries.append((info.st_mtime, path, info))
        used = 0
        now = time.time()
        for when, path, info in sorted(entries, reverse=True):
            used += info.st_size
            if now - when > ttl or (used > budget and now - when > 3600):
                check = plain(path)
                if os.path.samestat(check, info) and check.st_mtime_ns == info.st_mtime_ns:
                    path.unlink()
    except (OSError, RuntimeError):
        pass
