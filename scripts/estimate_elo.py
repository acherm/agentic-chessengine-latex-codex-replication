#!/usr/bin/env python3
"""Run matches for the LaTeX engine and estimate Elo against Stockfish anchors."""

from __future__ import annotations

import argparse
import json
import math
import re
import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path


SCORE_RE = re.compile(r"Score of .*?:\s+(\d+)\s*-\s*(\d+)\s*-\s*(\d+)")


@dataclass
class Opponent:
    name: str
    anchor_elo: int


@dataclass
class MatchEstimate:
    opponent: str
    opponent_elo: int
    wins: int
    losses: int
    draws: int
    games: int
    score_fraction: float
    elo_diff: float
    estimated_elo: float
    ci95: float
    command: str
    log_file: str
    pgn_file: str


def parse_opponent(text: str) -> Opponent:
    if ":" not in text:
        raise argparse.ArgumentTypeError("Opponent format must be NAME:ELO, e.g. sf1320:1320")
    name, elo_text = text.split(":", 1)
    try:
        elo = int(elo_text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Invalid Elo value in '{text}'") from exc
    return Opponent(name=name.strip(), anchor_elo=elo)


def default_opponents() -> list[Opponent]:
    return [
        Opponent(name="sf1320", anchor_elo=1320),
        Opponent(name="sf1450", anchor_elo=1450),
        Opponent(name="sf1600", anchor_elo=1600),
    ]


def check_binary(binary: str) -> None:
    if shutil.which(binary) is None:
        raise FileNotFoundError(f"Required binary not found in PATH: {binary}")


def run_command(cmd: list[str], cwd: Path) -> tuple[int, str]:
    completed = subprocess.run(
        cmd,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    return completed.returncode, completed.stdout


def parse_score(output: str) -> tuple[int, int, int]:
    matches = SCORE_RE.findall(output)
    if not matches:
        raise ValueError("Failed to parse match score from cutechess output.")
    wins, losses, draws = matches[-1]
    return int(wins), int(losses), int(draws)


def elo_from_score(score_points: float, games: int) -> tuple[float, float]:
    if games <= 0:
        raise ValueError("games must be positive")
    # Continuity correction avoids infinite Elo when score is 0% or 100%.
    p_adj = (score_points + 0.5) / (games + 1.0)
    p_adj = min(0.9999, max(0.0001, p_adj))
    elo_diff = 400.0 * math.log10(p_adj / (1.0 - p_adj))

    se_p = math.sqrt(p_adj * (1.0 - p_adj) / (games + 1.0))
    deriv = 400.0 / (math.log(10.0) * p_adj * (1.0 - p_adj))
    ci95 = 1.96 * se_p * deriv
    return elo_diff, ci95


def build_match_cmd(
    *,
    python_bin: str,
    engine_script: Path,
    engine_name: str,
    move_jitter: int,
    random_seed: int,
    stockfish_cmd: str,
    opponent: Opponent,
    move_time: float,
    games: int,
    concurrency: int,
    pgn_file: Path,
) -> list[str]:
    return [
        "cutechess-cli",
        "-engine",
        f"name={engine_name}",
        f"cmd={python_bin}",
        f"arg={engine_script}",
        "arg=--name",
        f"arg={engine_name}",
        "arg=--move-jitter",
        f"arg={move_jitter}",
        "arg=--random-seed",
        f"arg={random_seed}",
        "-engine",
        f"name={opponent.name}",
        f"cmd={stockfish_cmd}",
        "option.UCI_LimitStrength=true",
        f"option.UCI_Elo={opponent.anchor_elo}",
        "-each",
        "proto=uci",
        f"st={move_time}",
        "timemargin=200",
        "-games",
        str(games),
        "-rounds",
        "1",
        "-repeat",
        "-concurrency",
        str(concurrency),
        "-maxmoves",
        "200",
        "-draw",
        "movenumber=40",
        "movecount=8",
        "score=20",
        "-resign",
        "movecount=4",
        "score=900",
        "-pgnout",
        str(pgn_file),
        "fi",
    ]


def aggregate_estimates(estimates: list[MatchEstimate]) -> tuple[float, float]:
    weighted_sum = 0.0
    weight_total = 0.0
    for item in estimates:
        sigma = item.ci95 / 1.96
        variance = sigma * sigma
        if variance <= 0:
            continue
        weight = 1.0 / variance
        weighted_sum += item.estimated_elo * weight
        weight_total += weight
    if weight_total == 0:
        return float("nan"), float("nan")
    mean = weighted_sum / weight_total
    ci95 = 1.96 * math.sqrt(1.0 / weight_total)
    return mean, ci95


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Estimate Elo of the LaTeX chess engine.")
    parser.add_argument(
        "--engine-script",
        type=Path,
        default=Path("engine/latex_uci_engine.py"),
        help="Path to the UCI wrapper script for the LaTeX engine.",
    )
    parser.add_argument("--python-bin", default=sys.executable)
    parser.add_argument("--stockfish-cmd", default="stockfish")
    parser.add_argument("--games-per-opponent", type=int, default=20)
    parser.add_argument("--move-time", type=float, default=0.5, help="Seconds per move.")
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--move-jitter", type=int, default=6)
    parser.add_argument("--seed", type=int, default=int(time.time()) & 0x7FFFFFFF)
    parser.add_argument(
        "--opponent",
        action="append",
        type=parse_opponent,
        help="Add an opponent as NAME:ELO. Can be passed multiple times.",
    )
    parser.add_argument("--out-dir", type=Path, default=Path("results"))
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    check_binary("cutechess-cli")
    check_binary(args.stockfish_cmd)
    check_binary(args.python_bin)

    engine_script = args.engine_script.resolve()
    if not engine_script.exists():
        raise FileNotFoundError(f"Engine script not found: {engine_script}")

    opponents = args.opponent if args.opponent else default_opponents()
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    estimates: list[MatchEstimate] = []
    run_stamp = time.strftime("%Y%m%d-%H%M%S")
    engine_name = "LaTeXPicker"

    for index, opponent in enumerate(opponents):
        match_seed = args.seed + (index * 1009)
        pgn_file = out_dir / f"{run_stamp}_{opponent.name}.pgn"
        log_file = out_dir / f"{run_stamp}_{opponent.name}.log"

        cmd = build_match_cmd(
            python_bin=args.python_bin,
            engine_script=engine_script,
            engine_name=engine_name,
            move_jitter=max(0, min(200, args.move_jitter)),
            random_seed=match_seed,
            stockfish_cmd=args.stockfish_cmd,
            opponent=opponent,
            move_time=max(0.01, args.move_time),
            games=max(2, args.games_per_opponent),
            concurrency=max(1, args.concurrency),
            pgn_file=pgn_file,
        )

        rc, output = run_command(cmd, cwd=out_dir)
        log_file.write_text(output, encoding="utf-8")
        if rc != 0:
            print(f"[ERROR] Match failed vs {opponent.name}. See {log_file}", file=sys.stderr)
            return rc

        wins, losses, draws = parse_score(output)
        games = wins + losses + draws
        score_points = wins + (0.5 * draws)
        score_fraction = score_points / games if games else 0.0
        elo_diff, ci95 = elo_from_score(score_points, games)
        estimated_elo = opponent.anchor_elo + elo_diff

        estimates.append(
            MatchEstimate(
                opponent=opponent.name,
                opponent_elo=opponent.anchor_elo,
                wins=wins,
                losses=losses,
                draws=draws,
                games=games,
                score_fraction=score_fraction,
                elo_diff=elo_diff,
                estimated_elo=estimated_elo,
                ci95=ci95,
                command=shlex.join(cmd),
                log_file=str(log_file),
                pgn_file=str(pgn_file),
            )
        )

    aggregate_elo, aggregate_ci95 = aggregate_estimates(estimates)
    summary = {
        "timestamp": run_stamp,
        "engine_script": str(engine_script),
        "games_per_opponent": args.games_per_opponent,
        "move_time": args.move_time,
        "concurrency": args.concurrency,
        "matches": [asdict(item) for item in estimates],
        "aggregate_estimated_elo": aggregate_elo,
        "aggregate_ci95": aggregate_ci95,
    }

    json_path = out_dir / f"{run_stamp}_elo_summary.json"
    json_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print("Match-by-match estimate:")
    for item in estimates:
        print(
            f"- {item.opponent} ({item.opponent_elo}): "
            f"{item.wins}-{item.losses}-{item.draws} "
            f"score={item.score_fraction:.3f} "
            f"elo={item.estimated_elo:.1f} +/- {item.ci95:.1f}"
        )
    print(
        f"Aggregate estimated Elo: {aggregate_elo:.1f} +/- {aggregate_ci95:.1f} "
        f"(95% CI)"
    )
    print(f"Saved summary: {json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
