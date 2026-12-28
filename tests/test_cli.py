"""Exercise the same entry point as packaged batch jobs with generated images."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image


def invoke(*args):
    command = [sys.executable, str(Path(__file__).resolve().parents[1] / "app.py"), *map(str, args)]
    run = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=30,
                         env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert "Traceback" not in run.stderr
    return run.returncode, json.loads(run.stdout)


@pytest.fixture
def photo(tmp_path):
    path = tmp_path / "原图.png"
    Image.new("RGB", (40, 30), "orange").save(path)
    return path


def test_batch_without_tk(photo):
    code = """
import runpy, sys
sys.modules['tkinter'] = sys.modules['tkinterdnd2'] = None
sys.argv = ['app.py', '--batch', sys.argv[1]]
runpy.run_path('app.py', run_name='__main__')
"""
    run = subprocess.run([sys.executable, "-c", code, str(photo)], cwd=Path(__file__).resolve().parents[1],
                         capture_output=True, timeout=30)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout)["unchanged"] == 1


def test_batch_reports_consistent_json_and_output(tmp_path, photo):
    report = tmp_path / "summary.json"
    code, result = invoke("--batch", photo, "--target-mb", "0.01", "--result-json", report)
    assert code == 0 and result["unchanged"] == 1
    assert json.loads(report.read_text(encoding="utf-8")) == result
    assert (Path(result["output"]) / photo.name).read_bytes() == photo.read_bytes()
    assert Path(result["report"]).is_file()
    code, again = invoke("--batch", photo, "--result-json", report)
    assert code == 0 and again["output"] != result["output"]
    assert json.loads(report.read_text(encoding="utf-8")) == again


@pytest.mark.parametrize("kind", ["source", "other", "new-child", "missing-parent"])
def test_batch_refuses_unsafe_result_before_creating_a_copy(tmp_path, photo, kind):
    other = tmp_path / "existing.json"
    other.write_bytes(b"original contents")
    report = {"source": photo, "other": other, "new-child": tmp_path / "summary.json",
              "missing-parent": tmp_path / "missing" / "summary.json"}[kind]
    source = tmp_path if kind == "new-child" else photo
    original = photo.read_bytes()
    code, result = invoke("--batch", source, "--result-json", report)
    assert photo.read_bytes() == original
    assert other.read_bytes() == b"original contents"
    assert code == 1 and result["error"]
    assert set(tmp_path.iterdir()) == {photo, other}
    assert not (tmp_path.parent / (tmp_path.name + "_已压缩")).exists()


@pytest.mark.parametrize("value", ["oops", "NaN", "Infinity", "1e600", "0.009"])
def test_invalid_target_is_a_json_error(tmp_path, photo, value):
    report = tmp_path / "failure.json"
    code, result = invoke("--batch", photo, "--target-mb", value, "--result-json", report)
    assert code == 1 and "MB" in result["error"]
    assert json.loads(report.read_text(encoding="utf-8")) == result
    assert not (tmp_path / "原图_已压缩").exists()


def test_batch_partial_failure_is_visible(tmp_path, photo):
    (tmp_path / "broken.jpeg").write_bytes(b"not an image")
    code, result = invoke("--batch", tmp_path)
    assert code == 2 and result["errors"] == result["unchanged"] == 1
    assert result["processed"] == result["total"] == 2


def test_prior_error_can_be_replaced_but_annotations_are_preserved(tmp_path, photo):
    import qingtu_batch

    report = tmp_path / "summary.json"
    assert qingtu_batch.run_cli(str(photo), "invalid", None, report) == 1
    assert qingtu_batch.run_cli(str(photo), "1", None, report) == 0
    saved = json.loads(report.read_text(encoding="utf-8"))
    assert saved["processed"] == 1
    saved["notes"] = "Added manually"
    report.write_text(json.dumps(saved), encoding="utf-8")
    assert qingtu_batch.run_cli(str(photo), "1", None, report) == 1
    assert json.loads(report.read_text(encoding="utf-8")) == saved


def test_batch_does_not_replace_a_report_changed_while_running(tmp_path, photo, monkeypatch):
    import qingtu_batch

    report = tmp_path / "summary.json"
    assert qingtu_batch.run_cli(str(photo), "1", None, report) == 0
    original = qingtu_batch.run_batch

    def concurrent_edit(*args, **kwargs):
        report.write_bytes(b"new unrelated data")
        return original(*args, **kwargs)

    monkeypatch.setattr(qingtu_batch, "run_batch", concurrent_edit)
    assert qingtu_batch.run_cli(str(photo), "1", None, report) == 1
    assert report.read_bytes() == b"new unrelated data"
    assert not list(tmp_path.glob("*.part"))


def test_batch_refuses_a_link_to_a_previous_summary(tmp_path, photo):
    import qingtu_batch

    report = tmp_path / "summary.json"
    assert qingtu_batch.run_cli(str(photo), "1", None, report) == 0
    previous = report.read_bytes()
    alias = tmp_path / "alias.json"
    try:
        alias.symlink_to(report)
    except OSError:
        pytest.skip("Creating symlinks is unavailable")
    assert qingtu_batch.run_cli(str(photo), "1", None, alias) == 1
    assert alias.is_symlink() and report.read_bytes() == previous
