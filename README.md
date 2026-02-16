# LaTeX Chess Engine + Elo Evaluation

This project builds a chess engine whose move-selection logic is written in TeX/Lua (`engine/latex_move_picker.lua`) and exposed as a UCI engine (`engine/latex_uci_engine.py`).

## What is implemented

- `engine/latex_move_picker.tex`: TeX launcher that executes the move picker.
- `engine/latex_move_picker.lua`: chess heuristic scorer (material/captures/center/development/promotion).
- `engine/latex_uci_engine.py`: UCI protocol wrapper (for `cutechess-cli`), with Stockfish-based legality/FEN extraction.
- `scripts/estimate_elo.py`: runs automated matches and estimates Elo from results with 95% confidence intervals.

## Requirements

- `python3`
- `luatex`
- `stockfish`
- `cutechess-cli`

## Quick start

1. UCI smoke test:

```bash
printf 'uci\nisready\nposition startpos\ngo\nquit\n' | python3 engine/latex_uci_engine.py
```

2. Short head-to-head match:

```bash
cutechess-cli \
  -engine name=latex cmd=python3 arg=engine/latex_uci_engine.py \
  -engine name=sf1320 cmd=stockfish option.UCI_LimitStrength=true option.UCI_Elo=1320 \
  -each proto=uci st=0.5 \
  -games 20 -rounds 1 -repeat -concurrency 1 -maxmoves 200
```

3. Elo estimation run:

```bash
python3 scripts/estimate_elo.py --games-per-opponent 40 --out-dir results/run1
```

Default anchors are Stockfish at `1320`, `1450`, and `1600` (`UCI_Elo` mode).

## Elo method

- For each opponent, the script computes:
  - score fraction = `(wins + 0.5 * draws) / games`
  - Elo difference from logistic expectation
  - 95% confidence interval (normal approximation with continuity correction)
- It then combines per-opponent Elo estimates using inverse-variance weighting.

Outputs:

- PGN files (`results/.../*.pgn`)
- raw cutechess logs (`results/.../*.log`)
- JSON summary (`results/.../*_elo_summary.json`)

## Tuning strength

Edit `engine/latex_move_picker.lua` to change the evaluation policy:

- capture weights
- center/development bonuses
- opening penalties/bonuses
- random jitter

You can also change runtime parameters:

- `--move-jitter` and `--random-seed` in `engine/latex_uci_engine.py`
- match setup in `scripts/estimate_elo.py` (`--move-time`, opponents, number of games)
