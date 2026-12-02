"""`run`: per-run scratch directory lifecycle (init, stage-done, status, finalize, sweep).

All run directories live in `<workspace>/.ic-work/<run_id>/`; every entry point that takes a run id
goes through `resolve_run_dir()` before touching the disk.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import sys
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, NoReturn, cast

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
WORK_DIR_NAME = ".ic-work"
RESERVE_PREFIX = ".ic-reserve-"
RUN_ID_PATTERN = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{4}")
STALE_AFTER = timedelta(hours=24)
RUN_ID_ATTEMPTS = 5
ISSUES_MD_INDEX = 1  # position among the md entries of `expected_deliverables`

# Fixed stage order. The six dimensions are independent of each other; the rebuttal needs them all.
DIMENSION_STAGES = (
    "2-business-model",
    "2-investment-logic",
    "2-financial-red-flags",
    "2-valuation-sanity",
    "2-team-execution",
    "2-external-compliance",
)
STAGES = ("05-reliability", *DIMENSION_STAGES, "3-rebuttal")
# Registered only when the report has pages that are pictures (prompts/step0-transcribe.md).
TRANSCRIPT_STAGE = "00-transcript"
KNOWN_STAGES = (TRANSCRIPT_STAGE, *STAGES)
STAGE_DEPENDENCIES: dict[str, tuple[str, ...]] = {
    TRANSCRIPT_STAGE: (),
    "05-reliability": (TRANSCRIPT_STAGE,),
    **{stage: ("05-reliability",) for stage in DIMENSION_STAGES},
    "3-rebuttal": ("05-reliability", *DIMENSION_STAGES),
}

CALC_APPENDIX_MARKER = "<!-- ic-calc-appendix -->"
CALC_APPENDIX_TITLE = "## 附录：计算明细"
_APPENDIX_LINE = re.compile(
    "^" + re.escape(CALC_APPENDIX_MARKER) + r"[ \t]*\r?$", re.MULTILINE
)
CITATION_OPEN = "[calc:"
CITATION_MARKER = re.compile(r"\[calc:([^\]\n]*)\]")
RECEIPT_ID_PATTERN = re.compile(r"c-[0-9a-f]{4}-[0-9]{4}-[a-z0-9_]+")
STOP_TAG = re.compile(r"【计算停止：([a-z_]+)】$")
CITATION_LEFT_WINDOW = 80
CITATION_VIOLATION_KEYS = (
    "orphan_citations",
    "malformed_citation",
    "display_mismatch",
    "stopped_without_tag",
)
VIOLATION_KEYS = ("missing", "stale", *CITATION_VIOLATION_KEYS)
FINALIZE_KEYS = ("delivered", "degraded", *VIOLATION_KEYS)

# Windows briefly denies access while another process is swapping a file in with os.replace.
_IO_RETRIES = 40
_IO_RETRY_DELAY = 0.025


class RunError(Exception):
    """Reported as `{"error": ...}` on stdout; `code` is the process exit code (1 error, 2 input)."""

    def __init__(
        self, message: str, code: int = 1, extra: dict[str, object] | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.extra = extra or {}


# ---------------------------------------------------------------------------
# Small file helpers
# ---------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now().astimezone().replace(microsecond=0)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_text_retry(path: Path) -> str:
    for attempt in range(_IO_RETRIES):
        try:
            return path.read_text(encoding="utf-8")
        except PermissionError:
            if attempt == _IO_RETRIES - 1:
                raise
            time.sleep(_IO_RETRY_DELAY)
    raise AssertionError("unreachable")


def write_text_atomic(path: Path, text: str) -> None:
    """Write via a unique temp file and `os.replace`, so readers never see a partial file."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}-{secrets.token_hex(4)}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        for attempt in range(_IO_RETRIES):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == _IO_RETRIES - 1:
                    raise
                time.sleep(_IO_RETRY_DELAY)
    finally:
        tmp.unlink(missing_ok=True)


def write_json_atomic(path: Path, data: object) -> None:
    write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def load_json_object(path: Path) -> dict[str, Any]:
    data = json.loads(read_text_retry(path))
    if isinstance(data, dict):
        return data  # pyright: ignore[reportUnknownVariableType]
    raise ValueError(f"{path.name} is not a JSON object")


def _norm(path: Path) -> Path:
    return Path(os.path.normcase(str(path)))


def _is_within(path: Path, root: Path) -> bool:
    """Case-insensitively on Windows: `path` equals `root` or lies below it."""
    path_n, root_n = _norm(path), _norm(root)
    return path_n == root_n or root_n in path_n.parents


def _is_link_or_junction(path: Path) -> bool:
    """Symlink, or any Windows reparse point (junction); works on Python 3.10."""
    if path.is_symlink():
        return True
    attributes: int = getattr(os.lstat(path), "st_file_attributes", 0)
    return bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _portable(path: Path) -> str:
    return path.as_posix()


def _workspace_relative(path: Path, workspace: Path) -> str:
    resolved = path.resolve()
    root = workspace.resolve()
    if _is_within(resolved, root):
        return _portable(Path(os.path.relpath(resolved, root)))
    return _portable(resolved)


def _from_workspace(text: str, workspace: Path) -> Path:
    path = Path(text)
    return path if path.is_absolute() else workspace / path


# ---------------------------------------------------------------------------
# Run directory resolution (safety contract; also used by finalize)
# ---------------------------------------------------------------------------


def resolve_run_dir(run_id: str, workspace: Path | None = None) -> Path:
    """Return the validated `.ic-work/<run_id>` directory or raise `RunError` (exit 1).

    Checks: id format, directory is a direct child of the resolved `.ic-work`, is not a symlink or
    junction, and its manifest carries the same run_id. Nothing is modified.
    """
    root = WORKSPACE_ROOT if workspace is None else workspace
    if not RUN_ID_PATTERN.fullmatch(run_id):
        raise RunError("invalid run id")
    work_root = root / WORK_DIR_NAME
    candidate = work_root / run_id
    if not os.path.lexists(candidate):
        raise RunError(f"run directory not found: {run_id}")
    if _is_link_or_junction(candidate):
        raise RunError("run directory is a link or junction")
    if _norm(candidate.resolve().parent) != _norm(work_root.resolve()):
        raise RunError("run directory resolves outside .ic-work")
    if not candidate.is_dir():
        raise RunError("run directory is not a directory")
    try:
        manifest = load_json_object(candidate / "manifest.json")
    except (OSError, ValueError) as error:
        raise RunError(f"manifest unreadable: {error}") from error
    if manifest.get("run_id") != run_id:
        raise RunError("manifest run_id does not match the run directory")
    return candidate


def load_manifest(run_dir: Path) -> dict[str, Any]:
    return load_json_object(run_dir / "manifest.json")


def workspace_of(run_dir: Path) -> Path:
    return run_dir.parent.parent


def touch_activity(run_dir: Path) -> None:
    """Record that a call just used this run (`.ic-work/<run_id>/activity`)."""
    write_text_atomic(run_dir / "activity", _now().isoformat() + "\n")


def last_activity(run_dir: Path, manifest: dict[str, Any]) -> datetime | None:
    """The activity file wins; the manifest value is only the initial one. None when unparseable."""
    candidates: list[str] = []
    try:
        candidates.append(read_text_retry(run_dir / "activity").strip())
    except OSError:
        pass
    initial = manifest.get("last_activity")
    if isinstance(initial, str):
        candidates.append(initial)
    for text in candidates:
        try:
            return datetime.fromisoformat(text).astimezone()
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------------------
# Expected deliverables and output-path reservation
# ---------------------------------------------------------------------------


def expected_deliverables(
    output_dir: Path, report_name: str, date: str, suffix: str = ""
) -> list[dict[str, str]]:
    def md(label: str) -> dict[str, str]:
        return {
            "kind": "md",
            "path": _portable(output_dir / f"{report_name}-{label}-{date}{suffix}.md"),
        }

    def pdf(label: str) -> dict[str, str]:
        path = output_dir / f"{report_name}-{label}-{date}{suffix}.pdf"
        return {"kind": "pdf", "path": _portable(path), "degrade_to": "html"}

    return [
        md("快评"),
        md("问题清单"),
        md("首轮讨论"),
        pdf("快评"),
        pdf("问题清单"),
        pdf("首轮讨论"),
    ]


def reserved_targets(expected: list[dict[str, str]]) -> list[Path]:
    """Every path that must stay free for this run: each deliverable plus html fallbacks."""
    targets: list[Path] = []
    for item in expected:
        path = Path(item["path"])
        targets.append(path)
        if item.get("degrade_to") == "html":
            targets.append(path.with_suffix(".html"))
    return targets


def placeholder_for(target: Path) -> Path:
    return target.with_name(RESERVE_PREFIX + target.name)


def release_reservations(manifest: dict[str, Any]) -> list[str]:
    """Delete this run's placeholder files (only those whose content is this run_id).

    Returns one text per placeholder that could not be released; expected entries without a usable
    path have no identifiable placeholder and are skipped.
    """
    run_id = manifest.get("run_id")
    if not isinstance(run_id, str):
        return []
    failures: list[str] = []
    for target in reserved_targets(_expected_items(manifest, skip_invalid=True)):
        placeholder = placeholder_for(target)
        try:
            if (
                placeholder.is_file()
                and not placeholder.is_symlink()
                and placeholder.read_text(encoding="utf-8").strip() == run_id
            ):
                placeholder.unlink()
        except FileNotFoundError:
            continue
        except OSError as error:
            failures.append(f"{_portable(placeholder)}: {error}")
    return failures


# ---------------------------------------------------------------------------
# init
# ---------------------------------------------------------------------------


def _calc_spec_sha(workspace: Path) -> str | None:
    spec = workspace / "prompts" / "calc-spec.md"
    return sha256_file(spec) if spec.is_file() else None


def _new_run_id(started: datetime) -> str:
    return f"{started:%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"


def _rollback(placeholders: list[Path]) -> None:
    for placeholder in placeholders:
        placeholder.unlink(missing_ok=True)


def _create_run_dir(work_root: Path, started: datetime) -> tuple[str, Path]:
    """Create a fresh `.ic-work/<run_id>`; an id that already exists is never reused or touched."""
    try:
        work_root.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise RunError(f"cannot create run directory: {error}") from error
    for _ in range(RUN_ID_ATTEMPTS):
        run_id = _new_run_id(started)
        run_dir = work_root / run_id
        try:
            run_dir.mkdir()
        except FileExistsError:
            continue
        except OSError as error:
            raise RunError(f"cannot create run directory: {error}") from error
        return run_id, run_dir
    raise RunError("cannot allocate a unique run id; try again")


def init_run(
    output: str, report: str, allow_suffix: bool, workspace: Path | None = None
) -> dict[str, Any]:
    root = WORKSPACE_ROOT if workspace is None else workspace
    work_root = root / WORK_DIR_NAME
    output_dir = Path(output).resolve()
    if _is_within(output_dir, work_root.resolve()):
        raise RunError("output directory must not be inside .ic-work")
    report_path = Path(report).resolve()
    if not report_path.is_file():
        raise RunError(f"report file not found: {report}")
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise RunError(f"output directory cannot be created: {error}") from error

    started = _now()
    run_id, run_dir = _create_run_dir(work_root, started)
    reserved: list[Path] = []
    try:
        date = started.date().isoformat()
        report_name = report_path.stem
        suffix = f"-{run_id[-4:]}" if allow_suffix else ""
        expected = expected_deliverables(output_dir, report_name, date, suffix)
        targets = reserved_targets(expected)

        conflicts = [t for t in targets if t.exists() or placeholder_for(t).exists()]
        if conflicts:
            raise _conflict(conflicts)

        for target in targets:
            placeholder = placeholder_for(target)
            try:
                with open(placeholder, "x", encoding="utf-8") as handle:
                    handle.write(run_id)
            except FileExistsError:
                raise _conflict([target]) from None
            except OSError as error:
                raise RunError(
                    f"cannot reserve output path {target}: {error}"
                ) from error
            reserved.append(placeholder)

        manifest: dict[str, Any] = {
            "run_id": run_id,
            "status": "running",
            "started_at": started.isoformat(),
            "last_activity": started.isoformat(),
            "fingerprint": {
                "report_sha256": sha256_file(report_path),
                "calc_spec_sha256": _calc_spec_sha(root),
            },
            "stages_dir": f"{WORK_DIR_NAME}/{run_id}/stages/",
            "report": _workspace_relative(report_path, root),
            "output_dir": _portable(output_dir),
            "report_name": report_name,
            "date": date,
            "expected": expected,
        }
        try:
            (run_dir / "stages").mkdir()
            write_json_atomic(run_dir / "manifest.json", manifest)
            write_text_atomic(run_dir / "activity", started.isoformat() + "\n")
        except OSError as error:
            raise RunError(f"cannot create run directory: {error}") from error
    except Exception:
        # Only what this call created: its own placeholders and its own fresh run directory.
        _rollback(reserved)
        shutil.rmtree(run_dir, ignore_errors=True)
        raise
    return {
        "run_id": run_id,
        "work_dir": f"{WORK_DIR_NAME}/{run_id}",
        "expected": expected,
    }


def _conflict(paths: list[Path]) -> RunError:
    listed = [_portable(p) for p in paths]
    return RunError(
        "output paths already exist or are reserved by another run; "
        "choose another output folder or pass --allow-suffix",
        code=2,
        extra={"conflicts": listed},
    )


# ---------------------------------------------------------------------------
# stage-done / status
# ---------------------------------------------------------------------------


def stage_done(
    run_id: str, stage: str, file: str, workspace: Path | None = None
) -> dict[str, Any]:
    run_dir = resolve_run_dir(run_id, workspace)
    if stage not in KNOWN_STAGES:
        raise RunError(
            f"unknown stage: {stage}; expected one of {', '.join(KNOWN_STAGES)}"
        )
    path = Path(file).resolve()
    if not path.is_file():
        raise RunError(f"stage file not found: {file}")
    digest = sha256_file(path)
    upstream: dict[str, str] = {}
    for dependency in STAGE_DEPENDENCIES[stage]:
        try:
            dependency_sha = load_json_object(
                run_dir / "stages" / f"{dependency}.json"
            ).get("sha256")
        except (OSError, ValueError):
            continue
        if isinstance(dependency_sha, str):
            upstream[dependency] = dependency_sha
    record = {
        "file": _workspace_relative(path, workspace_of(run_dir)),
        "sha256": digest,
        "done_at": _now().isoformat(),
        "upstream": upstream,
    }
    write_json_atomic(run_dir / "stages" / f"{stage}.json", record)
    touch_activity(run_dir)
    return {"stage": stage, "sha256": digest}


def _fingerprint_problem(run_dir: Path, manifest: dict[str, Any]) -> str | None:
    workspace = workspace_of(run_dir)
    stored_raw = manifest.get("fingerprint")
    stored: dict[str, Any] = stored_raw if isinstance(stored_raw, dict) else {}  # pyright: ignore[reportUnknownVariableType]
    report = manifest.get("report")
    report_path = (
        _from_workspace(report, workspace) if isinstance(report, str) else None
    )
    current_report = (
        sha256_file(report_path)
        if report_path is not None and report_path.is_file()
        else None
    )
    if current_report != stored.get("report_sha256"):
        return "fingerprint_changed:report"
    if _calc_spec_sha(workspace) != stored.get("calc_spec_sha256"):
        return "fingerprint_changed:calc_spec"
    return None


def _registration_problem(
    stage_file: Path, workspace: Path
) -> tuple[bool, str | None, dict[str, Any]]:
    """(registered, reason, record): reason is None when the registered file still matches its hash."""
    try:
        record = load_json_object(stage_file)
    except FileNotFoundError:
        return False, None, {}
    except (OSError, ValueError):
        return True, "registration_unreadable", {}
    file, digest = record.get("file"), record.get("sha256")
    if not isinstance(file, str) or not isinstance(digest, str):
        return True, "registration_unreadable", {}
    target = _from_workspace(file, workspace)
    if not target.is_file():
        return True, "file_missing", record
    if sha256_file(target) != digest:
        return True, "content_changed", record
    return True, None, record


def analyze_stages(run_dir: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Return (reusable stages, invalid registrations with reasons) in stage order.

    Unregistered stages appear in neither list. A registered stage is invalid when its own file
    changed, the report / calc-spec fingerprint changed, a stage it depends on is not reusable, or a
    dependency was registered again after this stage (its recorded `upstream` sha256 differs).
    The transcript stage is optional: a dependent stays valid while it is registered neither now
    nor when the dependent was.
    """
    manifest = load_manifest(run_dir)
    workspace = workspace_of(run_dir)
    fingerprint_problem = _fingerprint_problem(run_dir, manifest)
    reusable: list[str] = []
    invalid: list[dict[str, str]] = []
    current_sha: dict[str, object] = {}
    for stage in KNOWN_STAGES:
        registered, reason, record = _registration_problem(
            run_dir / "stages" / f"{stage}.json", workspace
        )
        if not registered:
            continue
        current_sha[stage] = record.get("sha256")
        reason = fingerprint_problem or reason
        if reason is None:
            recorded = record.get("upstream")
            recorded_sha = (
                cast(dict[str, object], recorded) if isinstance(recorded, dict) else {}
            )
            for dependency in STAGE_DEPENDENCIES[stage]:
                if (
                    dependency == TRANSCRIPT_STAGE
                    and dependency not in current_sha
                    and dependency not in recorded_sha
                ):
                    continue
                if dependency not in reusable:
                    reason = f"upstream:{dependency}"
                    break
                if recorded_sha.get(dependency) != current_sha.get(dependency):
                    reason = f"upstream_changed:{dependency}"
                    break
        if reason is None:
            reusable.append(stage)
        else:
            invalid.append({"stage": stage, "reason": reason})
    return reusable, invalid


def completed_stages(run_dir: Path) -> list[str]:
    """Stages a resumed run may reuse (registered, unchanged, fingerprint and upstream valid)."""
    return analyze_stages(run_dir)[0]


def run_status(run_id: str, workspace: Path | None = None) -> dict[str, Any]:
    run_dir = resolve_run_dir(run_id, workspace)
    touch_activity(run_dir)
    reusable, invalid = analyze_stages(run_dir)
    return {
        "reusable": reusable,
        "invalid": invalid,
        "status": load_manifest(run_dir).get("status"),
    }


# ---------------------------------------------------------------------------
# sweep
# ---------------------------------------------------------------------------


def _remove_run(run_dir: Path, manifest: dict[str, Any]) -> str | None:
    """Delete one validated run directory; return an error text, or None on success."""
    try:
        _remove_run_dir(run_dir, manifest)
    except OSError as error:
        return str(error)
    if run_dir.exists():
        return "directory still exists after deletion"
    return None


def sweep(
    include_stale: bool, workspace: Path | None = None, now: datetime | None = None
) -> dict[str, Any]:
    root = WORKSPACE_ROOT if workspace is None else workspace
    work_root = root / WORK_DIR_NAME
    current = (_now() if now is None else now).astimezone()
    removed: list[str] = []
    stale_candidates: list[str] = []
    kept: list[str] = []
    errors: list[dict[str, str]] = []
    names = (
        sorted(entry.name for entry in work_root.iterdir())
        if work_root.is_dir()
        else []
    )
    for name in names:
        try:
            run_dir = resolve_run_dir(name, root)
            manifest = load_manifest(run_dir)
        except (RunError, OSError, ValueError):
            kept.append(name)
            continue
        status = manifest.get("status")
        if status in ("done", "delivered"):
            doomed = True
        elif status in ("running", "finalizing"):
            activity = last_activity(run_dir, manifest)
            is_stale = activity is None or current - activity > STALE_AFTER
            if not is_stale:
                kept.append(name)
                continue
            doomed = include_stale
            if not doomed:
                stale_candidates.append(name)
                continue
        elif status == "failed":
            doomed = include_stale
            if not doomed:
                stale_candidates.append(name)
                continue
        else:
            doomed = False
        if not doomed:
            kept.append(name)
            continue
        problem = _remove_run(run_dir, manifest)
        if problem is None:
            removed.append(name)
        else:
            errors.append({"run_id": name, "reason": problem})
            kept.append(name)
    return {
        "removed": removed,
        "stale_candidates": stale_candidates,
        "kept": kept,
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# finalize: delivery checks, calc appendix, cleanup
# ---------------------------------------------------------------------------


def read_text_exact(path: Path) -> str:
    """Read UTF-8 without newline translation, so rewriting keeps the file's own line endings."""
    for attempt in range(_IO_RETRIES):
        try:
            return path.read_bytes().decode("utf-8")
        except PermissionError:
            if attempt == _IO_RETRIES - 1:
                raise
            time.sleep(_IO_RETRY_DELAY)
    raise AssertionError("unreachable")


def _expected_items(
    manifest: dict[str, Any], skip_invalid: bool = False
) -> list[dict[str, str]]:
    """Typed `expected` entries; one without a string `path` is a damaged manifest (RunError)."""
    raw = manifest.get("expected")
    items: list[object] = list(cast(list[object], raw)) if isinstance(raw, list) else []
    result: list[dict[str, str]] = []
    for item in items:
        fields = cast(dict[object, object], item) if isinstance(item, dict) else {}
        if not isinstance(fields.get("path"), str):
            if skip_invalid:
                continue
            raise RunError("manifest expected entry has no usable path")
        result.append({str(k): str(v) for k, v in fields.items()})
    return result


def _inspect_deliverables(
    manifest: dict[str, Any], started: float, exempt: tuple[Path, ...] = ()
) -> dict[str, list[str]]:
    """Sort expected deliverables into delivered / degraded (html instead of pdf) / missing / stale.

    `exempt` targets are skipped: finalize regenerates them after this check.
    """
    found: dict[str, list[str]] = {
        "delivered": [],
        "degraded": [],
        "missing": [],
        "stale": [],
    }
    for item in _expected_items(manifest):
        path = Path(item["path"])
        if path in exempt:
            continue
        # A PDF (or its html fallback) rendered before the Markdown was last edited shows old text.
        source = path.with_suffix(".md") if item.get("kind") == "pdf" else None
        source_mtime = source.stat().st_mtime if source and source.is_file() else 0.0
        if path.is_file():
            old = path.stat().st_mtime < max(started, source_mtime)
            found["stale" if old else "delivered"].append(_portable(path))
            continue
        fallback = path.with_suffix(".html")
        if item.get("degrade_to") == "html" and fallback.is_file():
            old = fallback.stat().st_mtime < max(started, source_mtime)
            found["stale" if old else "degraded"].append(_portable(fallback))
            continue
        found["missing"].append(_portable(path))
    return found


def _receipt_is_wellformed(data: dict[str, Any]) -> bool:
    status = data.get("status")
    if status == "ok":
        result = data.get("result")
        if not isinstance(result, dict):
            return False
        display = cast(dict[str, Any], result).get("display")
        return isinstance(display, str) and display != ""
    return status == "stopped" and isinstance(data.get("stop_reason"), str)


def load_receipts(run_dir: Path) -> dict[str, dict[str, Any]]:
    """Receipts of this run only (`calc/<id>.json`); unreadable or malformed ones count as absent."""
    receipts: dict[str, dict[str, Any]] = {}
    calc_dir = run_dir / "calc"
    if not calc_dir.is_dir():
        return receipts
    for path in sorted(calc_dir.glob("*.json")):
        try:
            data = load_json_object(path)
        except (OSError, ValueError):
            continue
        if data.get("receipt_id") == path.stem and _receipt_is_wellformed(data):
            receipts[path.stem] = data
    return receipts


def check_marker(
    text: str, m: re.Match[str], receipts: dict[str, dict[str, Any]], run4: str
) -> str | None:
    """Validate one `[calc:...]` marker; return the violation key or None.

    The left context must end with the receipt's display (and that display must not be the tail of a
    longer number), or with the matching stop tag for a stopped receipt.
    """
    rid = m.group(1)
    if not RECEIPT_ID_PATTERN.fullmatch(rid):
        return "malformed_citation"
    if rid.split("-")[1] != run4 or rid not in receipts:
        return "orphan_citations"
    left = text[max(0, m.start() - CITATION_LEFT_WINDOW) : m.start()]
    if not left or left[-1].isspace() or left.endswith("]"):
        return "malformed_citation"
    receipt = receipts[rid]
    if receipt["status"] == "stopped":
        tag = STOP_TAG.search(left)
        if tag and tag.group(1) == receipt["stop_reason"]:
            return None
        return "stopped_without_tag"
    display = str(receipt["result"]["display"])
    if not left.endswith(display):
        return "display_mismatch"
    before = left[: len(left) - len(display)]
    if before and (before[-1].isdigit() or before[-1] in ".-"):
        return "display_mismatch"
    return None


def _citation_region(text: str, strip_appendix: bool) -> str:
    """The text to scan. Only the issues md carries a tool-written appendix (replaced on every
    finalize), so only there everything from the marker line on is skipped."""
    match = _APPENDIX_LINE.search(text) if strip_appendix else None
    return text if match is None else text[: match.start()]


def scan_citations(
    text: str,
    receipts: dict[str, dict[str, Any]],
    run4: str,
    strip_appendix: bool = False,
) -> tuple[list[tuple[str, int, str]], set[str]]:
    """Return (violations as (key, line, marker text), receipt ids that were cited and valid-shaped).

    Every `[calc:` occurrence is enumerated first, so an unterminated or otherwise odd marker that the
    strict pattern does not match is still reported as malformed.
    """
    region = _citation_region(text, strip_appendix)
    matches = list(CITATION_MARKER.finditer(region))
    violations: list[tuple[str, int, str]] = []
    cited: set[str] = set()

    def line_of(pos: int) -> int:
        return region.count("\n", 0, pos) + 1

    for m in matches:
        key = check_marker(region, m, receipts, run4)
        if key is not None:
            violations.append((key, line_of(m.start()), m.group(0)))
        elif m.group(1) in receipts:
            cited.add(m.group(1))
    pos = region.find(CITATION_OPEN)
    while pos != -1:
        inside_a_match = any(m.start() <= pos < m.end() for m in matches)
        if not inside_a_match:
            violations.append(
                ("malformed_citation", line_of(pos), region[pos : pos + 40])
            )
        pos = region.find(CITATION_OPEN, pos + 1)
    violations.sort(key=lambda v: v[1])
    return violations, cited


def _md_deliverables(manifest: dict[str, Any]) -> list[Path]:
    return [
        Path(item["path"])
        for item in _expected_items(manifest)
        if item.get("kind") == "md"
    ]


def _issues_deliverable(manifest: dict[str, Any]) -> Path | None:
    """The 问题清单 md: second md entry of `expected_deliverables` (quick, issues, discussion)."""
    mds = _md_deliverables(manifest)
    return mds[ISSUES_MD_INDEX] if len(mds) > ISSUES_MD_INDEX else None


def _check_citations(
    run_dir: Path, manifest: dict[str, Any], receipts: dict[str, dict[str, Any]]
) -> tuple[dict[str, list[dict[str, object]]], set[str]]:
    """Scan work-dir md files plus the md deliverables; cited ids are taken from deliverables only."""
    workspace = workspace_of(run_dir)
    run4 = run_dir.name[-4:]
    deliverables = _md_deliverables(manifest)
    issues = _issues_deliverable(manifest)
    issues_key = os.path.normcase(str(issues.resolve())) if issues else None
    paths: dict[str, tuple[Path, bool]] = {}
    for path in sorted(run_dir.rglob("*.md")):
        paths[os.path.normcase(str(path.resolve()))] = (path, False)
    for path in deliverables:
        if path.is_file():
            paths[os.path.normcase(str(path.resolve()))] = (path, True)
    found: dict[str, list[dict[str, object]]] = {
        key: [] for key in CITATION_VIOLATION_KEYS
    }
    cited_in_deliverables: set[str] = set()
    for path_key, (path, is_deliverable) in paths.items():
        violations, cited = scan_citations(
            read_text_exact(path), receipts, run4, strip_appendix=path_key == issues_key
        )
        if is_deliverable:
            cited_in_deliverables |= cited
        for violation_key, line, marker in violations:
            found[violation_key].append(
                {
                    "file": _workspace_relative(path, workspace),
                    "line": line,
                    "marker": marker,
                }
            )
    return found, cited_in_deliverables


def _render_input(name: str, spec: object) -> list[str]:
    if not isinstance(spec, dict):
        return [f"  - {name} = {json.dumps(spec, ensure_ascii=False)}"]
    fields = cast(dict[str, Any], spec)

    def one(value: Any, unit: object, period: object, source: object) -> str:
        parts = [json.dumps(value, ensure_ascii=False)]
        if isinstance(unit, str) and unit:
            parts.append(unit)
        detail = [f"期间：{period}"] if period else []
        detail.append(f"来源：{source}" if source else "来源：未提供")
        return " ".join(parts) + "（" + "；".join(detail) + "）"

    candidates = fields.get("candidates")
    if isinstance(candidates, list):
        lines = [f"  - {name}：候选值冲突"]
        for candidate in cast(list[object], candidates):
            if isinstance(candidate, dict):
                cand = cast(dict[str, Any], candidate)
                lines.append(
                    "    - "
                    + one(
                        cand.get("value"), fields.get("unit"), None, cand.get("source")
                    )
                )
        return lines
    return [
        f"  - {name} = "
        + one(
            fields.get("value"),
            fields.get("unit"),
            fields.get("period"),
            fields.get("source"),
        )
    ]


def _render_appendix(receipts: dict[str, dict[str, Any]], cited: set[str]) -> str:
    lines = [CALC_APPENDIX_MARKER, CALC_APPENDIX_TITLE, ""]
    if not cited:
        lines.append("本次交付物未引用脚本计算回执。")
    for rid in sorted(cited):
        receipt = receipts[rid]
        lines.append(f"### {rid}")
        lines.append(
            f"- 计算项：{receipt.get('calc_id', '')}（口径：{receipt.get('spec_ref', '')}）"
        )
        lines.append("- 输入：")
        inputs = receipt.get("inputs")
        if isinstance(inputs, dict):
            for name, spec in cast(dict[str, object], inputs).items():
                lines.extend(_render_input(name, spec))
        if receipt["status"] == "stopped":
            lines.append(f"- 结果：计算停止（{receipt['stop_reason']}）")
        else:
            result = cast(dict[str, Any], receipt["result"])
            lines.append(f"- 结果：{result['display']}")
        lines.append("")
    return "\n".join(lines).rstrip("\n")


def write_calc_appendix(
    path: Path, receipts: dict[str, dict[str, Any]], cited: set[str]
) -> None:
    """Replace (never append to) the appendix block, so a retry leaves exactly one."""
    text = read_text_exact(path)
    match = _APPENDIX_LINE.search(text)
    head = text if match is None else text[: match.start()]
    newline = "\r\n" if "\r\n" in head else "\n"
    body = _render_appendix(receipts, cited).replace("\n", newline)
    head = head.rstrip("\r\n")
    prefix = head + newline * 2 if head else ""
    write_text_atomic(path, prefix + body + newline)


def _remove_run_dir(run_dir: Path, manifest: dict[str, Any] | None = None) -> None:
    """Delete the run directory, `manifest.json` last: a half-finished delete stays retryable.

    With `manifest`, this run's output-path placeholders are released first; if one cannot be
    released the manifest stays, so the delete can be retried and no placeholder is leaked.
    """
    for entry in sorted(run_dir.iterdir()):
        if entry.name == "manifest.json":
            continue
        if _is_link_or_junction(entry):
            try:
                entry.unlink()
            except OSError:
                os.rmdir(entry)
        elif entry.is_dir():
            shutil.rmtree(entry)
        else:
            entry.unlink()
    if manifest is not None:
        failures = release_reservations(manifest)
        if failures:
            raise OSError("占位文件未能释放：" + "；".join(failures))
    (run_dir / "manifest.json").unlink()
    run_dir.rmdir()


def _finalize_payload(
    delivered: list[str],
    degraded: list[str],
    violations: dict[str, list[Any]] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {key: [] for key in FINALIZE_KEYS}
    payload.update(violations or {})
    payload["delivered"] = delivered
    payload["degraded"] = degraded
    payload["cleanup"] = "skipped"
    return payload


def _done_message(manifest: dict[str, Any], payload: dict[str, Any]) -> str:
    count = len(payload["delivered"]) + len(payload["degraded"])
    message = (
        f"✅ 分析完成：{count} 份交付物已写入「{manifest.get('output_dir')}」，"
        "本次暂存目录已删除并确认不存在。"
    )
    if payload["degraded"]:
        listed = "、".join(payload["degraded"])
        message += f" 其中 PDF 未能生成、已降级为 HTML：{listed}。"
    return message


def _cleanup(
    run_dir: Path,
    manifest: dict[str, Any],
    payload: dict[str, Any],
    remover: Callable[[Path], None],
) -> tuple[dict[str, Any], int]:
    try:
        remover(run_dir)
        if run_dir.exists():
            raise OSError("directory still exists after deletion")
    except OSError as error:
        payload["cleanup"] = "failed"
        payload["message"] = (
            f"⚠️ 分析完成，但暂存目录未能删除：{_portable(run_dir.resolve())}"
            f"（原因：{error}）。请关闭占用该目录的程序后运行 python tools/ic.py run sweep。"
        )
        return payload, 2
    payload["cleanup"] = "deleted"
    payload["message"] = _done_message(manifest, payload)
    return payload, 0


def _issues_pdf_target(manifest: dict[str, Any], issues: Path | None) -> Path | None:
    """The 问题清单 pdf target of this run; None for runs initialised before it was reserved."""
    if issues is None:
        return None
    wanted = issues.with_suffix(".pdf")
    for item in _expected_items(manifest):
        if item.get("kind") == "pdf" and Path(item["path"]) == wanted:
            return wanted
    return None


def _rerender_issues(
    issues_md: Path, target: Path, renderer: Callable[[Path], str | None]
) -> tuple[str, bool] | str:
    """Render the 问题清单 again after the appendix is written.

    Returns (final file, degraded) on success, or the failure reason. The old pdf and html are
    removed first so that only output newer than the appendix can be accepted.
    """
    fallback = target.with_suffix(".html")
    try:
        target.unlink(missing_ok=True)
        fallback.unlink(missing_ok=True)
        if renderer(target) is None:
            accepted, degraded = target, False
        else:
            # A degrade reason means the pdf is not trusted, even if a partial file is left behind.
            target.unlink(missing_ok=True)
            accepted, degraded = fallback, True
        if accepted.is_file() and accepted.stat().st_mtime >= issues_md.stat().st_mtime:
            return _portable(accepted), degraded
    except (OSError, RunError, ValueError) as error:
        return f"{type(error).__name__}: {error}"
    return "渲染后未找到与 Markdown 同步的 PDF 或 HTML"


def finalize_run(
    run_id: str,
    workspace: Path | None = None,
    remover: Callable[[Path], None] | None = None,
    renderer: Callable[[Path], str | None] | None = None,
) -> tuple[dict[str, Any], int]:
    """Verify deliverables and citations, write the calc appendix, render the 问题清单, clean up.

    `renderer` takes the 问题清单 pdf target and returns None (pdf written) or the reason it fell
    back to html; the default calls `iccalc.render.render_target` with this run's directory.
    Returns (payload, exit code). A `delivered` run (verified, cleanup unfinished) only retries cleanup.
    """
    run_dir = resolve_run_dir(run_id, workspace)
    manifest = load_manifest(run_dir)
    touch_activity(run_dir)

    def remove_with_release(directory: Path) -> None:
        _remove_run_dir(directory, manifest)

    remove = remove_with_release if remover is None else remover

    def render_issues(target: Path) -> str | None:
        # Imported here: iccalc.render imports this module.
        from iccalc.render import render_target

        return render_target(run_dir, target)

    render = render_issues if renderer is None else renderer

    if manifest.get("status") in ("delivered", "done"):
        stored = {
            key: [str(v) for v in cast(list[object], manifest.get(key) or [])]
            for key in ("delivered", "degraded")
        }
        payload = _finalize_payload(stored["delivered"], stored["degraded"])
        return _cleanup(run_dir, manifest, payload, remove)

    manifest["status"] = "finalizing"
    write_json_atomic(run_dir / "manifest.json", manifest)
    try:
        started = datetime.fromisoformat(str(manifest["started_at"])).timestamp()
    except (KeyError, ValueError) as error:
        raise RunError(f"manifest started_at unreadable: {error}") from error

    issues = _issues_deliverable(manifest)
    issues_pdf = _issues_pdf_target(manifest, issues)
    files = _inspect_deliverables(
        manifest, started, () if issues_pdf is None else (issues_pdf,)
    )
    receipts = load_receipts(run_dir)
    citation_violations, cited = _check_citations(run_dir, manifest, receipts)
    violations: dict[str, list[Any]] = {
        "missing": files["missing"],
        "stale": files["stale"],
        **citation_violations,
    }
    payload = _finalize_payload(files["delivered"], files["degraded"], violations)

    blocked = [key for key in VIOLATION_KEYS if payload[key]]
    if blocked:
        manifest["status"] = "failed"
        write_json_atomic(run_dir / "manifest.json", manifest)
        payload["message"] = (
            f"交付核验未通过（{', '.join(blocked)}），暂存目录已保留；"
            "修正后重新运行 run finalize。"
        )
        if payload["stale"]:
            payload["message"] += (
                " 若 PDF 早于对应 Markdown：修改 Markdown 后须重新 render。"
            )
        return payload, 2

    if issues is None:
        raise RunError("manifest has no 问题清单 md deliverable")
    write_calc_appendix(issues, receipts, cited)
    if issues_pdf is not None:
        outcome = _rerender_issues(issues, issues_pdf, render)
        if isinstance(outcome, str):
            manifest["status"] = "failed"
            write_json_atomic(run_dir / "manifest.json", manifest)
            payload["message"] = (
                f"问题清单 PDF 生成失败：{outcome}，暂存已保留，修正后重跑 run finalize"
            )
            return payload, 2
        final_path, degraded = outcome
        payload["degraded" if degraded else "delivered"].append(final_path)
    manifest.update(
        status="delivered",
        delivered=payload["delivered"],
        degraded=payload["degraded"],
    )
    write_json_atomic(run_dir / "manifest.json", manifest)
    return _cleanup(run_dir, manifest, payload, remove)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise RunError(f"usage: {message}")


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="ic.py run")
    sub = parser.add_subparsers(dest="action", required=True)

    init = sub.add_parser("init")
    init.add_argument("--output", required=True)
    init.add_argument("--report", required=True)
    init.add_argument("--allow-suffix", action="store_true")

    done = sub.add_parser("stage-done")
    done.add_argument("--run", required=True)
    done.add_argument("--stage", required=True)
    done.add_argument("--file", required=True)

    status = sub.add_parser("status")
    status.add_argument("--run", required=True)

    finalize = sub.add_parser("finalize")
    finalize.add_argument("--run", required=True)

    sweep_parser = sub.add_parser("sweep")
    sweep_parser.add_argument("--include-stale", action="store_true")
    return parser


def _dispatch(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    """Return (stdout payload, exit code)."""
    action: str = args.action
    if action == "init":
        return init_run(args.output, args.report, args.allow_suffix), 0
    if action == "stage-done":
        return stage_done(args.run, args.stage, args.file), 0
    if action == "status":
        return run_status(args.run), 0
    if action == "finalize":
        return finalize_run(args.run)
    return sweep(args.include_stale), 0


def main(argv: list[str]) -> int:
    try:
        args = _build_parser().parse_args(argv)
        payload, code = _dispatch(args)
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
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
