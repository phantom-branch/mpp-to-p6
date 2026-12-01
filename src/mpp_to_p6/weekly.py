# SPDX-License-Identifier: LGPL-2.1-or-later
"""Create independent dated MPP/XML/XER snapshots with incremental conversion."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import warnings
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from typing import cast

from .mspdi import read_project
from .weekly_changes import Delta, Schedule, compare, read_schedule
from .xer import write_xer

LOG = logging.getLogger(__name__)
CHUNK = 1024 * 1024
MANIFEST_VERSION = 1
Exporter = Callable[[Path, Path, float], Path]


@dataclass(frozen=True)
class Fingerprint:
    size: int
    mtime_ns: int
    sha256: str


@dataclass(frozen=True)
class Record:
    run_id: str
    stem: str
    source: Fingerprint
    xml_hash: str
    xer_hash: str
    converter: str
    warnings: list[str]


@dataclass
class Manifest:
    projects: dict[str, Record] = field(default_factory=dict[str, Record])
    configured: dict[str, str] = field(default_factory=dict[str, str])
    last_run: str | None = None


@dataclass
class Result:
    source: str
    stem: str
    change: str = "unknown"
    action: str = "failed"
    stage: str = "copy MPP"
    reason: str = ""
    previous_run: str | None = None
    fingerprint: Fingerprint | None = None
    counts: dict[str, int] = field(default_factory=dict[str, int])
    delta: dict[str, Delta] | None = None
    warnings: list[str] = field(default_factory=list[str])
    error: str | None = None


def safe_component(name: str) -> str:
    if not name or name in {".", ".."} or any(ch in name for ch in ("/", "\\", ":", "\x00")):
        raise ValueError(f"Invalid archive path component: {name!r}")
    return name


def validate_run_id(run_id: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", run_id):
        raise ValueError("Run ID must use 1–80 letters, digits, underscores or hyphens")
    return run_id


def project_key(path: Path) -> str:
    return os.path.normcase(os.path.abspath(path))


def project_list(path: Path) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for line_number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        item = line.strip()
        if not item or item.startswith("#"):
            continue
        source = Path(os.path.expandvars(os.path.expanduser(item)))
        source = (path.absolute().parent / source).absolute()
        if source.suffix.casefold() != ".mpp":
            raise ValueError(f"Line {line_number}: expected an MPP file path")
        key = project_key(source)
        if key in result:
            raise ValueError(f"Duplicate configured project: {source}")
        result[key] = source
    if not result:
        raise ValueError("Project list is empty")
    return result


def output_stems(projects: dict[str, Path]) -> dict[str, str]:
    counts = Counter(path.stem.casefold() for path in projects.values())
    stems = {
        key: safe_component(
            path.stem
            if counts[path.stem.casefold()] == 1
            else f"{path.stem}__{hashlib.sha256(key.encode('utf-8')).hexdigest()[:12]}"
        )
        for key, path in projects.items()
    }
    if len({stem.casefold() for stem in stems.values()}) != len(stems):
        raise ValueError("Archive filenames collide; use distinct source filenames")
    return stems


def object_map(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise TypeError("Invalid manifest object")
    return cast(dict[str, object], value)


def string_value(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError("Invalid manifest string")
    return value


def integer_value(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError("Invalid manifest integer")
    return value


def digest_value(value: object) -> str:
    result = string_value(value)
    if not re.fullmatch(r"[0-9a-f]{64}", result):
        raise ValueError("Invalid manifest SHA-256")
    return result


def read_record(raw: object) -> Record:
    obj = object_map(raw)
    fingerprint = object_map(obj["source"])
    notes = obj["warnings"]
    if not isinstance(notes, list):
        raise TypeError("Invalid manifest warnings")
    return Record(
        validate_run_id(string_value(obj["run_id"])),
        safe_component(string_value(obj["stem"])),
        Fingerprint(
            integer_value(fingerprint["size"]),
            integer_value(fingerprint["mtime_ns"]),
            digest_value(fingerprint["sha256"]),
        ),
        digest_value(obj["xml_hash"]),
        digest_value(obj["xer_hash"]),
        digest_value(obj["converter"]),
        [string_value(note) for note in cast(list[object], notes)],
    )


def load_manifest(path: Path) -> Manifest:
    if not path.exists():
        return Manifest()
    raw = object_map(json.loads(path.read_text(encoding="utf-8")))
    if raw.get("version") != MANIFEST_VERSION:
        raise ValueError("Unsupported manifest version; do not overwrite existing state")
    last_run = raw["last_run"]
    return Manifest(
        {key: read_record(item) for key, item in object_map(raw["projects"]).items()},
        {key: string_value(item) for key, item in object_map(raw["configured"]).items()},
        validate_run_id(string_value(last_run)) if last_run is not None else None,
    )


def stage(destination: Path) -> Path:
    fd, name = tempfile.mkstemp(prefix=".weekly-", dir=destination.parent)
    os.close(fd)
    return Path(name)


def atomic_text(path: Path, text: str) -> None:
    temp = stage(path)
    try:
        temp.write_text(text, encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def stat_identity(stat: os.stat_result) -> tuple[int, int, int, int]:
    return stat.st_size, stat.st_mtime_ns, stat.st_dev, stat.st_ino


def copy_stable(source: Path, destination: Path, *, expected: str | None = None) -> Fingerprint:
    """Hash the exact copied bytes, detect concurrent source saves, then publish."""
    if destination.exists():
        raise FileExistsError(destination)
    temp = stage(destination)
    digest = hashlib.sha256()
    count = 0
    try:
        before = source.stat()
        with source.open("rb") as reader, temp.open("wb") as writer:
            if stat_identity(os.fstat(reader.fileno())) != stat_identity(before):
                raise RuntimeError(f"Source changed before copying: {source}")
            while data := reader.read(CHUNK):
                writer.write(data)
                digest.update(data)
                count += len(data)
            if stat_identity(os.fstat(reader.fileno())) != stat_identity(before):
                raise RuntimeError(f"Source changed during copying: {source}")
        if count != before.st_size or stat_identity(source.stat()) != stat_identity(before):
            raise RuntimeError(f"Source changed during copying: {source}")
        fingerprint = Fingerprint(count, before.st_mtime_ns, digest.hexdigest())
        if expected is not None and fingerprint.sha256 != expected:
            raise ValueError(f"Stored output hash mismatch: {source}")
        os.utime(temp, ns=(before.st_atime_ns, before.st_mtime_ns))
        os.replace(temp, destination)
        return fingerprint
    finally:
        temp.unlink(missing_ok=True)


def hash_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def converter_id() -> str:
    """Invalidate reuse when the standard converter implementation changes."""
    digest = hashlib.sha256(b"weekly-standard-v1\0")
    package = files("mpp_to_p6")
    for name in ("project_com.py", "mspdi.py", "xer.py", "_weekly_worker.py"):
        digest.update(name.encode("ascii") + b"\0" + package.joinpath(name).read_bytes())
    return digest.hexdigest()


def export_with_timeout(snapshot: Path, work: Path, timeout: float) -> Path:
    try:
        result = subprocess.run(
            [sys.executable, "-m", "mpp_to_p6._weekly_worker", str(snapshot), str(work)],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            "MS Project export timed out; the Python worker was terminated. "
            "A Project instance may remain open. Check it manually before retrying."
        ) from exc
    if result.stdout:
        LOG.info("Project export: %s", result.stdout.rstrip())
    if result.stderr:
        LOG.warning("Project export diagnostics: %s", result.stderr.rstrip())
    if result.returncode != 0:
        raise RuntimeError(f"MS Project export worker failed (exit {result.returncode}); see log")
    xml = work / "project.xml"
    if not xml.is_file() or xml.stat().st_size == 0:
        raise RuntimeError("MS Project did not produce a usable XML export")
    return xml


@dataclass(frozen=True)
class RunPaths:
    root: Path
    run_id: str

    def folder(self, kind: str) -> Path:
        return self.root / kind / self.run_id

    def output(self, kind: str, stem: str) -> Path:
        return self.folder(kind) / f"{stem}.{kind.lower()}"

    @property
    def log(self) -> Path:
        return self.root / "logs" / f"{self.run_id}.log"

    @property
    def summary(self) -> Path:
        return self.root / "reports" / f"{self.run_id}.txt"

    @property
    def json_report(self) -> Path:
        return self.root / "reports" / f"{self.run_id}.json"

    def prepare(self) -> None:
        targets = [self.folder(kind) for kind in ("MPP", "XML", "XER")]
        if any(path.exists() for path in [*targets, self.log, self.summary, self.json_report]):
            raise FileExistsError(f"Snapshot run already exists: {self.run_id}")
        for target in targets:
            target.mkdir(parents=True, exist_ok=False)
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.summary.parent.mkdir(parents=True, exist_ok=True)


@contextmanager
def archive_lock(root: Path) -> Generator[None, None, None]:
    state = root / "state"
    state.mkdir(parents=True, exist_ok=True)
    lock = state / ".weekly.lock"
    try:
        lock.mkdir()
    except FileExistsError as exc:
        raise RuntimeError(
            f"Archive is locked: {lock}. Check no other run is active before removing a stale lock."
        ) from exc
    try:
        yield
    finally:
        lock.rmdir()


@contextmanager
def run_logging(path: Path) -> Generator[None, None, None]:
    file_handler = logging.FileHandler(path, mode="x", encoding="utf-8")
    console = logging.StreamHandler(sys.stderr)
    file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-8s %(message)s"))
    console.setFormatter(logging.Formatter("%(levelname)-8s %(message)s"))
    LOG.setLevel(logging.INFO)
    LOG.addHandler(file_handler)
    LOG.addHandler(console)
    old_propagate = LOG.propagate
    LOG.propagate = False
    try:
        yield
    finally:
        for handler in (console, file_handler):
            LOG.removeHandler(handler)
            handler.close()
        LOG.propagate = old_propagate


def classify(current: Fingerprint, previous: Record | None) -> str:
    if previous is None:
        return "new"
    if current.sha256 != previous.source.sha256:
        return "changed"
    return "unchanged" if current == previous.source else "metadata_only"


def reuse_reason(previous: Record | None, result: Result, engine: str, force: bool) -> str:
    if force:
        return "forced conversion"
    if previous is None:
        return "no previous successful conversion"
    if result.change == "changed":
        return "source content changed"
    if previous.converter != engine:
        return "converter implementation changed"
    if previous.stem != result.stem:
        return "output identity changed"
    return ""


def baseline(root: Path, previous: Record | None) -> Schedule | None:
    if previous is None:
        return None
    path = RunPaths(root, previous.run_id).output("XML", previous.stem)
    try:
        if hash_file(path) != previous.xml_hash:
            raise ValueError("Previous XML hash mismatch")
        return read_schedule(path)
    except (OSError, ValueError, RuntimeError, ET.ParseError) as exc:
        LOG.warning("Previous schedule comparison unavailable: %s", exc)
        return None


def clean_outputs(xml: Path, xer: Path) -> None:
    for path in (xml, xer):
        path.unlink(missing_ok=True)


def process_project(
    source: Path,
    stem: str,
    paths: RunPaths,
    previous: Record | None,
    engine: str,
    *,
    force: bool,
    timeout: float,
    exporter: Exporter,
) -> tuple[Result, Record | None]:
    result = Result(str(source), stem, previous_run=previous.run_id if previous else None)
    mpp = paths.output("MPP", stem)
    xml, xer = paths.output("XML", stem), paths.output("XER", stem)
    try:
        fingerprint = copy_stable(source, mpp)
        result.fingerprint = fingerprint
        result.change = classify(fingerprint, previous)
        reason = reuse_reason(previous, result, engine, force)
        result.stage = "reuse"
        if not reason and previous is not None:
            old = RunPaths(paths.root, previous.run_id)
            try:
                xml_fp = copy_stable(old.output("XML", previous.stem), xml, expected=previous.xml_hash)
                xer_fp = copy_stable(old.output("XER", previous.stem), xer, expected=previous.xer_hash)
                schedule = read_schedule(xml)
            except (OSError, ValueError, RuntimeError, ET.ParseError) as exc:
                LOG.warning("Reuse unavailable; regenerate %s: %s", source, exc)
                clean_outputs(xml, xer)
                reason = f"recovery: {exc}"
            else:
                result.action = "reused"
                result.reason = "source and converter unchanged; verified previous output hashes"
                result.warnings = previous.warnings.copy()
                result.counts = {section: len(entities) for section, entities in schedule.items()}
                result.delta = {}
                result.stage = "complete"
                record = Record(paths.run_id, stem, fingerprint, xml_fp.sha256, xer_fp.sha256, engine, result.warnings)
                return result, record
        result.reason = reason
        result.stage = "MS Project XML export"
        with tempfile.TemporaryDirectory(prefix="mpp-weekly-") as directory:
            work = Path(directory)
            source_xml = exporter(mpp, work, timeout)
            result.stage = "XER conversion"
            with warnings.catch_warnings(record=True) as captured:
                warnings.simplefilter("always")
                try:
                    project = read_project(source_xml)
                    scratch_xer = work / "converted.xer"
                    write_xer(project, scratch_xer, stem)
                finally:
                    result.warnings = [str(item.message) for item in captured]
            result.stage = "schedule comparison"
            current = read_schedule(source_xml)
            before = baseline(paths.root, previous)
            result.counts = {section: len(entities) for section, entities in current.items()}
            result.delta = compare(before, current) if before is not None else None
            result.stage = "publish outputs"
            xml_fp = copy_stable(source_xml, xml)
            xer_fp = copy_stable(scratch_xer, xer)
        result.action = "converted"
        result.stage = "complete"
        return result, Record(paths.run_id, stem, fingerprint, xml_fp.sha256, xer_fp.sha256, engine, result.warnings)
    except Exception as exc:  # Per-project boundary: continue the rest of the batch.
        result.error = f"{type(exc).__name__}: {exc}"
        LOG.exception("FAILED [%s] %s", result.stage, source)
        try:
            clean_outputs(xml, xer)
        except OSError:
            LOG.exception("Failed to remove partial outputs for %s; do not use them", source)
        return result, None


def short(value: str | None) -> str:
    text = repr(value)
    return text if len(text) <= 180 else text[:177] + "..."


def summary_text(
    paths: RunPaths,
    results: list[Result],
    removed: list[str],
    started: str,
    finished: str,
) -> str:
    actions = Counter(result.action for result in results)
    changes = Counter(result.change for result in results)
    lines = [
        f"Weekly MPP snapshot: {paths.run_id}",
        f"Status: {'FAILED PROJECTS' if actions['failed'] else 'COMPLETE'}",
        f"Started: {started}; finished: {finished}",
        (
            f"Projects: {len(results)}; converted: {actions['converted']}; reused: {actions['reused']}; "
            f"failed: {actions['failed']}"
        ),
        "Source changes: " + ", ".join(f"{key}={count}" for key, count in sorted(changes.items())),
        "P6 import/rescheduling has not been verified by this script.",
        f"Detailed log: {paths.log}",
        f"Full machine-readable differences: {paths.json_report}",
        "",
    ]
    if removed:
        lines.append("Removed from configured list (no archive deletion):")
        lines.extend(f"  {source}" for source in removed)
    for result in results:
        lines.extend(
            ("", f"[{result.action.upper()} / {result.change}] {result.source}", f"  Archive stem: {result.stem}")
        )
        if result.previous_run:
            lines.append(f"  Previous successful run: {result.previous_run}")
        if result.reason:
            lines.append(f"  Reason: {result.reason}")
        if result.error:
            lines.append(f"  FAILED at {result.stage}: {result.error}")
        for note in result.warnings:
            lines.append(f"  Conversion warning: {note}")
        if result.action == "failed":
            continue
        lines.append("  Source XML counts: " + ", ".join(f"{key}={count}" for key, count in result.counts.items()))
        if result.delta is None:
            lines.append("  No verified previous schedule for field comparison.")
        elif not result.delta:
            lines.append("  No differences in tracked schedule fields.")
        else:
            for section, delta in result.delta.items():
                lines.append(
                    f"  {section}: +{len(delta.added)} / -{len(delta.removed)} / changed {len(delta.modified)}"
                )
                for uid, values in delta.added.items():
                    lines.append(f"    + UID {uid}: {short(values.get('Name', values.get('TaskUID')))}")
                for uid, values in delta.removed.items():
                    lines.append(f"    - UID {uid}: {short(values.get('Name', values.get('TaskUID')))}")
                for uid, fields in delta.modified.items():
                    for name, (old, new) in fields.items():
                        lines.append(f"    UID {uid} {name}: {short(old)} -> {short(new)}")
    return "\n".join(lines) + "\n"


def run(
    list_path: Path,
    archive_root: Path,
    *,
    run_id: str | None = None,
    force: bool = False,
    timeout: float = 300,
    exporter: Exporter = export_with_timeout,
) -> int:
    if not 0 < timeout <= 86400:
        raise ValueError("Export timeout must be positive and at most 86400 seconds")
    projects = project_list(list_path)
    stems = output_stems(projects)
    started = datetime.now(UTC)
    paths = RunPaths(archive_root.absolute(), validate_run_id(run_id or started.strftime("%Y%m%dT%H%M%S%fZ")))
    with archive_lock(paths.root):
        manifest_path = paths.root / "state" / "manifest.json"
        manifest = load_manifest(manifest_path)
        engine = converter_id()
        paths.prepare()
        with run_logging(paths.log):
            LOG.info("Run %s: %d projects; archive %s", paths.run_id, len(projects), paths.root)
            removed = [manifest.configured[key] for key in sorted(manifest.configured.keys() - projects.keys())]
            results: list[Result] = []
            for index, (key, source) in enumerate(projects.items(), 1):
                LOG.info("[%d/%d] %s", index, len(projects), source)
                result, record = process_project(
                    source,
                    stems[key],
                    paths,
                    manifest.projects.get(key),
                    engine,
                    force=force,
                    timeout=timeout,
                    exporter=exporter,
                )
                results.append(result)
                if record is not None:
                    manifest.projects[key] = record
                LOG.info("%s / %s: %s", result.action.upper(), result.change, result.reason)
                for note in result.warnings:
                    LOG.warning("%s: %s", source, note)
            finished = datetime.now(UTC).isoformat()
            failures = sum(result.action == "failed" for result in results)
            report = {
                "run_id": paths.run_id,
                "started": started.isoformat(),
                "finished": finished,
                "converter": engine,
                "failure_count": failures,
                "removed": removed,
                "results": [asdict(result) for result in results],
            }
            atomic_text(paths.json_report, json.dumps(report, indent=2, ensure_ascii=False) + "\n")
            atomic_text(paths.summary, summary_text(paths, results, removed, started.isoformat(), finished))
            manifest.configured = {key: str(path) for key, path in projects.items()}
            manifest.last_run = paths.run_id
            atomic_text(
                manifest_path,
                json.dumps({"version": MANIFEST_VERSION, **asdict(manifest)}, indent=2, ensure_ascii=False) + "\n",
            )
            LOG.info("Finished: %d failed of %d projects. Summary: %s", failures, len(results), paths.summary)
            if failures:
                LOG.error("FAILED PROJECTS: %s", "; ".join(item.source for item in results if item.error))
            return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Create dated MPP/XML/XER snapshots; reuse unchanged conversions.")
    parser.add_argument("--project-list", required=True, type=Path, help="UTF-8 file, one MPP path per line")
    parser.add_argument("--archive-root", required=True, type=Path)
    parser.add_argument("--run-id", help="Optional unique snapshot directory name (default: UTC timestamp)")
    parser.add_argument("--force", action="store_true", help="Regenerate every conversion")
    parser.add_argument("--timeout", type=float, default=300, help="MS Project export timeout in seconds")
    args = parser.parse_args()
    try:
        return run(args.project_list, args.archive_root, run_id=args.run_id, force=args.force, timeout=args.timeout)
    except Exception as exc:  # noqa: BLE001 - CLI boundary includes filesystem/manifest failures
        print(f"Weekly snapshot fatal failure: {exc}. Check logs and do not assume completion.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
