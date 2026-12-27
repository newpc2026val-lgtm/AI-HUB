"""Native, directly opted-in, country-only language selection for Windows.

A Provider GET receives the public source address as usual. No query, cookies,
Hub credentials, path, chat history, account metadata or browser referrer is sent.
No server endpoint can start this lookup; a native click confirmation is required.
"""
import json

from PySide6.QtCore import QLocale, QTimer, QUrl
from PySide6.QtWidgets import QMessageBox

from hub_runtime.services.locale_hint import PREF, decode_country, region_state, resolve, windows_region

BASE = "https://api.country.is/"
MAX_BODY = 256
TIMEOUT = 3600


def settings(owner, busy=False):
    config = owner.hub.config
    state = region_state(config, windows_region(), QLocale.system().name())
    if busy:
        state["lookup"] = "busy"
    state["mode"] = config.get("language") if config.get("language") in ("uk", "en") else "auto"
    return state


def setup_script(port, values):
    values = json.dumps(values, ensure_ascii=True, separators=(",", ":"))
    return (
        "(()=>{const send=()=>{"
        "if(location.origin!=='http://127.0.0.1:" + str(int(port)) + "'||location.pathname!=='/ui/')return;"
        "const h=document.documentElement;if(!h)return;"
        "const v=" + values + ";h.dataset.geoNative='on';for(const k of ['device','source','lookup','suggestion','mode'])"
        "h.dataset['geo'+k[0].toUpperCase()+k.slice(1)]=v[k];"
        "window.dispatchEvent(new Event('hub-region-hint'));};"
        "if(document.documentElement)send();else document.addEventListener('readystatechange',send,{once:true});})()"
    )


def present(owner, busy=False):
    if getattr(owner, "_quitting", False) or not getattr(owner, "view", None):
        return
    owner.view.page().runJavaScript(setup_script(owner.hub.port, settings(owner, busy)))


def select_once(owner):
    if getattr(owner, "_smoke", True) or getattr(owner, "_quitting", False) or getattr(owner, "_country_pending", False):
        return
    config = owner.hub.config
    if config.get("language") in ("uk", "en"):
        present(owner)
        return
    owner._country_pending = True
    en = resolve(config, windows_region(), QLocale.system().name()) == "en"
    def use(uk, english):
        return english if en else uk

    box = QMessageBox(QMessageBox.Icon.Question,
                      use("Вибір мови за країною", "Choose language by country"),
                      use("Дозволити одноразову перевірку через Country.is?",
                          "Allow a one-time check with Country.is?"), parent=owner)
    box.setInformativeText(use(
        "Сервіс побачить вашу публічну IP-адресу, як при відкритті сайту. Hub не надсилає ключі, чати або інші дані програми й зберігає лише запропоновану мову. VPN може змінити результат.",
        "The service sees your public IP address, as when opening a website. Hub sends no keys, chats, or other app data and saves only the suggested language. A VPN can change the result."))
    yes = box.addButton(use("Перевірити один раз", "Check once"), QMessageBox.ButtonRole.AcceptRole)
    no = box.addButton(use("Без інтернету", "Stay offline"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(no)
    box.setEscapeButton(no)
    box.exec()
    if box.clickedButton() is not yes:
        owner._country_pending = False
        if config.get(PREF) not in ("uk", "en"):
            config.set(PREF, "offline")
        present(owner)
        return
    if config.get("language") in ("uk", "en") or getattr(owner, "_quitting", False):
        owner._country_pending = False
        present(owner)
        return
    try:
        start_request(owner)
    except (AttributeError, RuntimeError, OSError):
        owner._country_pending = False
        if config.get(PREF) not in ("uk", "en"):
            config.set(PREF, "failed")
        present(owner)


def start_request(owner):
    # Imported and created only after the owner approves a single request.
    from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
    manager = QNetworkAccessManager(owner)
    req = QNetworkRequest(QUrl(BASE))
    attr = QNetworkRequest.Attribute
    req.setAttribute(attr.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
    req.setAttribute(attr.CookieLoadControlAttribute, QNetworkRequest.LoadControl.Manual)
    req.setAttribute(attr.CookieSaveControlAttribute, QNetworkRequest.LoadControl.Manual)
    req.setAttribute(attr.AuthenticationReuseAttribute, QNetworkRequest.LoadControl.Manual)
    req.setAttribute(attr.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork)
    req.setAttribute(attr.CacheSaveControlAttribute, False)
    req.setRawHeader(b"Accept", b"application/json")
    req.setRawHeader(b"User-Agent", b"Hub-language/1")
    req.setTransferTimeout(TIMEOUT)
    reply = manager.get(req)
    reply.setReadBufferSize(MAX_BODY + 1)
    timer = QTimer(manager)
    timer.setSingleShot(True)
    timer.timeout.connect(reply.abort)
    reply.readyRead.connect(lambda: reply.abort() if reply.bytesAvailable() > MAX_BODY else None)
    # Invalid TLS certificates are never accepted, regardless of endpoint status.
    reply.sslErrors.connect(lambda *_: reply.abort())

    def complete():
        timer.stop()
        code = reply.attribute(attr.HttpStatusCodeAttribute)
        typ = bytes(reply.rawHeader(b"Content-Type")).lower().split(b";", 1)[0]
        fresh = ""
        if (reply.error() == QNetworkReply.NetworkError.NoError and code == 200 and
                not reply.attribute(attr.RedirectionTargetAttribute) and typ == b"application/json" and
                0 < reply.bytesAvailable() <= MAX_BODY):
            fresh = decode_country(bytes(reply.readAll()))
        cfg = owner.hub.config
        if not getattr(owner, "_quitting", False):
            if fresh or cfg.get(PREF) not in ("uk", "en"):
                cfg.set(PREF, fresh or "failed")
        owner._country_pending = False
        reply.deleteLater()
        manager.deleteLater()
        present(owner)

    reply.finished.connect(complete)
    present(owner, busy=True)
    timer.start(TIMEOUT)
