# SPDX-License-Identifier: LGPL-2.1-or-later
"""Single-file conversion CLI."""

import argparse
import os
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

from . import __version__
from .checklist import Checklist, inspect_source, record_export_basis
from .mspdi import read_project
from .project_com import export_xml
from .xer import write_xer


def stage_file(destination: Path, suffix: str) -> Path:
    descriptor, name = tempfile.mkstemp(prefix=".mpp-to-p6-", suffix=suffix, dir=destination.parent)
    os.close(descriptor)
    return Path(name)


def write_report(path: Path, report: Checklist, outcome: str) -> None:
    candidate = stage_file(path, ".txt")
    try:
        candidate.write_text(report.render(outcome), encoding="utf-8")
        os.replace(candidate, path)
    finally:
        candidate.unlink(missing_ok=True)


def check_distinct_paths(paths: list[Path]) -> None:
    for index, path in enumerate(paths):
        for other in paths[:index]:
            if path == other or (path.exists() and other.exists() and path.samefile(other)):
                raise ValueError(f"Input/output paths must be distinct: {path}")


def convert(
    source: Path,
    destination: Path,
    *,
    profile: str = "standard",
    status_date: date | None = None,
    confirmed_calculated: bool = False,
) -> None:
    source, destination = source.absolute(), destination.absolute()
    if source.suffix.lower() not in {".mpp", ".xml"} or destination.suffix.lower() != ".xer":
        raise ValueError("Expected .mpp or .xml input and .xer output")
    if not source.is_file():
        raise FileNotFoundError(source)
    if profile not in {"standard", "strict-transfer"}:
        raise ValueError(f"Unknown conversion profile: {profile}")
    strict = profile == "strict-transfer"
    if strict and status_date is None:
        raise ValueError("strict-transfer requires the agreed --status-date YYYY-MM-DD")
    if not strict and (status_date is not None or confirmed_calculated):
        raise ValueError("Checklist options require --profile strict-transfer")

    report_path = destination.with_suffix(".checklist.txt") if strict else None
    xml_output = destination.with_suffix(".mspdi.xml") if strict and source.suffix.lower() == ".mpp" else None
    paths = [source, destination]
    paths.extend(path for path in (report_path, xml_output) if path is not None)
    check_distinct_paths(paths)
    report = Checklist()
    if report_path:
        report.facts.append(f"Input: {source}")
        report.facts.append(f"Requested XER: {destination}")
        if xml_output:
            report.facts.append(f"Retained MSPDI on successful export: {xml_output}")
        else:
            report.facts.append("Input MSPDI retained as supplied.")
        write_report(report_path, report, "IN PROGRESS — no acceptance")

    try:
        # Keep COM scratch local; stage each published file beside its destination for atomic replacement.
        with tempfile.TemporaryDirectory(prefix="mpp-to-p6-") as directory:
            work = Path(directory)
            xml = export_xml(source, work) if source.suffix.lower() == ".mpp" else source
            if strict:
                assert status_date is not None
                inspect_source(xml, status_date, report, calculated=confirmed_calculated)
                if report.errors:
                    raise ValueError(f"Strict transfer blocked by {len(report.errors)} finding(s)")
            project = read_project(xml)
            if strict:
                record_export_basis(project, report)
            candidate = stage_file(destination, ".xer")
            xml_candidate: Path | None = None
            try:
                write_xer(project, candidate, source.stem)
                if xml_output:
                    xml_candidate = stage_file(xml_output, ".xml")
                    shutil.copyfile(xml, xml_candidate)
                    os.replace(xml_candidate, xml_output)
                os.replace(candidate, destination)
            finally:
                candidate.unlink(missing_ok=True)
                if xml_candidate is not None:
                    xml_candidate.unlink(missing_ok=True)
    except Exception as exc:  # noqa: BLE001 - record COM, parsing, mapping and publication failures
        if report_path:
            report.errors.append(f"Conversion stopped: {exc}")
            write_report(report_path, report, "FAILED — do not use prior output as current acceptance")
        raise
    if report_path:
        write_report(report_path, report, "XER EXPORTED — planner and native P6 review outstanding")


def main() -> int:
    parser = argparse.ArgumentParser(description="Convert an MPP or MSPDI XML file to Primavera XER.")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--profile", choices=("standard", "strict-transfer"), default="standard")
    parser.add_argument("--status-date", type=date.fromisoformat, help="Agreed status date for strict-transfer (YYYY-MM-DD)")
    parser.add_argument(
        "--confirm-calculated",
        action="store_true",
        help="Attest that the approved source has been calculated in MSP; no recalculation is performed",
    )
    args = parser.parse_args()
    try:
        convert(
            args.source,
            args.destination,
            profile=args.profile,
            status_date=args.status_date,
            confirmed_calculated=args.confirm_calculated,
        )
    except Exception as exc:  # noqa: BLE001 - CLI boundary includes COM and XML errors
        print(f"Conversion failed: {exc}", file=sys.stderr)
        if args.profile == "strict-transfer":
            print("See the .checklist.txt report if created.", file=sys.stderr)
        return 1
    print(f"Created experimental XER: {args.destination}; native P6 acceptance pending.")
    if args.profile == "strict-transfer":
        print(f"Checklist: {args.destination.with_suffix('.checklist.txt')}")
    return 0
