"""Manual release review for the pinned public feed. No self-install or startup I/O.

Only the built-in repository and Ed25519 public key are trusted. A private
repository is opened in the owner's browser, never via a borrowed credential.
Package bytes stay local. Nothing here launches or replaces an application.
"""
from __future__ import annotations
from dataclasses import dataclass
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import tempfile
import threading


# Set only during an approved build. Empty values intentionally do not contact
# GitHub or trust a signer retrieved from the same untrusted package.
REPOSITORY = "newpc2026val-lgtm/AI-HUB"
PUBLIC_KEY_HEX = "38842bb01ba6bbe545c3391c36ac6544dd3c557795a25a93e3cc683caa0a6b8f"
PUBLIC_FEED = True
SCHEMA = "ai-sync-hub/release-1"
PLATFORM = "windows-x64"
MAX_ASSET = 1024 * 1024 * 1024
MAX_MANIFEST = 8192
META_LIMIT = 1024 * 1024
VERSION = re.compile(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}")
REPO = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?/[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
HEX = re.compile("[0-9a-f]{64}")


class ReviewError(ValueError):
    """Only short, local error codes cross the UI boundary."""


def require(ok, reason="invalid"):
    if not ok:
        raise ReviewError(reason)


def version(text):
    require(type(text) is str and VERSION.fullmatch(text), "version")
    return tuple(map(int, text.split(".")))


@dataclass(frozen=True)
class Channel:
    repository: str = REPOSITORY
    public_key: str = PUBLIC_KEY_HEX
    public: bool = PUBLIC_FEED

    def repo(self):
        repo = self.repository
        require(type(repo) is str and REPO.fullmatch(repo) and ".." not in repo and
                not repo.endswith(".") and not repo.lower().endswith(".git"), "unconfigured")
        return repo

    def releases_url(self):
        return "https://github.com/" + self.repo() + "/releases"

    def key(self):
        require(type(self.public_key) is str and HEX.fullmatch(self.public_key)
                and self.public_key != "0" * 64, "unconfigured")
        return bytes.fromhex(self.public_key)


@dataclass(frozen=True)
class Asset:
    release: str
    filename: str
    size: int
    digest: str

    def validate(self):
        version(self.release)
        require(self.filename in (f"AI-Sync-Hub-v{self.release}-win-x64.exe",
                                  f"AI-Sync-Hub-v{self.release}-win-x64.zip"))
        require(type(self.size) is int and 0 < self.size <= MAX_ASSET)
        require(type(self.digest) is str and HEX.fullmatch(self.digest))
        return self


def _json(data, maximum):
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs))
        return obj
    require(isinstance(data, bytes) and 0 < len(data) <= maximum)
    try:
        result = json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    except (ValueError, RecursionError):
        raise ReviewError("invalid") from None
    require(type(result) is dict)
    return result


def signed_content(channel, asset):
    """Exact bytes to sign off-device. Never accepts a private key."""
    asset.validate()
    data = {"schema":SCHEMA, "repository":channel.repo(), "version":asset.release,
            "platform":PLATFORM, "asset":asset.filename, "size":asset.size,
            "sha256":asset.digest}
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode("ascii")


def review_manifest(data, channel):
    public_key = channel.key()
    item = _json(data, MAX_MANIFEST)
    require(set(item)=={"schema","repository","version","platform","asset","size","sha256","signature"})
    require(item["schema"]==SCHEMA and item["platform"]==PLATFORM)
    require(item["repository"]==channel.repo(), "repository")
    asset = Asset(item["version"],item["asset"],item["size"],item["sha256"]).validate()
    signature = item["signature"]
    require(type(signature) is str and re.fullmatch("[0-9a-f]{128}", signature), "signature")
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        Ed25519PublicKey.from_public_bytes(public_key).verify(
            bytes.fromhex(signature), signed_content(channel, asset))
    except ImportError:
        raise ReviewError("unavailable") from None
    except Exception:
        raise ReviewError("signature") from None
    return asset


def github_release(data, channel):
    """Validate an official releases/latest response. Metadata is never authority to install."""
    release = _json(data, META_LIMIT)
    require(release.get("draft") is False and release.get("prerelease") is False)
    tag = release.get("tag_name")
    require(type(tag) is str and tag.startswith("v"),"version")
    version(tag[1:])
    root = channel.releases_url()
    require(release.get("html_url") == root+"/tag/"+tag, "repository")
    require(type(release.get("assets")) is list and len(release["assets"])<=100)
    candidates = []
    for raw in release["assets"]:
        require(type(raw) is dict)
        name = raw.get("name")
        if name not in (f"AI-Sync-Hub-{tag}-win-x64.exe", f"AI-Sync-Hub-{tag}-win-x64.zip"):
            continue
        require(raw.get("state")=="uploaded" and raw.get("browser_download_url")==
                root+"/download/"+tag+"/"+name,"repository")
        digest = raw.get("digest")
        require(type(digest) is str and digest.startswith("sha256:"), "integrity")
        asset = Asset(tag[1:], name, raw.get("size"), digest[7:]).validate()
        require(not any(a.filename==name for a in candidates))
        candidates.append(asset)
    require(candidates, "unavailable")
    return tuple(candidates)


def check_latest(channel, *, confirmed=False):
    """One anonymous metadata request, only for builds explicitly using a public feed."""
    require(confirmed is True and channel.public is True, "private")
    repo = channel.repo()
    channel.key()
    conn = http.client.HTTPSConnection("api.github.com", timeout=6)
    try:
        conn.request("GET", f"/repos/{repo}/releases/latest",
                     headers={"Accept":"application/vnd.github+json",
                              "User-Agent":"AI-Sync-Hub-release-review",
                              "X-GitHub-Api-Version":"2026-03-10"})
        response = conn.getresponse()
        if response.status == 404:
            raise ReviewError("unavailable")
        require(response.status==200,"offline")  # never follow redirects
        return github_release(response.read(META_LIMIT+1),channel)
    except (OSError,http.client.HTTPException):
        raise ReviewError("offline") from None
    finally:
        conn.close()


def _local(path, *, file=False):
    path = Path(path)
    require(path.is_absolute() and ".." not in path.parts and path!=Path(path.anchor), "location")
    if os.name=="nt":
        require(re.fullmatch(r"[a-zA-Z]:",path.drive) and not any(":" in x for x in path.parts[1:]), "location")
        import ctypes
        require(ctypes.windll.kernel32.GetDriveTypeW(path.anchor) in (2,3,6), "location")
    for part in (*reversed(path.parents),path):
        require(not part.is_symlink() and not getattr(part,"is_junction",lambda:False)(),"location")
    if file:
        require(path.is_file(),"location")
    return path


def _digest(source, *, output=None, cancel=None):
    fingerprint, size = hashlib.sha256(), 0
    with source.open("rb") as stream:
        while block:=stream.read(1024*1024):
            require(not cancel or not cancel.is_set(),"cancelled")
            size += len(block)
            require(size<=MAX_ASSET,"size")
            fingerprint.update(block)
            if output is not None:
                output.write(block)
    require(size>0,"size")
    return size, fingerprint.hexdigest()


def checksum(path, *, cancel=None):
    """A lone digest does not authenticate the publisher or authorize staging."""
    path = _local(path,file=True)
    require(path.suffix.lower() in (".exe",".zip"), "invalid")
    return _digest(path,cancel=cancel)


def manifest_bytes(path):
    path = _local(path,file=True)
    require(path.suffix.lower()==".json","invalid")
    with path.open("rb") as file:
        return file.read(MAX_MANIFEST+1)


def verify(path, data, channel, *, metadata=None, cancel=None):
    approved = review_manifest(data,channel)
    if metadata is not None:
        require(approved in metadata,"integrity")
    source = _local(path,file=True)
    require(source.name==approved.filename,"filename")
    require(_digest(source,cancel=cancel)==(approved.size,approved.digest),"integrity")
    return approved


def stage_verified(path, data, channel, current, *, confirmed=False, metadata=None, cancel=None):
    """Make an inert, side-by-side pending copy. Never install, run, or edit an archive."""
    require(confirmed is True,"consent")
    asset = review_manifest(data,channel)
    require(version(asset.release)>version(current),"older")
    if metadata is not None:
        require(asset in metadata,"integrity")
    source = _local(path,file=True)
    require(source.name==asset.filename,"filename")
    base = _local(os.environ.get("LOCALAPPDATA",""))
    require("999" not in base.parts,"location")
    folder = _local(base / "AI Sync Hub" / "Pending Updates")
    target = _local(folder / ("v"+asset.release))
    require(not target.exists(),"exists")
    require(not source.is_relative_to(folder),"location")
    folder.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder,prefix=".review-") as tmp:
        # Keep the package inert even if the dialog is interrupted midway.
        pending = Path(tmp)/"bundle"
        pending.mkdir()
        with (pending/"package.pending").open("xb") as stream:
            actual = _digest(source,output=stream,cancel=cancel)
            stream.flush()
            os.fsync(stream.fileno())
        require(actual == (asset.size, asset.digest),"integrity")
        with (pending/"release.json").open("xb") as manifest:
            manifest.write(data)
        require(not cancel or not cancel.is_set(),"cancelled")
        require(not target.exists(),"exists")
        pending.rename(target)
    return target


def open_review(owner, current, language, *, _channel=None):
    """Native UI only. The web renderer cannot select files or authorize a copy."""
    from concurrent.futures import ThreadPoolExecutor
    from PySide6.QtCore import Qt, QTimer, QUrl
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                                   QMessageBox, QPushButton, QVBoxLayout)
    existing = getattr(owner, "_update_review", None)
    if existing:
        existing.raise_()
        existing.activateWindow()
        return existing

    tr = lambda uk,en: en if language=="en" else uk
    channel = _channel or Channel()
    try:
        page = channel.releases_url()
    except ReviewError:
        page = ""
    try:
        ready = bool(page and channel.key())
    except ReviewError:
        ready = False
    dialog = QDialog(owner)
    dialog.setObjectName("releaseReview")
    owner._update_review = dialog
    dialog.setWindowTitle(tr("Оновлення AI Sync Hub","AI Sync Hub updates"))
    dialog.setMinimumWidth(532)
    dialog.resize(586, 348)
    dialog.setWindowModality(Qt.WindowModality.WindowModal)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(24,22,24,22)
    layout.setSpacing(12)
    theme = getattr(getattr(owner,"hub",None),"config",{})
    dark = theme.get("theme") in ("dark","graphite") or dialog.palette().window().color().lightness()<100
    bg, panel, text, dim, edge = (("#14191f","#1e2630","#f0f5fc","#b1bfce","#354353") if dark else
                                   ("#f7f9fc","#ffffff","#15243a","#506175","#d9e1ec"))
    dialog.setStyleSheet(f"""
        QDialog#releaseReview {{background:{bg};}}
        QLabel {{color:{text};font:14px 'Segoe UI';background:transparent;}}
        QLabel#version {{font:600 22px 'Segoe UI';}}
        QLabel#muted {{color:{dim};font:13px 'Segoe UI';}}
        QLineEdit {{font:12px Consolas;padding:8px;background:{panel};color:{text};
                    border:1px solid {edge};border-radius:7px;}}
        QPushButton {{color:{text};font:600 13px 'Segoe UI';padding:8px 12px;
                      border:1px solid {edge};background:{panel};border-radius:9px;}}
        QPushButton:hover,QPushButton:focus {{border:1px solid #398fe0;}}
        QPushButton#primary {{background:#096abc;border:1px solid #096abc;color:white;}}
        QPushButton#primary:hover,QPushButton#primary:focus {{background:#075b9f;border:1px solid #51a8f3;}}
        QPushButton:disabled {{color:{dim};}}
    """)

    def label(value, name="muted", container=None):
        widget=QLabel()
        widget.setObjectName(name)
        widget.setTextFormat(Qt.TextFormat.PlainText)
        widget.setWordWrap(True)
        widget.setText(value)
        widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        (container or layout).addWidget(widget)
        return widget
    header=QHBoxLayout()
    layout.addLayout(header)
    label("AI Sync Hub  "+current,"version",header)
    header.addStretch()
    label(channel.repository if page else tr("Локальна збірка","Local build"))
    info = label("", "status")
    info.setMinimumHeight(54)
    hash_label = label("SHA-256")
    hash_label.hide()
    digest = QLineEdit()
    digest.setReadOnly(True)
    digest.ensurePolished()
    digest.setMinimumWidth(digest.fontMetrics().horizontalAdvance("0"*64)+30)
    digest.setObjectName("fingerprint")
    digest.hide()
    layout.addWidget(digest)
    layout.addStretch()
    label(tr("Файли залишаються на цьому ПК. Програма не встановлює та не запускає оновлення.",
             "Files stay on this PC. The app never installs or runs an update."))
    if ready:
        info.setText(tr("Виберіть release.json і відповідний пакет. Перевірю підпис видавця, версію й SHA-256.",
                        "Select release.json and its package to verify the publisher signature, version and SHA-256."))
    else:
        info.setText(tr("Ключ підпису ще не налаштовано. Можна обчислити SHA-256 власного файлу, але це не підтвердить автора.",
                        "No signing key is configured. You can calculate a local SHA-256 checksum, but it won’t verify the publisher."))
    row=QHBoxLayout()
    layout.addLayout(row)
    controls=[]
    def button(title, handler, *, primary=False, group=None):
        item=QPushButton(title)
        item.setAutoDefault(False)
        if primary:
            item.setObjectName("primary")
        item.clicked.connect(handler)
        item.ensurePolished()
        item.setMinimumWidth(item.fontMetrics().horizontalAdvance(title)+30)
        (group or row).addWidget(item)
        controls.append(item)
        return item

    pool=ThreadPoolExecutor(max_workers=1, thread_name_prefix="release-review")
    cancel=threading.Event()
    state={"job":None, "offer":None, "verified":None}
    timer=QTimer(dialog)
    timer.setInterval(90)

    def failure(exc):
        state["verified"]=None
        stage.hide()
        digest.hide()
        hash_label.hide()
        messages={
            "signature":tr("Підпис не підтверджено.","The release signature is invalid."),
            "repository":tr("Випуск належить іншому репозиторію.","The repository does not match."),
            "filename":tr("Назва файлу не збігається з описом випуску.","This file name does not match the release."),
            "offline":tr("GitHub недоступний. Спробуйте пізніше.","GitHub is unavailable. Try again later."),
            "unavailable":tr("Немає доступного підписаного випуску.","No signed release is available."),
            "integrity":tr("Розмір або SHA-256 не збігається.","Package size or SHA-256 does not match."),
            "exists":tr("Цю версію вже підготовлено. Копію не замінено.","This version is already staged. Nothing was replaced."),
            "location":tr("Виберіть звичайний файл на локальному диску.","Choose a regular file on a local drive."),
            "version":tr("Потрібна стабільна версія у форматі 1.2.3.","A stable version such as 1.2.3 is required."),
        }
        key=str(exc) if isinstance(exc,ReviewError) else ""
        info.setText(messages.get(key, tr("Не вдалося перевірити файл. Перевірте формат і вільне місце.",
                                          "Could not verify the file. Check the format and free disk space.")))

    def poll():
        job,done=state["job"]
        if not job.done():
            return
        timer.stop()
        state["job"]=None
        for widget in controls:
            widget.setEnabled(True)
        try:
            done(job.result())
        except Exception as exc:
            failure(exc)

    def start(fn, done):
        if state["job"] or cancel.is_set():
            return
        state["verified"]=None
        stage.hide()
        digest.hide()
        hash_label.hide()
        for widget in controls:
            widget.setEnabled(False)
        info.setText(tr("Перевіряю…","Checking…"))
        state["job"]=(pool.submit(fn),done)
        timer.start()

    def display_checksum(result):
        digest.setText(result[1])
        digest.setCursorPosition(0)
        digest.show()
        hash_label.show()
        info.setText(tr("SHA-256 обчислено локально. Підпис видавця не перевірено.",
                        "SHA-256 calculated locally. Publisher signature not verified."))

    def choose_asset():
        selected,_=QFileDialog.getOpenFileName(dialog,tr("Виберіть пакет","Select package"),"",
                                                "AI Sync Hub (*.zip *.exe)")
        return selected

    def hash_only():
        path=choose_asset()
        if path:
            start(lambda:checksum(path,cancel=cancel), display_checksum)

    def compare(release):
        if version(release) > version(current):
            return tr("Доступна новіша версія.","A newer version is available.")
        if version(release) == version(current):
            return tr("Цю версію вже встановлено.","This version is already installed.")
        return tr("Ця версія старіша за поточну.","This version is older than the installed version.")

    def verify_files():
        filename,_=QFileDialog.getOpenFileName(dialog,tr("Виберіть опис випуску","Select release manifest"),"",
                                               "Release (*.json)")
        if not filename:
            return
        try:
            data=manifest_bytes(filename)
            review_manifest(data,channel)
        except Exception as exc:
            failure(exc)
            return
        path=choose_asset()
        if not path:
            return
        def done(asset):
            state["verified"]=(path,data,asset)
            info.setText(f"v{asset.release}   ·   "+tr("Підпис і SHA-256 збігаються.","Signature and SHA-256 verified.")+
                         "\n"+compare(asset.release))
            digest.setText(asset.digest)
            digest.setCursorPosition(0)
            digest.show()
            hash_label.show()
            stage.setVisible(version(asset.release)>version(current))
        start(lambda:verify(path,data,channel,metadata=state["offer"],cancel=cancel), done)

    def keep():
        if not state["verified"]:
            return
        path,data,asset=state["verified"]
        answer=QMessageBox.question(dialog,tr("Зберегти перевірений пакет?","Keep verified package?"),
            f"v{asset.release}  ·  {asset.size / (1024*1024):.1f} MiB\n"+
            tr("Буде створено окрему копію для подальшого оновлення. Поточна програма й профіль не зміняться.",
               "A separate pending copy will be created. The app and your profile will not change."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer!=QMessageBox.StandardButton.Yes:
            return
        def done(target):
            info.setText(tr("Збережено окрему копію. Оновлення не встановлено.\n",
                            "Saved separately. No update was installed.\n")+str(target))
        start(lambda:stage_verified(path,data,channel,current,confirmed=True,metadata=state["offer"],cancel=cancel),done)

    def check():
        state["offer"]=None
        def done(assets):
            state["offer"]=assets
            release=assets[0].release
            info.setText(f"GitHub   ·   v{release}   ·   "+compare(release)+"\n"+
                         tr("Ще потрібно перевірити підпис файлу.","Verify the file signature before staging."))
        start(lambda:check_latest(channel,confirmed=True),done)

    def shutdown(*args):
        cancel.set()
        timer.stop()
        pool.shutdown(wait=False,cancel_futures=True)
        owner._update_review=None
        dialog.deleteLater()

    timer.timeout.connect(poll)
    if page:
        button(tr("Випуски GitHub","GitHub Releases"),lambda: QDesktopServices.openUrl(QUrl(page)),group=header)
    if ready and channel.public:
        button(tr("Звірити версію","Check version"),check,group=header)
    button(tr("SHA-256 файлу…","File SHA-256…"),hash_only)
    row.addStretch()
    if ready:
        button(tr("Перевірити підпис…","Verify signature…"),verify_files)
    else:
        button(tr("Закрити","Close"),dialog.reject,primary=True)
    stage=button(tr("Зберегти копію","Keep copy"),keep,primary=True)
    stage.hide()
    dialog.finished.connect(shutdown)
    dialog.open()
    return dialog
