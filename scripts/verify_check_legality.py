#!/usr/bin/env python3
"""Verify that the LaTeX engine plays legal moves when side-to-move is in check.

This script uses Stockfish as an oracle for legal move generation:
- it probes random legal positions generated from random playouts
- for each position where `Checkers:` is non-empty, it asks the LaTeX engine for a move
- it fails if the engine returns a move not present in Stockfish legal moves
"""

from __future__ import annotations

import argparse
import random
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


MOVE_RE = re.compile(r"^([a-h][1-8][a-h][1-8][qrbn]?):\s+\d+")
CHECKERS_RE = re.compile(r"^Checkers:\s*(.*)$")
BESTMOVE_RE = re.compile(r"^bestmove\s+([a-h][1-8][a-h][1-8][qrbn]?|0000)$")


@dataclass
class CheckCase:
    position: str
    checkers: str
    legal_moves: list[str]
    bestmove: str | None
    engine_output: str


def check_binary(binary: str) -> None:
    if shutil.which(binary) is None:
        raise FileNotFoundError(f"Required binary not found in PATH: {binary}")


def run_stockfish(position_command: str, stockfish_cmd: str) -> tuple[list[str], str]:
    payload = f"{position_command}\nd\ngo perft 1\nquit\n"
    completed = subprocess.run(
        stockfish_cmd,
        input=payload,
        text=True,
        shell=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"Stockfish command failed:\n{completed.stdout}")

    legal_moves: list[str] = []
    checkers = ""
    for line in completed.stdout.splitlines():
        match_move = MOVE_RE.match(line.strip())
        if match_move:
            legal_moves.append(match_move.group(1))
        match_check = CHECKERS_RE.match(line.strip())
        if match_check:
            checkers = match_check.group(1).strip()
    return legal_moves, checkers


def run_latex_engine(position_command: str, engine_script: Path, python_bin: str) -> tuple[str | None, str]:
    payload = f"uci\n{position_command}\ngo\nquit\n"
    completed = subprocess.run(
        [python_bin, str(engine_script)],
        input=payload,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    bestmove: str | None = None
    for line in completed.stdout.splitlines():
        match_best = BESTMOVE_RE.match(line.strip())
        if match_best:
            bestmove = match_best.group(1)
    return bestmove, completed.stdout


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verify legal check responses of the LaTeX engine.")
    parser.add_argument("--engine-script", type=Path, default=Path("engine/latex_uci_engine.py"))
    parser.add_argument("--python-bin", default=sys.executable)
    parser.add_argument("--stockfish-cmd", default="stockfish")
    parser.add_argument("--games", type=int, default=10, help="Number of random playouts.")
    parser.add_argument("--plies", type=int, default=30, help="Max plies per playout.")
    parser.add_argument("--seed", type=int, default=20260217)
    parser.add_argument(
        "--require-check-cases",
        type=int,
        default=5,
        help="Fail if fewer than this many in-check positions are encountered.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    engine_script = args.engine_script.resolve()
    if not engine_script.exists():
        raise FileNotFoundError(f"Engine script not found: {engine_script}")

    check_binary(args.stockfish_cmd)
    check_binary(args.python_bin)

    rng = random.Random(args.seed)
    total_checks = 0
    failures: list[CheckCase] = []

    for _ in range(max(1, args.games)):
        moves: list[str] = []
        for _ in range(max(1, args.plies)):
            pos = "position startpos" + (f" moves {' '.join(moves)}" if moves else "")
            legal_moves, checkers = run_stockfish(pos, args.stockfish_cmd)
            in_check = bool(checkers)

            if in_check:
                total_checks += 1
                bestmove, engine_output = run_latex_engine(pos, engine_script, args.python_bin)
                if legal_moves:
                    if bestmove is None or bestmove not in legal_moves:
                        failures.append(
                            CheckCase(
                                position=pos,
                                checkers=checkers,
                                legal_moves=legal_moves,
                                bestmove=bestmove,
                                engine_output=engine_output,
                            )
                        )
                else:
                    # Checkmate / stalemate expected behavior.
                    if bestmove != "0000":
                        failures.append(
                            CheckCase(
                                position=pos,
                                checkers=checkers,
                                legal_moves=legal_moves,
                                bestmove=bestmove,
                                engine_output=engine_output,
                            )
                        )

            if not legal_moves:
                break
            moves.append(rng.choice(legal_moves))

    print(f"in_check_positions_tested={total_checks}")
    print(f"failures={len(failures)}")

    if total_checks < max(0, args.require_check_cases):
        print(
            f"Too few check positions encountered ({total_checks} < {args.require_check_cases}).",
            file=sys.stderr,
        )
        return 2

    if failures:
        first = failures[0]
        print("First failure:")
        print(f"  position: {first.position}")
        print(f"  checkers: {first.checkers}")
        print(f"  legal: {first.legal_moves}")
        print(f"  bestmove: {first.bestmove}")
        print("  engine output:")
        print(first.engine_output)
        return 1

    print("All tested in-check responses were legal.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
