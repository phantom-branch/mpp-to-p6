# Local acceptance, 2026-12-01

One owner-supplied business MPP was tested locally using Python 3.14.5 and Microsoft Project Professional 16.0.20527.20194 on Windows. No business file, exported XML, XER, project name, activity name or source hash is included here. Private outputs and detailed source integrity evidence remain outside the repository.

The installed Project COM boundary successfully opened a temporary copy read-only, exported MSPDI XML and quit without saving the MPP. The converter also correctly refused to run while the user's Project session was open. Before/after SHA-256, file size and nanosecond modification time were identical for the original MPP during the completed end-to-end conversion.

The end-to-end trial was repeated with the Python script and final output on the W: SMB workspace. Python 3.14 private temporary-directory ACLs failed on that share. The CLI now uses the system temporary directory for COM scratch and creates only the staged XER file beside the destination, preserving same-filesystem atomic replacement. Conversion and integrity/comparison checks then passed on W:.

| Exported XER table | Rows |
| --- | ---: |
| PROJECT | 1 |
| PROJWBS | 9 (8 summaries plus project root) |
| TASK | 53 |
| CALENDAR | 7 |
| RSRC | 1 used work resource |
| TASKRSRC | 18 |
| TASKPRED | 457 |

An independent local tabular check compared XER against the Project-generated MSPDI: all activity UIDs, names (including trailing spaces), start/finish dates, original/remaining durations, WBS counts and real assignment IDs/resource references/units/work hours matched. This checks data transfer from the Project export, not agreement with a P6 scheduling engine. Direct leaf relationship records, calendar exception dates, and native MPP versus exported XML scheduling behavior need further qualification; the synthetic tests exercise the mapping rules separately.

Observed representation differences:

- Ten positive-duration Project milestones become ordinary P6 activities, retaining their dates and duration; each emits a warning.
- One manual summary becomes WBS; its entered summary dates are not exported; a warning is emitted.
- Two zero-lag FS summary links expand to descendant activity barriers, with warnings. The original 49 relationships become 457. This increases network size and requires native scheduling comparison.
- Project's synthetic unassigned work entries do not become resource assignments. Unused resource definitions are omitted. Costs, baselines, notes and custom fields remain outside this profile.
- Inherited resource calendars and duplicate legacy/modern daily holiday ranges are resolved. Non-daily recurrence, alternate work weeks and resource-calendar intersection remain unsupported.

P6 was not found in the inspected installed-application registry or normal Program Files locations. No P6 import, reschedule, float or critical-path comparison has been performed. Native qualification under roadmap #10 remains open. The converter is a working experimental single-file candidate, not a qualified contractual schedule exchange.
