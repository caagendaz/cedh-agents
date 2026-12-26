"""Package a replay as an offline HTML file. Never copies source logs."""
import argparse
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent

def build(data_file: Path, output: Path) -> None:
    data = json.loads(data_file.read_text(encoding="utf-8-sig"))
    if not isinstance(data.get("frames"), list) or not data["frames"]:
        raise ValueError("Replay has no frames")
    html = (HERE / "viewer.html").read_text(encoding="utf-8-sig")
    # JSON escapes prevent embedded text from terminating its script tag.
    payload = json.dumps(data, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")
    html = re.sub(r'<script\b[^>]*\bsrc=["\'](?:\./)?(?:app|voice)\.js["\'][^>]*>\s*</script>', '', html, flags=re.I)
    scripts = [
        "window.REPLAY_DATA=" + payload + ";",
        (HERE / "voice.js").read_text(encoding="utf-8-sig"),
        (HERE / "app.js").read_text(encoding="utf-8-sig"),
    ]
    injection = "\n".join("<script>\n" + s.replace("</script", "<\\/script") + "\n</script>" for s in scripts)
    if "</body>" not in html.lower():
        raise ValueError("Viewer must have a closing body tag")
    html = re.sub("</body>", lambda _: injection + "\n</body>", html, count=1, flags=re.I)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html, encoding="utf-8")
    print(f"Built {output.name} ({output.stat().st_size:,} bytes, {len(data['frames'])} frames)")

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("data", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    build(args.data, args.output)
