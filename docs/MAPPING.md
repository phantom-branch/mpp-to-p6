# Initial schedule-only mapping

Status: experimental; native acceptance #10 pending. Scope #1, #3–#7 and #12.

| MSPDI | XER |
| --- | --- |
| Project | PROJECT, root PROJWBS |
| Summary task | PROJWBS |
| Manual summary | PROJWBS, warning; entered summary dates discarded |
| Task UID | TASK numeric identity and A<UID> activity code |
| Leaf task | TASK, TT_Task |
| Milestone | TT_Mile if no incoming relationship, TT_FinMile otherwise (heuristic) |
| Nonzero-duration milestone | TT_Task, warning; dates and duration retained |
| Calendar | CALENDAR, resolved inheritance, weekly intervals and daily date-range exceptions |
| Predecessor | TASKPRED; 0 FF, 1 FS, 2 SF, 3 SS |
| Zero-lag FS summary relationship | All descendant predecessor leaves to all descendant successor leaves; warning |
| LinkLag | tenths of minutes / 600 = working hours |
| Duration | MSPDI PT hours/minutes/seconds converted to decimal hours |
| Task type | 0 fixed rate, 1 fixed duration, 2 fixed quantity |
| Constraint | P6 constraint code, explicit date if applicable |
| Dates / progress | reported starts/finishes, actual dates, remaining duration, duration percent type |
| Assigned work resource | RSRC; name, calendar, local R<UID> code; only used resources exported |
| Flat, unstarted work assignment | TASKRSRC; units, work hours, dates; calendars must match activity |

Project exports both legacy `WeekDay/DayType=0` ranges and modern `Exceptions`. Identical dates/hours are coalesced; conflicting local exceptions are refused. Daily contiguous ranges expand to dated XER exceptions. Other recurrence types and alternate work weeks are refused. Base calendar inheritance is resolved, including local overrides; missing/cyclic bases are refused. Duration display codes 21/53 are null formats emitted by Project; explicit ISO duration hours remain authoritative. They do not enable elapsed relationship lag.

Summary FS expansion is an activity barrier, not a general implementation of Project summary scheduling. Only zero-lag FS links are admitted; SS/FF/SF or nonzero-lag summary links, summary constraints, empty summaries, and resulting cycles are refused. This can substantially increase relationship counts. P6 rescheduling must qualify the resulting network before use. WBS dates are determined by descendant activities, not the source summary's entered dates. A source leaf flagged as a milestone with positive duration retains its duration as an ordinary activity, with a warning; a zero-duration leaf becomes a P6 milestone using the incoming-link heuristic above.

Resource support is deliberately narrow: work resources only, flat contour, no delay/leveling, no overtime or actual work, assignment dates equal to activity dates, work equal to duration multiplied by units, and remaining work equal to planned work. Resource and activity weekly hours and exceptions must match; resource-calendar intersection is not implemented. Project's `ResourceUID=-65535` synthetic unassigned work does not create a P6 resource. Costs/rates, availability changes, leveling and resource-driven rescheduling fidelity are outside this profile. Resource maximum units are recorded as the default rate, not a time-varying capacity model. P6 resource/activity dates still require native qualification.

Dates remain local wall-clock time; no timezone conversion or CPM calculation. XER format 20.12 is a candidate format, not an asserted native qualification. Project, resource and WBS numeric IDs are file-local; project code is derived from the input stem. Default calendar is required and all used calendar IDs must be present. Calendar day numbering follows MSPDI (Sunday 1). Dated exceptions use epoch 1899-12-30. Elapsed/percent lag and elapsed task duration are refused. Manual leaf/inactive/external/recurring tasks, backward scheduling, deadline and split-task fields are refused. No financial mapping or baseline/custom field preservation. Current project date is only a fallback for missing status date in an unstarted schedule. This profile does not guarantee identical P6 rescheduling.

Compare against upstream MPXJ in development and genuine authorised P6 imports. Record version, activity/WBS/relationship/calendar counts, IDs, dates, durations, lag, constraints, actuals, and rescheduled float/critical path. See #10.
