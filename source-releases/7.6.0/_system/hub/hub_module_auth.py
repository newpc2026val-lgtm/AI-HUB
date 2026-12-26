"""In-session native-only access boundary for the optional private module catalogue.

This does not register a GitHub App or read credentials from any other app.
The owner may paste a fine-grained repository read token into a masked Qt
dialog. No token is sent to renderer, storage, clipboard API or logs.
"""
from __future__ import annotations
import hmac
import re
import threading
from contextlib import contextmanager

# Reject classic tokens and arbitrary header values. A token's prefix does not establish
# its permissions: the native dialog explains the required restricted grant and the
# catalogue independently limits every HTTPS request to the one configured repository.
_FINE_GRAINED=re.compile(r"github_pat_[a-zA-Z0-9_]{20,200}\Z")

class ModuleCredential:
    __slots__=("_lock","_secret","_generation","_pending")
    def __init__(self):
        self._lock=threading.Lock()
        self._secret=bytearray()
        self._generation=0
        self._pending=False
    def __repr__(self):return "<ModuleCredential: session-only>"
    def connected(self):
        with self._lock:return bool(self._secret)
    def epoch(self):
        with self._lock:return self._generation
    def pending(self):
        with self._lock:return self._pending
    def credential(self):
        """For the scoped HTTPS transport only. Never call from an HTTP status handler."""
        with self._lock:return self._secret.decode("ascii") if self._secret else None
    def _clear(self):
        self._secret[:]=b"\0"*len(self._secret)
        self._secret.clear()
    def disconnect(self):
        with self._lock:
            self._generation+=1
            self._clear()
    def reject_credential(self,used,epoch):
        """Forget only the key rejected with a 401, never a newer login."""
        if type(used) is not str or not used.isascii():return False
        with self._lock:
            if epoch!=self._generation or not self._secret:return False
            if not hmac.compare_digest(self._secret,used.encode("ascii")):return False
            self._generation+=1
            self._clear()
            return True
    def connect_from_native(self,ask):
        """ask is a trusted Qt/native callback returning (accepted, masked text)."""
        if not callable(ask):return False
        with self._lock:
            if self._pending or self._secret:return False
            self._pending=True;generation=self._generation
        text=None
        try:
            accepted,text=ask()
            if accepted is not True or type(text) is not str or not _FINE_GRAINED.fullmatch(text):return False
            with self._lock:
                if self._generation!=generation:return False # a disconnect crossed the open modal
                self._clear()
                self._secret.extend(text.encode("ascii"))
                return True
        except Exception:
            # Native failures must never echo any dialog input to the console or server.
            return False
        finally:
            text=None
            with self._lock:self._pending=False
    def present(self,parent=None,*,language="uk"):
        """Qt GUI-thread only; triggered by explicit local owner connect action."""
        try:
            from PySide6.QtCore import QThread
            from PySide6.QtWidgets import QApplication
            app=QApplication.instance()
            if app is None or QThread.currentThread()!=app.thread():return False
            return self.connect_from_native(lambda:prompt_for_fine_grained_token(parent,language))
        except Exception:return False

def prompt_for_fine_grained_token(parent=None,language="uk"):
    """A separate native dialog; intentionally never part of WebView or HTTP."""
    from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QDialogButtonBox
    from PySide6.QtCore import Qt
    en=language=="en"
    def t(uk,en_text):return en_text if en else uk
    dlg=QDialog(parent)
    dlg.setWindowTitle(t("Підключити каталог модулів","Connect module catalogue"))
    dlg.setModal(True);dlg.setMinimumWidth(430)
    layout=QVBoxLayout(dlg);layout.setContentsMargins(22,20,22,18);layout.setSpacing(12)
    title=QLabel(t("Доступ до приватного AI-HUB","Access to private AI-HUB"),dlg)
    title.setStyleSheet("font-weight:600;font-size:15px")
    note=QLabel(t(
        "У GitHub створіть fine-grained token лише для newpc2026val-lgtm/AI-HUB із правом Contents: Read-only. "
        "Hub використовуватиме його тільки для читання описів модулів. Токен залишиться в пам’яті до закриття програми чи від’єднання.",
        "In GitHub, create a fine-grained token for newpc2026val-lgtm/AI-HUB only, granting Contents: Read-only. "
        "Hub uses it only to read module declarations. Kept in memory until you disconnect or close the app."),dlg)
    note.setWordWrap(True)
    field=QLineEdit(dlg);field.setEchoMode(QLineEdit.EchoMode.Password);field.setMaxLength(256)
    field.setPlaceholderText(t("Fine-grained token","Fine-grained token"))
    # No copying, external input method or form persistence by Hub. Paste is the owner's
    # direct native interaction, not a programmatic read of the system clipboard.
    field.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
    verdict=QLabel("",dlg);verdict.setWordWrap(True)
    buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel,dlg)
    ok=buttons.button(QDialogButtonBox.StandardButton.Ok);ok.setText(t("Підключити","Connect"))
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t("Скасувати","Cancel"));ok.setEnabled(False)
    def edited():
        valid=_FINE_GRAINED.fullmatch(field.text()) is not None
        ok.setEnabled(valid)
        verdict.setText("" if not field.text() or valid else t(
            "Потрібен fine-grained token GitHub, а не класичний PAT.",
            "Use a fine-grained GitHub token, not a classic PAT."))
    field.textChanged.connect(edited)
    buttons.accepted.connect(dlg.accept);buttons.rejected.connect(dlg.reject)
    for control in (title,note,field,verdict,buttons):layout.addWidget(control)
    try:
        yes=dlg.exec()==QDialog.DialogCode.Accepted
        return bool(yes),field.text() if yes else ""
    finally:
        field.clear();dlg.deleteLater()
