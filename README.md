# MPP to P6

Convert a Microsoft Project file to Primavera XER using installed Microsoft Project and a Python writer. No Java, MPXJ or P6 runtime required. The input MPP is never opened by Project directly; it is copied to a temporary directory.

## Install and use

On Windows, close Microsoft Project before running the converter.

```powershell
py -3.14 -m venv .venv
.venv\Scripts\python -m pip install -e .
.venv\Scripts\mpp-to-p6.exe programme.mpp programme.xer
```

An existing Microsoft Project XML (MSPDI) file can also be converted without Microsoft Project, including on Linux.

```powershell
mpp-to-p6 programme.xml programme.xer
```

## MVP limits

Pre-alpha. The first mapping profile handles unresourced, automatically scheduled, forward-scheduled activities, summary hierarchy, complete weekly calendar hours (including split shifts), single-day exceptions, all four relationship types and ordinary working-time lag. It maps ordinary constraints, basic actual dates and remaining duration, and distinguishes start/finish milestones by a documented heuristic. Unsupported scheduling features are refused, rather than silently dropped. Notes, custom fields, baseline data, costs and resource information are not exported. This is a schedule-only candidate, not a P6 CPM implementation. Native P6 import and rescheduling fidelity are not yet verified. Do not use an unqualified conversion for a contractual submission.

Batch conversion, reporting and archive workflows are outside the MVP.

[Roadmap #1](https://github.com/phantom-branch/mpp-to-p6/issues/1) · [Mapping](docs/MAPPING.md) · [Third-party notices](THIRD_PARTY_NOTICES.md)

## Development

```powershell
python -m pip install -e ".[dev]"
python -m pytest
ruff check .
ruff format --check .
pyright
python -m build
```

Python 3.12 and newer are supported; prefer 3.14 for local development. Hosted CI runs only on Python 3.12. Older Python versions are not deliberately blocked, but are untested and unsupported. No compatibility work is undertaken for them. LGPL-2.1-or-later.
