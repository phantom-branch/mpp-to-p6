# SPDX-License-Identifier: LGPL-2.1-or-later
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from mpp_to_p6.cli import convert
from mpp_to_p6.mspdi import NS, duration, read_project
from mpp_to_p6.xer import field

DATE = "2026-12-01T08:00:00"
FINISH = "2026-12-01T16:00:00"


def schedule(*, extra: str = "", link: str = "") -> str:
    days = "".join(
        f"<WeekDay><DayType>{i}</DayType><DayWorking>1</DayWorking>"
        "<WorkingTimes><WorkingTime><FromTime>08:00:00</FromTime>"
        "<ToTime>16:00:00</ToTime></WorkingTime></WorkingTimes></WeekDay>"
        for i in range(1, 8)
    )
    return (
        '<Project xmlns="http://schemas.microsoft.com/project">'
        f"<Title>Test</Title><StartDate>{DATE}</StartDate><FinishDate>{FINISH}</FinishDate>"
        f"<CalendarUID>1</CalendarUID><Calendars><Calendar><UID>1</UID><Name>Test</Name>"
        f"<WeekDays>{days}</WeekDays></Calendar></Calendars><Tasks>"
        f"<Task><UID>1</UID><Name>A</Name><OutlineLevel>1</OutlineLevel><Start>{DATE}</Start>"
        f"<Finish>{FINISH}</Finish><Duration>PT8H0M0S</Duration>{extra}</Task>"
        f"<Task><UID>2</UID><Name>B</Name><OutlineLevel>1</OutlineLevel><Start>{DATE}</Start>"
        f"<Finish>{FINISH}</Finish><Duration>PT8H0M0S</Duration>{link}</Task>"
        "</Tasks></Project>"
    )


def test_conversion(tmp_path: Path) -> None:
    src, dst = tmp_path / "source.xml", tmp_path / "result.xer"
    xml = schedule(
        link="<PredecessorLink><PredecessorUID>1</PredecessorUID><Type>3</Type>"
        "<LinkLag>600</LinkLag><LagFormat>5</LagFormat></PredecessorLink>"
    )
    src.write_text(xml, encoding="utf-8")
    convert(src, dst)
    assert src.read_text(encoding="utf-8") == xml
    data = dst.read_text(encoding="cp1252")
    assert data.startswith("ERMHDR\t20.12")
    assert data.endswith("%E\n")
    assert "%T\tCALENDAR\n" in data
    assert "%T\tPROJWBS\n" in data
    assert "%R\t1\t2\t1\t1\t1\tPR_SS\t1\n" in data
    assert "TT_Task" in data
    assert "CalendarData" in data


@pytest.mark.parametrize("extra", ["<Manual>1</Manual>", "<Active>0</Active>", "<DurationFormat>8</DurationFormat>"])
def test_refusal_preserves_existing_output(tmp_path: Path, extra: str) -> None:
    src, dst = tmp_path / "source.xml", tmp_path / "result.xer"
    src.write_text(schedule(extra=extra), encoding="utf-8")
    dst.write_bytes(b"previous")
    with pytest.raises(ValueError):
        convert(src, dst)
    assert dst.read_bytes() == b"previous"


def test_duration_and_field() -> None:
    assert duration("PT1H30M0S") == 1.5
    assert field(duration("PT0S")) == "0"
    with pytest.raises(ValueError):
        field("invalid\tfield")


def save_xml(tmp_path: Path, root: ET.Element) -> Path:
    path = tmp_path / "source.xml"
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    return path


def append_xml(node: ET.Element, xml: str) -> ET.Element:
    child = ET.fromstring(f'<wrapper xmlns="http://schemas.microsoft.com/project">{xml}</wrapper>')
    node.extend(child)
    return node


def test_desktop_calendar_ranges_and_inheritance(tmp_path: Path) -> None:
    root = ET.fromstring(schedule())
    calendars = root.find(NS + "Calendars")
    assert calendars is not None
    base = calendars[0]
    days = base.find(NS + "WeekDays")
    assert days is not None
    period = (
        "<DayWorking>0</DayWorking><TimePeriod><FromDate>2026-12-24T00:00:00</FromDate>"
        "<ToDate>2026-12-26T23:59:00</ToDate></TimePeriod>"
    )
    append_xml(days, f"<WeekDay><DayType>0</DayType>{period}</WeekDay>")
    append_xml(
        base, f"<Exceptions><Exception>{period}<Type>1</Type><Occurrences>3</Occurrences></Exception></Exceptions>"
    )
    append_xml(calendars, "<Calendar><UID>2</UID><Name>Inherited</Name><BaseCalendarUID>1</BaseCalendarUID></Calendar>")
    project = read_project(save_xml(tmp_path, root))
    assert project.calendars[1].days == project.calendars[2].days
    assert project.calendars[1].exceptions == project.calendars[2].exceptions
    assert len(project.calendars[1].exceptions) == 3
    exception_type = base.find(NS + "Exceptions/" + NS + "Exception/" + NS + "Type")
    assert exception_type is not None
    exception_type.text = "6"
    with pytest.raises(ValueError, match="daily"):
        read_project(save_xml(tmp_path, root))


def test_calendar_cycle_refused(tmp_path: Path) -> None:
    root = ET.fromstring(schedule())
    calendar = root.find(NS + "Calendars/" + NS + "Calendar")
    assert calendar is not None
    append_xml(calendar, "<BaseCalendarUID>1</BaseCalendarUID>")
    with pytest.raises(ValueError, match="cyclic"):
        read_project(save_xml(tmp_path, root))


def test_nonzero_milestone_keeps_duration(tmp_path: Path) -> None:
    src, dst = tmp_path / "source.xml", tmp_path / "result.xer"
    src.write_text(schedule(extra="<Milestone>1</Milestone><DurationFormat>21</DurationFormat>"))
    with pytest.warns(UserWarning, match="nonzero-duration milestone"):
        convert(src, dst)
    data = dst.read_text(encoding="cp1252")
    assert "TT_Mile" not in data and "TT_FinMile" not in data
    assert "\t8\t8\t" in data


def test_summary_fs_expansion(tmp_path: Path) -> None:
    root = ET.fromstring(schedule())
    tasks = root.find(NS + "Tasks")
    assert tasks is not None
    summary = ET.fromstring(
        f'<Task xmlns="http://schemas.microsoft.com/project"><UID>10</UID><Name>Summary</Name>'
        f"<OutlineLevel>1</OutlineLevel><Summary>1</Summary><Manual>1</Manual>"
        f"<Start>{DATE}</Start><Finish>{FINISH}</Finish><Duration>PT8H</Duration>"
        "</Task>"
    )
    tasks.insert(1, summary)
    level = tasks[2].find(NS + "OutlineLevel")
    assert level is not None
    level.text = "2"
    append_xml(summary, "<PredecessorLink><PredecessorUID>1</PredecessorUID><Type>1</Type></PredecessorLink>")
    with pytest.warns(UserWarning) as notes:
        project = read_project(save_xml(tmp_path, root))
    assert len(notes) == 2
    assert project.tasks[10].links == ()
    assert project.tasks[2].links[0].predecessor == 1
    kind = summary.find(NS + "PredecessorLink/" + NS + "Type")
    assert kind is not None
    kind.text = "3"
    with pytest.warns(UserWarning), pytest.raises(ValueError, match="zero-lag FS"):
        read_project(save_xml(tmp_path, root))


def test_flat_work_assignments(tmp_path: Path) -> None:
    root = ET.fromstring(schedule())
    append_xml(
        root,
        "<Resources><Resource><UID>6</UID><Name>Worker</Name><Type>1</Type>"
        "<CalendarUID>1</CalendarUID></Resource></Resources>",
    )
    append_xml(
        root,
        f"<Assignments><Assignment><UID>100</UID><TaskUID>1</TaskUID><ResourceUID>6</ResourceUID>"
        f"<Units>0.5</Units><Work>PT4H</Work><Start>{DATE}</Start><Finish>{FINISH}</Finish>"
        "</Assignment><Assignment><UID>101</UID><TaskUID>2</TaskUID><ResourceUID>-65535</ResourceUID>"
        "</Assignment></Assignments>",
    )
    src = save_xml(tmp_path, root)
    project = read_project(src)
    assert len(project.resources) == len(project.assignments) == 1
    assert project.assignments[0].work == 4
    dst = tmp_path / "result.xer"
    convert(src, dst)
    data = dst.read_text(encoding="cp1252")
    assert "%T\tRSRC\n" in data and "%T\tTASKRSRC\n" in data
    assert "%R\t100\t1\t1\t6\t4\t4\t0.5\t0.5\t" in data
    assignment = root.find(NS + "Assignments/" + NS + "Assignment")
    assert assignment is not None
    append_xml(assignment, "<WorkContour>1</WorkContour>")
    with pytest.raises(ValueError, match="WorkContour"):
        read_project(save_xml(tmp_path, root))


def test_relationship_cycle_refused(tmp_path: Path) -> None:
    root = ET.fromstring(schedule(link="<PredecessorLink><PredecessorUID>1</PredecessorUID></PredecessorLink>"))
    first = root.find(NS + "Tasks/" + NS + "Task")
    assert first is not None
    append_xml(first, "<PredecessorLink><PredecessorUID>2</PredecessorUID></PredecessorLink>")
    with pytest.raises(ValueError, match="Cyclic"):
        read_project(save_xml(tmp_path, root))


def test_failed_xer_write_preserves_output_and_removes_candidate(tmp_path: Path) -> None:
    src, dst = tmp_path / "source.xml", tmp_path / "result.xer"
    src.write_text(schedule().replace("<Name>A</Name>", "<Name>\u96ea</Name>"), encoding="utf-8")
    dst.write_bytes(b"previous")
    with pytest.raises(UnicodeEncodeError):
        convert(src, dst)
    assert dst.read_bytes() == b"previous"
    assert not list(tmp_path.glob(".mpp-to-p6-*"))


@pytest.mark.parametrize("summary_first", [True, False])
def test_summary_and_explicit_leaf_link_coalesce(tmp_path: Path, summary_first: bool) -> None:
    link = "<PredecessorLink><PredecessorUID>1</PredecessorUID><Type>1</Type></PredecessorLink>"
    root = ET.fromstring(schedule(link=link if summary_first else ""))
    tasks = root.find(NS + "Tasks")
    assert tasks is not None
    summary = ET.fromstring(
        f'<Task xmlns="http://schemas.microsoft.com/project"><UID>10</UID><Name>Summary</Name>'
        f"<OutlineLevel>1</OutlineLevel><Summary>1</Summary>"
        f"<Start>{DATE}</Start><Finish>{FINISH}</Finish><Duration>PT8H</Duration>"
        f"{link if summary_first else ''}</Task>"
    )
    tasks.insert(1 if summary_first else 0, summary)
    child = tasks[2] if summary_first else tasks[1]
    level = child.find(NS + "OutlineLevel")
    assert level is not None
    level.text = "2"
    if not summary_first:
        # The source leaf relationship is encountered before a later summary predecessor.
        # Task 1 is now a descendant of summary 10, and task 2 follows that summary.
        append_xml(tasks[2], link)
        append_xml(tasks[2], "<PredecessorLink><PredecessorUID>10</PredecessorUID></PredecessorLink>")
    with pytest.warns(UserWarning, match="summary relationship"):
        project = read_project(save_xml(tmp_path, root))
    assert len(project.tasks[2].links) == 1
    assert project.tasks[2].links[0].predecessor == 1


def test_duplicate_source_links_still_refused(tmp_path: Path) -> None:
    link = "<PredecessorLink><PredecessorUID>1</PredecessorUID></PredecessorLink>"
    root = ET.fromstring(schedule(link=link + link))
    with pytest.raises(ValueError, match="duplicate predecessor"):
        read_project(save_xml(tmp_path, root))
