# SPDX-License-Identifier: LGPL-2.1-or-later
from pathlib import Path
from types import SimpleNamespace

import pytest

from mpp_to_p6 import project_com


@pytest.mark.parametrize("opens", [True, False])
def test_export_opens_only_copy_and_quits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, opens: bool) -> None:
    source = tmp_path / "original.mpp"
    source.write_bytes(b"original")
    work = tmp_path / "work"
    work.mkdir()
    calls: list[int] = []

    class Application:
        Visible = True

        def FileOpenEx(self, *, Name: str, ReadOnly: bool, NoAuto: bool) -> bool:
            assert Path(Name) == work / source.name
            assert Path(Name) != source
            assert Path(Name).read_bytes() == b"original"
            assert ReadOnly and NoAuto
            return opens

        def FileSaveAs(self, *, Name: str, FormatID: str) -> bool:
            assert FormatID == "MSProject.xml"
            Path(Name).write_text("<Project/>")
            return True

        def Quit(self, save: int) -> None:
            calls.append(save)

    monkeypatch.setattr(project_com, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(project_com.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout=""))
    monkeypatch.setattr(
        project_com.importlib, "import_module", lambda name: SimpleNamespace(DispatchEx=lambda prog: Application())
    )
    if opens:
        assert project_com.export_xml(source, work).read_text() == "<Project/>"
    else:
        with pytest.raises(RuntimeError, match="refused"):
            project_com.export_xml(source, work)
    assert source.read_bytes() == b"original"
    assert calls == [0]


def test_existing_project_session_is_not_touched(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(project_com, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(project_com.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout='"WINPROJ.EXE"'))
    with pytest.raises(RuntimeError, match="Close Microsoft Project"):
        project_com.export_xml(tmp_path / "source.mpp", tmp_path)
    assert not (tmp_path / "source.mpp").exists()
