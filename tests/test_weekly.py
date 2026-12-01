# SPDX-License-Identifier: LGPL-2.1-or-later
import json
import os
import subprocess
from pathlib import Path

import pytest

from mpp_to_p6 import weekly
from mpp_to_p6.weekly import run

START = "2026-12-01T08:00:00"
FINISH = "2026-12-01T16:00:00"


def xml(name: str) -> str:
    days = "".join(
        f"<WeekDay><DayType>{i}</DayType><DayWorking>1</DayWorking><WorkingTimes>"
        "<WorkingTime><FromTime>08:00:00</FromTime><ToTime>16:00:00</ToTime></WorkingTime>"
        "</WorkingTimes></WeekDay>"
        for i in range(1, 8)
    )
    return (
        '<Project xmlns="http://schemas.microsoft.com/project">'
        f"<StartDate>{START}</StartDate><FinishDate>{FINISH}</FinishDate><CalendarUID>1</CalendarUID>"
        f"<Calendars><Calendar><UID>1</UID><Name>Test</Name><WeekDays>{days}</WeekDays></Calendar></Calendars>"
        f"<Tasks><Task><UID>1</UID><Name>{name}</Name><OutlineLevel>1</OutlineLevel>"
        f"<Start>{START}</Start><Finish>{FINISH}</Finish><Duration>PT8H</Duration></Task></Tasks></Project>"
    )


class Exporter:
    def __init__(self) -> None:
        self.calls: list[Path] = []

    def __call__(self, source: Path, work: Path, timeout: float) -> Path:
        self.calls.append(source)
        assert timeout > 0
        value = source.read_text(encoding="utf-8")
        if value == "FAIL":
            raise RuntimeError("simulated COM failure")
        target = work / "project.xml"
        target.write_text(xml(value), encoding="utf-8")
        return target


def setup(tmp_path: Path) -> tuple[Path, Path, Path, Path, Exporter]:
    a, b = tmp_path / "a.mpp", tmp_path / "b.mpp"
    a.write_text("Alpha", encoding="utf-8")
    b.write_text("Beta", encoding="utf-8")
    listing = tmp_path / "projects.txt"
    listing.write_text("# source list\n\na.mpp\nb.mpp\n", encoding="utf-8")
    return a, b, listing, tmp_path / "archive", Exporter()


def report(root: Path, run_id: str) -> dict:
    return json.loads((root / "reports" / f"{run_id}.json").read_text(encoding="utf-8"))


def test_weekly_incremental_and_field_changes(tmp_path: Path) -> None:
    a, b, listing, root, exporter = setup(tmp_path)
    initial_mtime = a.stat().st_mtime_ns
    assert run(listing, root, run_id="one", exporter=exporter) == 0
    assert exporter.calls == [root / "MPP/one/a.mpp", root / "MPP/one/b.mpp"]
    assert a.read_text() == "Alpha" and a.stat().st_mtime_ns == initial_mtime
    assert run(listing, root, run_id="two", exporter=exporter) == 0
    assert len(exporter.calls) == 2
    for kind in ("MPP", "XML", "XER"):
        for name in ("a", "b"):
            assert (root / kind / "one" / f"{name}.{kind.lower()}").read_bytes() == (
                root / kind / "two" / f"{name}.{kind.lower()}"
            ).read_bytes()
    assert [item["action"] for item in report(root, "two")["results"]] == ["reused", "reused"]
    a.write_text("Omega", encoding="utf-8")
    # Content changes must be detected even if a save preserves both size and timestamp.
    os.utime(a, ns=(a.stat().st_atime_ns, initial_mtime))
    assert run(listing, root, run_id="three", exporter=exporter) == 0
    assert len(exporter.calls) == 3
    changed, unchanged = report(root, "three")["results"]
    assert changed["change"] == "changed" and unchanged["action"] == "reused"
    assert changed["delta"]["tasks"]["modified"]["1"]["Name"] == ["Alpha", "Omega"]
    assert b.read_text() == "Beta"


def test_metadata_only_change_reuses(tmp_path: Path) -> None:
    a, _, listing, root, exporter = setup(tmp_path)
    assert run(listing, root, run_id="one", exporter=exporter) == 0
    old = a.stat()
    os.utime(a, ns=(old.st_atime_ns, old.st_mtime_ns + 10_000_000_000))
    assert run(listing, root, run_id="two", exporter=exporter) == 0
    result = report(root, "two")["results"][0]
    assert result["change"] == "metadata_only"
    assert result["action"] == "reused"
    assert len(exporter.calls) == 2


def test_failed_project_retried_and_previous_success_retained(tmp_path: Path) -> None:
    a, b, listing, root, exporter = setup(tmp_path)
    assert run(listing, root, run_id="one", exporter=exporter) == 0
    a.write_text("FAIL")
    b.write_text("Changed")
    assert run(listing, root, run_id="two", exporter=exporter) == 1
    assert (root / "MPP/two/a.mpp").read_text() == "FAIL"
    assert not (root / "XML/two/a.xml").exists()
    assert not (root / "XER/two/a.xer").exists()
    failed, success = report(root, "two")["results"]
    assert failed["previous_run"] == "one" and "simulated COM failure" in failed["error"]
    assert success["action"] == "converted"
    assert "FAILED PROJECTS" in (root / "reports/two.txt").read_text(encoding="utf-8")
    a.write_text("Fixed")
    assert run(listing, root, run_id="three", exporter=exporter) == 0
    fixed, reused = report(root, "three")["results"]
    assert fixed["previous_run"] == "one"
    assert fixed["delta"]["tasks"]["modified"]["1"]["Name"] == ["Alpha", "Fixed"]
    assert reused["action"] == "reused"


@pytest.mark.parametrize("kind", ["XML", "XER"])
@pytest.mark.parametrize("missing", [False, True])
def test_unusable_output_is_recovered(tmp_path: Path, kind: str, missing: bool) -> None:
    _, _, listing, root, exporter = setup(tmp_path)
    assert run(listing, root, run_id="one", exporter=exporter) == 0
    path = root / kind / "one" / f"a.{kind.lower()}"
    if missing:
        path.unlink()
    else:
        path.write_bytes(b"corrupt")
    assert run(listing, root, run_id="two", exporter=exporter) == 0
    assert len(exporter.calls) == 3
    result = report(root, "two")["results"][0]
    assert result["change"] == "unchanged" and result["action"] == "converted"
    assert "recovery" in result["reason"]


def test_force_converter_change_and_removal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, _, listing, root, exporter = setup(tmp_path)
    assert run(listing, root, run_id="one", exporter=exporter) == 0
    assert run(listing, root, run_id="two", exporter=exporter, force=True) == 0
    assert len(exporter.calls) == 4
    listing.write_text("a.mpp\n")
    monkeypatch.setattr(weekly, "converter_id", lambda: "0" * 64)
    assert run(listing, root, run_id="three", exporter=exporter) == 0
    data = report(root, "three")
    assert len(data["removed"]) == 1
    assert data["results"][0]["reason"] == "converter implementation changed"
    assert len(exporter.calls) == 5
    assert run(listing, root, run_id="four", exporter=exporter) == 0
    assert not report(root, "four")["removed"]
    assert len(exporter.calls) == 5


def test_locked_duplicate_run_and_corrupt_manifest(tmp_path: Path) -> None:
    _, _, listing, root, exporter = setup(tmp_path)
    lock = root / "state/.weekly.lock"
    lock.mkdir(parents=True)
    with pytest.raises(RuntimeError, match="locked"):
        run(listing, root, run_id="one", exporter=exporter)
    assert lock.exists() and not exporter.calls
    lock.rmdir()
    assert run(listing, root, run_id="one", exporter=exporter) == 0
    with pytest.raises(FileExistsError):
        run(listing, root, run_id="one", exporter=exporter)
    manifest = root / "state/manifest.json"
    manifest.write_text("{}")
    with pytest.raises(ValueError, match="manifest"):
        run(listing, root, run_id="two", exporter=exporter)
    assert manifest.read_text() == "{}"
    assert not lock.exists()


def test_duplicate_basenames_and_missing_source(tmp_path: Path) -> None:
    a, _, listing, root, exporter = setup(tmp_path)
    other = tmp_path / "other/a.mpp"
    other.parent.mkdir()
    other.write_text("Another")
    listing.write_text(f"{a}\n{other}\nmissing.mpp\n")
    assert run(listing, root, run_id="one", exporter=exporter) == 1
    assert len(list((root / "MPP/one").glob("a__*.mpp"))) == 2
    assert len(list((root / "XER/one").glob("a__*.xer"))) == 2
    assert report(root, "one")["results"][2]["action"] == "failed"


def test_source_save_during_copy_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a, _, listing, root, exporter = setup(tmp_path)
    original = weekly.stat_identity
    calls = 0

    def changed(stat: os.stat_result) -> tuple[int, int, int, int]:
        nonlocal calls
        result = original(stat)
        calls += 1
        if calls == 3:
            return (result[0], result[1] + 1, result[2], result[3])
        return result

    monkeypatch.setattr(weekly, "stat_identity", changed)
    listing.write_text(str(a))
    assert run(listing, root, run_id="one", exporter=exporter) == 1
    assert not exporter.calls
    assert not (root / "MPP/one/a.mpp").exists()
    assert "Source changed" in report(root, "one")["results"][0]["error"]


def test_timeout_error_explains_safe_recovery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("worker", 1)

    monkeypatch.setattr(weekly.subprocess, "run", timeout)
    with pytest.raises(RuntimeError, match="Project instance may remain open"):
        weekly.export_with_timeout(tmp_path / "snapshot.mpp", tmp_path, 1)
