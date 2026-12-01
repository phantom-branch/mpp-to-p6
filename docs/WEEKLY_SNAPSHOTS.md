# Optional weekly schedule snapshots

This is a separate workflow, not part of ordinary single-file conversion. It uses the standard conversion mapping from the library; it neither requires P6 nor certifies native P6 import. It is not a background service.

## Run

Install the package as usual on Windows with Microsoft Project desktop available. Create a UTF-8 text file with one MPP path per line. Blank lines and lines beginning with `#` are ignored. Relative paths are relative to the list's directory; paths containing spaces do not need quotes within the list. Prefer UNC paths when running with a different Windows logon context.

```text
# Schedules to snapshot
\\server\share\Project A\programme.mpp
\\server\share\Project B\programme.mpp
```

```powershell
mpp-weekly-snapshot --project-list "C:\Schedules\projects.txt" --archive-root "\\server\share\ScheduleSnapshots"
```

Use `--force` to regenerate all XML/XER conversions, e.g. after an installed Microsoft Project version/settings change. Use `--timeout 300` to set the maximum seconds for each COM export. The default is 300 seconds. Use `--run-id 2026-12-01` to name a snapshot explicitly; an existing run ID is refused. By default a unique UTC timestamp is used. Alternatively, `python -m mpp_to_p6.weekly` runs the same command.

## Files

```text
ScheduleSnapshots/
  MPP/<run-id>/programme.mpp
  XML/<run-id>/programme.xml
  XER/<run-id>/programme.xer
  logs/<run-id>.log
  reports/<run-id>.txt
  reports/<run-id>.json
  state/manifest.json
```

Every run copies each current source MPP, preserving its bytes and modification time. Source paths are only read; Microsoft Project opens a disposable local copy of the archived MPP. The archive is never used as a live working schedule. Duplicate source filenames are disambiguated with path-derived suffixes; when a collision changes an output identity, conversion is regenerated. The same output stem is used across the three directories.

The last successful per-source manifest stores source byte count, timestamp, SHA-256, XML and XER SHA-256, converter implementation fingerprint, mapping warnings and run ID. Because every MPP must be copied anyway, hashing occurs during the copy rather than relying on timestamps alone. Size, modification time and file identity are checked during copying to detect concurrent saves; users should avoid saving schedules during the run. A file change that evades those metadata checks is not guaranteed to be detected.

When content and converter identity are unchanged, the previous XML and XER are copied into the new run and checked against their recorded hashes. No Microsoft Project process is invoked. Missing/corrupt outputs, a changed converter or `--force` trigger conversion. Metadata-only changes reuse outputs. A source failure retains its previous successful manifest entry; a stable current MPP copy may still be retained without XML/XER. No old conversion is silently substituted for a failed changed source. Removed list entries are reported, not deleted. No automatic retention/deletion is implemented.

## Reports and failures

The console and log identify every source, action, failure stage, traceback and mapping warning. The text report contains project counts and changes from the last successful source export; the JSON contains all selected field differences. Changes are grouped by UID (not visible task row number) and include source task additions/removals/renames, dates, durations, progress, WBS, links, constraints, calendar references/definitions, resource and assignment fields. Calendar definitions are compared by canonical XML digests; the retained XML contains the actual detail. This is a comparison of tracked MSPDI fields, not every possible MPP property or a P6 scheduling comparison. New sources or unavailable/corrupt prior XML are explicitly reported without a verified comparison baseline.

| Exit | Meaning |
| --- | --- |
| 0 | All configured projects succeeded. |
| 1 | One or more projects failed; other projects were processed. |
| 2 | Fatal configuration, locking, publication or state failure. |

The manifest is updated atomically after the reports are written. The individual files are staged beside their destinations and replaced atomically; the run is not a multi-directory transaction. An interrupted run may leave files without an advanced manifest; inspect the log and rerun under a new ID. A directory lock prevents overlapping runs. If a process crashes, confirm no instance remains before manually removing `state/.weekly.lock`. Never delete or reset the manifest merely because an input failed.

Each new/changed MPP is exported by an isolated Python child process with a timeout. The existing converter refuses to use a running Project session. Close Microsoft Project before running. On timeout the Python worker is terminated; a Project process may remain open and needs manual attention. The script never indiscriminately kills WINPROJ.EXE. Subsequent conversions may therefore fail safely while unchanged sources can still be copied. The script does not suppress every possible Office dialog or guarantee unattended Office automation. Use a designated interactive Windows user/session and test its SMB permissions before scheduling. If using Task Scheduler, configure the exit-code failure handling or approved alert mechanism separately; no popup, email, Teams integration or scheduled task is installed.

Keep the project list, snapshots, state and reports outside the public repository (or under ignored `local/`). They may contain confidential paths and scheduling information.

## Acceptance

Offline tests use synthetic MPP bytes and a fake exporter to cover initial runs, no-change reuse, content changes with identical size/mtime, metadata-only changes, recovery from missing/corrupt artifacts, per-file failure/retry, duplicate basenames, list removals, source mutation, lock and manifest safety. Local Windows/SMB acceptance under #11 must use the actual installed Project application, including one representative multi-file run, zero-export repeat, single changed file, failure/retry and manual timeout recovery. P6 import and rescheduling remain separately tracked under #10.
