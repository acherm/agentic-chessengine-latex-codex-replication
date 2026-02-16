#!/usr/bin/env python3
"""UCI wrapper for a LaTeX-based move selector."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path


PERFT_MOVE_RE = re.compile(r"^([a-h][1-8][a-h][1-8][qrbn]?):\s+\d+")


class StockfishHelper:
    def __init__(self, binary: str) -> None:
        self.binary = binary
        self.proc = subprocess.Popen(
            [self.binary],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        self._send("uci")
        self._read_until(lambda line: line == "uciok")
        self._send("setoption name Threads value 1")
        self._send("setoption name Hash value 16")
        self._send("isready")
        self._read_until(lambda line: line == "readyok")

    def _send(self, command: str) -> None:
        if self.proc.stdin is None:
            raise RuntimeError("Stockfish stdin is unavailable")
        self.proc.stdin.write(command + "\n")
        self.proc.stdin.flush()

    def _read_until(self, stop_condition, max_lines: int = 200000) -> list[str]:
        if self.proc.stdout is None:
            raise RuntimeError("Stockfish stdout is unavailable")
        lines: list[str] = []
        for _ in range(max_lines):
            line = self.proc.stdout.readline()
            if line == "":
                raise RuntimeError("Stockfish terminated unexpectedly")
            line = line.rstrip("\r\n")
            lines.append(line)
            if stop_condition(line):
                return lines
        raise RuntimeError("Stockfish output did not reach the expected marker")

    def query_position(self, position_command: str) -> tuple[str, list[str], bool]:
        self._send(position_command)
        self._send("d")
        debug_lines = self._read_until(lambda line: line.startswith("Checkers:"))

        fen = ""
        in_check = False
        for line in debug_lines:
            if line.startswith("Fen:"):
                fen = line.split(":", 1)[1].strip()
            elif line.startswith("Checkers:"):
                checkers = line.split(":", 1)[1].strip()
                in_check = bool(checkers)

        self._send("go perft 1")
        perft_lines = self._read_until(lambda line: line.startswith("Nodes searched:"))

        legal_moves: list[str] = []
        for line in perft_lines:
            match = PERFT_MOVE_RE.match(line.strip())
            if match:
                legal_moves.append(match.group(1))

        self._send("isready")
        self._read_until(lambda line: line == "readyok")

        if not fen:
            raise RuntimeError("Failed to parse FEN from Stockfish output")
        return fen, legal_moves, in_check

    def close(self) -> None:
        if self.proc.poll() is None:
            try:
                self._send("quit")
            except Exception:
                pass
            try:
                self.proc.terminate()
            except Exception:
                pass


@dataclass
class LatexPickerConfig:
    tex_bin: str
    latex_program: Path
    lua_program: Path
    texmf_cache_dir: Path
    move_jitter: int
    random_seed: int
    timeout_sec: float


class LatexMovePicker:
    def __init__(self, config: LatexPickerConfig) -> None:
        self.config = config
        self.warmed_up = False

    def _run_latex(self, fen: str, legal_moves: list[str], bestmove_file: Path) -> bool:
        env = os.environ.copy()
        env["FEN"] = fen
        env["LEGAL_MOVES"] = " ".join(legal_moves)
        env["MOVE_JITTER"] = str(self.config.move_jitter)
        env["ENGINE_SEED"] = str(self.config.random_seed)
        env["BESTMOVE_FILE"] = str(bestmove_file)
        env["LATEX_PICKER_LUA"] = str(self.config.lua_program)
        env["TEXMFCACHE"] = str(self.config.texmf_cache_dir)
        env["TEXMFVAR"] = str(self.config.texmf_cache_dir)

        cmd = [
            self.config.tex_bin,
            "-interaction=batchmode",
            "-halt-on-error",
            f"-output-directory={bestmove_file.parent}",
            str(self.config.latex_program),
        ]
        try:
            subprocess.run(
                cmd,
                env=env,
                cwd=bestmove_file.parent,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=self.config.timeout_sec,
                check=False,
            )
            return True
        except subprocess.TimeoutExpired:
            return False

    def warmup(self) -> None:
        if self.warmed_up:
            return
        with tempfile.TemporaryDirectory(prefix="latex-engine-warmup-") as temp_dir:
            temp_path = Path(temp_dir)
            bestmove_file = temp_path / "bestmove.txt"
            self._run_latex(
                "8/8/8/8/8/8/8/8 w - - 0 1",
                ["a1a1"],
                bestmove_file,
            )
        self.warmed_up = True

    def pick_move(self, fen: str, legal_moves: list[str]) -> str:
        if not legal_moves:
            return "0000"

        self.warmup()

        with tempfile.TemporaryDirectory(prefix="latex-engine-") as temp_dir:
            temp_path = Path(temp_dir)
            bestmove_file = temp_path / "bestmove.txt"
            success = self._run_latex(fen, legal_moves, bestmove_file)
            if not success:
                return legal_moves[0]

            if not bestmove_file.exists():
                return legal_moves[0]

            selected = bestmove_file.read_text(encoding="utf-8").strip().splitlines()
            move = selected[0].strip() if selected else ""
            if move in legal_moves:
                return move
            return legal_moves[0]


class LatexUCIEngine:
    def __init__(self, helper: StockfishHelper, picker: LatexMovePicker, engine_name: str) -> None:
        self.helper = helper
        self.picker = picker
        self.engine_name = engine_name
        self.position_command = "position startpos"
        self.random_seed = picker.config.random_seed
        self.move_jitter = picker.config.move_jitter

    def _uci_id(self) -> None:
        print(f"id name {self.engine_name}", flush=True)
        print("id author Codex", flush=True)
        print("option name MoveJitter type spin default 6 min 0 max 200", flush=True)
        print("option name RandomSeed type spin default 1 min 0 max 2147483647", flush=True)
        print("uciok", flush=True)

    def _setoption(self, line: str) -> None:
        # Expected format:
        # setoption name <Name> value <Value>
        tokens = line.split()
        if len(tokens) < 4:
            return
        try:
            name_index = tokens.index("name")
        except ValueError:
            return

        try:
            value_index = tokens.index("value")
            option_name = " ".join(tokens[name_index + 1 : value_index]).strip()
            option_value = " ".join(tokens[value_index + 1 :]).strip()
        except ValueError:
            option_name = " ".join(tokens[name_index + 1 :]).strip()
            option_value = ""

        option_name_lower = option_name.lower()
        if option_name_lower == "movejitter":
            try:
                self.move_jitter = max(0, min(200, int(option_value)))
            except ValueError:
                return
            self.picker.config.move_jitter = self.move_jitter
        elif option_name_lower == "randomseed":
            try:
                self.random_seed = max(0, int(option_value))
            except ValueError:
                return
            self.picker.config.random_seed = self.random_seed

    def _handle_go(self) -> None:
        try:
            fen, legal_moves, in_check = self.helper.query_position(self.position_command)
        except Exception as exc:
            print(f"info string helper_error {exc}", flush=True)
            print("bestmove 0000", flush=True)
            return

        if not legal_moves:
            result = "checkmate_or_mated" if in_check else "stalemate"
            print(f"info string no_legal_moves {result}", flush=True)
            print("bestmove 0000", flush=True)
            return

        bestmove = self.picker.pick_move(fen, legal_moves)
        if bestmove not in legal_moves:
            bestmove = legal_moves[0]
        print(f"info string legal_moves {len(legal_moves)}", flush=True)
        print(f"bestmove {bestmove}", flush=True)

    def run(self) -> None:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue

            if line == "uci":
                self._uci_id()
            elif line == "isready":
                self.picker.warmup()
                print("readyok", flush=True)
            elif line.startswith("setoption "):
                self._setoption(line)
            elif line == "ucinewgame":
                self.position_command = "position startpos"
            elif line.startswith("position "):
                self.position_command = line
            elif line.startswith("go"):
                self._handle_go()
            elif line == "stop":
                # Search is synchronous and short, so there is no ongoing computation to stop.
                continue
            elif line == "quit":
                break


def parse_args() -> argparse.Namespace:
    default_root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="UCI wrapper around a LaTeX move selector.")
    parser.add_argument("--stockfish", default=os.getenv("STOCKFISH_PATH", "stockfish"))
    parser.add_argument("--tex-bin", default=os.getenv("TEX_BIN", "luatex"))
    parser.add_argument(
        "--latex-program",
        type=Path,
        default=default_root / "latex_move_picker.tex",
    )
    parser.add_argument(
        "--lua-program",
        type=Path,
        default=default_root / "latex_move_picker.lua",
    )
    parser.add_argument(
        "--texmf-cache",
        type=Path,
        default=default_root.parent / ".texmf-cache",
    )
    parser.add_argument("--name", default="LaTeXPicker")
    parser.add_argument("--move-jitter", type=int, default=6)
    parser.add_argument("--random-seed", type=int, default=int(time.time()) & 0x7FFFFFFF)
    parser.add_argument("--latex-timeout", type=float, default=4.0)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    latex_program = args.latex_program.resolve()
    if not latex_program.exists():
        print(f"fatal: missing LaTeX program at {latex_program}", file=sys.stderr)
        return 2
    lua_program = args.lua_program.resolve()
    if not lua_program.exists():
        print(f"fatal: missing Lua move picker at {lua_program}", file=sys.stderr)
        return 2
    texmf_cache = args.texmf_cache.resolve()
    texmf_cache.mkdir(parents=True, exist_ok=True)

    config = LatexPickerConfig(
        tex_bin=args.tex_bin,
        latex_program=latex_program,
        lua_program=lua_program,
        texmf_cache_dir=texmf_cache,
        move_jitter=max(0, min(200, args.move_jitter)),
        random_seed=max(0, args.random_seed),
        timeout_sec=max(0.5, args.latex_timeout),
    )

    helper = StockfishHelper(args.stockfish)
    picker = LatexMovePicker(config)
    engine = LatexUCIEngine(helper=helper, picker=picker, engine_name=args.name)

    try:
        engine.run()
    finally:
        helper.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
