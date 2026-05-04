#!/usr/bin/env python3
"""UCI wrapper for a pure TeX-macro chess engine."""

from __future__ import annotations

import argparse
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path


MOVE_RE = re.compile(r"^[a-h][1-8][a-h][1-8][qrbn]?$")


@dataclass
class LatexPickerConfig:
    tex_bin: str
    latex_program: Path
    timeout_sec: float
    search_depth: int
    move_jitter: int
    random_seed: int
    min_movetime_depth2_ms: int


class LatexMovePicker:
    def __init__(self, config: LatexPickerConfig) -> None:
        self.config = config
        self.warmed_up = False

    @staticmethod
    def _normalize_position(position_command: str) -> str:
        # The TeX engine expects comma-separated tokens.
        return ",".join(position_command.strip().split())

    def _run_tex(
        self,
        position_command: str,
        search_depth: int,
        move_jitter: int,
        random_seed: int,
        bestmove_file: Path,
    ) -> bool:
        driver = bestmove_file.parent / "driver.tex"
        normalized_position = self._normalize_position(position_command)

        # Token list is comma-separated; no braces/backslashes in UCI tokens.
        driver.write_text(
            "\n".join(
                [
                    rf"\def\ChessPositionCommand{{{normalized_position}}}",
                    r"\def\ChessBestmoveFile{bestmove.txt}",
                    rf"\def\ChessSearchDepth{{{search_depth}}}",
                    rf"\def\ChessMoveJitter{{{move_jitter}}}",
                    rf"\def\ChessRandomSeed{{{random_seed}}}",
                    rf"\input{{{self.config.latex_program}}}",
                    "",
                ]
            ),
            encoding="utf-8",
        )

        cmd = [
            self.config.tex_bin,
            "-interaction=batchmode",
            "-halt-on-error",
            f"-output-directory={bestmove_file.parent}",
            str(driver),
        ]

        try:
            completed = subprocess.run(
                cmd,
                cwd=bestmove_file.parent,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=self.config.timeout_sec,
                check=False,
            )
            return completed.returncode == 0
        except subprocess.TimeoutExpired:
            return False

    def warmup(self) -> None:
        if self.warmed_up:
            return
        with tempfile.TemporaryDirectory(prefix="latex-engine-warmup-") as temp_dir:
            temp_path = Path(temp_dir)
            self._run_tex(
                "position startpos",
                1,
                self.config.move_jitter,
                self.config.random_seed,
                temp_path / "bestmove.txt",
            )
        self.warmed_up = True

    def pick_move(self, position_command: str, search_depth: int, move_jitter: int, random_seed: int) -> str:
        self.warmup()

        with tempfile.TemporaryDirectory(prefix="latex-engine-") as temp_dir:
            temp_path = Path(temp_dir)
            bestmove_file = temp_path / "bestmove.txt"

            depth = max(1, min(2, search_depth))
            jitter = max(0, min(500, move_jitter))
            seed = max(0, min(2_147_483_000, random_seed))
            ok = self._run_tex(position_command, depth, jitter, seed, bestmove_file)
            if not ok or not bestmove_file.exists():
                return "0000"

            move = bestmove_file.read_text(encoding="utf-8").strip().splitlines()
            candidate = move[0].strip() if move else ""
            return candidate if MOVE_RE.match(candidate) else "0000"


class LatexUCIEngine:
    def __init__(self, picker: LatexMovePicker, engine_name: str) -> None:
        self.picker = picker
        self.engine_name = engine_name
        self.position_command = "position startpos"
        self.search_depth = picker.config.search_depth
        self.move_jitter = picker.config.move_jitter
        self.random_seed = picker.config.random_seed
        self.min_movetime_depth2_ms = picker.config.min_movetime_depth2_ms
        self.last_elapsed_ms = 0

    def _uci_id(self) -> None:
        print(f"id name {self.engine_name}", flush=True)
        print("id author Codex", flush=True)
        print("option name SearchDepth type spin default 1 min 1 max 2", flush=True)
        print("option name MoveJitter type spin default 0 min 0 max 500", flush=True)
        print("option name RandomSeed type spin default 0 min 0 max 2147483000", flush=True)
        print("option name MinMoveTimeForDepth2 type spin default 9500 min 1000 max 60000", flush=True)
        print("uciok", flush=True)

    def _setoption(self, line: str) -> None:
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

        if option_name.lower() == "searchdepth":
            try:
                self.search_depth = max(1, min(2, int(option_value)))
            except ValueError:
                return
        elif option_name.lower() == "movejitter":
            try:
                self.move_jitter = max(0, min(500, int(option_value)))
            except ValueError:
                return
        elif option_name.lower() == "randomseed":
            try:
                self.random_seed = max(0, min(2_147_483_000, int(option_value)))
            except ValueError:
                return
        elif option_name.lower() == "minmovetimefordepth2":
            try:
                self.min_movetime_depth2_ms = max(1000, min(60_000, int(option_value)))
            except ValueError:
                return

    @staticmethod
    def _depth_from_go(line: str) -> int | None:
        parts = line.split()
        for i, token in enumerate(parts[:-1]):
            if token == "depth":
                try:
                    return int(parts[i + 1])
                except ValueError:
                    return None
        return None

    @staticmethod
    def _go_time_value_ms(go_line: str, key: str) -> int | None:
        parts = go_line.split()
        for i, token in enumerate(parts[:-1]):
            if token == key:
                try:
                    return max(0, int(parts[i + 1]))
                except ValueError:
                    return None
        return None

    def _side_to_move(self) -> str:
        parts = self.position_command.split()
        if len(parts) < 2:
            return "w"

        if parts[1] == "startpos":
            side = "w"
            if "moves" in parts:
                move_index = parts.index("moves")
                if (len(parts) - move_index - 1) % 2 == 1:
                    side = "b"
            return side

        if parts[1] == "fen":
            side = "w"
            if len(parts) >= 4 and parts[3] in ("w", "b"):
                side = parts[3]
            if "moves" in parts:
                move_index = parts.index("moves")
                if (len(parts) - move_index - 1) % 2 == 1:
                    side = "b" if side == "w" else "w"
            return side

        return "w"

    def _time_budget_ms(self, go_line: str) -> int | None:
        movetime = self._go_time_value_ms(go_line, "movetime")
        if movetime is not None:
            return movetime

        side = self._side_to_move()
        if side == "w":
            remaining = self._go_time_value_ms(go_line, "wtime")
            increment = self._go_time_value_ms(go_line, "winc") or 0
        else:
            remaining = self._go_time_value_ms(go_line, "btime")
            increment = self._go_time_value_ms(go_line, "binc") or 0

        if remaining is None:
            return None
        if remaining <= 0:
            return 0

        # Conservative allocation: some increment + fraction of remaining clock.
        return max(50, min((remaining * 8) // 10, (remaining // 24) + increment + 50))

    def _handle_go(self, go_line: str) -> None:
        depth_override = self._depth_from_go(go_line)
        requested_depth = self.search_depth if depth_override is None else max(1, min(2, depth_override))
        depth = requested_depth
        budget_ms = self._time_budget_ms(go_line)
        timeout_budget_ms = int(self.picker.config.timeout_sec * 1000)

        if depth > 1 and timeout_budget_ms < self.min_movetime_depth2_ms:
            depth = 1
            print(
                f"info string reducing_depth_to_1 timeout_ms={timeout_budget_ms} threshold_ms={self.min_movetime_depth2_ms}",
                flush=True,
            )

        if depth > 1 and budget_ms is not None and budget_ms < self.min_movetime_depth2_ms:
            depth = 1
            print(
                f"info string reducing_depth_to_1 budget_ms={budget_ms} threshold_ms={self.min_movetime_depth2_ms}",
                flush=True,
            )

        if depth > 1 and budget_ms is not None and self.last_elapsed_ms > 0:
            if self.last_elapsed_ms > max(1000, budget_ms - 250):
                depth = 1
                print(
                    f"info string reducing_depth_to_1 recent_elapsed_ms={self.last_elapsed_ms} budget_ms={budget_ms}",
                    flush=True,
                )

        seed = self.random_seed if self.random_seed > 0 else (secrets.randbelow(2_147_483_000) + 1)
        start = time.perf_counter()
        bestmove = self.picker.pick_move(self.position_command, depth, self.move_jitter, seed)
        self.last_elapsed_ms = int((time.perf_counter() - start) * 1000)
        if budget_ms is not None:
            print(
                f"info string depth={depth} elapsed_ms={self.last_elapsed_ms} budget_ms={budget_ms}",
                flush=True,
            )
        if bestmove == "0000":
            print("info string no_legal_move_found", flush=True)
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
                self._handle_go(line)
            elif line == "stop":
                continue
            elif line == "quit":
                break


def parse_args() -> argparse.Namespace:
    default_root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="UCI wrapper around a pure TeX macro engine.")
    parser.add_argument("--tex-bin", default=os.getenv("TEX_BIN", "pdflatex"))
    parser.add_argument(
        "--latex-program",
        type=Path,
        default=default_root / "latex_move_picker.tex",
    )
    parser.add_argument("--name", default="LaTeXMacroEngine")
    parser.add_argument("--search-depth", type=int, default=1)
    parser.add_argument("--latex-timeout", type=float, default=8.0)
    # Kept for compatibility with scripts that still pass these options.
    parser.add_argument("--move-jitter", type=int, default=0)
    parser.add_argument("--random-seed", type=int, default=0)
    parser.add_argument("--min-movetime-depth2-ms", type=int, default=9500)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    latex_program = args.latex_program.resolve()
    if not latex_program.exists():
        print(f"fatal: missing LaTeX program at {latex_program}", file=sys.stderr)
        return 2

    config = LatexPickerConfig(
        tex_bin=args.tex_bin,
        latex_program=latex_program,
        timeout_sec=max(1.0, args.latex_timeout),
        search_depth=max(1, min(2, args.search_depth)),
        move_jitter=max(0, min(500, args.move_jitter)),
        random_seed=max(0, min(2_147_483_000, args.random_seed)),
        min_movetime_depth2_ms=max(1000, min(60_000, args.min_movetime_depth2_ms)),
    )

    picker = LatexMovePicker(config)
    engine = LatexUCIEngine(picker=picker, engine_name=args.name)
    engine.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
