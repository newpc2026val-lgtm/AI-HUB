# -*- coding: utf-8 -*-
"""AI Sync Hub Rebuilt · локальний запуск.

    pythonw app.pyw                                  # локально, порт 50165
    pythonw app.pyw --port 50166 --profile test      # додатковий профіль
    pythonw app.pyw --qt-webengine                    # вбудоване вікно Qt (типово)
    pythonw app.pyw --native                          # стара оболонка HubShell / WebView2
    pythonw app.pyw --browser                         # окреме вікно Edge / Chrome

Повторний запуск показує наявне вікно. Автозапуск тунелю лише для чату потребує попередньої явної згоди; --no-tunnel завжди має пріоритет.
"""
import argparse
import os
import sys

# Keep bytecode out of the portable application tree.
sys.dont_write_bytecode = True
import subprocess
import traceback
from contextlib import closing

HERE = os.path.dirname(os.path.abspath(__file__))
CODE_DIR = os.path.join(HERE, "_system", "hub")
sys.path.insert(0, CODE_DIR)
os.chdir(HERE)


def _resolve_log_dir():
    """Only a confirmed absent public marker permits the historical log path."""
    from hub_data_locations import UserLocations, is_public_install
    if not is_public_install(HERE):
        return os.path.join(HERE, "_system", "data", "logs")
    loc = UserLocations.discover(install_dir=HERE)
    loc.ensure_layout()
    return str(loc.logs)


def _report_bootstrap_error():
    # No file logging before trusted storage has been selected. A pythonw
    # launch has no console; give it a local actionable error dialog instead.
    message = ("AI Sync Hub cannot safely start: the installation marker or "
               "your Windows user data folders are invalid or unavailable. "
               "Check access to your Desktop and LocalAppData, or reinstall "
               "the verified Hub package. No legacy storage fallback was used.\n\n"
               "AI Sync Hub не може безпечно запуститися. Перевірте доступ "
               "до Робочого столу й LocalAppData або перевстановіть "
               "перевірений пакет Hub.")
    if sys.stderr is not None:
        try:
            print(message, file=sys.stderr)
            return
        except Exception:
            pass
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, message, "AI Sync Hub", 0x10)
        except Exception:
            pass


try:
    LOG_DIR = _resolve_log_dir()
except Exception:
    _report_bootstrap_error()
    raise SystemExit(78) from None


os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu-shader-disk-cache")

# No persistent stdout/stderr unless the owner explicitly enables diagnostics.
if sys.stdout is None or sys.stderr is None:
    from hub_storage import ErrorStream
    _errlog = ErrorStream(os.path.join(LOG_DIR, "app.err.log"))
    if sys.stdout is None:
        sys.stdout = _errlog
    if sys.stderr is None:
        sys.stderr = _errlog


def _excepthook(tp, val, tb):
    import datetime
    try:
        sys.stderr.write(f"\n[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] uncaught exception\n")
        traceback.print_exception(tp, val, tb, file=sys.stderr)
        sys.stderr.flush()
    except Exception:
        pass


sys.excepthook = _excepthook
APP_USER_MODEL_ID = "AI.SyncHub.Rebuilt"


def set_taskbar_app_id():
    """Власна іконка/група в панелі задач Windows."""
    if os.name != "nt":
        return ""
    try:
        import ctypes
        fn = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        fn.argtypes = [ctypes.c_wchar_p]
        fn.restype = ctypes.c_long
        hr = int(fn(APP_USER_MODEL_ID))
        return "" if hr >= 0 else f"HRESULT 0x{hr & 0xFFFFFFFF:08X}"
    except Exception as e:
        return str(e)


def options():
    from hub_lifecycle import DEFAULT_PORT, valid_port, valid_profile

    parser = argparse.ArgumentParser(description="AI Sync Hub Rebuilt · локальний запуск")
    parser.add_argument("--port", type=valid_port, default=DEFAULT_PORT)
    parser.add_argument("--profile", type=valid_profile, default="")
    parser.add_argument("--no-tunnel", action="store_true", help="Вимкнути будь-які тунелі кімнат у цьому запуску")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--browser", action="store_true", help="Окреме вікно Edge або Chrome")
    mode.add_argument("--qt-webengine", action="store_true", help="Вбудоване вікно QtWebEngine (типово)")
    mode.add_argument("--native", action="store_true", help="Сумісність: стара оболонка HubShell / WebView2")
    mode.add_argument("--smoke-test", action="store_true", help="Перевірити інтерфейс без вікна і вийти")
    opts = parser.parse_args()
    if opts.smoke_test and not opts.profile:
        parser.error("--smoke-test потребує окремого --profile для перевірки")
    return opts


def configure_renderer(args):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    if args.smoke_test:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    native = os.path.isfile(os.path.join(HERE, "_system", "shell", "HubShell.exe"))
    if args.native and (os.name != "nt" or not native):
        raise RuntimeError("Не знайдено оболонку HubShell для Windows. Запустіть без --native.")
    use_qt = not (args.native or args.browser)
    os.environ["HUB_QT_WEBENGINE"] = "0"
    if use_qt:
        # Set the Qt attribute before QApplication; load the renderer only
        # after the first native frame, not on the critical path to show().
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
        os.environ["HUB_QT_WEBENGINE"] = "1"


def smoke_check(app, win):
    """Exercise the real renderer, not just the static index or its error page."""
    from PySide6.QtCore import QTimer

    def check():
        win.view.page().runJavaScript(
            "Boolean(document.querySelector('#root aside') && document.querySelector('#root main'))",
            lambda ok: app.exit(0) if ok else None,
        )

    timer = QTimer(win)
    timer.timeout.connect(check)
    timer.start(300)
    QTimer.singleShot(20000, lambda: app.exit(3))


def run_owned(app, gate, args, sock):
    from PySide6.QtCore import QTimer
    import hub_core as core
    import hub_shell
    from hub_lifecycle import ApiRunner
    intro = prepared = None
    if not (args.smoke_test or args.browser or args.native):
        from concurrent.futures import ThreadPoolExecutor
        from PySide6.QtCore import QEventLoop
        import importlib
        # Read this profile once. The very first native frame should already
        # match the saved theme; do not show Kyiv's default then flash to it.
        prepared = core.Config(core.Paths(HERE, args.profile))
        intro = hub_shell.MainWindow(initial_theme=prepared.get("theme"), initial_mark=prepared.get("icon_variant"))
        app.processEvents()
        # Let the native window render and respond while FastAPI imports.
        # Data, UI objects, and all user operations stay on the main thread.
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="hub-import") as pool:
            load = pool.submit(importlib.import_module, "hub_api")
            # Qt stays on the GUI thread. Prepare its existing profile while
            # importing the local API. No page navigates before its listener.
            if not getattr(intro, "_intro_cancelled", False):
                intro.prepare_renderer(prepared.paths.data, args.profile, prepared.get("theme"))
            loop = QEventLoop()
            poll = QTimer()
            poll.timeout.connect(lambda: loop.quit() if load.done() else None)
            poll.start(16)
            if not load.done():
                loop.exec()
            poll.stop()
            hub_api = load.result()
        if getattr(intro, "_intro_cancelled", False):
            return 0, False
    else:
        if not (args.native or args.browser):
            hub_shell.load_renderer()
        import hub_api

    hub = core.Hub(HERE, profile=args.profile, port=args.port, prepared=prepared)
    hub._tunnel = None  # Legacy, full-Hub tunnelling and directory publication stay disabled.
    hub.room_public_disabled = bool(hub.paths.public_install or args.no_tunnel or args.smoke_test)
    worker = win = None
    code, restart = 1, False
    try:
        hub.log.add("system", f"{core.APP_NAME} {core.VERSION} · локальний порт {args.port}")
        if args.smoke_test:
            hub.config.set("language", "uk")
        bridge = hub_shell.Bridge(hub)
        api = hub_api.create_app(hub, ui_bridge=bridge)
        server = hub_api.run_server(api, args.port)
        worker = ApiRunner(server, sock)
        worker.start()
        if not (args.native or args.browser) and not hub_shell.HAS_WEBENGINE:
            raise RuntimeError("QtWebEngine недоступний для цієї збірки.")
        if intro is not None:
            intro.attach(hub, bridge, None, server)
            win = intro
        else:
            win = hub_shell.MainWindow(hub, bridge, None, server,
                                       browser=args.browser, smoke=args.smoke_test)
        gate.on_ready(win.bring_to_front)
        if not hub.room_public_disabled:
            # An explicit per-profile opt-in is required. Never reuse an old
            # folder, grant, or chat. The provider starts outside the UI thread.
            hub.rooms.startup.begin()
        if args.smoke_test:
            smoke_check(app, win)
        elif hub_shell.HAS_WEBENGINE and intro is None:
            win.show()

        def watch_server():
            if worker.done.is_set():
                hub.log.add("error", "Локальний API несподівано зупинився.", "error")
                app.exit(2)

        watch = QTimer(win)
        watch.timeout.connect(watch_server)
        watch.start(1000)
        code = app.exec()
        restart = win._restarting and not args.smoke_test
    finally:
        try:
            startup = getattr(getattr(hub, "rooms", None), "startup", None)
            if startup is not None:
                startup.stop(closing=True)
            if win is not None and not win.dispose():
                restart = False
                code = 2
        finally:
            try:
                if worker is not None and not worker.stop():
                    restart = False
                    code = 2
                    hub.log.add("error", "Локальний API не завершив роботу вчасно.", "error")
            finally:
                credential=getattr(hub,"module_credential",None)
                if credential is not None:credential.disconnect()
                hub.shutdown("вихід з програми")
    return code, restart


def main():
    from PySide6.QtWidgets import QApplication, QMessageBox
    from hub_lifecycle import InstanceGate, reserve_loopback

    args = options()
    renderer_error = None
    try:
        configure_renderer(args)
    except RuntimeError as exc:
        renderer_error = exc
    set_taskbar_app_id()
    app = QApplication(sys.argv)
    app.setApplicationName("AI Sync Hub Rebuilt")
    app.setQuitOnLastWindowClosed(False)
    try:
        if renderer_error:
            raise renderer_error
        gate = InstanceGate(HERE, args.profile)
        try:
            if not gate.claim():
                return 4 if args.smoke_test else 0
            with closing(reserve_loopback(args.port)) as sock:
                code, restart = run_owned(app, gate, args, sock)
        finally:
            gate.close()
        if restart:
            # перезапуск без вікна консолі (pythonw / DETACHED_PROCESS)
            flags = 0
            if os.name == "nt":
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
            exe = sys.executable
            if os.name == "nt" and exe.lower().endswith("python.exe"):
                cand = exe[:-10] + "pythonw.exe"
                if os.path.isfile(cand):
                    exe = cand
            subprocess.Popen([exe, "-I", "-B", "-X", "utf8", os.path.abspath(__file__), *sys.argv[1:]], cwd=HERE,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=flags, close_fds=True)
        return code
    except Exception as exc:
        traceback.print_exc()
        if not args.smoke_test:
            text = str(exc) if isinstance(exc, RuntimeError) else "Для діагностики запустіть із HUB_DIAGNOSTICS=1."
            QMessageBox.warning(None, "AI Sync Hub Rebuilt", f"Не вдалося запустити AI Sync Hub.\n{text}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
