# SPDX-License-Identifier: LGPL-2.1-or-later
from datetime import date
from pathlib import Path

import pytest

from mpp_to_p6 import cli
from mpp_to_p6.checklist import Checklist, inspect_source
from mpp_to_p6.cli import convert

STATUS = date(2026, 12, 1)
START = "2026-12-01T08:00:00"
FINISH = "2026-12-01T16:00:00"
LINK = "<PredecessorLink><PredecessorUID>1</PredecessorUID><Type>1</Type></PredecessorLink>"


def task(uid: int, *, extra: str = "", name: str = "Activity", level: int = 2, calendar: str = "1") -> str:
    return (
        f"<Task><UID>{uid}</UID><Name>{name}</Name><OutlineLevel>{level}</OutlineLevel>"
        f"<CalendarUID>{calendar}</CalendarUID><Manual>0</Manual>"
        f"<Start>{START}</Start><Finish>{FINISH}</Finish><Duration>PT8H</Duration>{extra}</Task>"
    )


def source_xml(tasks: str, *, status: str = START, extra: str = "") -> str:
    days = "".join(
        f"<WeekDay><DayType>{i}</DayType><DayWorking>1</DayWorking><WorkingTimes>"
        "<WorkingTime><FromTime>08:00:00</FromTime><ToTime>16:00:00</ToTime></WorkingTime>"
        "</WorkingTimes></WeekDay>"
        for i in range(1, 8)
    )
    return (
        '<Project xmlns="http://schemas.microsoft.com/project">'
        f"<Title>Example</Title><StartDate>{START}</StartDate><FinishDate>{FINISH}</FinishDate>"
        f"<StatusDate>{status}</StatusDate><CalendarUID>1</CalendarUID>"
        "<MinutesPerDay>480</MinutesPerDay><MinutesPerWeek>3360</MinutesPerWeek><DaysPerMonth>30</DaysPerMonth>"
        f"<Calendars><Calendar><UID>1</UID><Name>Test</Name><WeekDays>{days}</WeekDays></Calendar></Calendars>"
        f"<Tasks>{tasks}</Tasks>{extra}</Project>"
    )


def approved_xml() -> str:
    return source_xml(task(10, level=1, extra="<Summary>1</Summary>") + task(1) + task(2, extra=LINK))


def test_strict_success_keeps_source_and_reports_pending_review(tmp_path: Path) -> None:
    source, target = tmp_path / "source.xml", tmp_path / "target.xer"
    xml = approved_xml()
    source.write_text(xml, encoding="utf-8")
    convert(source, target, profile="strict-transfer", status_date=STATUS, confirmed_calculated=True)
    assert source.read_text(encoding="utf-8") == xml
    assert target.read_text(encoding="cp1252").endswith("%E\n")
    report = target.with_suffix(".checklist.txt").read_text(encoding="utf-8")
    assert "Blocking findings: 0" in report
    assert "confirmed by caller" in report
    assert "2 activities, 2 WBS nodes, 1 calendars, 1 relationships" in report
    assert "P6 POST-IMPORT CHECKS — NOT PERFORMED" in report
    assert not target.with_suffix(".mspdi.xml").exists()


def test_strict_multiple_failures_preserve_output(tmp_path: Path) -> None:
    source, target = tmp_path / "source.xml", tmp_path / "target.xer"
    xml = source_xml(
        task(1, level=1)
        + task(10, level=1, extra="<Summary>1</Summary>" + LINK).replace("<Manual>0", "<Manual>1")
        + task(2, name=" ", calendar="-1", extra="<Cost>50</Cost>"),
        status="2026-11-30T08:00:00",
    )
    source.write_text(xml, encoding="utf-8")
    target.write_bytes(b"previous")
    with pytest.raises(ValueError, match="Strict transfer blocked"):
        convert(source, target, profile="strict-transfer", status_date=STATUS)
    assert target.read_bytes() == b"previous"
    report = target.with_suffix(".checklist.txt").read_text(encoding="utf-8")
    for code in ("STATUS_DATE", "MANUAL", "SUMMARY_LOGIC", "BLANK_NAME", "TASK_CALENDAR", "financial fields"):
        assert code in report
    assert "FAILED" in report


def test_standard_remains_permissive(tmp_path: Path) -> None:
    source, target = tmp_path / "source.xml", tmp_path / "target.xer"
    xml = source_xml(task(1, level=1, calendar="-1") + task(10, level=1, extra="<Summary>1</Summary>" + LINK) + task(2))
    source.write_text(xml, encoding="utf-8")
    with pytest.warns(UserWarning, match="summary relationship"):
        convert(source, target)
    assert target.is_file()
    assert not target.with_suffix(".checklist.txt").exists()
    with pytest.raises(ValueError, match="Strict transfer blocked"):
        convert(source, target, profile="strict-transfer", status_date=STATUS)


def test_strict_mpp_retains_exact_xml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source, target = tmp_path / "source.mpp", tmp_path / "target.xer"
    source.write_bytes(b"original")
    xml = approved_xml().encode("utf-8")

    def export(input_path: Path, work: Path) -> Path:
        assert input_path == source
        exported = work / "project.xml"
        exported.write_bytes(xml)
        return exported

    monkeypatch.setattr(cli, "export_xml", export)
    convert(source, target, profile="strict-transfer", status_date=STATUS)
    assert source.read_bytes() == b"original"
    assert target.with_suffix(".mspdi.xml").read_bytes() == xml
    assert target.is_file()


def test_summary_as_predecessor_and_external_link_refused(tmp_path: Path) -> None:
    source = tmp_path / "source.xml"
    link = "<PredecessorLink><PredecessorUID>10</PredecessorUID><CrossProject>1</CrossProject></PredecessorLink>"
    source.write_text(source_xml(task(10, level=1, extra="<Summary>1</Summary>") + task(1) + task(2, extra=link)))
    report = Checklist()
    inspect_source(source, STATUS, report, calculated=False)
    assert any("SUMMARY_LOGIC: 10 -> 2" in error for error in report.errors)
    assert any("EXTERNAL_LOGIC" in error for error in report.errors)


def test_missing_status_and_null_row_refused(tmp_path: Path) -> None:
    source = tmp_path / "source.xml"
    source.write_text(source_xml(task(1, level=1) + "<Task><IsNull>1</IsNull><ID>2</ID></Task>", status=""))
    report = Checklist()
    inspect_source(source, STATUS, report, calculated=False)
    assert any("STATUS_DATE" in error for error in report.errors)
    assert any("BLANK_TASK" in error for error in report.errors)


def test_strict_requires_expected_date(tmp_path: Path) -> None:
    source = tmp_path / "source.xml"
    source.write_text(approved_xml(), encoding="utf-8")
    with pytest.raises(ValueError, match="requires the agreed"):
        convert(source, tmp_path / "out.xer", profile="strict-transfer")


def test_mapping_failure_report_preserves_output(tmp_path: Path) -> None:
    source, target = tmp_path / "source.xml", tmp_path / "target.xer"
    # A normal source check passes, but the writer rejects an unsupported character.
    source.write_text(approved_xml().replace("<Name>Activity</Name>", "<Name>雪</Name>"), encoding="utf-8")
    target.write_bytes(b"previous")
    with pytest.raises(UnicodeEncodeError):
        convert(source, target, profile="strict-transfer", status_date=STATUS)
    assert target.read_bytes() == b"previous"
    assert "FAILED" in target.with_suffix(".checklist.txt").read_text(encoding="utf-8")
    assert not list(tmp_path.glob(".mpp-to-p6-*"))
