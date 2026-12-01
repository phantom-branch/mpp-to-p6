from pathlib import Path

import pytest

from mpp_to_p6.cli import convert
from mpp_to_p6.mspdi import duration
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
    xml = schedule(link="<PredecessorLink><PredecessorUID>1</PredecessorUID><Type>3</Type>"
                   "<LinkLag>600</LinkLag><LagFormat>5</LagFormat></PredecessorLink>")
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
