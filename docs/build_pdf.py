"""Build docs/design.pdf from docs/design.md.

Renders Markdown (marked) and Mermaid diagrams in a headless Chromium browser
(Edge or Chrome) and prints the page to PDF. Needs internet access for the two
JavaScript libraries loaded from a CDN.

Usage:  python docs/build_pdf.py
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

DOCS = Path(__file__).resolve().parent
SOURCE = DOCS / "design.md"
HTML_OUT = DOCS / "design.html"
PDF_OUT = DOCS / "design.pdf"

BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "msedge", "google-chrome", "chromium", "chrome",
]

TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>PS-157 Design Document - Team AI-093</title>
<style>
  @page { size: A4; margin: 16mm 14mm 16mm 14mm; }
  body { font-family: "Segoe UI", Arial, sans-serif; font-size: 10pt; line-height: 1.45;
         color: #1b1f24; max-width: 100%; }
  h1 { font-size: 20pt; color: #0b3d6e; border-bottom: 3px solid #0b3d6e; padding-bottom: 6px; }
  h2 { font-size: 14pt; color: #0b3d6e; border-bottom: 1px solid #c9d3df; padding-bottom: 3px;
       margin-top: 22px; break-after: avoid; }
  h3 { font-size: 11.5pt; color: #24496f; break-after: avoid; }
  table { border-collapse: collapse; width: 100%; margin: 8px 0 12px; font-size: 8.6pt; }
  th, td { border: 1px solid #c9d3df; padding: 4px 6px; vertical-align: top; text-align: left; }
  th { background: #e8eef5; }
  tr { break-inside: avoid; }
  code { font-family: Consolas, monospace; font-size: 8.6pt; background: #f2f4f7;
         padding: 0 3px; border-radius: 3px; }
  pre { background: #f6f8fa; border: 1px solid #dde3ea; padding: 8px 10px; border-radius: 4px;
        overflow: hidden; white-space: pre-wrap; break-inside: avoid; }
  pre code { background: none; padding: 0; }
  blockquote { border-left: 4px solid #e0a100; background: #fff8e5; margin: 8px 0;
               padding: 6px 10px; }
  hr { border: none; border-top: 1px solid #c9d3df; margin: 16px 0; }
  .mermaid { text-align: center; margin: 10px 0 14px; break-inside: avoid; }
  .mermaid svg { max-width: 100%; max-height: 225mm; height: auto; }
</style></head>
<body><main id="content">Rendering...</main>
<script src="https://cdn.jsdelivr.net/npm/marked@12/marked.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/mermaid@10/dist/mermaid.min.js"></script>
<script>
  const MD = __MARKDOWN__;
  const main = document.getElementById("content");
  main.innerHTML = marked.parse(MD);
  document.querySelectorAll("pre > code.language-mermaid").forEach((code) => {
    const div = document.createElement("div");
    div.className = "mermaid";
    div.textContent = code.textContent;
    code.parentElement.replaceWith(div);
  });
  mermaid.initialize({ startOnLoad: false, theme: "neutral", securityLevel: "loose",
                       flowchart: { htmlLabels: true }, fontFamily: "Segoe UI, Arial" });
  mermaid.run({ querySelector: ".mermaid" });
</script></body></html>
"""


def find_browser() -> str:
    for candidate in BROWSERS:
        path = Path(candidate)
        if path.is_file():
            return str(path)
        found = shutil.which(candidate)
        if found:
            return found
    sys.exit("No Edge/Chrome found to print the PDF.")


def main() -> None:
    markdown = SOURCE.read_text(encoding="utf-8")
    embedded = json.dumps(markdown).replace("</", "<\\/")
    HTML_OUT.write_text(TEMPLATE.replace("__MARKDOWN__", embedded), encoding="utf-8")

    browser = find_browser()
    subprocess.run(
        [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--no-pdf-header-footer",
            "--virtual-time-budget=20000",
            f"--print-to-pdf={PDF_OUT}",
            HTML_OUT.as_uri(),
        ],
        check=True,
        capture_output=True,
        timeout=120,
    )
    HTML_OUT.unlink(missing_ok=True)
    print(f"Wrote {PDF_OUT}")


if __name__ == "__main__":
    main()
