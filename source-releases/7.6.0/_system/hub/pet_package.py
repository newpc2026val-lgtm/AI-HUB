"""Offline first-party package resolver. No remote requests, extraction, execution,
or executable trust from local/GitHub manifests. Host supplies explicitly selected
source and profile-isolated installed roots. Registry owns transaction lock.
"""
from contextlib import contextmanager
import hashlib
import os
import secrets
from hub_modules import _checked, _ordinary, _absolute, _read, require, ModuleError

PET_ID="hub.pet"
VERSION="1.0.0"
PINS={'first-party-package.json': (767, 'c184dcd4dc154ec9dffe87ba9bb6aa4fce1f279fecb56bbee3f623302a2373d8'), 'orbit.js': (27943, '1093672e9993c1b560a0a1fd7c3b0600faf30a0486d05bb00736297ede133211'), 'orbit.css': (15893, '99703d64e9bcfeda1d66725c8e52cabf872aca2413905944ca9a710ae988987c')}
PET_RECORD={"manifest":{"id":PET_ID,"apiVersion":1,"version":VERSION,
  "title":{"uk":"Улюбленець Orbit","en":"Orbit companion"},
  "description":{"uk":"Місцевий анімований улюбленець на головній.","en":"Local animated companion on the Home page."},
  "routes":[],"permissions":[],"icon":"sparkles"},
  "manifestHash":PINS["first-party-package.json"][1],"source":"builtin"}
ASSETS={"orbit.js":"text/javascript","orbit.css":"text/css"}

def _target(root):return root/PET_ID/VERSION

def _read_bundle(path):
    path=_checked(path,directory=True)
    require(os.path.lexists(path),"Pet package missing",404)
    _ordinary(path,True)
    require({p.name for p in path.iterdir()}==set(PINS),"Unexpected pet package content",409)
    data={}
    for name,(size,digest) in PINS.items():
        fp=_checked(path/name);_ordinary(fp,False)
        first=fp.lstat()
        require(first.st_size==size,"Pet artifact size mismatch",409)
        try:
            with fp.open("rb") as stream:
                require(os.path.samestat(first,os.fstat(stream.fileno())),"Pet artifact replaced",409)
                raw=stream.read(size+1)
        except OSError:raise ModuleError("Pet artifact unreadable",409) from None
        _ordinary(fp,False)
        require(os.path.samestat(first,fp.lstat()) and len(raw)==size and
                hashlib.sha256(raw).hexdigest()==digest,"Pet artifact integrity mismatch",409)
        data[name]=raw
    _ordinary(path,True)
    require({p.name for p in path.iterdir()}==set(PINS),"Pet package changed",409)
    return data

def _status(path):
    if path is None:return "absent"
    try:
        _checked(path,directory=True)
        if not os.path.lexists(path):return "absent"
        _read_bundle(path);return "valid"
    except (OSError,ModuleError):return "damaged"

def _erase_owned(path, *, partial=False):
    # No recursion, unexpected/tampered directories retained.
    try:
        _checked(path,directory=True);_ordinary(path,True)
        names={p.name for p in path.iterdir()}
        require(names <= set(PINS),"Unexpected pet package content",409)
        if not partial:_read_bundle(path)
        for name in names:
            fp=_checked(path/name);_ordinary(fp,False)
            if not partial:
                raw=_read(fp,PINS[name][0])
                require(len(raw)==PINS[name][0] and hashlib.sha256(raw).hexdigest()==PINS[name][1],
                        "Pet package changed",409)
            fp.unlink()
        path.rmdir()
        return True
    except (OSError,ModuleError):return False

class PetPackageInstaller:
    def __init__(self, installed_root, *, source_root=None):
        self.installed_root=_absolute(installed_root)
        self.source_root=_absolute(source_root) if source_root is not None else None
        _checked(self.installed_root,directory=True)
        if self.source_root is not None:
            _checked(self.source_root,directory=True)
            require(not self.source_root.is_relative_to(self.installed_root) and
                    not self.installed_root.is_relative_to(self.source_root),
                    "Pet source and installed roots must not overlap")
        self.dest=_target(self.installed_root)
        self.source=_target(self.source_root) if self.source_root is not None else None
    def status(self):return {"installed":_status(self.dest),"source":_status(self.source)}
    def installed_valid(self):return _status(self.dest)=="valid"
    def read_asset(self,name):
        require(isinstance(name,str) and name in ASSETS,"Unknown pet artifact",404)
        return _read_bundle(self.dest)[name],ASSETS[name]
    def _publish(self):
        physical=_status(self.dest)
        if physical=="valid":return False # approved state still required
        require(physical=="absent","Damaged pet package retained; repair manually",409)
        require(self.source is not None,"Select a trusted local pet package first",409)
        raw=_read_bundle(self.source)
        parent=_checked(self.dest.parent,directory=True,create=True)
        stage=parent/(".pet-stage-"+secrets.token_hex(12));stage.mkdir()
        try:
            for name,data in raw.items():
                with (stage/name).open("xb") as stream:
                    stream.write(data);stream.flush();os.fsync(stream.fileno())
            _read_bundle(stage)
            _checked(self.dest,directory=True)
            require(not os.path.lexists(self.dest),"Pet destination changed",409)
            # Same-volume rename; Windows refuses destination replacement.
            os.rename(stage,self.dest)
        finally:
            if os.path.lexists(stage):_erase_owned(stage,partial=True)
        return True
    @contextmanager
    def transition(self,op):
        """Called only with ModuleRegistry profile writer lock. State-commit failure
        reverses verified publication/retirement; crashes never grant activation.
        """
        if op=="install":
            created=self._publish()
            try:
                require(self.installed_valid(),"Pet package invalid",409);yield
            except BaseException:
                if created:_erase_owned(self.dest)
                raise
        elif op=="uninstall":
            current=_status(self.dest)
            require(current!="damaged","Damaged pet package retained; disable or repair manually",409)
            if current=="absent":
                yield;return
            retired=self.dest.parent/(".pet-retired-"+secrets.token_hex(12))
            _read_bundle(self.dest)
            require(not os.path.lexists(retired),"Pet retirement collision",409)
            os.rename(self.dest,retired)
            try:
                yield
            except BaseException:
                if not os.path.lexists(self.dest) and _status(retired)=="valid":os.rename(retired,self.dest)
                raise
            else:
                # State is committed disabled; failed cleanup retains quarantine.
                _erase_owned(retired)
        elif op=="enable":
            require(self.installed_valid(),"Pet package unavailable",409);yield
        elif op=="disable":yield
        else:raise ModuleError("Unknown first-party package action",400)
