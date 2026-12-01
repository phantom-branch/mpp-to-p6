# Initial schedule-only mapping

Status: experimental; native acceptance #10 pending. Scope #1, #3–#7 and #12.

| MSPDI | XER |
| --- | --- |
| Project | PROJECT, root PROJWBS |
| Summary task | PROJWBS |
| Task UID | TASK numeric identity and A<UID> activity code |
| Leaf task | TASK, TT_Task |
| Milestone | TT_Mile if no incoming relationship, TT_FinMile otherwise (heuristic) |
| Calendar | CALENDAR, weekly intervals and single-day exceptions |
| Predecessor | TASKPRED; 0 FF, 1 FS, 2 SF, 3 SS |
| LinkLag | tenths of minutes / 600 = working hours |
| Duration | MSPDI PT hours/minutes/seconds converted to decimal hours |
| Task type | 0 fixed rate, 1 fixed duration, 2 fixed quantity |
| Constraint | P6 constraint code, explicit date if applicable |
| Dates / progress | reported starts/finishes, actual dates, remaining duration, duration percent type |

Dates remain local wall-clock time; no timezone conversion or CPM calculation. XER format 20.12 is a candidate format, not an asserted native qualification. Project and WBS numeric IDs are file-local; project ID is derived from the input stem. Default calendar is required and all used calendar IDs must be present. Calendar day numbering follows MSPDI (Sunday 1). Single-date exceptions use epoch 1899-12-30. Calendar inheritance and recurring/work-week exceptions are deferred. Elapsed/percent lag and elapsed task duration are refused. Assigned resources, manual/inactive/external/recurring tasks, relationships to summaries, backward scheduling, deadline and split-task fields are refused. No resource loading, financial mapping or baseline/custom field preservation. Current project date is only a fallback for missing status date in an unstarted schedule. This profile does not guarantee identical P6 rescheduling.

Compare against upstream MPXJ in development and genuine authorised P6 imports. Record version, activity/WBS/relationship/calendar counts, IDs, dates, durations, lag, constraints, actuals, and rescheduled float/critical path. See #10.
