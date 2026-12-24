"""Declarative module registry. No package code, imports or arbitrary extraction."""
import hashlib
import io
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import tempfile
import zipfile

from core.contract import matches
from core import workspace
from core.engine import CORE_VERSION

ROOT = Path(__file__).resolve().parents[1]
CAT = ROOT / "catalog"
SCHEMA = json.loads((ROOT/"core/module.schema.json").read_bytes())
SIM_ID = "hub.model-similarity"
SIM_SCHEMA = json.loads((ROOT/"core/similarity.schema.json").read_bytes())
THERM_ID = "hub.temperatures"
THERM_SCHEMA = json.loads((ROOT/"core/thermal.schema.json").read_bytes())
TG_ID = "hub.telegram-preview"
TG_SCHEMA = json.loads((ROOT/"core/telegram-preview.schema.json").read_bytes())
TYPED_SCHEMAS = {SIM_ID: SIM_SCHEMA, THERM_ID: THERM_SCHEMA, TG_ID: TG_SCHEMA}
TYPED_FILES = {SIM_ID:"model-similarity-", THERM_ID:"temperatures-", TG_ID:"telegram-preview-"}
THERM_DEFAULT = {"unit":"C","refresh":"balanced","graph":"show"}
THERM_VALUES = {"unit":("C","F"),"refresh":("quick","balanced","calm"),"graph":("show","hide")}
def valid_thermal(value):
    return (type(value) is dict and set(value)==set(THERM_VALUES) and
            all(type(v) is str and v in THERM_VALUES[k] for k,v in value.items()))

LIMIT = 16384
PREFERENCE_VALUES = {
    "theme": frozenset(("dark","light","warm","graphite")),
    "accent": frozenset(("blue","sky","violet","green","teal","orange","pink","red","mono")),
    "language": frozenset(("uk","en")),
}
DEFAULT_PREFERENCES = {"theme":"dark","accent":"blue","language":"uk"}

def valid_preferences(value):
    return (type(value) is dict and set(value) == set(PREFERENCE_VALUES) and
            all(type(v) is str and v in PREFERENCE_VALUES[k] for k,v in value.items()))


def require(ok, reason="invalid"):
    if not ok:
        raise ValueError(reason)


def unique(pairs):
    d = dict(pairs)
    require(len(d) == len(pairs), "duplicate")
    return d


def read_json(raw):
    return json.loads(raw.decode("utf8"), object_pairs_hook=unique)


def guard(path):
    # Check every existing component below the known root, including junctions.
    cursor = ROOT
    for name in path.relative_to(ROOT).parts:
        require(name not in ("..", ".") and ":" not in name)
        cursor /= name
        try:
            st = cursor.lstat()
        except FileNotFoundError:
            continue
        require(not stat.S_ISLNK(st.st_mode) and not (getattr(st, "st_file_attributes", 0) & 1024), "link")
        require(stat.S_ISDIR(st.st_mode) or (stat.S_ISREG(st.st_mode) and st.st_nlink == 1), "unsafe")
    return path


def bounded(path, limit=LIMIT):
    with guard(path).open("rb") as f:
        data = f.read(limit + 1)
    require(len(data) <= limit, "size")
    return data


def manifest(raw):
    require(len(raw) <= LIMIT, "size")
    m = read_json(raw)
    require(type(m) is dict, "schema")
    mid = m.get("id")
    require(type(mid) is str, "id")
    typed = mid in TYPED_SCHEMAS
    work = type(m.get("view")) is dict and m["view"].get("type")=="workspace"
    if work:
        require(not typed and workspace.validate(m), "workspace schema")
    else:
        require(matches(TYPED_SCHEMAS[mid] if typed else SCHEMA, m), "schema")
    require(not PureWindowsPath(m["id"]).is_reserved() and
            m["id"].split(".")[0] not in ("core", "system") and
            "\n" not in m["id"] + m["version"], "name")
    if not typed and not work:
        require(type(m["command"]["step"]) is int)
    require(m.get("attachTo") != m["id"], "cycle")
    json.dumps(m, ensure_ascii=False).encode("utf8")
    return m


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def pack(raw):
    manifest(raw)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(zipfile.ZipInfo("module.json"), raw)
    return buf.getvalue()


def unpack(data, expected):
    require(len(data) <= LIMIT + 512 and digest(data) == expected, "digest")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        require(len(z.infolist()) == 1, "entries")
        info = z.infolist()[0]
        require(info.orig_filename == "module.json" and info.filename == info.orig_filename
                and not info.extra and not info.flag_bits and not info.header_offset
                and not (info.external_attr & 0x410)
                and stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG)
                and info.compress_type == zipfile.ZIP_STORED
                and info.file_size == info.compress_size <= LIMIT, "archive")
        raw = z.read(info)
    require(pack(raw) == data, "noncanonical")
    return raw


def atomic(path, data):
    guard(path.parent).mkdir(parents=True, exist_ok=True)
    guard(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def catalog():
    index = read_json(bounded(CAT/"index.json"))
    entries = {}
    for i, pin in enumerate(index):
        require(type(pin) is dict and type(pin.get("size")) is int)
        filename = pin.get("file")
        if filename is None:
            require(set(pin) == {"version","size","sha256"}, "catalog shape")
            filename = f"pulse-{i}.zip"
        else:
            require(set(pin) == {"id","file","version","size","sha256"} and isinstance(pin["id"], str) and pin["id"] in TYPED_FILES and
                    isinstance(pin["version"],str) and re.fullmatch(r"(?:0|[1-9][0-9]{0,3})[.](?:0|[1-9][0-9]{0,3})[.](?:0|[1-9][0-9]{0,3})",pin["version"]) and
                    filename == TYPED_FILES[pin["id"]] + pin["version"] + ".zip", "catalog path")
        blob = bounded(CAT/filename, LIMIT + 512)
        raw = unpack(blob, pin["sha256"])
        m = manifest(raw)
        require(len(blob) == pin["size"] and m["version"] == pin["version"])
        require(m["id"] == pin.get("id", "demo.pulse"), "catalog identity")
        versions = entries.setdefault(m["id"], {})
        require(m["version"] not in versions)
        versions[m["version"]] = raw
    return entries


def versions_of(rows):
    return sorted(rows, key=lambda s: tuple(map(int, s.split("."))))


class Registry:
    def __init__(self, root, *, catalog_provider=None):
        self.catalog_provider = catalog_provider or catalog
        self.local = guard(root/"modules/local")
        self.installed = guard(root/"modules/installed")
        self.state = guard(root/"runtime/state.json")
        for folder in (self.local, self.installed):
            folder.mkdir(exist_ok=True, parents=True)

    def load(self):
        if not guard(self.state).exists():
            return {"revision": 0, "modules": {}, "values": {}, "order": []}
        return read_json(bounded(self.state, 1024 * 1024))

    def path(self, mid, version):
        return guard(self.installed/mid/version/"module.json")

    def inspect(self, state):
        issues, items = [], {}
        try:
            source = self.catalog_provider()
        except Exception:
            source = {}
            issues.append("catalog")
        for mid, rows in source.items():
            history = versions_of(rows)
            rec = state["modules"].get(mid, {})
            current = rec.get("version")
            if current is not None and current not in history:
                issues.append("integrity")
                continue
            version = current or history[0]
            pos = history.index(version)
            m = manifest(rows[version])
            if m["view"]["type"]=="workspace":
                issues.append("local-only"); continue
            valid = True
            if current:
                try:
                    require(bounded(self.path(mid, version)) == rows[version])
                except (ValueError, OSError):
                    valid = False
                    issues.append("integrity")
            items[mid] = dict(m, local=False, installed=bool(current), valid=valid,
                              enabled=bool(rec.get("enabled") and valid),
                              previous=rec.get("previous"), next=history[pos+1] if current and pos+1 < len(history) else None)
        for folder in guard(self.local).iterdir():
            if folder.name == "AGENTS.md":
                continue
            try:
                guard(folder)
                require(folder.is_dir() and {p.name for p in folder.iterdir()} == {"module.json"})
                raw = bounded(folder/"module.json")
                m = manifest(raw)
                mid = m["id"]
                require(folder.name == mid)
                if mid == "demo.pulse" or mid in TYPED_SCHEMAS or mid in items or mid in state["modules"] and "version" in state["modules"][mid]:
                    issues.append("conflict")
                    continue
                rec = state["modules"].get(mid, {})
                items[mid] = dict(m, local=True, installed=True, valid=True, previous=None, next=None,
                                  enabled=bool(rec.get("enabled") and rec.get("pin") == digest(raw)), pin=digest(raw))
            except Exception:
                issues.append("local")
        for mid, item in items.items():
            if item["view"]["type"] == "counter":
                item["value"] = state["values"].get(mid, 0)
            elif item["view"]["type"]=="workspace":
                saved = state.get("workspaceValues",{}).get(mid,{})
                item["controls"] = workspace.controls(item,saved,item["pin"])
            elif mid == THERM_ID:
                saved = state.get("moduleSettings",{}).get(mid)
                item["settings"] = dict(saved) if valid_thermal(saved) else dict(THERM_DEFAULT)
            if not item["local"]:
                item["removedVersion"] = state["modules"].get(mid,{}).get("removedVersion")
        return {"core": CORE_VERSION, "items": list(items.values()), "issues": issues, "revision": state["revision"],
                "order": state["order"], "preferences": dict(state["preferences"])
                if valid_preferences(state.get("preferences")) else dict(DEFAULT_PREFERENCES)}

    def snapshot(self):
        return self.inspect(self.load())

    def act(self, event):
        state = self.load()
        require(event["revision"] == state["revision"], "stale")
        mid, op = event["id"], event["op"]
        view = self.inspect(state)
        items = {m["id"]: m for m in view["items"]}
        records = state["modules"]
        if op == "preferences":
            require(mid == "" and set(event) == {"op","id","revision","preferences"} and
                    valid_preferences(event.get("preferences")), "preferences")
            state["preferences"] = dict(event["preferences"])
        elif op == "order":
            enabled = {("models" if k == SIM_ID else k) for k, m in items.items() if m["enabled"]}
            order = event["order"]
            base = enabled | {"home", "modules", "chat"}
            # Older clients saved sidebar order before Models became a permanent page.
            # Accept their exact three native ids; the new shell appends Models on read.
            require(isinstance(order,list) and len(order)==len(set(order)) and set(order) in (base,base | {"models"}))
            state["order"] = order + [k for k in state["order"] if k not in order]
        else:
            require(mid in items)
            item = items[mid]
            rec = records.setdefault(mid, {})
            if op in ("install", "update", "rollback"):
                require(not item["local"])
                target = {"install":item["version"], "update":item["next"], "rollback":item["previous"]}[op]
                rows = self.catalog_provider()[mid]
                if "targetVersion" in event:
                    choice = event["targetVersion"]
                    require(op in ("install", "update") and type(choice) is str and choice in rows, "target version")
                    if op == "update":
                        require(versions_of(rows).index(choice) > versions_of(rows).index(item["version"]), "newer version required")
                    target = choice
                require(bool(target) and (op == "install") != item["installed"])
                raw = rows[target]
                path = self.path(mid, target)
                if not path.exists():
                    atomic(path, raw)
                require(bounded(path) == raw, "integrity")
                rec.update(version=target, previous=rec.get("version") if op == "update" else None)
                rec.pop("removedVersion",None)
            elif op == "uninstall":
                require(set(event)=={"op","id","revision"} and not item["local"] and item["installed"], "uninstall")
                rec.update(removedVersion=item["version"], enabled=False, previous=None)
                rec.pop("version",None)  # lose no data or user-local files; allow intentional reinstall
            elif op == "workspace-set":
                require(set(event)=={"op","id","revision","pin","field","value"} and item["local"] and item["enabled"] and
                        item["valid"] and item["view"]["type"]=="workspace" and event["pin"]==item["pin"], "workspace")
                fields={f["id"]:f for f in item["view"]["fields"]}
                fid=event["field"]; require(type(fid) is str and fid in fields and workspace.accepts(fields[fid],event["value"]), "field")
                vals=dict(item["controls"]); vals[fid]=event["value"]
                state.setdefault("workspaceValues",{})[mid]={"pin":item["pin"],"values":vals}
            elif op == "thermal-settings":
                require(set(event)=={"op","id","revision","settings"} and mid==THERM_ID and
                        item["installed"] and item["enabled"] and item["valid"] and valid_thermal(event.get("settings")),"thermal settings")
                state.setdefault("moduleSettings",{})[mid]=dict(event["settings"])
            elif op in ("enable", "disable"):
                require(item["installed"] and item["valid"])
                rec["enabled"] = op == "enable"
                if item["local"]:
                    require(event.get("pin") == item["pin"])
                    rec["pin"] = item["pin"]
            elif op == "increment":
                require(item["enabled"] and item["view"]["type"] == "counter")
                state["values"][mid] = min(999999999, item["value"] + item["command"]["step"])
            else:
                raise ValueError("operation")
        state["revision"] += 1
        result = self.inspect(state)
        if op in ("install", "update", "rollback", "enable"):
            check = next(m for m in result["items"] if m["id"] == mid)
            require(check["valid"] and (op != "enable" or check["enabled"]))
        payload = json.dumps(state).encode()
        require(len(payload) <= 1024 * 1024)
        atomic(self.state, payload)
        return result



