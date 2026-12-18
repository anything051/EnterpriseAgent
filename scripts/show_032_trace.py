"""Inspect persisted 032 multi-agent traces from the command line."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from enterprise_rag.apps.enterprise_agent.orchestration.trace import FileTraceStore, TraceStep


def _print_steps(trace_id: str, steps: list[TraceStep]) -> None:
    print(f"trace_id={trace_id} steps={len(steps)}")
    for step in steps:
        tokens = f"{step.input_tokens}/{step.output_tokens}({step.token_source})"
        print(f"{step.sequence:>2} {step.node:<7} {step.duration_ms:>8.2f}ms tokens={tokens}")
        print(f"   in : {step.input_summary}")
        print(f"   out: {step.output_summary}")
        if step.metadata:
            print(f"   meta: {json.dumps(step.metadata, ensure_ascii=False, sort_keys=True)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=Path("runs/enterprise/032-traces"))
    parser.add_argument("--trace-id", help="Show one trace; omit to list recent traces")
    parser.add_argument("--last", type=int, default=1, help="Show the N most recent traces")
    parser.add_argument("--json", action="store_true", help="Emit raw JSON instead of a table")
    args = parser.parse_args()

    store = FileTraceStore(args.dir)
    if args.trace_id:
        steps = store.load(args.trace_id)
        if not steps:
            print(f"trace not found: {args.trace_id}")
            return 1
        if args.json:
            print(json.dumps([step.model_dump(mode="json") for step in steps], ensure_ascii=False, indent=2))
        else:
            _print_steps(args.trace_id, steps)
        return 0

    traces = store.list_traces()
    if not traces:
        print(f"no traces under {args.dir}")
        return 1
    if args.json:
        print(json.dumps(traces[: max(1, args.last)], ensure_ascii=False, indent=2))
        return 0
    for trace_id in traces[: max(1, args.last)]:
        _print_steps(trace_id, store.load(trace_id))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
