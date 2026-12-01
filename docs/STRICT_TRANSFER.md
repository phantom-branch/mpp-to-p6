# Optional strict-transfer profile

The normal single-file converter is unchanged. Select this profile only for schedules with additional transfer requirements.

```powershell
mpp-to-p6 approved.mpp transfer.xer --profile strict-transfer --status-date 2026-12-01
```

Use the actual agreed date, not necessarily today's date. The profile verifies the exported source StatusDate calendar date; the full date/time appears in the report and the planner must confirm the time in P6. Add `--confirm-calculated` only if the planner has already run the final MSP calculation and approved the schedule. This is a caller attestation, not an independent check. The converter does not force a recalculation, edit the source or invent missing links/calendars/dates.

For an MPP, a successful strict conversion creates `transfer.xer`, `transfer.mspdi.xml` (the actual intermediate export) and `transfer.checklist.txt`. The input MPP is retained untouched. With MSPDI input, the original XML is used as supplied and no additional XML copy is required. Existing outputs are replaced individually and atomically only after preflight and XER generation succeed; publication is not a multi-file transaction. Do not treat a previous XER as current following a failed run. A report is produced for checks/conversion failures when the output directory is writable; an invalid invocation, unavailable input or report path may fail before a report can be created.

## Source gates

| Check | Disposition |
| --- | --- |
| Summary logic, including predecessors and successors | Block. Correct logic in the approved source; never expand summary links in this profile. |
| Explicit calendars | Block if any real task (including summaries) lacks a valid explicit calendar, or project calendar is invalid. |
| Manual tasks | Block. Documented manual exceptions require separate planner review; no automatic conversion to auto scheduled. Missing Manual flag is listed for review, not treated as verified auto scheduling. |
| Status date | Required explicit agreed date; missing or mismatched source date blocks. |
| External project links/tasks | Block; resolve interface milestones in the approved source, not in the converter. |
| Blank task rows/names | Block; exclude the special project summary UID 0 from ordinary task checks. |
| Hierarchy | Existing reader validates levels/parents; top-level detail tasks are listed for intended-outline review. |
| Time-unit options | List minutes/day, minutes/week, days/month; block impossible ranges. No assumed 8-hour or five-day calendar. |
| Constraints | List hard and other constraints for planner justification; do not remove. |
| Resources | List task type and effort-driven setting counts, overallocations, assignment count and admitted work hours; the existing converter still refuses unsupported assignment/calendar semantics. |
| Financial data | Block nonzero task/assignment costs and used resource costs/rates detected in mapped MSPDI fields because financial transfer is not implemented. |
| Milestones | List source milestone IDs/dates/durations, flag positive-duration milestones that would become activities. |
| Final calculation, formatting, intended calendars and approval | Planner review; final calculation/approval can be explicitly attested, not automatically inferred. |

The report also records source open ends, negative total slack when reported, counts, resolved weekly calendar intervals and exception counts, resource calendars and work totals. These are reference observations, not proof that the generated XER has been imported or scheduled successfully. No client-specific documents, data or identifiers are required by the profile.

## After P6 import

The report retains pending checks for the planner:

- Match project/activity calendars and holidays to the approved standard.
- Set and confirm the P6 Data Date and schedule with the agreed options.
- Compare contractual milestones, key dates, critical path and float.
- Run open-end, constraint, negative-float, relationship and calendar quality checks.
- Compare activity durations, remaining duration, predecessors/successors, lag and calendars.
- Reconcile resource hours/units/costs where applicable.

Native P6 verification and independent acceptance remain #10. An eventual comparison against a P6 re-export can automate more of this evidence; the current profile neither drives P6 nor claims its results. See [mapping limits](MAPPING.md).
