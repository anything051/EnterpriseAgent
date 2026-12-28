"""Offline interleaved timing for the E2 failure scenarios.

The measurement reuses the EA-040 synthetic overview task, the real
SessionService/CoordinatedRun LangGraph path, and deterministic planner/tool
doubles from ``scripts/e2_timing.py``. It covers exactly three groups:
``normal``, ``transient`` (inventory timeout retried successfully), and
``permanent`` (inventory permanently failed, partial report). It does not call
real models, databases, networks, or holdout data. The recorded numbers only
describe this synthetic in-process environment; they must not be used to claim
an online bottleneck, speedup, or optimization benefit. Each run writes to an
independent archive directory and refuses to overwrite legacy EA-042/EA-054
archives or any populated target.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import platform
import sys
import time
from typing import Callable, Sequence
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import e2_timing  # noqa: E402

ARCHIVE_ROOT = ROOT / "docs/evaluation_runs/enterprise"
PROTOCOL_VERSION = "ea-063-failure-timing-v1"
RUN_ID_PREFIX = "ea-063-failure-timing"
BRANCH = "sol/ea-063-failure-timing"
BASE_SHORT_SHA = "1be3936f"
OUTPUT_LOCK_NAME = ".archive-lock"
LEGACY_OUTPUT_NAMES = (
    "ea-042-e2-timing-20261227",
    "ea-054-comparison-timing-20261228",
)
GROUPS = ("normal", "transient", "permanent")
DEFAULT_SAMPLES = 30
DEFAULT_WARMUP = 3
MIN_SAMPLES = 1

QUANTILE_ALGORITHM = {
    "p50": "statistics.median; even n averages the two middle values; rounded to 2 decimals",
    "p95": "nearest-rank: sorted[ceil(0.95 * n) - 1]; rounded to 2 decimals",
    "empty": "null",
}

percentile_p50 = e2_timing.percentile_p50
percentile_p95 = e2_timing.percentile_p95
summarize_values = e2_timing.summarize_values

COMPARABILITY_NOTE = (
    "本归档是断网合成替身在平衡交错顺序下的单调时钟测量；EA-042 使用顺序分组"
    "（含 resume 共四组），EA-034 使用真实 Ollama/PostgreSQL HTTP 且 n=6。"
    "三者口径不同，不可直接比较；不推断线上瓶颈、提速或优化收益。"
)


class ArchiveConflictError(ValueError):
    """Raised when an archive target could overwrite history or a populated run."""


def _normalized_path(path: Path) -> Path:
    return path.expanduser().resolve(strict=False)


def _reject_broken_symlinks(output: Path) -> None:
    """Reject dangling links before resolve() hides their original link state."""
    absolute = Path(os.path.abspath(Path(output).expanduser()))
    for candidate in (absolute, *absolute.parents):
        try:
            if candidate.is_symlink() and not candidate.exists():
                raise ArchiveConflictError(
                    f"refusing to write through broken symlink: {output}"
                )
        except OSError as error:
            raise ArchiveConflictError(
                f"refusing to write through inaccessible symlink: {output}"
            ) from error


def _path_is_within(path: Path, parent: Path) -> bool:
    path_text = path.as_posix().casefold()
    parent_text = parent.as_posix().casefold().rstrip("/")
    return path_text == parent_text or path_text.startswith(parent_text + "/")


def _same_existing_path(left: Path, right: Path) -> bool:
    try:
        return left.exists() and right.exists() and os.path.samefile(left, right)
    except OSError:
        return False


def legacy_archive_dirs() -> tuple[Path, ...]:
    return tuple(ARCHIVE_ROOT / name for name in LEGACY_OUTPUT_NAMES)


def new_run_id(
    now: datetime | None = None,
    token: str | None = None,
) -> str:
    moment = now if now is not None else datetime.now(timezone.utc)
    stamp = moment.strftime("%Y%m%d-%H%M%S")
    suffix = token if token is not None else uuid4().hex[:8]
    if len(suffix) != 8 or any(
        character not in "0123456789abcdef" for character in suffix
    ):
        raise ValueError("run token must be 8 lowercase hexadecimal characters")
    return f"{RUN_ID_PREFIX}-{stamp}-{suffix}"


def validate_output_dir(output: Path) -> Path:
    """Reject legacy archives, equivalent paths, files, and non-empty targets."""
    raw = Path(output)
    _reject_broken_symlinks(raw)
    try:
        target = _normalized_path(raw)
    except (OSError, RuntimeError) as error:
        raise ArchiveConflictError(
            f"refusing to use inaccessible output path: {output}"
        ) from error
    for protected in legacy_archive_dirs():
        _reject_broken_symlinks(protected)
        protected_path = _normalized_path(protected)
        if (
            _path_is_within(target, protected_path)
            or _path_is_within(protected_path, target)
            or _same_existing_path(target, protected_path)
        ):
            raise ArchiveConflictError(
                f"refusing to write into legacy archive path: {output}"
            )
    if target.exists():
        if not target.is_dir():
            raise ArchiveConflictError(
                f"refusing to overwrite non-directory output: {output}"
            )
        if any(target.iterdir()):
            raise ArchiveConflictError(
                f"refusing to overwrite non-empty output: {output}"
            )
    return target


def allocate_default_output(
    *,
    now: datetime | None = None,
    token: str | None = None,
) -> tuple[str, Path]:
    """Reserve a fresh archive directory and matching per-run identifier."""
    _reject_broken_symlinks(ARCHIVE_ROOT)
    root = _normalized_path(ARCHIVE_ROOT)
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise ArchiveConflictError(f"unable to create archive root: {error}") from error
    for _ in range(64):
        run_id = new_run_id(now=now, token=token)
        target = root / run_id
        try:
            validate_output_dir(target)
            os.mkdir(target)
        except FileExistsError:
            if token is not None:
                break
            continue
        except ArchiveConflictError:
            if token is not None:
                break
            continue
        return run_id, target
    raise ArchiveConflictError("unable to allocate a unique default output directory")


@contextmanager
def _exclusive_output_dir(output: Path):
    target = validate_output_dir(output)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.mkdir(target)
        except FileExistsError:
            pass
    except OSError as error:
        raise ArchiveConflictError(
            f"refusing to create output directory: {output}"
        ) from error
    target = validate_output_dir(output)
    lock_path = target / OUTPUT_LOCK_NAME
    try:
        descriptor = os.open(
            lock_path,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY,
            0o600,
        )
    except FileExistsError as error:
        raise ArchiveConflictError(
            f"refusing to overwrite concurrently claimed output: {output}"
        ) from error
    except OSError as error:
        raise ArchiveConflictError(
            f"refusing to create output lock: {output}"
        ) from error
    os.close(descriptor)
    try:
        if any(path.name != OUTPUT_LOCK_NAME for path in target.iterdir()):
            raise ArchiveConflictError(
                f"refusing to overwrite non-empty output: {output}"
            )
        yield target
    finally:
        try:
            lock_path.unlink()
        except FileNotFoundError:
            pass


def build_reproduce_command(*, samples: int, warmup: int) -> str:
    if isinstance(samples, bool) or not isinstance(samples, int) or samples < MIN_SAMPLES:
        raise ValueError(f"samples must be at least {MIN_SAMPLES}")
    if isinstance(warmup, bool) or not isinstance(warmup, int) or warmup < 0:
        raise ValueError("warmup must be a non-negative integer")
    return (
        "UV_CACHE_DIR=/tmp/uv-cache-full uv run --offline --no-sync "
        "python scripts/failure_timing.py "
        f"--samples {samples} --warmup {warmup}"
    )


def display_output_path(output: Path) -> str:
    """Render an output path without leaking local absolute paths."""
    resolved = _normalized_path(Path(output))
    try:
        return resolved.relative_to(_normalized_path(ROOT)).as_posix()
    except ValueError:
        return "<external>"


def balanced_order(groups: Sequence[str], rounds: int) -> list[tuple[int, int, str]]:
    if rounds < 0:
        raise ValueError("rounds must be non-negative")
    if not groups:
        return []
    ordered: list[tuple[int, int, str]] = []
    for round_index in range(rounds):
        shift = round_index % len(groups)
        for offset in range(len(groups)):
            ordered.append((
                round_index + 1,
                offset + 1,
                groups[(shift + offset) % len(groups)],
            ))
    return ordered


def measure_once(
    group: str,
    *,
    index: int,
    clock: Callable[[], float] = time.perf_counter,
    sleep_fn: Callable[[float], None] = time.sleep,
    wall_clock: Callable[[], datetime] | None = None,
) -> dict:
    try:
        observation = e2_timing.run_observation(
            group,
            clock=clock,
            sleep_fn=sleep_fn,
            wall_clock=wall_clock,
        )
    except Exception as error:
        return e2_timing.failure_record(
            group, index, f"exception:{type(error).__name__}"
        )
    return e2_timing.evaluate_observation(index, observation)


def run_measurement(
    samples: int = DEFAULT_SAMPLES,
    warmup: int = DEFAULT_WARMUP,
    *,
    clock: Callable[[], float] = time.perf_counter,
    sleep_fn: Callable[[float], None] = time.sleep,
    wall_clock: Callable[[], datetime] | None = None,
) -> tuple[dict[str, list[dict]], dict[str, list[dict]]]:
    if samples < 0 or warmup < 0:
        raise ValueError("samples and warmup must be non-negative")
    records = {group: [] for group in GROUPS}
    warmup_records = {group: [] for group in GROUPS}
    for round_index, position, group in balanced_order(GROUPS, warmup):
        index = len(warmup_records[group]) + 1
        record = measure_once(
            group,
            index=index,
            clock=clock,
            sleep_fn=sleep_fn,
            wall_clock=wall_clock,
        )
        record.update({
            "phase": "warmup",
            "warmup": round_index,
            "order_position": position,
        })
        warmup_records[group].append(record)
    for round_index, position, group in balanced_order(GROUPS, samples):
        index = len(records[group]) + 1
        record = measure_once(
            group,
            index=index,
            clock=clock,
            sleep_fn=sleep_fn,
            wall_clock=wall_clock,
        )
        record.update({
            "phase": "measure",
            "round": round_index,
            "order_position": position,
        })
        records[group].append(record)
    return records, warmup_records


def _package_version(name: str) -> str | None:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def _group_config(group: str) -> dict:
    spec = e2_timing.GROUP_SPECS[group]
    return {
        "label": spec["label"],
        "injected_failures": list(spec["failures"]),
        "expected_status": spec["expected_status"],
        "expected_stop_reason": spec["expected_stop_reason"],
        "expected_sections": spec["expected_sections"],
        "expected_evidence": spec["expected_evidence"],
        "expected_missing_tools": list(spec["expected_missing"]),
        "expected_retries": spec["expected_retries"],
        "expected_reused_results": spec["expected_reused"],
        "expected_planner_calls": spec["expected_planner_calls"],
        "expected_tool_calls": spec["expected_tool_calls"],
        "expected_tool_calls_total": spec["expected_tool_calls_total"],
    }


def build_config(
    samples: int,
    warmup: int,
    *,
    run_id: str,
    output: Path,
) -> dict:
    reproduce_command = build_reproduce_command(samples=samples, warmup=warmup)
    return {
        "protocol_version": PROTOCOL_VERSION,
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "branch": BRANCH,
        "base_short_sha": BASE_SHORT_SHA,
        "output": display_output_path(output),
        "legacy_archives_read_only": list(LEGACY_OUTPUT_NAMES),
        "scope": (
            "offline synthetic interleaved timing of the real E2 CoordinatedRun path "
            "for normal, transient inventory retry, and permanent inventory failure "
            "partial report; no real model, database, network, or holdout; independent "
            "archive that never overwrites legacy EA-042/EA-054 runs"
        ),
        "dataset": "EA-040 synthetic overview task with fixed input and deterministic doubles",
        "task": {
            "kind": "overview",
            "question": e2_timing.TASK_QUESTION,
            "day": "2026-06-01",
            "region": "华东",
            "sku": "A100",
        },
        "groups": {group: _group_config(group) for group in GROUPS},
        "retry_contract": (
            "transient retry is a same-run tool retry inside _journaled: inventory_timeout "
            "fails once, sleep(RETRY_DELAY) is requested, and the second attempt succeeds "
            "with retries=1 and reused_results=0"
        ),
        "permanent_contract": (
            "permanent failure injects inventory_invalid, so the run ends as partial with "
            "missing_tools=['inventory_status'], two sections and two evidence items while "
            "keeping the valid sales and policy evidence"
        ),
        "budgets": {"model_calls": 3, "tool_calls": 6, "wall_seconds": 90},
        "retry": {
            "delay_seconds": 0.15,
            "transient_codes": [
                "interrupted",
                "inventory_timeout",
                "inventory_unavailable",
                "sql_timeout",
            ],
        },
        "measurement": {
            "clock": "time.perf_counter (monotonic)",
            "start": "immediately before SessionService.start",
            "end": "immediately after SessionService.start returns",
            "report_window": (
                "independent monotonic window from the original run row start "
                "(store.prepare) to the report boundary; compared with report.elapsed_ms"
            ),
            "covered_top_level_stages": list(e2_timing.TOP_STAGES),
            "covered_nested_stages": list(e2_timing.NESTED_STAGES),
            "uncovered": [
                "supervisor node",
                "LangGraph scheduling and checkpoint writes",
                "store prepare and save_report outside timed nodes",
                "fixture construction before the timed window",
                "Python GC and OS scheduling",
            ],
            "samples_per_group": samples,
            "warmup_per_group": warmup,
            "warmup_included_in_stats": False,
            "order": (
                "balanced rotation across the three groups; each round rotates the "
                "starting group so every group occupies every position equally often"
            ),
            "attempt_policy": "fixed attempts per group; invalid samples are excluded from stats and retained in failures",
            "tolerance_ms": e2_timing.TOLERANCE_MS,
            "wall_clock_tolerance_ms": e2_timing.WALL_CLOCK_TOLERANCE_MS,
            "quantile_algorithm": QUANTILE_ALGORITHM,
            "partition": (
                "mutually exclusive top-level plan + execute + report + remainder = total; "
                "nested planner inside plan and tool/retry_wait inside execute are unioned, "
                "never added twice"
            ),
            "no_machine_duration_threshold": True,
            "no_optimization_claim": True,
        },
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "langgraph": _package_version("langgraph"),
            "pytest": _package_version("pytest"),
            "install": "UV_CACHE_DIR=/tmp/uv-cache-full uv sync --locked --offline --extra agent",
            "network": False,
            "base_short_sha": BASE_SHORT_SHA,
        },
        "reproduce_parameters": {"samples": samples, "warmup": warmup},
        "reproduce_command": reproduce_command,
    }


def build_metrics(
    config: dict,
    records: dict[str, list[dict]],
    warmup_records: dict[str, list[dict]],
) -> dict:
    groups = {
        group: e2_timing.summarize_group(records[group], group)
        for group in GROUPS
    }
    warmup_groups = {
        group: e2_timing.summarize_group(warmup_records[group], group)
        for group in GROUPS
    }
    failures = [
        {
            "group": group,
            "sample": record.get("sample"),
            "reason": record["exclusion_reason"],
        }
        for group in GROUPS
        for record in records[group]
        if not record["valid"]
    ]
    warmup_failures = [
        {
            "group": group,
            "sample": record.get("sample"),
            "reason": record["exclusion_reason"],
        }
        for group in GROUPS
        for record in warmup_records[group]
        if not record["valid"]
    ]
    return {
        "schema": PROTOCOL_VERSION,
        "protocol_version": config["protocol_version"],
        "run_id": config["run_id"],
        "created_at": config["created_at"],
        "base_short_sha": config["base_short_sha"],
        "branch": config["branch"],
        "output": config["output"],
        "groups": groups,
        "failures": failures,
        "warmup": {
            "per_group": config["measurement"]["warmup_per_group"],
            "total": sum(len(warmup_records[group]) for group in GROUPS),
            "included_in_stats": False,
            "groups": warmup_groups,
            "failures": warmup_failures,
        },
        "quantile_algorithm": QUANTILE_ALGORITHM,
        "measurement": config["measurement"],
        "environment": config["environment"],
        "reproduce_parameters": config["reproduce_parameters"],
        "reproduce_command": config["reproduce_command"],
        "comparability": COMPARABILITY_NOTE,
    }


def _fmt(value: object) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.2f}"
    return str(value)


def build_report_md(config: dict, metrics: dict) -> str:
    created = datetime.fromisoformat(config["created_at"]).astimezone(
        timezone(timedelta(hours=8))
    )
    lines = [
        f"# {config['run_id']} 失败场景性能验证（断网合成）",
        "",
        f"日期：{created.date().isoformat()}（Asia/Shanghai）",
        f"分支：`{config['branch']}`",
        f"基准短 SHA：`{config['base_short_sha']}`（完整 40 位 SHA 见最终回执）",
        f"固定口径版本：`{config['protocol_version']}`；运行标识：`{config['run_id']}`；"
        f"输出目录：`{config['output']}`（外部路径不记录目录名）。",
        "范围：新增离线失败场景计时脚本、专项测试、脱敏归档与交接；未修改产品代码、依赖、锁文件、种子或历史归档。断网合成，未触碰 holdout。",
        "旧档案（" + "、".join(f"`{name}`" for name in config["legacy_archives_read_only"]) + "）"
        "仅只读保留，脚本拒绝写入旧目录及其子目录、等价路径、非空目标。",
        "",
        "## 测量口径",
        "",
        f"- 时钟：`{config['measurement']['clock']}`。起点为调用 `SessionService.start` 之前，终点为调用返回之后。",
        "- 三组：`normal`（正常完成）、`transient`（库存超时重试成功，`retries=1`）、`permanent`（库存永久失败，部分报告，`missing_tools=['inventory_status']`）。",
        "- 复用 EA-040 合成 `overview` 任务与确定性 planner/tool 替身，经真实 `SessionService` → `CoordinatedRun` LangGraph 节点 → `InMemorySaver` 检查点；未修改 `src/`。",
        "- 预热单列且不计入统计；正式测量按轮转平衡顺序交错执行，每轮三组各一次，并轮换起始组。",
        "- 固定每组尝试次数；失败与排除保留在逐次样本与汇总分母中，不静默剔除。",
        "- P50 使用 `statistics.median`（偶数取中间两值均值）；P95 使用最近秩 `sorted[ceil(0.95 * n) - 1]`；均四舍五入到 2 位小数。逐次样本毫秒保留 3 位小数。",
        "- 不设任何机器相关耗时阈值；不宣称优化收益；本归档不用于推断真实浏览器、网络、数据库、模型或线上瓶颈。",
        "",
        "## 有效样本汇总",
        "",
        "| 组别 | 标签 | 尝试 | n（有效） | 排除 | 失败率 | P50 ms | P95 ms | 质量通过 | 重试率 | 状态分布 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for group in GROUPS:
        row = metrics["groups"][group]
        total = row["timings"]["total_ms"]
        statuses = "; ".join(
            f"{key}:{value}" for key, value in sorted(row["status_counts"].items())
        ) or "—"
        lines.append(
            f"| {group} | {row['label']} | {row['attempted']} | {row['n']} | "
            f"{row['excluded']} | {_fmt(row['measurement_failure_rate'])} | "
            f"{_fmt(total['p50'])} | {_fmt(total['p95'])} | "
            f"{row['quality']['passed']}/{row['quality']['total']} | "
            f"{_fmt(row['retry_rate'])} | {statuses} |"
        )
    lines.extend([
        "",
        "## 分段耗时（有效样本）",
        "",
        "| 组别 | 总墙钟 P50/P95 | plan P50/P95 | tool P50/P95 | retry_wait P50/P95 | report P50/P95 | remainder P50/P95 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for group in GROUPS:
        row = metrics["groups"][group]["timings"]
        def pair(key: str) -> str:
            stat = row.get(key) or {}
            return f"{_fmt(stat.get('p50'))} / {_fmt(stat.get('p95'))}"
        lines.append(
            f"| {group} | {pair('total_ms')} | {pair('plan_ms')} | {pair('tool_ms')} | "
            f"{pair('retry_wait_ms')} | {pair('report_ms')} | {pair('remainder_ms')} |"
        )
    lines.extend([
        "",
        "## 预热（不计入有效统计）",
        "",
        "| 组别 | 尝试 | n（有效） | 排除 |",
        "| --- | ---: | ---: | ---: |",
    ])
    for group in GROUPS:
        row = metrics["warmup"]["groups"][group]
        lines.append(
            f"| {group} | {row['attempted']} | {row['n']} | {row['excluded']} |"
        )
    lines.extend([
        "",
        "## 失败与排除",
        "",
    ])
    if metrics["failures"]:
        for failure in metrics["failures"]:
            lines.append(
                f"- 有效测量失败：`{failure['group']}` 第 {failure['sample']} 次：`{failure['reason']}`"
            )
    else:
        lines.append("- 有效测量阶段失败/排除：0 条。")
    if metrics["warmup"]["failures"]:
        for failure in metrics["warmup"]["failures"]:
            lines.append(
                f"- 预热失败：`{failure['group']}` 第 {failure['sample']} 次：`{failure['reason']}`"
            )
    else:
        lines.append("- 预热阶段失败/排除：0 条。")
    lines.extend([
        "",
        "## 环境与复现",
        "",
        f"- 环境：CPython {config['environment']['python']}，LangGraph {config['environment']['langgraph']}，"
        f"pytest {config['environment']['pytest']}，`{config['environment']['platform']}`。",
        "- 断网：`network=false`；无浏览器、无真实数据库、无模型、无外部服务；使用进程内确定性替身与固定合成报告。",
        "",
        "```sh",
        config["environment"]["install"],
        config["reproduce_command"],
        "```",
        "",
        "逐次样本见 [`samples.jsonl`](samples.jsonl)，预热样本见 [`warmup.jsonl`](warmup.jsonl)，机器可读汇总见 [`metrics.json`](metrics.json)，配置见 [`config.json`](config.json)。",
        "",
        "## 可比性与边界",
        "",
        f"- {COMPARABILITY_NOTE}",
        "- 仅验证断网合成替身上的计时与质量契约；不代表真实模型、数据库、库存服务、网络、权限隔离或线上延迟。",
        "- 同版双 job、runner 推送后的完整候选 SHA、初审与固定 SHA 终审由后续流程核实。",
    ])
    return "\n".join(lines) + "\n"


def write_archive(
    output: Path,
    *,
    config: dict,
    metrics: dict,
    records: dict[str, list[dict]],
    warmup_records: dict[str, list[dict]],
) -> None:
    with _exclusive_output_dir(output) as target:
        (target / "config.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        (target / "metrics.json").write_text(
            json.dumps(metrics, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        samples = sorted(
            (record for group in GROUPS for record in records[group]),
            key=lambda record: (record.get("round", 0), record.get("order_position", 0)),
        )
        warmups = sorted(
            (record for group in GROUPS for record in warmup_records[group]),
            key=lambda record: (record.get("warmup", 0), record.get("order_position", 0)),
        )
        (target / "samples.jsonl").write_text(
            "".join(
                json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
                for record in samples
            ),
            encoding="utf-8",
        )
        (target / "warmup.jsonl").write_text(
            "".join(
                json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
                for record in warmups
            ),
            encoding="utf-8",
        )
        (target / "report.md").write_text(
            build_report_md(config, metrics), encoding="utf-8"
        )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--samples", type=int, default=DEFAULT_SAMPLES)
    parser.add_argument("--warmup", type=int, default=DEFAULT_WARMUP)
    args = parser.parse_args(argv)
    if args.samples < MIN_SAMPLES:
        parser.error(f"--samples must be at least {MIN_SAMPLES}")
    if args.warmup < 0:
        parser.error("--warmup must be non-negative")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    allocated_default = args.output is None
    if allocated_default:
        run_id, output = allocate_default_output()
    else:
        output = args.output if args.output.is_absolute() else ROOT / args.output
        try:
            validate_output_dir(output)
        except ArchiveConflictError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        run_id = new_run_id()
    try:
        records, warmup_records = run_measurement(args.samples, args.warmup)
        config = build_config(
            samples=args.samples,
            warmup=args.warmup,
            run_id=run_id,
            output=output,
        )
        metrics = build_metrics(config, records, warmup_records)
        write_archive(
            output,
            config=config,
            metrics=metrics,
            records=records,
            warmup_records=warmup_records,
        )
    except ArchiveConflictError as error:
        if allocated_default:
            try:
                output.rmdir()
            except OSError:
                pass
        print(f"error: {error}", file=sys.stderr)
        return 2
    except Exception:
        if allocated_default:
            try:
                output.rmdir()
            except OSError:
                pass
        raise
    for group in GROUPS:
        row = metrics["groups"][group]
        total = row["timings"]["total_ms"]
        print(
            f"{group}: n={row['n']} attempted={row['attempted']} "
            f"total_p50={total['p50']} total_p95={total['p95']} "
            f"quality={row['quality']['passed']}/{row['quality']['total']}"
        )
    return 0 if not metrics["failures"] and not metrics["warmup"]["failures"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
