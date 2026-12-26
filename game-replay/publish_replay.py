"""Publish a sanitized public replay to an explicitly configured GitHub Pages site."""

import argparse
import base64
import json
import re
import secrets
import subprocess
import tempfile
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import quote, urlsplit

from build_replay import build, sanitize_replay

REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*")
GAME_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")


def gh_api(endpoint, method="GET", payload=None):
    cmd = ["gh", "api", "--method", method, endpoint]
    if payload is not None:
        cmd += ["--input", "-"]
    result = subprocess.run(
        cmd,
        input=json.dumps(payload) if payload is not None else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    if result.returncode:
        # Do not echo raw subprocess output (it could contain account details).
        raise RuntimeError(
            "GitHub request failed. Check gh auth status, repository permissions, "
            "Pages configuration, and whether that replay already exists."
        )
    return json.loads(result.stdout)


def prepare(data_file, output, card_bulk=None):
    raw = json.loads(data_file.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict) or raw.get("privacy") != "public":
        raise ValueError(
            "Publishing requires independently generated public replay JSON. Private replays are never published."
        )
    data = sanitize_replay(raw)
    game_id = data.get("gameId", "")
    if not GAME_ID.fullmatch(game_id):
        raise ValueError("A valid game ID is required for the public URL.")
    # Package the exact validated public payload; never re-read a potentially
    # changed input file after checking its disclosure mode.
    with tempfile.TemporaryDirectory(prefix="cedh-public-data-") as d:
        safe = Path(d) / "public.json"
        safe.write_text(json.dumps(data), encoding="utf-8")
        build(safe, output, card_bulk)
    return game_id


def publish(repo, game_id, html, replace=False, api=gh_api):
    if not REPO.fullmatch(repo) or not GAME_ID.fullmatch(game_id):
        raise ValueError("Invalid repository or game ID.")
    info = api(f"repos/{repo}")
    if info.get("private") is not False or info.get("visibility") != "public":
        raise ValueError("Choose a public, dedicated Pages repository for anonymous viewing.")
    pages = api(f"repos/{repo}/pages")
    if pages.get("public") is False:
        raise ValueError("The selected Pages site is not publicly accessible.")
    source = pages.get("source") or {}
    if pages.get("build_type") != "legacy" or source.get("branch") != "gh-pages":
        raise ValueError(
            "Enable GitHub Pages from the dedicated gh-pages branch first; the default branch is never modified."
        )
    folder = source.get("path")
    if folder not in ("/", "/docs"):
        raise ValueError("Unsupported Pages source folder.")
    url = pages.get("html_url", "")
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
    ):
        raise ValueError("GitHub did not return a valid HTTPS Pages URL.")
    relative = f"replays/game-{game_id}/index.html"
    path = ("docs/" if folder == "/docs" else "") + relative
    endpoint = f"repos/{repo}/contents/{quote(path, safe='/')}"
    payload = {
        "message": f"Publish public game {game_id} replay",
        "branch": "gh-pages",
        "content": base64.b64encode(html).decode("ascii"),
    }
    if replace:
        current = api(endpoint + "?ref=gh-pages")
        if not current.get("sha"):
            raise ValueError("No existing replay to replace.")
        payload["sha"] = current["sha"]
    # Without a SHA, GitHub rejects an attempt to overwrite an existing file.
    api(endpoint, "PUT", payload)
    return url.rstrip("/") + "/" + relative.removesuffix("index.html")


DASHBOARD = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Publish cEDH replay</title>
<style>body{margin:0;background:#111923;color:#e7edf4;font:15px system-ui}
header{display:flex;align-items:center;flex-wrap:wrap;gap:12px;padding:12px 18px;background:#202b37}
strong{font-size:17px}button,a{font:inherit;color:inherit}button{background:#396754;border:1px solid #83beaa;border-radius:6px;padding:8px 13px;cursor:pointer}
#status{flex:1;min-width:220px}#link{overflow-wrap:anywhere;color:#a5e5d5}
iframe{width:100%;height:calc(100vh - 102px);border:0}small{display:block;color:#adb9c5}</style></head>
<body><header><div><strong>Public replay publishing</strong><small id="destination"></small></div>
<button id="publish">Publish replay</button><button id="copy" hidden>Copy public link</button>
<a id="link" hidden target="_blank" rel="noopener noreferrer"></a>
<div id="status" role="status">Preview only — nothing uploaded yet.</div></header>
<iframe title="Public replay preview" src="/replay"></iframe>
<script>
const settings=CONFIG;
const by=id=>document.getElementById(id);
by('destination').textContent=settings.repo+' · public hands-hidden export';
by('publish').onclick=async()=>{
 if(!confirm('Publish this public-safe replay to '+settings.repo+'? Anyone with the link may be able to view it.'))return;
 by('publish').disabled=true;by('status').textContent='Uploading public replay…';
 try{
  const res=await fetch('/publish',{method:'POST',headers:{'X-Replay-Publish':settings.nonce}});
  const data=await res.json();if(!res.ok)throw Error(data.error||'Publish failed.');
  by('link').textContent=data.url;by('link').href=data.url;by('link').hidden=false;by('copy').hidden=false;
  by('status').textContent='Uploaded. GitHub Pages may take a few minutes to deploy.';
 }catch(err){by('status').textContent=err.message;by('publish').disabled=false;}
};
by('copy').onclick=async()=>{try{await navigator.clipboard.writeText(by('link').href);by('status').textContent='Link copied.';}catch{prompt('Copy replay link:',by('link').href);}};
</script></body></html>"""


def serve(repo, game_id, html, replace=False):
    nonce = secrets.token_urlsafe(32)
    published_url = None

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def allowed_host(self):
            return self.headers.get("Host") == f"127.0.0.1:{server.server_port}"

        def reply(self, status, content, mime):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self):
            if not self.allowed_host():
                self.reply(403, b"Forbidden", "text/plain")
            elif self.path == "/":
                settings = json.dumps({"repo": repo, "nonce": nonce}).replace("<", "\\u003c")
                self.reply(
                    200, DASHBOARD.replace("CONFIG", settings).encode(), "text/html; charset=utf-8"
                )
            elif self.path == "/replay":
                self.reply(200, html, "text/html; charset=utf-8")
            else:
                self.reply(404, b"Not found", "text/plain")

        def do_POST(self):
            nonlocal published_url
            if (
                self.path != "/publish"
                or not self.allowed_host()
                or self.headers.get("Origin") != f"http://127.0.0.1:{server.server_port}"
                or not secrets.compare_digest(self.headers.get("X-Replay-Publish", ""), nonce)
                or self.headers.get("Content-Length", "0") != "0"
            ):
                self.reply(403, b'{"error":"Forbidden"}', "application/json")
                return
            try:
                if published_url is None:
                    published_url = publish(repo, game_id, html, replace=replace)
                self.reply(200, json.dumps({"url": published_url}).encode(), "application/json")
            except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
                self.reply(400, json.dumps({"error": str(exc)}).encode(), "application/json")

    # Single-threaded to serialize repeated clicks and avoid concurrent writes.
    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        local = f"http://127.0.0.1:{server.server_port}/"
        print(
            f"Local publishing dashboard: {local}\nPress Ctrl+C to stop. Nothing is published until you confirm."
        )
        webbrowser.open(local)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path, help="Public replay JSON from parse_replay.py")
    parser.add_argument("--repo", required=True, help="Public GitHub Pages repository, owner/name")
    parser.add_argument("--card-bulk", type=Path)
    parser.add_argument(
        "--replace", action="store_true", help="Explicitly permit replacing the existing replay"
    )
    parser.add_argument(
        "--cli",
        action="store_true",
        help="Publish from the terminal instead of the local dashboard",
    )
    parser.add_argument(
        "--preview-only",
        action="store_true",
        help="Validate and build; do not launch a server or upload",
    )
    args = parser.parse_args()
    if not REPO.fullmatch(args.repo):
        parser.error("Repository must be owner/name.")
    try:
        with tempfile.TemporaryDirectory(prefix="cedh-public-replay-") as d:
            out = Path(d) / "replay.html"
            game_id = prepare(args.data, out, args.card_bulk)
            if args.preview_only:
                print("Public replay validated; nothing uploaded.")
                return
            html = out.read_bytes()
            if args.cli:
                if (
                    input(f"Type PUBLISH to upload game {game_id} to public {args.repo}: ")
                    != "PUBLISH"
                ):
                    print("Cancelled; nothing uploaded.")
                    return
                print(publish(args.repo, game_id, html, replace=args.replace))
                print("GitHub Pages deployment may take a few minutes.")
            else:
                serve(args.repo, game_id, html, args.replace)
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Could not publish: {exc}\n")


if __name__ == "__main__":
    main()
