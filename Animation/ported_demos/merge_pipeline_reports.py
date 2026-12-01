"""Merge benchmark reports produced in different virtual environments into one comparison.

Taichi runs in `.venv-taichi` (Python 3.11) and Julia in `.venv-julia` (Python 3.14), so absolute times are not
comparable across reports. Every report must contain a `python` baseline mode; each backend is compared with the
baseline measured in its own report and the speedups are what gets put side by side.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

BASELINE_MODE = "python"
STAGE_NAMES = (
    "scene_collection", "projection_clipping", "broad_phase", "exact_tests",
    "topological_ordering", "line_occlusion", "node_creation",
)


def p95_total_ms(workload: dict) -> float:
    """Nearest-rank 95th percentile of the full-rebuild samples; with few samples this is close to the maximum."""
    values = sorted(sample["total_rebuild"] for sample in workload["raw_samples_ns"])
    return values[max(1, math.ceil(0.95 * len(values))) - 1] / 1e6


def mode_label(row: dict) -> str:
    return f"{row['mode']} (Julia {row['julia_version']})" if row.get("julia_version") else row["mode"]


def load_report(path: Path) -> dict:
    report = json.loads(path.read_text(encoding="utf-8"))
    if report.get("schema_version") != 1 or report.get("timing_unit") != "nanoseconds":
        raise ValueError(f"{path}: unsupported report schema or timing unit")
    if BASELINE_MODE not in report["modes"]:
        raise ValueError(f"{path}: no '{BASELINE_MODE}' baseline mode, so it cannot be compared")
    return report


def merge_reports(paths: list[Path]) -> dict:
    reports = [(path, load_report(path)) for path in paths]
    environments = []
    rows = []
    notes = []
    for path, report in reports:
        environments.append({
            "report": path.name,
            "python_version": report["python_version"],
            "executable": report["executable"],
            "repository_revision": report["repository_revision"],
            "worktree_dirty": report["worktree_dirty"],
            "package_versions": report.get("package_versions", {}),
            "samples": report["samples"],
            "warmups": report["warmups"],
            "logical_cpus": report["logical_cpus"],
            "platform": report["platform"],
        })
        baseline = report["modes"][BASELINE_MODE]["workloads"]
        for mode_name, mode in report["modes"].items():
            if mode_name == BASELINE_MODE:
                continue
            for workload_name, workload in mode["workloads"].items():
                base = baseline.get(workload_name)
                if base is None:
                    notes.append(f"{path.name}: {mode_name}/{workload_name} has no baseline workload; skipped")
                    continue
                base_ms = base["median_stage_ms"]["total_rebuild"]
                mode_ms = workload["median_stage_ms"]["total_rebuild"]
                rows.append({
                    "workload": workload_name,
                    "report": path.name,
                    "python_version": report["python_version"],
                    "mode": mode_name,
                    "julia_version": mode.get("julia_version"),
                    "threads": mode.get("threads"),
                    "baseline_total_ms": base_ms,
                    "total_ms": mode_ms,
                    "baseline_p95_ms": p95_total_ms(base),
                    "p95_ms": p95_total_ms(workload),
                    "speedup_vs_own_baseline": base_ms / mode_ms if mode_ms > 0 else None,
                    "baseline_samples": len(base["raw_samples_ns"]),
                    "samples": len(workload["raw_samples_ns"]),
                    "parity": workload.get("parity"),
                    "stage_ms": {
                        stage: workload["median_stage_ms"].get(stage, 0.0) for stage in STAGE_NAMES
                    },
                    "baseline_stage_ms": {
                        stage: base["median_stage_ms"].get(stage, 0.0) for stage in STAGE_NAMES
                    },
                    "bridge_ms": workload.get("julia_bridge_median_ms"),
                    "runtime_initialization_ms": mode.get("runtime_initialization_ns", 0) / 1e6,
                    "first_use_ms": mode.get("first_use_ns", 0) / 1e6,
                })
    return {
        "schema_version": 1,
        "kind": "merged_pipeline_comparison",
        "source_reports": [str(path) for path in paths],
        "environments": environments,
        "notes": notes,
        "rows": rows,
    }


def render_markdown(merged: dict) -> str:
    lines = [
        "# Merged pipeline comparison",
        "",
        "Each backend is compared with the Python baseline measured in its own report (own virtual environment, "
        "own interpreter). Compare the **speedup** column across backends; the absolute baselines differ between "
        "interpreter versions.",
        "",
        "## Environments",
        "",
        "| Report | Python | Packages | Revision | Samples/warmups |",
        "|---|---|---|---|---|",
    ]
    for environment in merged["environments"]:
        packages = ", ".join(f"{name} {version}" for name, version in sorted(environment["package_versions"].items()))
        revision = environment["repository_revision"][:9] + (" (dirty)" if environment["worktree_dirty"] else "")
        lines.append(
            f"| {environment['report']} | {environment['python_version']} | {packages or 'n/a'} | {revision} | "
            f"{environment['samples']}/{environment['warmups']} |"
        )
    workloads = list(dict.fromkeys(row["workload"] for row in merged["rows"]))
    for workload in workloads:
        lines += [
            "",
            f"## {workload}",
            "",
            "| Backend mode | Python | Own Python baseline (ms) | Backend (ms) | Speedup vs own baseline "
            "| Baseline P95 (ms) | Backend P95 (ms) | Parity |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for row in sorted(
            (item for item in merged["rows"] if item["workload"] == workload),
            key=lambda item: (item["report"], item["mode"]),
        ):
            speedup = row["speedup_vs_own_baseline"]
            lines.append(
                f"| {mode_label(row)} | {row['python_version']} | {row['baseline_total_ms']:.2f} | "
                f"{row['total_ms']:.2f} | {'n/a' if speedup is None else f'{speedup:.2f}x'} | "
                f"{row['baseline_p95_ms']:.2f} | {row['p95_ms']:.2f} | {row['parity']} |"
            )
    cold = {
        (row["report"], mode_label(row)): (row["runtime_initialization_ms"], row["first_use_ms"])
        for row in merged["rows"] if row["runtime_initialization_ms"] or row["first_use_ms"]
    }
    if cold:
        lines += [
            "", "## Cold start (paid once per process, not per frame)", "",
            "| Report | Mode | Runtime init (ms) | First call incl. JIT (ms) |", "|---|---|---|---|",
        ]
        for (report, mode), (init_ms, first_ms) in sorted(cold.items()):
            lines.append(f"| {report} | {mode} | {init_ms:.0f} | {first_ms:.0f} |")
    bridge_rows = [row for row in merged["rows"] if row["bridge_ms"]]
    if bridge_rows:
        lines += [
            "", "## Julia bridge cost (median per frame)", "",
            "| Workload | Mode | Pack (ms) | Julia pipeline (ms) | Unpack (ms) |", "|---|---|---|---|---|",
        ]
        for row in sorted(bridge_rows, key=lambda item: (item["workload"], item["report"], item["mode"])):
            bridge = row["bridge_ms"]
            lines.append(
                f"| {row['workload']} | {mode_label(row)} | {bridge['pack']:.2f} | "
                f"{bridge['julia_pipeline']:.2f} | {bridge['unpack']:.2f} |"
            )
    if merged["notes"]:
        lines += ["", "## Notes", ""] + [f"- {note}" for note in merged["notes"]]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", action="append", type=Path, required=True,
                        help="a benchmark JSON report; repeat for reports from other virtual environments")
    parser.add_argument("--output", type=Path, help="write the merged JSON here (must not exist)")
    parser.add_argument("--markdown", type=Path, help="write the markdown summary here (must not exist)")
    args = parser.parse_args(argv)
    for target in (args.output, args.markdown):
        if target is not None and target.exists():
            parser.error(f"output already exists: {target}")
    try:
        merged = merge_reports(args.report)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    markdown = render_markdown(merged)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(merged, indent=2), encoding="utf-8")
    if args.markdown is not None:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(markdown, encoding="utf-8")
    sys.stdout.write(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
