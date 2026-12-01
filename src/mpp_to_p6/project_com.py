# SPDX-License-Identifier: LGPL-2.1-or-later
"""Microsoft Project desktop export boundary; Windows acceptance required."""

import importlib
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any


def export_xml(source: Path, working_dir: Path) -> Path:
    if os.name != "nt":
        raise RuntimeError(
            "MPP export requires Windows and installed Microsoft Project; use MSPDI XML on other systems."
        )
    # Do not attach to or close a user's existing Project application.
    processes = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq WINPROJ.EXE", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    if "winproj.exe" in processes.stdout.casefold():
        raise RuntimeError("Close Microsoft Project before running this converter.")
    snapshot = working_dir / source.name
    shutil.copy2(source, snapshot)
    destination = working_dir / "project.xml"
    client: Any = importlib.import_module("win32com.client")
    app: Any = client.DispatchEx("MSProject.Application")
    try:
        app.Visible = False
        opened = app.FileOpenEx(Name=str(snapshot), ReadOnly=True, NoAuto=True)
        if opened is False:
            raise RuntimeError("Microsoft Project refused to open the temporary MPP")
        saved = app.FileSaveAs(Name=str(destination), FormatID="MSProject.xml")
        if saved is False or not destination.is_file() or destination.stat().st_size == 0:
            raise RuntimeError("Microsoft Project XML export failed")
    finally:
        app.Quit(0)
    return destination
