# LaTeX Macro Chess Engine + Elo Evaluation

This project implements a chess engine where the chess logic is written in pure LaTeX `expl3` macros (`engine/latex_move_picker.tex`) and exposed as a UCI engine (`engine/latex_uci_engine.py`).

## What is implemented

- `engine/latex_move_picker.tex`: pure macro chess engine:
  - FEN position setup
  - pseudo-legal move generation
  - legal move filtering with king safety checks
  - move application (castling, en passant, promotion, clocks, side to move)
  - attack detection
  - static evaluation (material + positional bonuses)
  - search depth 1 or 2 (one-ply eval or two-ply minimax)
- `engine/latex_uci_engine.py`: UCI wrapper that runs `pdflatex` per move and reads `bestmove.txt`.
- `scripts/estimate_elo.py`: automated cutechess matches and Elo estimation with 95% confidence intervals.

## Requirements

- `python3`
- `pdflatex` (or compatible LaTeX binary, configurable with `--tex-bin`)
- `stockfish` (as opponent for testing/Elo anchoring)
- `cutechess-cli`

## Quick start

1. UCI smoke test:

```bash
printf 'uci\nisready\nposition startpos\ngo\nquit\n' | python3 engine/latex_uci_engine.py
```

2. Short legality/match check:

```bash
cutechess-cli \
  -engine name=latex cmd=python3 arg=engine/latex_uci_engine.py \
  -engine name=sf1320 cmd=stockfish option.UCI_LimitStrength=true option.UCI_Elo=1320 \
  -each proto=uci st=0.5 \
  -games 2 -rounds 1 -repeat -concurrency 1 -maxmoves 80
```

3. Elo estimation run:

```bash
python3 scripts/estimate_elo.py --games-per-opponent 40 --out-dir results/run1
```

Check-response legality audit:

```bash
python3 scripts/verify_check_legality.py --games 10 --plies 30
```

Default anchor opponents are Stockfish `UCI_Elo` levels `1200`, `1350`, `1500`, and `1650`.

Convenience launchers:

```bash
# Fast smoke estimate
./scripts/run_elo_quick.sh

# Longer estimate
./scripts/run_elo_proper.sh

# Strongest practical settings (slow)
./scripts/run_elo_best.sh
```

`scripts/estimate_elo.py` now parses PGN game results directly (not only cutechess stdout)
and writes:

- `<run_id>_elo_summary.json` with full config + match details
- `<run_id>_elo_matches.csv` with per-opponent rows

It reports two global Elo aggregates:

- inverse-variance weighted mean of per-anchor estimates
- MLE fit across all anchors using logistic Elo likelihood

## Overleaf play loop

Use the ready template in `overleaf/`:

1. Upload `overleaf/` and `engine/latex_move_picker.tex` to Overleaf (preserve paths).
2. Open `overleaf/single_file.tex`.
3. Edit `MyMovesCSV` (your moves only), `SearchDepth`, and optional randomness knobs `MoveJitter`/`RandomSeed`.
4. Compile `overleaf/single_file.tex` to both run the engine and render the board/AI move.
5. AI moves are auto-maintained in `ai_moves.csv` (no manual AI move appending).

Alternative split-file mode (`state.tex` + `ask_ai.tex` + `play.tex`) is still available.

## Elo method

- For each opponent:
  - score fraction = `(wins + 0.5 * draws) / games`
  - Elo difference from logistic expectation
  - 95% confidence interval (continuity-corrected normal approximation)
- Aggregate estimates:
  - inverse-variance weighted average of per-opponent estimates
  - logistic MLE fit across all anchor matchups

Outputs:

- PGN files: `results/.../*.pgn`
- raw cutechess logs: `results/.../*.log`
- JSON summary: `results/.../*_elo_summary.json`
- CSV summary: `results/.../*_elo_matches.csv`

## Tuning strength

Edit `engine/latex_move_picker.tex` to tune evaluation/search behavior:

- material piece values
- positional/center bonuses
- search policy and depth limit

Runtime knobs:

- UCI option `SearchDepth` (1 or 2)
- UCI option `MoveJitter` (0..500) for controlled randomness
- UCI option `RandomSeed` (0 for auto, fixed value for reproducibility)
- UCI option `MinMoveTimeForDepth2` (milliseconds): auto-reduces to depth 1 in short controls
- wrapper options: `--tex-bin`, `--latex-timeout`, `--search-depth`, `--move-jitter`, `--random-seed`, `--min-movetime-depth2-ms`
- match setup in `scripts/estimate_elo.py` (`--move-time`, `--time-margin-ms`, opponents, games, openings, seeds, resume)

Best-strength recommendation (slow):

- `SearchDepth=2`
- `--move-time 12.0` or higher
- `--time-margin-ms 1500` or higher
- `--min-movetime-depth2-ms 10500` (or lower if your machine is faster)
- `--latex-timeout 30` or higher
- `MoveJitter=0` for reproducible Elo runs
