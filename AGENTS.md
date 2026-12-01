# Agent instructions

- Read roadmap issue #1, README.md and docs/MAPPING.md. Single-file MPP → XER MVP; weekly snapshots are an optional separate command (#8/#9). Do not couple batch behavior to the converter.
- Target Python 3.12+ and modern built-in generics; develop on 3.14 where possible. Do not add compatibility work or deliberate installation/runtime version guards for older Python versions. Hosted CI uses Python 3.12 only for PRs and main. Ruff (120 columns), strict Pyright and pytest.
- Keep the MSPDI parser, XER mapping, COM boundary and CLI separate. No unnecessary dependencies or frameworks.
- Use a branch and PR. Preserve unrelated changes. Do not merge without owner direction.
- Selectively translate MPXJ rather than reproduce its Java object model. Preserve original notices, record source paths/pinned commit and modifications in THIRD_PARTY_NOTICES.md. Repository licence LGPL-2.1-or-later.
- Only synthetic or explicitly authorised fixtures. Do not commit business schedules.
- Never silently drop scheduling-significant unsupported features; document/refuse them. No claims of P6 fidelity from offline tests. Windows COM and P6 import/reschedule require local acceptance.
