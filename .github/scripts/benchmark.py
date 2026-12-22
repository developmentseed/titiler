#!/usr/bin/env python3
"""Run Siege benchmarks and compare paired metrics."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import Any

MATRICES = ("WebMercator", "WGS1984Quad")
METRICS = {
    "elapsed_time": "s",
    "data_transferred": "Megabytes",
    "response_time": "s",
    "longest_transaction": "s",
}
TABLE_UNITS = {**METRICS, "data_transferred": "MB"}


def parse_args() -> argparse.Namespace:
    """Parse the benchmark command and its arguments."""
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run")
    run.add_argument("urls_file", type=Path)
    run.add_argument("metric_prefix")
    run.add_argument("metrics_file", type=Path)

    compare = commands.add_parser("compare")
    compare.add_argument("metrics_file", type=Path)
    return parser.parse_args()


def run_benchmark(urls_file: Path, metric_prefix: str, metrics_file: Path) -> None:
    """Run a Siege benchmark and append its metrics to a JSONL file."""
    command = [
        "siege",
        "--file",
        str(urls_file),
        "-b",
        "-c",
        "1",
        "-r",
        "100",
        "--json-output",
    ]
    completed = subprocess.run(
        command,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if completed.returncode != 0:
        raise SystemExit(
            f"siege failed with exit status {completed.returncode}: {completed.stdout.strip()}"
        )

    try:
        result = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"could not parse siege output: {exc}") from exc

    try:
        transactions = int(result["transactions"])
        failed_transactions = int(result["failed_transactions"])
    except (KeyError, TypeError, ValueError) as exc:
        raise SystemExit(f"unexpected siege result: {exc}") from exc

    if transactions <= 0 or failed_transactions != 0:
        raise SystemExit("benchmark did not complete successfully")

    try:
        elapsed_time = float(result["elapsed_time"])
        values = {
            "elapsed_time": elapsed_time,
            "data_transferred": float(result["data_transferred"]),
            "response_time": round(elapsed_time / transactions, 6),
            "longest_transaction": float(result["longest_transaction"]),
        }
    except (KeyError, TypeError, ValueError) as exc:
        raise SystemExit(f"unexpected siege result: {exc}") from exc

    with metrics_file.open("a", encoding="utf-8") as metrics:
        for name, unit in METRICS.items():
            record = {
                "name": f"{metric_prefix} {name}",
                "unit": unit,
                "value": values[name],
            }
            metrics.write(json.dumps(record, separators=(",", ":")) + "\n")


def load_metrics(metrics_file: Path) -> dict[str, Any]:
    """Load metric values keyed by their names."""
    metrics: dict[str, Any] = {}
    with metrics_file.open(encoding="utf-8") as file:
        for line in file:
            if not line.strip():
                continue
            try:
                record = json.loads(line)
                metrics[record["name"]] = record["value"]
            except (json.JSONDecodeError, KeyError) as exc:
                raise SystemExit(
                    f"invalid metrics entry in {metrics_file}: {exc}"
                ) from exc
    return metrics


def metric_value(metrics: dict[str, Any], metric_name: str) -> Any:
    """Return one metric value or fail when it is missing."""
    try:
        return metrics[metric_name]
    except KeyError as exc:
        raise SystemExit(f"missing metric: {metric_name}") from exc


def format_ratio(baseline: float, candidate: float) -> str:
    """Format a candidate-to-baseline ratio for the Markdown table."""
    if baseline == 0:
        return "n/a"
    ratio = round(candidate / baseline * 1000) / 1000
    return f"{ratio:.3f}".rstrip("0").rstrip(".") + "x"


def compare_metrics(metrics_file: Path) -> None:
    """Print the paired benchmark comparison as a Markdown table."""
    metrics = load_metrics(metrics_file)
    print("| Metric | Baseline | Candidate | Candidate / baseline |")
    print("| --- | ---: | ---: | ---: |")
    for matrix in MATRICES:
        for metric in METRICS:
            baseline = metric_value(metrics, f"baseline {matrix} {metric}")
            candidate = metric_value(metrics, f"candidate {matrix} {metric}")
            print(
                f"| {matrix} {metric} | {baseline} {TABLE_UNITS[metric]} "
                f"| {candidate} {TABLE_UNITS[metric]} "
                f"| {format_ratio(baseline, candidate)} |"
            )


def main() -> None:
    """Dispatch the selected benchmark command."""
    args = parse_args()
    if args.command == "run":
        run_benchmark(args.urls_file, args.metric_prefix, args.metrics_file)
    else:
        compare_metrics(args.metrics_file)


if __name__ == "__main__":
    main()
