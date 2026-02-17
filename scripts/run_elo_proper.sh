#!/usr/bin/env bash
set -euo pipefail

# Longer run for a more stable Elo estimate.
# You can export OPENINGS_FILE=/path/to/openings.epd to diversify starts.
OPENINGS_ARGS=()
if [[ -n "${OPENINGS_FILE:-}" ]]; then
  OPENINGS_ARGS+=(--openings-file "$OPENINGS_FILE" --openings-format epd --openings-order random --openings-ply 16)
fi

python3 scripts/estimate_elo.py \
  --run-id proper-$(date +%Y%m%d-%H%M%S) \
  --games-per-opponent 80 \
  --move-time 0.40 \
  --concurrency 1 \
  --search-depth 1 \
  --move-jitter 0 \
  --opponent sf1200:1200 \
  --opponent sf1350:1350 \
  --opponent sf1500:1500 \
  --opponent sf1650:1650 \
  --out-dir results/proper \
  "${OPENINGS_ARGS[@]}"
