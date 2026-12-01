# SPDX-License-Identifier: LGPL-2.1-or-later
"""Opt-in source transfer checks; never rewrite scheduling logic."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from .mspdi import NS, Project, children, duration, flag, moment, value

# MSPDI fields: https://learn.microsoft.com/en-us/office-project/xml-data-interchange/task-element
# and https://learn.microsoft.com/en-us/office-project/xml-data-interchange/project-element
COST_FIELDS = (
    "Cost",
    "ActualCost",
    "RemainingCost",
    "FixedCost",
    "OvertimeCost",
    "ActualOvertimeCost",
    "RemainingOvertimeCost",
    "StandardRate",
    "OvertimeRate",
    "CostPerUse",
)
NATIVE_REVIEW = (
    "Confirm project/activity calendars, working intervals and holiday exceptions against the intended standard.",
    "Confirm P6 Data Date (including time), then run Schedule with agreed settings.",
    "Compare contractual milestones and project dates before and after scheduling.",
    "Check open ends, constraints, negative float, relationship count, calendar count and critical path.",
    "Compare activity durations, remaining durations, predecessor/successor types, lags and calendars.",
    "Reconcile resource hours, units and costs where applicable; investigate rounding/settings differences.",
)


@dataclass
class Checklist:
    """Local text report; a successful export is not a client sign-off."""

    errors: list[str] = field(default_factory=list[str])
    review: list[str] = field(default_factory=list[str])
    facts: list[str] = field(default_factory=list[str])

    def render(self, outcome: str) -> str:
        lines = [
            "STRICT TRANSFER CHECKLIST",
            f"Result: {outcome}",
            f"Blocking findings: {len(self.errors)}",
            "",
            "SOURCE / EXPORT EVIDENCE",
            *(f"- {item}" for item in self.facts),
            "",
            "BLOCKING FINDINGS",
            *(f"- {item}" for item in self.errors),
        ]
        if not self.errors:
            lines.append("- None reported by the checks executed.")
        lines.extend(("", "PLANNER REVIEW (not automatically approved)"))
        lines.extend(f"- {item}" for item in self.review)
        lines.extend(("", "P6 POST-IMPORT CHECKS — NOT PERFORMED"))
        lines.extend(f"- {item}" for item in NATIVE_REVIEW)
        return "\n".join(lines) + "\n"


def check_financial_fields(node: ET.Element, label: str, report: Checklist) -> None:
    nonzero: list[str] = []
    for tag in COST_FIELDS:
        raw = value(node, tag)
        if raw and Decimal(raw) != 0:
            nonzero.append(tag)
    if nonzero:
        report.errors.append(f"{label}: nonzero financial fields not preserved by converter: {', '.join(nonzero)}.")


def inspect_source(path: Path, expected_status: date, report: Checklist, *, calculated: bool) -> None:
    """Examine original MSPDI, including source properties lost by normalization."""
    root = ET.parse(path).getroot()
    if root.tag != NS + "Project":
        raise ValueError("Expected Microsoft Project MSPDI XML")

    actual = moment(root, "StatusDate")
    report.facts.append(f"Agreed status date: {expected_status}; source StatusDate: {actual or 'not set'}.")
    if actual is None or actual.date() != expected_status:
        report.errors.append("STATUS_DATE: source StatusDate must be explicitly set to the agreed date.")

    if calculated:
        report.facts.append("Final MSP calculation and approval: confirmed by caller, not independently verified.")
    else:
        report.review.append("Confirm the final calculation was run in MSP and the source schedule approved.")
    report.review.append(
        "Confirm no required scheduling information exists only in formatting or omitted custom fields."
    )
    report.review.append("Review calendar working weeks, breaks and holidays against the intended P6 standard.")
    report.review.append("Review time-unit defaults against the P6 import/scheduling settings.")

    calendar_uids = {int(value(node, "UID")) for node in children(root, "Calendars/Calendar")}
    default = int(value(root, "CalendarUID", "-1"))
    report.facts.append(f"Project CalendarUID: {default}; source calendar definitions: {len(calendar_uids)}.")
    if default < 0 or default not in calendar_uids:
        report.errors.append("PROJECT_CALENDAR: missing or unknown project calendar.")
    limits = {"MinutesPerDay": 1440, "MinutesPerWeek": 10080, "DaysPerMonth": 31}
    for name, limit in limits.items():
        raw = value(root, name)
        report.facts.append(f"{name}: {raw or 'not reported'}")
        if not raw:
            report.review.append(f"{name}: source default missing; confirm actual MSP/P6 setting.")
        elif not 1 <= int(raw) <= limit:
            report.errors.append(f"TIME_UNITS: {name} outside physical range 1–{limit}: {raw}.")
    day, week = value(root, "MinutesPerDay"), value(root, "MinutesPerWeek")
    if day and week and int(week) < int(day):
        report.errors.append("TIME_UNITS: minutes per week less than minutes per day.")

    nodes = children(root, "Tasks/Task")
    summaries: set[int] = {0}
    tasks: dict[int, ET.Element] = {}
    for node in nodes:
        raw_uid = value(node, "UID")
        if flag(node, "IsNull"):
            report.errors.append(f"BLANK_TASK: null/blank task row (ID {value(node, 'ID', '?')}).")
            continue
        uid = int(raw_uid)
        if uid == 0:
            if children(node, "PredecessorLink"):
                report.errors.append("SUMMARY_LOGIC: project summary UID 0 has predecessors.")
            continue
        if uid in tasks:
            report.errors.append(f"TASK_UID: duplicate task UID {uid}.")
        tasks[uid] = node
        if flag(node, "Summary"):
            summaries.add(uid)

    leaves = set(tasks) - summaries
    incoming: set[int] = set()
    outgoing: set[int] = set()
    types: Counter[tuple[str, str]] = Counter()
    manual_unknown = 0
    link_count = 0
    negative: list[int] = []
    slack_known = 0
    for uid, node in tasks.items():
        label = f"Task UID {uid}"
        if not value(node, "Name"):
            report.errors.append(f"BLANK_NAME: {label} has no task name.")
        if flag(node, "Manual"):
            report.errors.append(f"MANUAL: {label} is manually scheduled; resolve in the approved source.")
        elif not value(node, "Manual"):
            manual_unknown += 1
        calendar = int(value(node, "CalendarUID", "-1"))
        if calendar < 0 or calendar not in calendar_uids:
            report.errors.append(f"TASK_CALENDAR: {label} requires an explicit valid task calendar.")
        if any(flag(node, tag) for tag in ("ExternalTask", "IsSubproject", "IsPublishedSubproject")):
            report.errors.append(f"EXTERNAL_LOGIC: {label} is external or an inserted project.")
        if uid in leaves and value(node, "OutlineLevel") == "1":
            report.review.append(f"OUTLINE: {label} is outside a named summary; confirm intended hierarchy.")
        constraint = int(value(node, "ConstraintType", "0"))
        if constraint in {2, 3}:
            report.review.append(f"HARD_CONSTRAINT: {label}, type {constraint}; confirm contractual justification.")
        elif constraint != 0:
            report.review.append(f"CONSTRAINT: {label}, type {constraint}; confirm necessary rather than logic-driven.")
        if uid in leaves:
            if flag(node, "OverAllocated"):
                report.review.append(f"OVERALLOCATION: {label}; review resource and manual-date assumptions.")
            types[(value(node, "Type", "not reported"), value(node, "EffortDriven", "not reported"))] += 1
            slack = value(node, "TotalSlack")
            if slack:
                slack_known += 1
                if int(slack) < 0:
                    negative.append(uid)
            if flag(node, "Milestone") or duration(value(node, "Duration")) == 0:
                length = duration(value(node, "Duration"))
                report.facts.append(
                    f"Milestone UID {uid}: start {value(node, 'Start')}, finish {value(node, 'Finish')}, "
                    f"duration {length} h."
                )
                if length > 0:
                    report.review.append(f"MILESTONE: {label} has positive duration; XER represents it as an activity.")
        check_financial_fields(node, label, report)
        for link in children(node, "PredecessorLink"):
            predecessor = int(value(link, "PredecessorUID"))
            link_count += 1
            if uid in summaries or predecessor in summaries:
                report.errors.append(f"SUMMARY_LOGIC: {predecessor} -> {uid}; move logic to detail tasks in MSP.")
            if flag(link, "CrossProject"):
                report.errors.append(f"EXTERNAL_LOGIC: {predecessor} -> {uid}; resolve or document interface in MSP.")
            if uid in leaves and predecessor in leaves:
                incoming.add(uid)
                outgoing.add(predecessor)

    if manual_unknown:
        report.review.append(
            f"Auto-scheduling flag absent for {manual_unknown} task(s); confirm scheduling mode in MSP."
        )
    report.facts.append(
        f"Source detail tasks: {len(leaves)}; summaries: {len(tasks) - len(leaves)}; links: {link_count}."
    )
    report.facts.append(f"Open starts (no detail predecessor), UIDs: {sorted(leaves - incoming)}.")
    report.facts.append(f"Open finishes (no detail successor), UIDs: {sorted(leaves - outgoing)}.")
    report.facts.append(
        f"Negative source total slack, UIDs: {negative}; slack supplied for {slack_known}/{len(leaves)}."
    )
    for (kind, effort), count in sorted(types.items()):
        report.facts.append(f"Task type {kind}, EffortDriven={effort}: {count} detail task(s).")

    real_assignments = [
        node for node in children(root, "Assignments/Assignment") if value(node, "ResourceUID") != "-65535"
    ]
    used = {int(value(node, "ResourceUID")) for node in real_assignments}
    report.facts.append(f"Source real assignments: {len(real_assignments)}; assigned resources: {len(used)}.")
    if real_assignments:
        report.review.append("Review assigned task types, effort-driven settings, units, rates and resource calendars.")
    for node in real_assignments:
        check_financial_fields(node, f"Assignment UID {value(node, 'UID')}", report)
    for node in children(root, "Resources/Resource"):
        if int(value(node, "UID")) in used:
            check_financial_fields(node, f"Resource UID {value(node, 'UID')}", report)


def record_export_basis(project: Project, report: Checklist) -> None:
    """Record the normalized data supplied to the writer, not a native P6 result."""
    report.facts.append(
        f"Writer input: {sum(not t.summary for t in project.tasks.values())} activities, "
        f"{1 + sum(t.summary for t in project.tasks.values())} WBS nodes, "
        f"{len(project.calendars)} calendars, {sum(len(t.links) for t in project.tasks.values())} relationships."
    )
    report.facts.append(f"Admitted resource assignment work: {sum(a.work for a in project.assignments)} h.")
    for calendar in project.calendars.values():
        week = "; ".join(
            f"{day}: {', '.join(f'{start}-{end}' for start, end in hours) or 'off'}"
            for day, hours in sorted(calendar.days.items())
        )
        report.facts.append(f"Calendar UID {calendar.uid} ({calendar.name}), Sunday=1: {week}.")
        report.facts.append(f"Calendar UID {calendar.uid}: {len(calendar.exceptions)} dated exceptions.")
    for resource in project.resources.values():
        report.facts.append(
            f"Resource UID {resource.uid}: calendar {resource.calendar}, maximum units {resource.units}."
        )
