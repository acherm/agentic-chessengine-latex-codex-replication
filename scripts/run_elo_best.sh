#!/usr/bin/env bash
set -euo pipefail

# Strongest practical setup for this pure-LaTeX engine.
# Depth 2 is enabled, with enough per-move time to avoid clock forfeits.
python3 scripts/estimate_elo.py \
  --run-id best-$(date +%Y%m%d-%H%M%S) \
  --games-per-opponent 24 \
  --move-time 12.0 \
  --time-margin-ms 1500 \
  --latex-timeout 30 \
  --search-depth 2 \
  --min-movetime-depth2-ms 10500 \
  --move-jitter 0 \
  --engine-random-seed 1 \
  --concurrency 1 \
  --max-moves 120 \
  --opponent sf1200:1200 \
  --opponent sf1350:1350 \
  --opponent sf1500:1500 \
  --out-dir results/best
