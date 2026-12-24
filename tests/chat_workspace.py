"""Browser contract test for the actual Hub chat view. All service data is synthetic.
Uses a new disposable Edge/Chrome headless profile. No desktop capture, accounts or network.
Run: bin/python.exe -I -S -B tests/chat_workspace.py [--evidence] [--scene chat|catalog|workspace|oauth|formatted]
"""
import argparse
import base64
import html
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "core"
TESTS = ROOT / "tests"


def browser():
    for home, rel in [
        ("ProgramFiles(x86)", "Microsoft/Edge/Application/msedge.exe"),
        ("ProgramFiles", "Microsoft/Edge/Application/msedge.exe"),
        ("ProgramFiles", "Google/Chrome/Application/chrome.exe"),
    ]:
        path = Path(os.getenv(home) or "") / rel
        if path.is_file():
            return str(path)
    raise SystemExit("No installed Edge/Chrome found.")


def uri(path, kind):
    return "data:" + kind + ";base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def build(scene):
    shell = (CORE / "index.html").read_text(encoding="utf-8")
    body = re.search(r"<body[^>]*>(.*?)</body>", shell, re.S).group(1)
    # Bundle only the declarative shell's own fixed-text asset filenames.
    def files(tag, suffix):
        names = re.findall(tag + r'[^>]+(?:src|href)="/([A-Za-z0-9_.-]+\.' + suffix + r')"', shell)
        if not names:
            raise AssertionError("Missing shell assets: " + suffix)
        return [CORE / n for n in names]
    css = "\n".join(p.read_text(encoding="utf-8") for p in files("<link", "css"))
    for f in sorted((CORE / "fonts").glob("inter-*.woff2")):
        css = css.replace("fonts/" + f.name, uri(f, "font/woff2"))
    body = body.replace('src="/app-icon.png"', 'src="' + uri(CORE / "app-icon.png", "image/png") + '"')
    fixture = (TESTS / "chat_workspace.browser.js").read_text(encoding="utf-8")
    app = [p.read_text(encoding="utf-8") for p in files("<script", "js")]
    scripts = [fixture, *app]
    if any("</script" in s.lower() for s in scripts):
        raise ValueError("Unescaped closing script tag in source")
    return ('<!doctype html><html lang="uk" data-theme="dark" data-accent="blue"><head><meta charset="utf-8">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
            'script-src \'unsafe-inline\'; style-src \'unsafe-inline\'; img-src data:; font-src data:; connect-src \'none\'">'
            '<meta name="viewport" content="width=device-width,initial-scale=1"><style>' + css + '</style></head>'
            '<body data-scene="' + scene + '">' + body + ''.join('<script>' + s + '</script>' for s in scripts) + '</body></html>')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene", choices=["catalog", "chat", "workspace", "oauth", "formatted", "session", "picker", "history"], default="chat")
    parser.add_argument("--evidence", action="store_true")
    parser.add_argument("--compact", action="store_true")
    parser.add_argument("--small", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="session-chat-workspace-", dir=TESTS,ignore_cleanup_errors=False) as temp:
        work = Path(temp)
        page = work / "index.html"
        page.write_text(build(args.scene), encoding="utf-8")
        exe = browser()
        argv = [exe, "--headless", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                "--disable-sync", "--disable-extensions", "--disable-background-networking", "--disable-component-update",
                "--metrics-recording-only", "--host-resolver-rules=MAP * ~NOTFOUND", "--user-data-dir=" + str(work / "profile"),
                "--window-size=" + ("580,600" if args.small else "720,700" if args.compact else "1220,800"), "--hide-scrollbars",
                "--virtual-time-budget=22000", "--run-all-compositor-stages-before-draw", "--dump-dom"]
        screenshot = work / "capture.png"
        if args.evidence:
            argv.append("--screenshot=" + str(screenshot))
        p = subprocess.run([*argv, page.as_uri() + "#chat"], cwd=work, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=65,
                           creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        dom=p.stdout.decode("utf-8",errors="replace")
        result=re.search(r'<body[^>]* data-test-result="([^"]+)"',dom)
        checks=re.search(r'<body[^>]* data-checks="([^"]+)"',dom)
        summary=html.unescape(result[1]) if result else "no-result"
        cases=json.loads(html.unescape(checks[1])) if checks else []
        print("Browser:", Path(exe).name, "scene:",args.scene,"window:", "small" if args.small else "compact" if args.compact else "wide")
        for case in cases:
            print("PASS:", case)
        print("Verdict:",summary, "browser exit:",p.returncode, flush=True)
        if p.returncode or not summary.startswith("pass:"):
            raise SystemExit(1)
        if args.evidence:
            data=screenshot.read_bytes()
            assert data[:8]==b"\x89PNG\r\n\x1a\n" and len(data)>10_000
            dest=ROOT/"docs"/"research"/"visual"/"previews"
            dest.mkdir(parents=True,exist_ok=True)
            out=dest/("chat-"+args.scene+("-small" if args.small else "-compact" if args.compact else "")+".png")
            out.write_bytes(data)
            print("Synthetic app-only preview:",out.name,len(data),"bytes")

if __name__=="__main__":
    main()

