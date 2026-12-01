# SPDX-License-Identifier: LGPL-2.1-or-later
# MSPDI field mapping informed by MPXJ, Jon Iles / Packwood Software (2023).
# Upstream LGPL notices and pinned source paths: THIRD_PARTY_NOTICES.md.
# Modified 2026-12-01. Distributed WITHOUT ANY WARRANTY; see LICENSE.
"""Read a deliberately bounded Microsoft Project XML schedule."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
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


def read_calendar(node: ET.Element) -> Calendar:
    uid = int(value(node, "UID"))
    if int(value(node, "BaseCalendarUID", "-1")) not in {-1, uid} or children(node, "WorkWeeks/WorkWeek"):
        raise ValueError(f"Calendar {uid}: inheritance or alternate work weeks are unsupported")
    days: dict[int, Hours] = {}
    exceptions: dict[date, Hours] = {}
    for day in children(node, "WeekDays/WeekDay"):
        index = int(value(day, "DayType"))
        if index not in range(1, 8) or index in days:
            raise ValueError(f"Calendar {uid}: invalid/duplicate weekday {index}")
        hours = periods(day)
        if flag(day, "DayWorking") != bool(hours):
            raise ValueError(f"Calendar {uid}: inconsistent weekday hours")
        days[index] = hours
    if set(days) != set(range(1, 8)):
        raise ValueError(f"Calendar {uid}: explicit seven weekdays required")
    for exception in children(node, "Exceptions/Exception"):
        period = exception.find(NS + "TimePeriod")
        if period is None:
            raise ValueError(f"Calendar {uid}: missing exception dates")
        start = datetime.fromisoformat(value(period, "FromDate")).date()
        finish = datetime.fromisoformat(value(period, "ToDate")).date()
        if start != finish or start in exceptions or int(value(exception, "Occurrences", "1")) > 1:
            raise ValueError(f"Calendar {uid}: only unique single-day exceptions supported")
        hours = periods(exception)
        if flag(exception, "DayWorking") != bool(hours):
            raise ValueError(f"Calendar {uid}: inconsistent exception hours")
        exceptions[start] = hours
    return Calendar(uid, value(node, "Name"), days, exceptions)


def read_task(node: ET.Element, parent: int, default_calendar: int) -> Task:
    uid = int(value(node, "UID"))
    for tag in ("Manual", "ExternalTask", "Recurring", "IsSubproject", "IsPublishedSubproject", "Rollup"):
        if flag(node, tag):
            raise ValueError(f"Task {uid}: unsupported {tag}")
    if not flag(node, "Active", True) or moment(node, "Deadline") or moment(node, "Stop") or moment(node, "Resume"):
        raise ValueError(f"Task {uid}: inactive, deadline or split/progress-stop semantics unsupported")
    if int(value(node, "DurationFormat", "7")) not in WORKING_UNITS:
        raise ValueError(f"Task {uid}: unsupported duration format")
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
    summary = flag(node, "Summary")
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
        if milestone != (length == 0):
            raise ValueError(f"Task {uid}: inconsistent milestone duration")
    return Task(
        uid, value(node, "Name"), value(node, "OutlineNumber"), parent, summary, milestone,
        default_calendar if calendar == -1 else calendar, start, finish, length, remaining, task_type,
        constraint, constraint_date, actual_start, actual_finish, percent, tuple(links),
    )


def read_project(path: Path) -> Project:
    root = ET.parse(path).getroot()
    if root.tag != NS + "Project":
        raise ValueError("Expected Microsoft Project MSPDI XML")
    if not flag(root, "ScheduleFromStart", True):
        raise ValueError("Backward scheduled projects are unsupported")
    if children(root, "Assignments/Assignment"):
        raise ValueError("Resource-assigned schedules are outside the MVP mapping")
    default_calendar = int(value(root, "CalendarUID"))
    calendar_nodes = children(root, "Calendars/Calendar")
    calendars = {c.uid: c for c in map(read_calendar, calendar_nodes)}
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
    for task in tasks.values():
        seen: set[tuple[int, int]] = set()
        for link in task.links:
            key = (link.predecessor, link.kind)
            if task.summary or link.predecessor not in tasks or tasks[link.predecessor].summary:
                raise ValueError(f"Task {task.uid}: unsupported summary or missing predecessor")
            if link.predecessor == task.uid or key in seen:
                raise ValueError(f"Task {task.uid}: self/duplicate predecessor")
            seen.add(key)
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
    return Project(
        value(root, "Title") or value(root, "Name") or path.stem, start, finish, status,
        default_calendar, day, week, month, value(root, "CurrencyCode", "AUD"),
        value(root, "CurrencySymbol", "$"), calendars, tasks,
    )
