# SPDX-License-Identifier: LGPL-2.1-or-later
"""Internal isolated COM export process for the weekly script."""

import sys
from pathlib import Path

from .project_com import export_xml


def main() -> int:
    if len(sys.argv) != 3:
        raise ValueError("Expected archived MPP and scratch directory")
    export_xml(Path(sys.argv[1]), Path(sys.argv[2]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
