# SPDX-License-Identifier: LGPL-2.1-or-later
"""Compare selected scheduling fields in original MSPDI exports by source UID."""

from __future__ import annotations

import hashlib
import json
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from .mspdi import NS, children, flag, value

Fields = dict[str, str]
Entities = dict[str, Fields]
Schedule = dict[str, Entities]

PROJECT_FIELDS = (
    "Title",
    "StartDate",
    "FinishDate",
    "StatusDate",
    "CalendarUID",
    "ScheduleFromStart",
    "MinutesPerDay",
    "MinutesPerWeek",
    "DaysPerMonth",
)
TASK_FIELDS = (
    "Name",
    "Summary",
    "OutlineLevel",
    "OutlineNumber",
    "WBS",
    "Start",
    "Finish",
    "Duration",
    "RemainingDuration",
    "ActualStart",
    "ActualFinish",
    "ActualDuration",
    "PercentComplete",
    "PhysicalPercentComplete",
    "CalendarUID",
    "ConstraintType",
    "ConstraintDate",
    "Deadline",
    "Milestone",
    "Manual",
    "Active",
    "Type",
    "EffortDriven",
    "TotalSlack",
    "FreeSlack",
    "Critical",
    "Work",
    "RemainingWork",
    "ActualWork",
    "Cost",
    "FixedCost",
)
LINK_FIELDS = ("PredecessorUID", "Type", "LinkLag", "LagFormat", "CrossProject", "CrossProjectName")
RESOURCE_FIELDS = ("Name", "Type", "CalendarUID", "MaxUnits", "StandardRate", "OvertimeRate", "CostPerUse")
ASSIGNMENT_FIELDS = (
    "TaskUID",
    "ResourceUID",
    "Start",
    "Finish",
    "Units",
    "Work",
    "RemainingWork",
    "ActualWork",
    "WorkContour",
    "Delay",
    "Cost",
    "ActualCost",
)


def fields(node: ET.Element, names: tuple[str, ...]) -> Fields:
    return {name: node.findtext(NS + name, "") for name in names if node.find(NS + name) is not None}


def read_schedule(path: Path) -> Schedule:
    root = ET.parse(path).getroot()
    if root.tag != NS + "Project":
        raise ValueError("Expected MSPDI XML for change comparison")
    tasks: Entities = {}
    for node in children(root, "Tasks/Task"):
        uid = value(node, "UID")
        if uid == "0" or flag(node, "IsNull"):
            continue
        task = fields(node, TASK_FIELDS)
        links = sorted(tuple(value(link, name) for name in LINK_FIELDS) for link in children(node, "PredecessorLink"))
        task["PredecessorLinks"] = json.dumps(links, ensure_ascii=False)
        tasks[uid] = task
    calendars: Entities = {}
    for node in children(root, "Calendars/Calendar"):
        calendar = fields(node, ("Name", "BaseCalendarUID", "IsBaseCalendar"))
        for name in ("WeekDays", "Exceptions", "WorkWeeks"):
            element = node.find(NS + name)
            if element is not None:
                canonical = ET.canonicalize(ET.tostring(element, encoding="unicode"), strip_text=True)
                calendar[name + " SHA256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        calendars[value(node, "UID")] = calendar
    resources = {value(node, "UID"): fields(node, RESOURCE_FIELDS) for node in children(root, "Resources/Resource")}
    assignments = {
        value(node, "UID"): fields(node, ASSIGNMENT_FIELDS)
        for node in children(root, "Assignments/Assignment")
        if value(node, "ResourceUID") != "-65535"
    }
    return {
        "project": {"project": fields(root, PROJECT_FIELDS)},
        "tasks": tasks,
        "calendars": calendars,
        "resources": resources,
        "assignments": assignments,
    }


@dataclass(frozen=True)
class Delta:
    added: Entities
    removed: Entities
    modified: dict[str, dict[str, tuple[str | None, str | None]]]


def compare(before: Schedule, after: Schedule) -> dict[str, Delta]:
    result: dict[str, Delta] = {}
    for section, current in after.items():
        old = before[section]
        added = {uid: current[uid] for uid in sorted(current.keys() - old.keys())}
        removed = {uid: old[uid] for uid in sorted(old.keys() - current.keys())}
        modified: dict[str, dict[str, tuple[str | None, str | None]]] = {}
        for uid in sorted(current.keys() & old.keys()):
            changes = {
                name: (old[uid].get(name), current[uid].get(name))
                for name in sorted(old[uid].keys() | current[uid].keys())
                if old[uid].get(name) != current[uid].get(name)
            }
            if changes:
                modified[uid] = changes
        if added or removed or modified:
            result[section] = Delta(added, removed, modified)
    return result
