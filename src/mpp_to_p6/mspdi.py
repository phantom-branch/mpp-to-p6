# SPDX-License-Identifier: LGPL-2.1-or-later
# MSPDI field mapping informed by MPXJ, Jon Iles / Packwood Software (2023).
# Upstream LGPL notices and pinned source paths: THIRD_PARTY_NOTICES.md.
# Modified 2026-12-01. Distributed WITHOUT ANY WARRANTY; see LICENSE.
"""Read a deliberately bounded Microsoft Project XML schedule."""

from __future__ import annotations

import re
import warnings
import xml.etree.ElementTree as ET
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

NS = "{http://schemas.microsoft.com/project}"
WORKING_UNITS = {3, 5, 7, 9, 11, 35, 37, 39, 41, 43, 53}
Hours = tuple[tuple[str, str], ...]


def value(node: ET.Element, name: str, default: str = "") -> str:
    return node.findtext(NS + name, default).strip()


def children(node: ET.Element, path: str) -> list[ET.Element]:
    return node.findall("/".join(NS + part for part in path.split("/")))


def flag(node: ET.Element, name: str, default: bool = False) -> bool:
    raw = value(node, name, "1" if default else "0")
    if raw not in {"0", "1", "false", "true"}:
        raise ValueError(f"Invalid {name}: {raw}")
    return raw in {"1", "true"}


def moment(node: ET.Element, name: str) -> datetime | None:
    raw = value(node, name)
    if not raw or raw == "NA":
        return None
    result = datetime.fromisoformat(raw)
    if result.tzinfo is not None or result.second or result.microsecond:
        raise ValueError(f"{name} must be local and minute-aligned: {raw}")
    return result


def required_moment(node: ET.Element, name: str) -> datetime:
    result = moment(node, name)
    if result is None:
        raise ValueError(f"Missing {name}")
    return result


def duration(raw: str) -> Decimal:
    match = re.fullmatch(r"PT(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?", raw)
    if match is None or not any(match.groups()):
        raise ValueError(f"Unsupported duration: {raw}")
    h, m, s = (Decimal(part or "0") for part in match.groups())
    return h + m / 60 + s / 3600


def periods(node: ET.Element) -> Hours:
    result: list[tuple[str, str]] = []
    for item in children(node, "WorkingTimes/WorkingTime"):
        start = time.fromisoformat(value(item, "FromTime"))
        finish = time.fromisoformat(value(item, "ToTime"))
        if start.second or finish.second or start.microsecond or finish.microsecond:
            raise ValueError("Calendar intervals must be minute-aligned")
        if start.tzinfo is not None or finish.tzinfo is not None or start >= finish:
            raise ValueError("Unsupported overnight or timezone calendar interval")
        pair = (start.strftime("%H:%M"), finish.strftime("%H:%M"))
        if result and result[-1][1] > pair[0]:
            raise ValueError("Calendar intervals overlap or are unordered")
        result.append(pair)
    return tuple(result)


@dataclass(frozen=True)
class Calendar:
    uid: int
    name: str
    days: dict[int, Hours]
    exceptions: dict[date, Hours]


@dataclass(frozen=True)
class Link:
    predecessor: int
    kind: int
    lag_hours: Decimal


@dataclass(frozen=True)
class Task:
    uid: int
    name: str
    outline: str
    parent: int
    summary: bool
    milestone: bool
    calendar: int
    start: datetime
    finish: datetime
    duration: Decimal
    remaining: Decimal
    task_type: int
    constraint: int
    constraint_date: datetime | None
    actual_start: datetime | None
    actual_finish: datetime | None
    percent: int
    links: tuple[Link, ...]


@dataclass(frozen=True)
class Project:
    name: str
    start: datetime
    finish: datetime
    status: datetime
    calendar: int
    minutes_day: int
    minutes_week: int
    days_month: int
    currency: str
    symbol: str
    calendars: dict[int, Calendar]
    tasks: dict[int, Task]
    resources: dict[int, Resource]
    assignments: tuple[Assignment, ...]


@dataclass(frozen=True)
class Resource:
    uid: int
    name: str
    calendar: int
    units: Decimal


@dataclass(frozen=True)
class Assignment:
    uid: int
    task: int
    resource: int
    units: Decimal
    work: Decimal


def exception_days(node: ET.Element) -> tuple[date, ...]:
    period = node.find(NS + "TimePeriod")
    if period is None:
        raise ValueError("Calendar exception missing dates")
    start = datetime.fromisoformat(value(period, "FromDate")).date()
    finish = datetime.fromisoformat(value(period, "ToDate")).date()
    count = (finish - start).days + 1
    if not 1 <= count <= 36600:
        raise ValueError("Invalid or excessive calendar exception range")
    # Project exports daily date ranges both as legacy DayType=0 and Exceptions.
    if int(value(node, "Type", "1")) != 1 or int(value(node, "Period", "1")) != 1:
        raise ValueError("Only contiguous daily calendar exceptions supported")
    if value(node, "Occurrences") and int(value(node, "Occurrences")) != count:
        raise ValueError("Calendar exception recurrence does not match its date range")
    return tuple(start + timedelta(days=i) for i in range(count))


def read_calendar(node: ET.Element, base: Calendar | None = None) -> Calendar:
    uid = int(value(node, "UID"))
    if children(node, "WorkWeeks/WorkWeek"):
        raise ValueError(f"Calendar {uid}: alternate work weeks are unsupported")
    days: dict[int, Hours] = dict(base.days) if base else {}
    exceptions: dict[date, Hours] = dict(base.exceptions) if base else {}
    seen: set[int] = set()
    dated: list[ET.Element] = []
    for day in children(node, "WeekDays/WeekDay"):
        index = int(value(day, "DayType"))
        if index == 0:
            dated.append(day)
            continue
        if index not in range(1, 8) or index in seen:
            raise ValueError(f"Calendar {uid}: invalid/duplicate weekday {index}")
        hours = periods(day)
        if flag(day, "DayWorking") != bool(hours):
            raise ValueError(f"Calendar {uid}: inconsistent weekday hours")
        days[index] = hours
        seen.add(index)
    if set(days) != set(range(1, 8)):
        raise ValueError(f"Calendar {uid}: explicit seven weekdays required")
    local_exceptions: dict[date, Hours] = {}
    for exception in dated + children(node, "Exceptions/Exception"):
        hours = periods(exception)
        if flag(exception, "DayWorking") != bool(hours):
            raise ValueError(f"Calendar {uid}: inconsistent exception hours")
        for day_date in exception_days(exception):
            if day_date in local_exceptions and local_exceptions[day_date] != hours:
                raise ValueError(f"Calendar {uid}: conflicting exceptions")
            local_exceptions[day_date] = hours
    exceptions.update(local_exceptions)
    return Calendar(uid, node.findtext(NS + "Name", ""), days, exceptions)


def read_task(node: ET.Element, parent: int, default_calendar: int) -> Task:
    uid = int(value(node, "UID"))
    summary = flag(node, "Summary")
    if flag(node, "Manual") and not summary:
        raise ValueError(f"Task {uid}: unsupported Manual")
    if flag(node, "Manual") and summary:
        warnings.warn(f"Task {uid}: manual summary exported as WBS; summary dates are not retained.", stacklevel=2)
    for tag in ("ExternalTask", "Recurring", "IsSubproject", "IsPublishedSubproject"):
        if flag(node, tag):
            raise ValueError(f"Task {uid}: unsupported {tag}")
    if not flag(node, "Active", True) or moment(node, "Deadline") or moment(node, "Stop") or moment(node, "Resume"):
        raise ValueError(f"Task {uid}: inactive, deadline or split/progress-stop semantics unsupported")
    # 21 is the null display format emitted by desktop Project, not elapsed time.
    if int(value(node, "DurationFormat", "7")) not in WORKING_UNITS | {21}:
        raise ValueError(f"Task {uid}: unsupported duration format")
    if Decimal(value(node, "LevelingDelay", "0")) != 0:
        raise ValueError(f"Task {uid}: resource leveling delay unsupported")
    calendar = int(value(node, "CalendarUID", "-1"))
    links: list[Link] = []
    for link in children(node, "PredecessorLink"):
        kind = int(value(link, "Type", "1"))
        lag = int(value(link, "LinkLag", "0"))
        if kind not in range(4) or flag(link, "CrossProject"):
            raise ValueError(f"Task {uid}: unsupported predecessor")
        if lag and int(value(link, "LagFormat", "7")) not in WORKING_UNITS:
            raise ValueError(f"Task {uid}: elapsed or percentage lag unsupported")
        links.append(Link(int(value(link, "PredecessorUID")), kind, Decimal(lag) / 600))
    start, finish = required_moment(node, "Start"), required_moment(node, "Finish")
    length = duration(value(node, "Duration"))
    percent = int(value(node, "PercentComplete", "0"))
    actual_start, actual_finish = moment(node, "ActualStart"), moment(node, "ActualFinish")
    remaining = duration(value(node, "RemainingDuration", value(node, "Duration")))
    milestone = flag(node, "Milestone")
    constraint = int(value(node, "ConstraintType", "0"))
    task_type = int(value(node, "Type", "0"))
    constraint_date = moment(node, "ConstraintDate")
    if finish < start or not 0 <= percent <= 100 or not 0 <= remaining <= length:
        raise ValueError(f"Task {uid}: inconsistent dates or duration")
    if constraint not in range(8) or task_type not in range(3) or (constraint >= 2 and constraint_date is None):
        raise ValueError(f"Task {uid}: unsupported constraint or task type")
    if not summary:
        if (percent > 0 and actual_start is None) or (percent == 100 and actual_finish is None):
            raise ValueError(f"Task {uid}: missing actual dates")
        if actual_finish is not None and (actual_start is None or percent != 100 or remaining != 0):
            raise ValueError(f"Task {uid}: inconsistent completion")
        if milestone and length > 0:
            warnings.warn(
                f"Task {uid}: nonzero-duration milestone exported as an activity to retain dates and duration.",
                stacklevel=2,
            )
        if length == 0 and start != finish:
            raise ValueError(f"Task {uid}: zero-duration activity has different start and finish")
    return Task(
        uid,
        node.findtext(NS + "Name", ""),
        value(node, "OutlineNumber"),
        parent,
        summary,
        milestone,
        default_calendar if calendar == -1 else calendar,
        start,
        finish,
        length,
        remaining,
        task_type,
        constraint,
        constraint_date,
        actual_start,
        actual_finish,
        percent,
        tuple(links),
    )


def read_project(path: Path) -> Project:
    root = ET.parse(path).getroot()
    if root.tag != NS + "Project":
        raise ValueError("Expected Microsoft Project MSPDI XML")
    if not flag(root, "ScheduleFromStart", True):
        raise ValueError("Backward scheduled projects are unsupported")
    default_calendar = int(value(root, "CalendarUID"))
    calendar_nodes = children(root, "Calendars/Calendar")
    calendar_elements = {int(value(c, "UID")): c for c in calendar_nodes}
    calendars: dict[int, Calendar] = {}
    resolving: set[int] = set()

    def resolve_calendar(uid: int) -> Calendar:
        if uid in calendars:
            return calendars[uid]
        if uid not in calendar_elements or uid in resolving:
            raise ValueError("Missing or cyclic base calendar")
        resolving.add(uid)
        node = calendar_elements[uid]
        base_uid = int(value(node, "BaseCalendarUID", "-1"))
        base = resolve_calendar(base_uid) if base_uid != -1 else None
        calendars[uid] = read_calendar(node, base)
        resolving.remove(uid)
        return calendars[uid]

    for uid in calendar_elements:
        resolve_calendar(uid)
    if len(calendars) != len(calendar_nodes) or default_calendar not in calendars:
        raise ValueError("Missing project calendar or duplicate calendar UID")
    tasks: dict[int, Task] = {}
    parents: list[int] = [0]
    for node in children(root, "Tasks/Task"):
        uid = int(value(node, "UID"))
        if uid == 0 or flag(node, "IsNull"):
            continue
        level = int(value(node, "OutlineLevel"))
        if uid < 1 or uid in tasks or level < 1 or level > len(parents):
            raise ValueError(f"Task {uid}: duplicate UID or invalid outline level")
        parents = parents[:level]
        task = read_task(node, parents[-1], default_calendar)
        if task.calendar not in calendars:
            raise ValueError(f"Task {uid}: missing calendar")
        tasks[uid] = task
        if task.summary:
            parents.append(uid)
    if not any(not t.summary for t in tasks.values()):
        raise ValueError("No activities found")
    tasks = expand_summary_links(tasks)
    for task in tasks.values():
        seen: set[tuple[int, int]] = set()
        for link in task.links:
            key = (link.predecessor, link.kind)
            if task.summary or link.predecessor not in tasks or tasks[link.predecessor].summary:
                raise ValueError(f"Task {task.uid}: unsupported summary or missing predecessor")
            if link.predecessor == task.uid or key in seen:
                raise ValueError(f"Task {task.uid}: self/duplicate predecessor")
            seen.add(key)
    try:
        tuple(
            TopologicalSorter(
                {uid: {link.predecessor for link in task.links} for uid, task in tasks.items()}
            ).static_order()
        )
    except CycleError as exc:
        raise ValueError("Cyclic activity relationships") from exc
    start, finish = required_moment(root, "StartDate"), required_moment(root, "FinishDate")
    status = moment(root, "StatusDate")
    if status is None and any(t.actual_start is not None for t in tasks.values() if not t.summary):
        raise ValueError("Progressed project requires an explicit StatusDate")
    status = status or moment(root, "CurrentDate") or start
    day, week, month = (
        int(value(root, "MinutesPerDay", "480")),
        int(value(root, "MinutesPerWeek", "2400")),
        int(value(root, "DaysPerMonth", "20")),
    )
    if min(day, week, month) <= 0 or finish < start:
        raise ValueError("Invalid project dates or time-unit defaults")
    resources, assignments = read_resources(root, tasks, calendars, default_calendar)
    return Project(
        root.findtext(NS + "Title") or root.findtext(NS + "Name") or path.stem,
        start,
        finish,
        status,
        default_calendar,
        day,
        week,
        month,
        value(root, "CurrencyCode", "AUD"),
        value(root, "CurrencySymbol", "$"),
        calendars,
        tasks,
        resources,
        assignments,
    )


def read_resources(
    root: ET.Element,
    tasks: dict[int, Task],
    calendars: dict[int, Calendar],
    default_calendar: int,
) -> tuple[dict[int, Resource], tuple[Assignment, ...]]:
    """Admit flat, unstarted work assignments whose calendar matches the activity."""
    nodes = children(root, "Resources/Resource")
    resource_nodes = {int(value(n, "UID")): n for n in nodes}
    if len(resource_nodes) != len(nodes):
        raise ValueError("Duplicate resource UID")
    resources: dict[int, Resource] = {}
    assignments: list[Assignment] = []
    seen: set[int] = set()
    for node in children(root, "Assignments/Assignment"):
        resource_uid = int(value(node, "ResourceUID"))
        # Desktop Project's synthetic 'unassigned' work is not a resource assignment.
        if resource_uid == -65535:
            continue
        uid, task_uid = int(value(node, "UID")), int(value(node, "TaskUID"))
        if uid in seen or task_uid not in tasks or resource_uid not in resource_nodes:
            raise ValueError("Duplicate assignment UID or missing task/resource")
        seen.add(uid)
        task, resource = tasks[task_uid], resource_nodes[resource_uid]
        if flag(resource, "IsInactive") or children(resource, "AvailabilityPeriods/AvailabilityPeriod"):
            raise ValueError("Inactive resources and variable resource availability unsupported")
        calendar = int(value(resource, "CalendarUID", str(default_calendar)))
        if calendar == -1:
            calendar = default_calendar
        if int(value(resource, "Type", "1")) != 1 or calendar not in calendars:
            raise ValueError("Only work resources with known calendars supported")
        a, b = calendars[calendar], calendars[task.calendar]
        if a.days != b.days or a.exceptions != b.exceptions:
            raise ValueError("Resource and activity calendars differ; intersection mapping unsupported")
        units = Decimal(value(node, "Units", "1"))
        work = duration(value(node, "Work", "PT0S"))
        if task.summary or task.actual_start or units <= 0 or work != task.duration * units:
            raise ValueError("Only flat, unstarted leaf work assignments supported")
        if required_moment(node, "Start") != task.start or required_moment(node, "Finish") != task.finish:
            raise ValueError("Assignment and activity dates differ")
        for tag in ("Delay", "LevelingDelay", "WorkContour"):
            if Decimal(value(node, tag, "0")) != 0:
                raise ValueError(f"Assignment {uid}: unsupported {tag}")
        for tag in ("ActualWork", "OvertimeWork", "ActualOvertimeWork"):
            if duration(value(node, tag, "PT0S")) != 0:
                raise ValueError(f"Assignment {uid}: actual/overtime work unsupported")
        if duration(value(node, "RemainingWork", value(node, "Work", "PT0S"))) != work:
            raise ValueError("Assignment remaining work differs from planned work")
        capacity = Decimal(value(resource, "MaxUnits", "1"))
        if not capacity.is_finite() or capacity <= 0:
            raise ValueError("Invalid resource maximum units")
        resources[resource_uid] = Resource(resource_uid, resource.findtext(NS + "Name", ""), calendar, capacity)
        assignments.append(Assignment(uid, task_uid, resource_uid, units, work))
    return resources, tuple(assignments)


def expand_summary_links(tasks: dict[int, Task]) -> dict[int, Task]:
    """A zero-lag summary FS barrier requires every successor leaf after every predecessor leaf."""
    leaves: dict[int, list[int]] = {uid: [] for uid, task in tasks.items() if task.summary}
    for task in tasks.values():
        if task.summary:
            if task.constraint != 0:
                raise ValueError(f"Summary {task.uid}: constraints cannot be represented by WBS")
            continue
        parent = task.parent
        while parent:
            leaves[parent].append(task.uid)
            parent = tasks[parent].parent
    links: dict[int, list[Link]] = {uid: [] for uid in tasks}
    for task in tasks.values():
        direct_keys: set[tuple[int, int]] = set()
        for link in task.links:
            key = (link.predecessor, link.kind)
            if link.predecessor == task.uid or key in direct_keys:
                raise ValueError(f"Task {task.uid}: self/duplicate predecessor")
            direct_keys.add(key)
            if link.predecessor not in tasks:
                raise ValueError(f"Task {task.uid}: missing predecessor")
            summary = task.summary or tasks[link.predecessor].summary
            if summary and (link.kind != 1 or link.lag_hours != 0):
                raise ValueError("Only zero-lag FS summary relationships can be expanded")
            successors = leaves[task.uid] if task.summary else [task.uid]
            predecessors = leaves[link.predecessor] if tasks[link.predecessor].summary else [link.predecessor]
            if not successors or not predecessors:
                raise ValueError("Relationship references an empty summary")
            if summary:
                warnings.warn(
                    f"Zero-lag FS summary relationship {link.predecessor} -> {task.uid} expanded to descendant activity barriers.",
                    stacklevel=2,
                )
            for successor in successors:
                for predecessor in predecessors:
                    expanded = Link(predecessor, link.kind, link.lag_hours)
                    # An explicit leaf link can follow an identical generated link (or vice versa).
                    # Original duplicate relationships were checked above; only identical expanded links coalesce.
                    if expanded in links[successor]:
                        continue
                    links[successor].append(expanded)
    return {uid: replace(task, links=tuple(links[uid])) for uid, task in tasks.items()}
