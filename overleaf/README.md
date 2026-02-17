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
   - `\def\PlayedMovesCSV{...}`: comma-separated full history in UCI.
   - `\def\MyMove{...}`: your current move in UCI.
   - `\def\SearchDepth{1}` or `\def\SearchDepth{2}`.
3. Compile `single_file.tex`.
4. Read the AI move shown in the PDF (and also in `bestmove.txt`).
5. Append both moves to `\PlayedMovesCSV`, set next `\MyMove`, repeat.

## Alternative workflow (split files)

1. Edit `state.tex`.
2. Compile `ask_ai.tex`.
3. Compile `play.tex` to render the board and AI move.

## Example

```tex
\def\PlayedMovesCSV{e2e4,e7e5,g1f3}
\def\MyMove{d2d4}
\def\SearchDepth{2}
```

After compiling `single_file.tex`, you get the AI response for the position after `d2d4`.
