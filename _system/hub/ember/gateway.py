"""Read-only compatibility with the original Mistral Gateway desktop folder.

The primary native Hub scans the user's local Desktop at startup. No requests, migration, environment override, shell command, or file
creation occurs during discovery. There is no write API for config.json.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat
from typing import NamedTuple

NAME = "Mistral Gateway"
LIMIT = 1_048_576
FIELDS = ("port","language","theme","contexts","disabled_models","prompt_state")


class Snapshot(NamedTuple):
    status: str
    data: dict

    def __repr__(self):
        return "Gateway snapshot (%s)" % self.status

    __str__ = __repr__


def desktop_folder():
    """Use the same Windows known folder as the desktop version, including redirection."""
    if os.name != "nt":
        return None
    import ctypes
    from uuid import UUID
    from ctypes import wintypes

    identifier = (ctypes.c_ubyte*16).from_buffer_copy(
        UUID("B4BFCC3A-DB2C-424C-B029-7FE99A87C641").bytes_le)
    result = ctypes.c_wchar_p()
    try:
        hr=ctypes.windll.shell32.SHGetKnownFolderPath(
            ctypes.byref(identifier), 0, None, ctypes.byref(result))
        if hr == 0 and result.value:
            return Path(result.value)
    except (AttributeError,OSError):
        pass
    finally:
        if result:
            ctypes.windll.ole32.CoTaskMemFree(result)
    try:
        buffer=ctypes.create_unicode_buffer(32768)
        if ctypes.windll.shell32.SHGetFolderPathW(None,16,None,0,buffer)==0 and buffer.value:
            return Path(buffer.value)
    except (AttributeError,OSError):
        pass
    return None


def _verify_entry(info, directory):
    if getattr(info,"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("reparse")
    if directory:
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError("directory")
    elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("file")


def _verify_root(desktop):
    if not isinstance(desktop,Path) or not desktop.is_absolute() or ".." in desktop.parts:
        raise ValueError("location")
    if os.name == "nt":
        import ctypes
        if (len(desktop.drive)!=2 or not desktop.drive[0].isalpha()
                or desktop.anchor != desktop.drive + "\\"
                or ctypes.windll.kernel32.GetDriveTypeW(str(desktop.anchor)) not in (2,3,6)):
            raise ValueError("location")
    for item in (*reversed(desktop.parents),desktop):
        _verify_entry(item.lstat(),True)
    return desktop / NAME


def _distinct_fields(pairs):
    result={}
    for name,value in pairs:
        if name in result:
            raise ValueError("duplicate")
        result[name]=value
    return result


def _validate(raw, models, sizes):
    if not isinstance(raw,dict):
        raise ValueError("schema")
    data={}
    key=raw.get("api_key","")
    if not isinstance(key,str):
        raise ValueError("schema")
    key=key.strip()
    if key and (not 8 <= len(key) <= 4096 or any(not 33 <= ord(c) <=126 for c in key)):
        raise ValueError("schema")
    if key:
        data["api_key"]=key
    if type(raw.get("port")) is int and 1024<=raw["port"]<=65535:
        data["port"]=raw["port"]
    if raw.get("theme") in ("light","dark","system"):
        data["theme"]=raw["theme"]
    if raw.get("language") in ("uk","en","auto"):
        data["language"]=raw["language"]
    # Treat the original custom models file as a suggestion, not permission
    # to open it or to grant background writes. Purely lexical on discovery.
    path=raw.get("workbuddy_path")
    if os.name=="nt" and isinstance(path,str) and 0<len(path)<1024:
        hint=Path(path)
        if (hint.is_absolute() and len(hint.drive)==2 and hint.drive[0].isalpha()
                and hint.name.lower()=="models.json" and ".." not in hint.parts
                and all(not os.path.isreserved(part) for part in hint.parts[1:])):
            data["workbuddy_hint"]=str(hint)
    if isinstance(raw.get("contexts"),dict):
        data["contexts"]={k:n for k,n in raw["contexts"].items()
                          if k in models and type(n) is int and n in sizes}
    if isinstance(raw.get("disabled_models"),list):
        data["disabled_models"]=sorted({v for v in raw["disabled_models"]
                                       if isinstance(v,str) and v in models})
    if isinstance(raw.get("prompt_state"),dict):
        prefs={}
        for model,spec in raw["prompt_state"].items():
            if model not in models or not isinstance(spec,dict):
                continue
            enabled=spec.get("enabled",True)
            mode=spec.get("mode","first_turn")
            if type(enabled) is bool and mode in ("first_turn","always"):
                prefs[model]={"enabled":enabled,"mode":mode}
        data["prompt_state"]=prefs
    return data


def read(desktop, models, sizes):
    if desktop is None:
        return Snapshot("isolated",{})
    try:
        folder=_verify_root(desktop)
        try:
            info=folder.lstat()
        except FileNotFoundError:
            return Snapshot("missing",{})
        _verify_entry(info,True)
        path=folder / "config.json"
        try:
            first=path.lstat()
        except FileNotFoundError:
            return Snapshot("empty",{})
        _verify_entry(first,False)
        if first.st_size > LIMIT:
            return Snapshot("invalid",{})
        with path.open("rb") as stream:
            opened=os.fstat(stream.fileno())
            _verify_entry(opened,False)
            if not os.path.samestat(first,opened):
                return Snapshot("blocked",{})
            if _verify_root(desktop)!=folder:
                return Snapshot("blocked",{})
            current=folder.lstat()
            _verify_entry(current,True)
            if not os.path.samestat(info,current):
                return Snapshot("blocked",{})
            raw=stream.read(LIMIT+1)
            final=os.fstat(stream.fileno())
            if len(raw)>LIMIT or len(raw)!=first.st_size or first.st_mtime_ns!=final.st_mtime_ns:
                return Snapshot("invalid",{})
    except (ValueError, OSError, RuntimeError):
        return Snapshot("blocked",{})
    try:
        obj=json.loads(raw.decode("utf-8-sig"),object_pairs_hook=_distinct_fields)
        data=_validate(obj,models,sizes)
        return Snapshot("ready" if data.get("api_key") else "settings",data)
    except (TypeError,ValueError,RecursionError,OverflowError):
        return Snapshot("invalid",{})


def create_folder(desktop):
    """Explicit native button only; never create or update a settings file."""
    if desktop is None:
        return False
    try:
        target=_verify_root(desktop)
        target.mkdir(parents=False,exist_ok=False)
        _verify_entry(target.lstat(),True)
        return True
    except (ValueError,OSError,RuntimeError):
        return False
