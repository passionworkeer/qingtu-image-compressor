"""Headless batch execution and safe, reusable JSON summaries."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from dataclasses import asdict, fields
from decimal import Decimal, InvalidOperation
from pathlib import Path

from compressor import BatchResult, fs_path, is_link_like, publish_staged, run_batch, source_identity

MAX_REPORT_BYTES = 1024 * 1024
SUMMARY_FIELDS = {field.name for field in fields(BatchResult)}


def target_bytes(raw: str) -> int:
    try:
        mb = Decimal(raw)
        if mb.is_finite() and Decimal("0.01") <= mb <= Decimal(sys.maxsize) / 1_000_000:
            return int(mb * 1_000_000)
    except InvalidOperation:
        pass
    raise ValueError("目标大小须为至少 0.01 MB 的有效数字，字节数不能超过系统文件大小上限")


def _previous_summary(path: Path) -> bool:
    """Recognize the original BatchResult JSON and errors emitted by this CLI."""
    try:
        with path.open("rb") as handle:
            result = json.loads(handle.read(MAX_REPORT_BYTES + 1))
    except (ValueError, RecursionError):
        return False
    if not isinstance(result, dict):
        return False
    if result.keys() == {"application", "error"}:
        return result["application"] == "qingtu" and isinstance(result["error"], str)
    return (result.keys() == SUMMARY_FIELDS and isinstance(result["output"], str)
            and isinstance(result["report"], str) and isinstance(result["processed"], int))


def _check_report(source: str, requested: Path):
    target = requested.expanduser().absolute()
    if not fs_path(target.parent).is_dir():
        raise ValueError("JSON 报告所在目录不存在")
    if target.resolve().is_relative_to(Path(source).expanduser().resolve()):
        raise ValueError("JSON 报告不能写到原图或源文件夹内")
    target = fs_path(target.parent.resolve() / target.name)
    try:
        info = target.lstat()
    except FileNotFoundError:
        return target, None
    if (is_link_like(target, info) or not target.is_file() or info.st_nlink != 1
            or info.st_size > MAX_REPORT_BYTES or not _previous_summary(target)):
        raise ValueError("此文件已存在且不是可更新的轻图报告，请另选 JSON 路径")
    return target, source_identity(info)


def _publish_report(path: Path, previous, data: dict) -> None:
    handle = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".summary-", suffix=".part",
                                         delete=False, mode="w", encoding="utf-8")
    staged = Path(handle.name)
    try:
        with handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        if previous is None:
            publish_staged(staged, path, threading.Event())
        elif source_identity(path.lstat()) == previous:
            os.replace(staged, path)
        else:
            raise ValueError("处理期间 JSON 报告已更改，未覆盖")
    finally:
        staged.unlink(missing_ok=True)


def run_cli(source: str, target_mb: str, output_dir: Path | None, result_json: Path | None) -> int:
    report = None
    try:
        if not source.strip():
            raise ValueError("请选择存在的图片或文件夹")
        if result_json is not None:
            report = _check_report(source, result_json)
        result = run_batch(source, target_bytes(target_mb), output_parent=output_dir)
        data = dict(asdict(result), output=str(result.output), report=str(result.report))
        code = 2 if result.errors or result.skipped or result.preserved or result.fatal_error else 0
    except Exception as exc:
        data, code = {"application": "qingtu", "error": str(exc)}, 1
    if report is not None:
        try:
            _publish_report(*report, data)
        except (OSError, ValueError) as exc:
            data["error"] = f"未能保存 JSON 报告：{exc}"
            code = 1
    if sys.stdout:
        print(json.dumps(data, ensure_ascii=sys.stdout.encoding != "utf-8"))
    return code
