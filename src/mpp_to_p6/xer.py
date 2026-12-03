# SPDX-License-Identifier: LGPL-2.1-or-later
# Adapted from MPXJ by Jon Iles, copyright (c) Packwood Software 2023.
# Modified 2026-12-01. Exact upstream sources: THIRD_PARTY_NOTICES.md.
# This library is free software under LGPL version 2.1 or (at your option)
# any later version. Distributed WITHOUT ANY WARRANTY; see LICENSE.
"""Restricted XER writer based on MPXJ's table and calendar mappings."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import TextIO

from .mspdi import Calendar, Hours, Project

Field = str | int | Decimal | datetime | date | None
RELATION = ("PR_FF", "PR_FS", "PR_SF", "PR_SS")
CONSTRAINT = ("", "CS_ALAP", "CS_MANDSTART", "CS_MANDFIN", "CS_MSOA", "CS_MSOB", "CS_MEOA", "CS_MEOB")
DURATION_TYPE = ("DT_FixedRate", "DT_FixedDrtn", "DT_FixedQty")


def field(value: Field) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value.quantize(Decimal("0.000001")), "f").rstrip("0").rstrip(".")
    text = str(value)
    if any(ch in text for ch in ("\t", "\r", "\n", "\x00")):
        raise ValueError("XER field contains a record delimiter")
    return text.replace('"', '""')


def record(name: str, attrs: str = "", content: str = "") -> str:
    return f"(0||{name}({attrs})({content}))"


def interval_records(hours: Hours) -> str:
    return "".join(record(str(i), f"f|{end}|s|{start}") for i, (start, end) in enumerate(hours))


def calendar_data(calendar: Calendar) -> str:
    weekdays = "".join(record(str(i), content=interval_records(calendar.days[i])) for i in range(1, 8))
    epoch = date(1899, 12, 30)
    exceptions = "".join(
        record(str(i), f"d|{(day - epoch).days}", interval_records(hours))
        for i, (day, hours) in enumerate(sorted(calendar.exceptions.items()))
    )
    return record(
        "CalendarData", content=record("DaysOfWeek", content=weekdays) + record("Exceptions", content=exceptions)
    )


class Writer:
    def __init__(self, stream: TextIO) -> None:
        self.stream = stream

    def line(self, values: tuple[Field, ...]) -> None:
        self.stream.write("\t".join(map(field, values)) + "\n")

    def table(self, name: str, columns: str, rows: list[tuple[Field, ...]]) -> None:
        if not rows:
            return
        fields = tuple(columns.split())
        self.line(("%T", name))
        self.line(("%F", *fields))
        for row in rows:
            if len(row) != len(fields):
                raise ValueError(f"{name}: field count mismatch")
            self.line(("%R", *row))


def write_xer(project: Project, destination: Path, project_code: str) -> None:
    """Write an experimental XER 20.12 schedule; caller manages atomic publication."""
    with destination.open("w", encoding="cp1252", newline="\r\n") as stream:
        w = Writer(stream)
        w.line(
            (
                "ERMHDR",
                "20.12",
                project.status.date(),
                "Project",
                "admin",
                "admin",
                "dbxDatabaseNoName",
                "Project Management",
                project.currency,
            )
        )
        w.table(
            "CURRTYPE",
            "curr_id decimal_digit_cnt curr_symbol decimal_symbol digit_group_symbol "
            "pos_curr_fmt_type neg_curr_fmt_type curr_type curr_short_name group_digit_cnt base_exch_rate",
            [(1, 2, project.symbol, ".", ",", "#1.1", "(#1.1)", project.currency, project.currency, 3, 1)],
        )
        w.table(
            "PROJECT",
            "proj_id project_flag proj_short_name clndr_id plan_start_date scd_end_date last_recalc_date "
            "def_complete_pct_type def_task_type def_duration_type task_code_prefix task_code_base task_code_step "
            "name_sep_char priority_num loaded_scope_level export_flag",
            [
                (
                    1,
                    "Y",
                    project_code,
                    project.calendar,
                    project.start,
                    project.finish,
                    project.status,
                    "CP_Drtn",
                    "TT_Task",
                    "DT_FixedRate",
                    "A",
                    1,
                    1,
                    ".",
                    10,
                    7,
                    "Y",
                )
            ],
        )
        w.table(
            "CALENDAR",
            "clndr_id default_flag clndr_name proj_id base_clndr_id clndr_type day_hr_cnt week_hr_cnt "
            "month_hr_cnt year_hr_cnt rsrc_private clndr_data",
            [
                (
                    c.uid,
                    "Y" if c.uid == project.calendar else "N",
                    c.name,
                    1,
                    None,
                    "CA_Project",
                    Decimal(project.minutes_day) / 60,
                    Decimal(project.minutes_week) / 60,
                    Decimal(project.minutes_day * project.days_month) / 60,
                    Decimal(project.minutes_day * project.days_month * 12) / 60,
                    "N",
                    calendar_data(c),
                )
                for c in project.calendars.values()
            ],
        )
        w.table(
            "RSRC",
            "rsrc_id clndr_id rsrc_name rsrc_short_name def_qty_per_hr cost_qty_type active_flag "
            "auto_compute_act_flag def_cost_qty_link_flag curr_id rsrc_type",
            [
                (r.uid, r.calendar, r.name, f"R{r.uid}", r.units, "QT_Hour", "Y", "N", "N", 1, "RT_Labor")
                for r in project.resources.values()
            ],
        )
        # Use a positive root ID distinct from every source task UID.
        root = max(project.tasks) + 1
        wbs: list[tuple[Field, ...]] = [(root, 1, 0, "Y", "WS_Open", project_code, project.name, None)]
        activities: list[tuple[Field, ...]] = []
        predecessors: list[tuple[Field, ...]] = []
        for seq, task in enumerate(project.tasks.values(), 1):
            parent = task.parent or root
            if task.summary:
                wbs.append((task.uid, 1, seq, "N", "WS_Open", task.outline, task.name, parent))
                continue
            activity_type = ("TT_FinMile" if task.links else "TT_Mile") if task.duration == 0 else "TT_Task"
            status = "TK_Complete" if task.actual_finish else "TK_Active" if task.actual_start else "TK_NotStart"
            activities.append(
                (
                    task.uid,
                    1,
                    parent,
                    task.calendar,
                    0,
                    "CP_Drtn",
                    activity_type,
                    DURATION_TYPE[task.task_type],
                    status,
                    f"A{task.uid}",
                    task.name,
                    task.remaining,
                    task.duration,
                    task.actual_start,
                    task.actual_finish,
                    task.start,
                    task.finish,
                    task.start,
                    task.finish,
                    CONSTRAINT[task.constraint],
                    task.constraint_date,
                )
            )
            for link in task.links:
                predecessors.append(
                    (len(predecessors) + 1, task.uid, link.predecessor, 1, 1, RELATION[link.kind], link.lag_hours)
                )
        w.table(
            "PROJWBS", "wbs_id proj_id seq_num proj_node_flag status_code wbs_short_name wbs_name parent_wbs_id", wbs
        )
        w.table(
            "TASK",
            "task_id proj_id wbs_id clndr_id phys_complete_pct complete_pct_type task_type duration_type "
            "status_code task_code task_name remain_drtn_hr_cnt target_drtn_hr_cnt act_start_date act_end_date "
            "early_start_date early_end_date target_start_date target_end_date cstr_type cstr_date",
            activities,
        )
        w.table("TASKPRED", "task_pred_id task_id pred_task_id proj_id pred_proj_id pred_type lag_hr_cnt", predecessors)
        w.table(
            "TASKRSRC",
            "taskrsrc_id task_id proj_id rsrc_id remain_qty target_qty remain_qty_per_hr target_qty_per_hr "
            "act_reg_qty act_ot_qty target_lag_drtn_hr_cnt relag_drtn_hr_cnt target_start_date target_end_date "
            "rollup_dates_flag cost_qty_link_flag rsrc_type",
            [
                (
                    a.uid,
                    a.task,
                    1,
                    a.resource,
                    a.work,
                    a.work,
                    a.units,
                    a.units,
                    0,
                    0,
                    0,
                    0,
                    project.tasks[a.task].start,
                    project.tasks[a.task].finish,
                    "Y",
                    "N",
                    "RT_Labor",
                )
                for a in project.assignments
            ],
        )
        w.line(("%E",))
