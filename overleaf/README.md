# Overleaf Play Template (Pure LaTeX Engine)

This folder gives a compile-based way to play against the LaTeX macro engine in Overleaf.

## Files

- `state.tex`: your editable game state.
- `ask_ai.tex`: compiles the engine and writes:
  - `bestmove.txt` (AI reply in UCI)
  - `position.fen` (board position after your move)
- `play.tex`: renders the board from `position.fen` and shows `bestmove.txt`.

## Setup in Overleaf

Upload:

- this `overleaf/` folder
- `engine/latex_move_picker.tex`

Keep the relative path so `ask_ai.tex` can load `../engine/latex_move_picker.tex`.

## Per-turn workflow

1. Edit `state.tex`:
   - `\def\PlayedMovesCSV{...}`: comma-separated full history in UCI.
   - `\def\MyMove{...}`: your current move in UCI.
   - `\def\SearchDepth{1}` or `\def\SearchDepth{2}`.
2. Compile `ask_ai.tex`.
3. Open `bestmove.txt` or compile `play.tex` to view:
   - board position after your move
   - AI best move
4. Append both moves to `\PlayedMovesCSV`, clear `\MyMove`, repeat.

## Example

```tex
\def\PlayedMovesCSV{e2e4,e7e5,g1f3}
\def\MyMove{d2d4}
\def\SearchDepth{2}
```

After compiling `ask_ai.tex`, you get the AI response for the position after `d2d4`.
