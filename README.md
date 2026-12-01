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

Pre-alpha. The mapping handles automatically scheduled, forward-scheduled activities, summary hierarchy, weekly calendar hours (including split shifts), inherited calendars and contiguous daily holiday ranges. It maps all four activity relationship types, working-time lag, ordinary constraints, basic actual dates and remaining duration. Flat, unstarted work-resource assignments are supported when resource and activity calendars match. Other scheduling-significant features are refused. Notes, custom fields, baseline data and costs are not exported.

Nonzero-duration Project milestones become ordinary activities to retain dates and duration. Manual summaries become WBS nodes; their entered summary dates are not retained. Zero-lag finish-to-start summary links expand to relationships between descendant activities. These transformations emit warnings; see [Mapping](docs/MAPPING.md). P6 import and rescheduling fidelity remain unverified. Do not use an unqualified conversion for a contractual submission. [Local acceptance evidence](docs/ACCEPTANCE.md) records the installed-Project trial without publishing its business schedule.

## Optional weekly snapshots

The separate `mpp-weekly-snapshot` command copies a configured list of MPPs into dated MPP/XML/XER directories and reuses verified unchanged conversions. It records detailed logs, change summaries and per-project failures. See [weekly snapshot workflow](docs/WEEKLY_SNAPSHOTS.md). It does not change the single-file MVP.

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
