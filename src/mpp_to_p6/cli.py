# SPDX-License-Identifier: LGPL-2.1-or-later
"""Single-file conversion CLI."""

import argparse
import os
import sys
import tempfile
from pathlib import Path

from . import __version__
from .mspdi import read_project
from .project_com import export_xml
from .xer import write_xer


def convert(source: Path, destination: Path) -> None:
    source, destination = source.absolute(), destination.absolute()
    if source.suffix.lower() not in {".mpp", ".xml"} or destination.suffix.lower() != ".xer":
        raise ValueError("Expected .mpp or .xml input and .xer output")
    if not source.is_file():
        raise FileNotFoundError(source)
    if destination.exists() and source.samefile(destination):
        raise ValueError("Input and output refer to the same file")
    # Windows' private temporary-directory ACLs may not work on an SMB destination.
    # Keep COM scratch local; stage the final file beside its destination for atomic replacement.
    with tempfile.TemporaryDirectory(prefix="mpp-to-p6-") as directory:
        work = Path(directory)
        xml = export_xml(source, work) if source.suffix.lower() == ".mpp" else source
        project = read_project(xml)
        descriptor, name = tempfile.mkstemp(prefix=".mpp-to-p6-", suffix=".xer", dir=destination.parent)
        os.close(descriptor)
        candidate = Path(name)
        try:
            write_xer(project, candidate, source.stem)
            os.replace(candidate, destination)
        finally:
            candidate.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Convert an MPP or MSPDI XML file to Primavera XER.")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        convert(args.source, args.destination)
    except Exception as exc:  # noqa: BLE001 - CLI boundary includes COM and XML errors
        print(f"Conversion failed: {exc}", file=sys.stderr)
        return 1
    print(f"Created experimental XER: {args.destination}; native P6 acceptance pending.")
    return 0
