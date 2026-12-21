#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 4 ]]; then
  echo "Usage: $0 <urls-file> <metric-prefix> <result-file> <metrics-file>" >&2
  exit 2
fi

urls_file=$1
metric_prefix=$2
result_file=$3
metrics_file=$4

siege --file "$urls_file" -b -c 1 -r 100 --json-output 2>&1 |
  jq --exit-status -c '
    if (.transactions <= 0 or .failed_transactions != 0) then
      error("benchmark did not complete successfully")
    else
      {
        elapsed_time,
        data_transferred,
        response_time: (.elapsed_time / .transactions),
        longest_transaction
      }
    end
  ' > "$result_file"

jq --exit-status -c --arg prefix "$metric_prefix" '
  [
    {name: ($prefix + " elapsed_time"), unit: "s", value: .elapsed_time},
    {name: ($prefix + " data_transferred"), unit: "Megabytes", value: .data_transferred},
    {name: ($prefix + " response_time"), unit: "s", value: .response_time},
    {name: ($prefix + " longest_transaction"), unit: "s", value: .longest_transaction}
  ][]
' "$result_file" >> "$metrics_file"
