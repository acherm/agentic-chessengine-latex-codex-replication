# Overleaf Play Template (Pure LaTeX Engine)

This folder gives compile-based ways to play against the LaTeX macro engine in Overleaf.

## Files

- `single_file.tex`: easiest mode. Edit this file only and compile it.
- `state.tex`: your editable game state.
- `ask_ai.tex`: compiles the engine and writes:
  - `bestmove.txt` (AI reply in UCI)
  - `position.fen` (board position after your move)
- `play.tex`: renders the board from `position.fen` and shows `bestmove.txt`.

## Setup in Overleaf

Upload:

- this `overleaf/` folder
- `engine/latex_move_picker.tex`

Keep the relative path so the templates can load `../engine/latex_move_picker.tex`.

## Recommended workflow (single file)

1. Open `single_file.tex`.
2. Edit:
   - `\def\MyMovesCSV{...}`: your move history only (comma-separated UCI).
   - `\def\SearchDepth{1}` or `\def\SearchDepth{2}`.
   - `\def\MoveJitter{...}` (0 for deterministic, 8-20 for varied play).
   - `\def\RandomSeed{...}` (0 auto-seed, fixed int for reproducible games).
3. Compile `single_file.tex`.
4. Read the AI move shown in the PDF (also written to `bestmove.txt`).
5. The template auto-appends AI moves into `ai_moves.csv`.
6. Append only your next move to `\MyMovesCSV`, then compile again.

The PDF also lists the full move history (both human and AI moves).

## Overleaf timeout tips

- Keep `\def\SearchDepth{1}` on Overleaf (depth 2 can be slow).
- Keep `\def\MoveJitter{8}` to `\def\MoveJitter{20}` for lightweight variety.
- Add only one new human move per compile.
- If you edited old moves, delete `ai_moves.csv` once, then recompile.

## Alternative workflow (split files)

1. Edit `state.tex`.
2. Compile `ask_ai.tex`.
3. Compile `play.tex` to render the board and AI move.

## Example

```tex
\def\MyMovesCSV{e2e4,g1f3,d2d4}
\def\SearchDepth{2}
\def\MoveJitter{12}
\def\RandomSeed{0}
```

After compiling `single_file.tex`, the AI response for the newest human move is computed and persisted.
