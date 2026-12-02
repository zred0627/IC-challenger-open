"""`render`: Markdown deliverables -> offline HTML -> PDF through headless Edge (HTML fallback).

Usage: `python tools/ic.py render --run <run_id>`. The PDF targets come from the run manifest
(`expected` entries with kind `pdf`); each one is rendered from the Markdown file with the same name.
Rendering is offline end to end: the HTML is sanitised against an allowlist, carries a
Content-Security-Policy that forbids network access, and Edge runs with every host name unresolvable.
"""

from __future__ import annotations

import argparse
import html
import importlib
import json
import re
import shutil
import subprocess
import sys
import time
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, NoReturn

from iccalc.run import (
    CITATION_MARKER,
    RunError,
    load_manifest,
    resolve_run_dir,
    touch_activity,
    write_text_atomic,
)
from iccalc.selfcheck import find_edge

_VENDOR_DIR = Path(__file__).resolve().parents[1] / "vendor"
if str(_VENDOR_DIR) not in sys.path:
    sys.path.insert(0, str(_VENDOR_DIR))

CSS_PATH = Path(__file__).resolve().parents[2] / "assets" / "report-style.css"
EDGE_TIMEOUT_SECONDS = 120
# Edge may report completion a moment before the PDF is fully flushed to disk.
PDF_WAIT_SECONDS = 15.0
MARKDOWN_EXTENSIONS = ["tables", "md_in_html", "fenced_code"]

# Sandbox for the printed page: inline style only, no network of any kind.
CONTENT_SECURITY_POLICY = "default-src 'none'; style-src 'unsafe-inline'"

# ---------------------------------------------------------------------------
# HTML allowlist sanitiser
# ---------------------------------------------------------------------------

# Tags produced by Markdown plus the V5 report components (div / span / section carry their classes).
ALLOWED_TAGS = frozenset(
    {
        "a", "abbr", "b", "blockquote", "br", "caption", "code", "col", "colgroup",
        "dd", "del", "details", "div", "dl", "dt", "em", "h1", "h2", "h3", "h4",
        "h5", "h6", "hr", "i", "ins", "li", "mark", "ol", "p", "pre", "s",
        "section", "small", "span", "strong", "sub", "summary", "sup", "table",
        "tbody", "td", "tfoot", "th", "thead", "tr", "u", "ul",
    }
)  # fmt: skip
VOID_TAGS = frozenset({"br", "col", "hr"})
# Tags removed together with everything inside them; any other unknown tag is dropped but its text stays.
DROP_WITH_CONTENT = frozenset(
    {
        "applet", "audio", "canvas", "frameset", "head", "iframe", "math",
        "noscript", "object", "script", "style", "svg", "template", "textarea",
        "title", "video",
    }
)  # fmt: skip

_TOKEN = re.compile(r"[A-Za-z0-9_-]+")
_DIGITS = re.compile(r"[0-9]{1,4}")
_ALIGNS = ("left", "center", "right")
_TEXT_ALIGN = re.compile(r"\s*text-align:\s*(left|right|center)\s*;?\s*")
_CONTROL = re.compile(r"[\x00-\x20\x7f]+")
_SAFE_HREF = re.compile(r"(?:https?://|#)", re.IGNORECASE)
_IMG_URL_LIMIT = 200


def _clean_tokens(value: str) -> str:
    return " ".join(_TOKEN.findall(value))


def _href_is_safe(value: str) -> bool:
    return _SAFE_HREF.match(_CONTROL.sub("", value)) is not None


class _Sanitizer(HTMLParser):
    """Rebuilds the HTML keeping only allowlisted tags and attributes."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._out: list[str] = []
        self._open: list[str] = []
        self._skip: str | None = None
        self._skip_depth = 0
        self._h1_state = 0  # 0 = not seen, 1 = inside the first h1, 2 = done
        self._title: list[str] = []

    @property
    def title(self) -> str:
        return " ".join("".join(self._title).split())

    def result(self) -> str:
        self.close()
        while self._open:
            self._out.append(f"</{self._open.pop()}>")
        return "".join(self._out)

    # -- attributes ---------------------------------------------------------

    def _attributes(self, tag: str, attrs: list[tuple[str, str | None]]) -> str:
        kept: list[tuple[str, str]] = []
        for name, raw in attrs:
            value = raw or ""
            name = name.lower()
            if name in ("class", "id"):
                cleaned = _clean_tokens(value)
                if cleaned:
                    kept.append((name, cleaned))
            elif tag == "a" and name == "href" and _href_is_safe(value):
                kept.append((name, value.strip()))
            elif tag in ("td", "th") and name == "align" and value in _ALIGNS:
                kept.append((name, value))
            elif tag in ("td", "th") and name == "style":
                # Python-Markdown writes table alignment as a style attribute; keep only that.
                aligned = _TEXT_ALIGN.fullmatch(value)
                if aligned:
                    kept.append(("align", aligned.group(1)))
            elif tag in ("td", "th") and name in ("colspan", "rowspan"):
                if _DIGITS.fullmatch(value):
                    kept.append((name, value))
            elif tag == "ol" and name == "start" and _DIGITS.fullmatch(value):
                kept.append((name, value))
        return "".join(f' {n}="{html.escape(v, quote=True)}"' for n, v in kept)

    # -- parser callbacks ---------------------------------------------------

    def _enter(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._skip is not None:
            if tag == self._skip:
                self._skip_depth += 1
            return
        if tag in DROP_WITH_CONTENT:
            self._skip, self._skip_depth = tag, 1
            return
        if tag == "img":
            source = dict(attrs).get("src") or ""
            shown = source.strip()[:_IMG_URL_LIMIT]
            self._text(f"[外部图片未加载：{shown}]")
            return
        if tag not in ALLOWED_TAGS:
            return
        self._out.append(f"<{tag}{self._attributes(tag, attrs)}>")
        if tag in VOID_TAGS:
            return
        self._open.append(tag)
        if tag == "h1" and self._h1_state == 0:
            self._h1_state = 1

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._enter(tag, attrs)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # A self-closing script / iframe has no content to skip; only the tag itself is dropped.
        if self._skip is None and tag in DROP_WITH_CONTENT:
            return
        self._enter(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if self._skip is not None:
            if tag == self._skip:
                self._skip_depth -= 1
                if self._skip_depth == 0:
                    self._skip = None
            return
        if tag not in ALLOWED_TAGS or tag in VOID_TAGS or tag not in self._open:
            return
        while self._open:
            closed = self._open.pop()
            self._out.append(f"</{closed}>")
            if closed == "h1" and self._h1_state == 1:
                self._h1_state = 2
            if closed == tag:
                break

    def _text(self, text: str) -> None:
        self._out.append(html.escape(text, quote=False))
        if self._h1_state == 1:
            self._title.append(text)

    def handle_data(self, data: str) -> None:
        if self._skip is None:
            self._text(data)

    # Comments, doctype, processing instructions and CDATA sections are dropped (base class no-ops).


def sanitize_html(fragment: str) -> tuple[str, str]:
    """Return (safe HTML, text of the first h1)."""
    sanitizer = _Sanitizer()
    sanitizer.feed(fragment)
    safe = sanitizer.result()
    return safe, sanitizer.title


# ---------------------------------------------------------------------------
# Document building
# ---------------------------------------------------------------------------


def _markdown_to_html(text: str) -> str:
    markdown: Any = importlib.import_module("markdown")
    return str(
        markdown.markdown(text, extensions=MARKDOWN_EXTENSIONS, output_format="html")
    )


def build_html(markdown_text: str, css: str, fallback_title: str) -> str:
    """Complete self-contained HTML document: sanitised body, inline CSS, no external resources.

    `[calc:...]` markers are dropped so the printed copy shows only the number; the Markdown keeps
    them for `run finalize` to verify, and the issues list appendix carries the receipt details.
    """
    readable = CITATION_MARKER.sub("", markdown_text)
    body, title = sanitize_html(_markdown_to_html(readable))
    shown_title = html.escape(title or fallback_title, quote=False)
    return (
        "<!doctype html>\n"
        '<html lang="zh-CN"><head><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="{CONTENT_SECURITY_POLICY}">'
        f"<title>{shown_title}</title><style>\n{css}\n</style></head>"
        f"<body>\n{body}\n</body></html>\n"
    )


# ---------------------------------------------------------------------------
# Edge
# ---------------------------------------------------------------------------


def edge_command(edge: Path, work: Path, html_file: Path, pdf_file: Path) -> list[str]:
    return [
        str(edge),
        "--headless=new",
        "--disable-gpu",
        "--no-pdf-header-footer",
        "--host-resolver-rules=MAP * ~NOTFOUND",
        f"--user-data-dir={work / 'edge-profile'}",
        f"--print-to-pdf={pdf_file}",
        html_file.as_uri(),
    ]


def _is_pdf(path: Path) -> bool:
    try:
        with open(path, "rb") as handle:
            return handle.read(5) == b"%PDF-"
    except OSError:
        return False


def _print_pdf(edge: Path, work: Path, html_file: Path, target: Path) -> str | None:
    """Print `html_file` to `target` with Edge. Returns None on success, else the failure reason.

    Edge writes into the run's work folder first, so a timed-out or half-written file never lands
    at the deliverable path.
    """
    scratch = work / f"{target.stem}.pdf"
    scratch.unlink(missing_ok=True)
    command = edge_command(edge, work, html_file, scratch)
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            timeout=EDGE_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return f"Edge timed out after {EDGE_TIMEOUT_SECONDS}s"
    except OSError as error:
        return f"Edge could not be started: {error}"
    deadline = time.monotonic() + PDF_WAIT_SECONDS
    while not _is_pdf(scratch) and time.monotonic() < deadline:
        time.sleep(0.25)
    if not _is_pdf(scratch):
        return f"Edge produced no PDF (exit code {completed.returncode})"
    try:
        shutil.copyfile(scratch, target)
    except OSError as error:
        return f"cannot write {target}: {error}"
    return None


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------


def _pdf_targets(manifest: dict[str, Any]) -> list[Path]:
    expected = manifest.get("expected")
    if not isinstance(expected, list):
        raise RunError("manifest has no expected deliverables")
    targets: list[Path] = []
    for item in expected:  # pyright: ignore[reportUnknownVariableType]
        if (
            isinstance(item, dict)
            and item.get("kind") == "pdf"  # pyright: ignore[reportUnknownMemberType]
            and isinstance(item.get("path"), str)  # pyright: ignore[reportUnknownMemberType]
        ):
            targets.append(Path(str(item["path"])))  # pyright: ignore[reportUnknownArgumentType]
    return targets


def render_target(run_dir: Path, target: Path) -> str | None:
    """Render `target` (a pdf path) from the Markdown file with the same name.

    Returns None when the PDF was written, else the reason it fell back; the html fallback is
    then written next to the target.
    """
    source = target.with_suffix(".md")
    work = run_dir / "render"
    work.mkdir(exist_ok=True)
    css = CSS_PATH.read_text(encoding="utf-8")
    edge = find_edge()
    document = build_html(source.read_text(encoding="utf-8-sig"), css, source.stem)
    html_file = work / f"{target.stem}.html"
    write_text_atomic(html_file, document)
    reason = (
        "Edge not found" if edge is None else _print_pdf(edge, work, html_file, target)
    )
    if reason is None:
        return None
    fallback = target.with_suffix(".html")
    try:
        shutil.copyfile(html_file, fallback)
    except OSError as error:
        raise RunError(f"cannot write html fallback {fallback}: {error}") from error
    return reason


def render_run(run_id: str, workspace: Path | None = None) -> dict[str, Any]:
    run_dir = resolve_run_dir(run_id, workspace)
    manifest = load_manifest(run_dir)
    targets = _pdf_targets(manifest)
    sources = [target.with_suffix(".md") for target in targets]
    missing = [str(source) for source in sources if not source.is_file()]
    if missing:
        raise RunError(
            "markdown source not found: " + ", ".join(missing),
            extra={"missing": missing},
        )

    rendered: list[str] = []
    html_fallback: list[str] = []
    reasons: dict[str, str] = {}
    for target in targets:
        reason = render_target(run_dir, target)
        if reason is None:
            rendered.append(target.as_posix())
            continue
        fallback = target.with_suffix(".html").as_posix()
        html_fallback.append(fallback)
        reasons[fallback] = reason
    touch_activity(run_dir)
    return {
        "rendered": rendered,
        "html_fallback": html_fallback,
        "fallback_reasons": reasons,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise RunError(f"usage: {message}")


def main(argv: list[str]) -> int:
    try:
        parser = _Parser(prog="ic.py render")
        parser.add_argument("--run", required=True)
        args = parser.parse_args(argv)
        payload = render_run(args.run)
    except RunError as error:
        print(json.dumps({"error": str(error), **error.extra}, ensure_ascii=False))
        return error.code
    except (OSError, ValueError) as error:
        print(
            json.dumps(
                {"error": f"{type(error).__name__}: {error}"}, ensure_ascii=False
            )
        )
        return 1
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
