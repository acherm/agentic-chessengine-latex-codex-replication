#!/usr/bin/env bash
set -euo pipefail

# Fast smoke benchmark (few games, quick feedback).
python3 scripts/estimate_elo.py \
  --run-id quick-$(date +%Y%m%d-%H%M%S) \
  --games-per-opponent 8 \
  --move-time 1.00 \
  --time-margin-ms 1000 \
  --concurrency 1 \
  --search-depth 1 \
  --move-jitter 0 \
  --out-dir results/quick
