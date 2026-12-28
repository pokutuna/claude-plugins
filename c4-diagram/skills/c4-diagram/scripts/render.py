#!/usr/bin/env python3
"""Render Mermaid diagrams to PNG with headless Chrome for visual review.

Usage:
  render.py <file.md|file.mmd> [-o OUTDIR] [--mermaid VERSION]

Renders every ```mermaid block of a Markdown file, or a whole .mmd file, and prints
one line per diagram: the PNG path, or the parse error. Mermaid is loaded from a CDN;
the diagram source itself stays on this machine.

Exit status: 0 all rendered, 1 a diagram failed, 69 Chrome or Mermaid is unavailable.
"""
import argparse
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

CHROMES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome",
    "chromium",
    "chromium-browser",
]

PAGE = """<!DOCTYPE html><meta charset="utf-8">
<style>body{margin:16px;background:#fff}#out{display:inline-block}</style>
<div id="out"></div><pre id="result"></pre>
<script type="module">
const out = document.getElementById("out"), result = document.getElementById("result");
const report = (r) => { result.textContent = JSON.stringify(r); result.hidden = true; };
try {
  const { default: mermaid } = await import("https://cdn.jsdelivr.net/npm/mermaid@__VERSION__/dist/mermaid.esm.min.mjs");
  mermaid.initialize({ startOnLoad: false });
  try {
    out.innerHTML = (await mermaid.render("diagram", __SOURCE__)).svg;
    const svg = out.querySelector("svg"), box = svg.viewBox.baseVal;
    svg.style.maxWidth = "none";
    svg.setAttribute("width", box.width);
    svg.setAttribute("height", box.height);
    report({ width: Math.ceil(box.width), height: Math.ceil(box.height) });
  } catch (e) { report({ error: String(e.message || e) }); }
} catch (e) { report({ unavailable: String(e.message || e) }); }
</script>
"""


def find_chrome():
    for c in CHROMES:
        path = shutil.which(c)
        if path:
            return path
    return None


def run_chrome(chrome, profile, page, *args):
    # Chrome does not always exit once its work is done, so a timeout is not a failure here
    cmd = [chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars",
           f"--user-data-dir={profile}", "--virtual-time-budget=20000", *args, page.as_uri()]
    try:
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=40).stdout
    except subprocess.TimeoutExpired as e:
        return e.stdout or b""


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("input", type=Path)
    p.add_argument("-o", "--outdir", type=Path, help="default: a new temporary directory")
    p.add_argument("--mermaid", default="12", metavar="VERSION",
                   help="default: 12, the major version GitHub renders with")
    a = p.parse_args()

    text = a.input.read_text(encoding="utf-8")
    if a.input.suffix in (".mmd", ".mermaid"):
        sources = [text]
    else:
        sources = re.findall(r"^```mermaid[^\n]*\n(.*?)^```", text, re.S | re.M)
    if not sources:
        sys.exit(f"no mermaid block in {a.input}")
    chrome = find_chrome()
    if not chrome:
        print("unavailable: Chrome / Chromium not found", file=sys.stderr)
        return 69

    outdir = a.outdir or Path(tempfile.mkdtemp(prefix="c4-diagram-"))
    outdir.mkdir(parents=True, exist_ok=True)
    failed = False
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        page = Path(tmp) / "page.html"
        for i, source in enumerate(sources, 1):
            page.write_text(PAGE.replace("__VERSION__", a.mermaid)
                            .replace("__SOURCE__", json.dumps(source).replace("</", "<\\/")), encoding="utf-8")
            dom = run_chrome(chrome, f"{tmp}/profile", page, "--dump-dom").decode("utf-8", "replace")
            m = re.search(r'<pre id="result"[^>]*>(.+?)</pre>', dom, re.S)
            r = json.loads(html.unescape(m[1])) if m else {"unavailable": "no response from Chrome"}
            if "unavailable" in r:
                print(f"unavailable: {r['unavailable']}", file=sys.stderr)
                return 69
            if "error" in r:
                print(f"#{i} ERROR {r['error']}")
                failed = True
                continue
            png = (outdir / f"{a.input.stem}-{i}.png").resolve()
            png.unlink(missing_ok=True)
            run_chrome(chrome, f"{tmp}/profile", page, f"--screenshot={png}",
                       f"--window-size={max(r['width'] + 32, 500)},{r['height'] + 32}")
            if png.exists():
                print(f"#{i} {png}")
            else:
                print(f"#{i} ERROR screenshot failed")
                failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
