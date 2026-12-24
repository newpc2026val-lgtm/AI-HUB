"""Run with python -I -B pilot.py. No access to the production Hub."""
import argparse
import json
import re
import sys
import threading
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.append(str(ROOT))
from core.catalog_host import CatalogHost
from core.chat import Bridge
from core.thermal import asset as thermal_asset
from core.workspace import asset as workspace_asset
from core.telegram_preview import asset as telegram_asset
from core.engine_update_control import EngineUpdateControl
from core.similarity import SimilarityBridge, asset as similarity_asset
from core.opencode import EngineError
from core.registry import Registry, bounded, digest, guard, manifest, pack, require, read_json

ASSETS = {"/chat.js":"chat.js","/chat.css":"chat.css","/":"index.html", "/ui.js":"ui.js", "/hub.css":"hub.css", "/pilot.css":"pilot.css",
          "/app-icon.png":"app-icon.png"}
ASSETS.update({"/visual/home.js":"visual/home.js","/chat-actions.css":"chat-actions.css","/chat-connection.js":"chat-connection.js","/chat-content.js":"chat-content.js"})
for font in ("lat","latext","cyr","cyrext"):
    name = "fonts/inter-" + font + ".woff2"
    ASSETS["/"+name] = name
MIME = {"html":"text/html", "css":"text/css", "js":"text/javascript", "png":"image/png", "woff2":"font/woff2"}


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def log_message(self, *args):
        pass

    def respond(self, status, body, mime="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        origin="http://"+self.server.address
        return (self.headers.get_all("Host")==[self.server.address]
                and self.headers.get_all("Origin",[]) in ([],[origin])
                and self.headers.get_all("Sec-Fetch-Site",[]) in ([],["none"],["same-origin"])
                and len(self.headers.get_all("X-Hub-Launch",[]))==1
                and secrets.compare_digest(self.headers["X-Hub-Launch"].encode("latin1"),self.server.launch_key))

    def do_GET(self):
        if not self.allowed():
            return self.respond(403, b"{}")
        if self.path in ("/workspace/host.mjs","/workspace/workspace.css"):
            item=workspace_asset(self.path)
            return self.respond(200,*item) if item else self.respond(404,b"{}")
        if self.path in ("/telegram-preview/host.mjs","/telegram-preview/telegram.css"):
            item=telegram_asset(self.path)
            return self.respond(200,*item) if item else self.respond(404,b"{}")
        if self.path in ("/thermal/host.mjs","/thermal/thermal.css"):
            item=thermal_asset(self.path)
            return self.respond(200,*item) if item else self.respond(404,b"{}")
        if self.path == "/engine-updates":
            return self.respond(200,json.dumps(self.server.engine_updates.status()).encode())
        if self.path.startswith("/similarity/"):
            item=similarity_asset(self.path)
            return self.respond(200,*item) if item else self.respond(404,b"{}")
        if self.path == "/module-catalog":
            return self.respond(200,json.dumps(self.server.catalog_host.status()).encode())
        if self.path == "/state":
            try:
                data = self.server.store.snapshot()
            except Exception:
                return self.respond(500, b'{"error":"state"}')
            return self.respond(200, json.dumps(data).encode())
        if self.path == "/smoke.js" and self.server.smoke:
            return self.respond(200, bounded(ROOT/"tests/window.js"), MIME["js"])
        if self.path not in ASSETS:
            return self.respond(404, b"{}")
        file = ASSETS[self.path]
        data = bounded(ROOT/"core"/file, 300000)
        if self.server.smoke and file == "index.html":
            data = data.replace(b"</head>", b'<script defer src="/smoke.js"></script></head>')
        self.respond(200, data, MIME[file.split(".")[-1]])

    def do_POST(self):
        if (not self.allowed() or self.path not in ("/action","/ready","/smoke","/engine","/similarity","/module-catalog","/engine-updates") or
            self.headers.get("Origin") != "http://" + self.server.address or
            self.headers.get("Content-Type") != "application/json" or self.headers.get("X-Hub") != "pilot"):
            return self.respond(403, b"{}")
        try:
            size = int(self.headers.get("Content-Length", -1))
            require(0 < size <= (192*1024 if self.path=="/similarity" else 16384 if self.path=="/engine" else 8192))
            event = read_json(self.rfile.read(size))
            if self.path == "/engine-updates":
                return self.respond(200,json.dumps(self.server.engine_updates.action(event)).encode())
            if self.path == "/module-catalog":
                return self.respond(200,json.dumps(self.server.catalog_host.action(event)).encode())
            if self.path == "/similarity":
                return self.respond(200,json.dumps(self.server.similarity.request(event)).encode())
            if self.path == "/engine":
                try:
                    data=self.server.engine.request(event)
                except EngineError as exc:
                    return self.respond(409,json.dumps({"error":str(exc)}).encode())
                return self.respond(200,json.dumps(data).encode())
            if self.path == "/ready":
                print("READY", flush=True)
                return self.respond(200, b"{}")
            if self.path == "/smoke":
                require(self.server.smoke)
                result = event["result"]
                require(re.fullmatch(r"(PASS|COMPACT|RESTORE|FAIL [a-zA-Z0-9-]{1,48})", result))
                self.respond(200, b"{}")
                print("SMOKE "+result, flush=True)
                return
            with self.server.writer:
                data = self.server.store.act(event)
                if event.get("id")=="hub.model-similarity" and event.get("op") in ("disable","uninstall"):
                    self.server.similarity.reset()
        except Exception:
            return self.respond(409, b'{"error":"rejected"}')
        self.respond(200, json.dumps(data).encode())


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", help="isolated synthetic session name")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--test-stdin", action="store_true")
    parser.add_argument("--desktop-stdin", action="store_true")
    parser.add_argument("--ui-smoke", action="store_true")
    parser.add_argument("--check", metavar="ID")
    parser.add_argument("--pack", metavar="ID")
    args = parser.parse_args()
    root = ROOT
    if args.test:
        require(re.fullmatch("[a-z0-9_-]{1,40}", args.test))
        root = guard(ROOT/"tests"/("session-"+args.test))
    if args.ui_smoke:
        require(args.test and args.desktop_stdin)
    if args.desktop_stdin:
        guard(root/"runtime/WebView2").mkdir(parents=True,exist_ok=True)
    catalog_host=CatalogHost(root)
    store=Registry(root,catalog_provider=catalog_host.registry_source)
    name = args.check or args.pack
    if name:
        require(re.fullmatch("[a-z][a-z0-9-]*[.][a-z][a-z0-9-]*", name))
        folder = guard(store.local/name)
        require({p.name for p in folder.iterdir()} == {"module.json"})
        raw = bounded(folder/"module.json")
        m = manifest(raw)
        require(m["id"] == name)
        require(not store.snapshot()["issues"], "check catalog and local modules")
        if args.pack:
            guard(root/"out").mkdir(exist_ok=True)
            path = guard(root/"out"/(name+"-"+m["version"]+".zip"))
            data = pack(raw)
            with path.open("xb") as f:
                f.write(data)
            print(path.name, digest(data))
        print("OK", name, m["version"])
        return
    require(args.desktop_stdin or (args.test and args.test_stdin), "Use the Windows launcher")
    launch_key=sys.stdin.buffer.readline(80).strip()
    require(re.fullmatch(b"[0-9a-fA-F]{64}",launch_key),"missing private channel")
    # Nonblocking Windows file lock. Only one writer per data root.
    import msvcrt
    guard(root/"runtime").mkdir(exist_ok=True)
    with guard(root/"runtime/pilot.lock").open("a+b") as lock, ThreadingHTTPServer(("127.0.0.1",0), Handler) as server:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        server.catalog_host=catalog_host
        server.store = store
        server.engine=Bridge(root)
        server.engine_updates=EngineUpdateControl(root,idle_guard=server.engine.update_idle_guard)
        server.engine_updates.start_scheduler()
        server.similarity=SimilarityBridge(store)
        server.writer = threading.Lock()
        server.launch_key=launch_key
        server.smoke = args.ui_smoke
        server.address = "127.0.0.1:" + str(server.server_port)
        url = "http://"+server.address+"/"
        print(url, flush=True)
        if args.desktop_stdin or (args.test_stdin and args.test):
            def stop_on_eof():
                sys.stdin.buffer.read()
                server.shutdown()
            threading.Thread(target=stop_on_eof, daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            try: server.similarity.reset()
            finally:
                try: server.engine_updates.close()
                finally: server.engine.close()


if __name__ == "__main__":
    run()


