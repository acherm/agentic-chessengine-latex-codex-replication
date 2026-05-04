#!/usr/bin/env python3
"""Launch cutechess Stockfish experiments and estimate Elo for the LaTeX engine."""

from __future__ import annotations

import argparse
import csv
import json
import math
import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
import re


TAG_RE = re.compile(r'^\[(\w+)\s+"(.*)"\]$')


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
    ignored_games: int
    games: int
    score_points: float
    score_fraction: float
    elo_diff: float
    estimated_elo: float
    ci95: float
    seed: int
    command: str
    log_file: str
    pgn_file: str


def parse_opponent(text: str) -> Opponent:
    if ":" not in text:
        raise argparse.ArgumentTypeError("Opponent format must be NAME:ELO (example: sf1400:1400)")
    name, elo_text = text.split(":", 1)
    try:
        elo = int(elo_text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Invalid Elo value in '{text}'") from exc
    clean_name = name.strip()
    if not clean_name:
        raise argparse.ArgumentTypeError("Opponent name cannot be empty")
    return Opponent(name=clean_name, anchor_elo=elo)


def default_opponents() -> list[Opponent]:
    return [
        Opponent(name="sf1200", anchor_elo=1200),
        Opponent(name="sf1350", anchor_elo=1350),
        Opponent(name="sf1500", anchor_elo=1500),
        Opponent(name="sf1650", anchor_elo=1650),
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


def parse_pgn_tag_games(pgn_path: Path) -> list[dict[str, str]]:
    games: list[dict[str, str]] = []
    current: dict[str, str] = {}

    for raw_line in pgn_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if line.startswith("[Event "):
            if current:
                games.append(current)
            current = {}

        if line.startswith("[") and line.endswith("]"):
            match = TAG_RE.match(line)
            if match:
                current[match.group(1)] = match.group(2)

    if current:
        games.append(current)
    return games


def classify_results_for_engine(games: list[dict[str, str]], engine_name: str) -> tuple[int, int, int, int]:
    wins = 0
    losses = 0
    draws = 0
    ignored = 0

    for game in games:
        white = game.get("White", "")
        black = game.get("Black", "")
        result = game.get("Result", "*")

        if white == engine_name:
            engine_is_white = True
        elif black == engine_name:
            engine_is_white = False
        else:
            ignored += 1
            continue

        if result == "1-0":
            if engine_is_white:
                wins += 1
            else:
                losses += 1
        elif result == "0-1":
            if engine_is_white:
                losses += 1
            else:
                wins += 1
        elif result == "1/2-1/2":
            draws += 1
        else:
            ignored += 1

    return wins, losses, draws, ignored


def elo_diff_from_score(score_points: float, games: int) -> tuple[float, float]:
    if games <= 0:
        raise ValueError("games must be positive")
    # Continuity correction avoids +/-inf when score is 0% or 100%.
    p_adj = (score_points + 0.5) / (games + 1.0)
    p_adj = min(0.9999, max(0.0001, p_adj))
    elo_diff = 400.0 * math.log10(p_adj / (1.0 - p_adj))

    se_p = math.sqrt(p_adj * (1.0 - p_adj) / (games + 1.0))
    deriv = 400.0 / (math.log(10.0) * p_adj * (1.0 - p_adj))
    ci95 = 1.96 * se_p * deriv
    return elo_diff, ci95


def mle_engine_elo(matches: list[MatchEstimate]) -> tuple[float, float]:
    if not matches:
        return float("nan"), float("nan")

    n_games = sum(item.games for item in matches)
    if n_games <= 0:
        return float("nan"), float("nan")

    # Start from weighted mean of per-anchor estimates.
    estimate = sum(item.estimated_elo * item.games for item in matches) / n_games
    k = math.log(10.0) / 400.0

    hessian = float("nan")
    for _ in range(50):
        gradient = 0.0
        hessian = 0.0

        for item in matches:
            # Jeffreys-style continuity correction keeps estimates finite
            # for very small samples and 0%/100% score cases.
            n = float(item.games) + 1.0
            s = float(item.score_points) + 0.5
            opponent_elo = float(item.opponent_elo)
            p = 1.0 / (1.0 + (10.0 ** ((opponent_elo - estimate) / 400.0)))
            gradient += s - (n * p)
            hessian -= n * p * (1.0 - p)

        gradient *= k
        hessian *= k * k
        if abs(hessian) < 1e-12:
            break

        step = gradient / hessian
        next_estimate = estimate - step
        next_estimate = min(4000.0, max(-1000.0, next_estimate))

        if abs(next_estimate - estimate) < 1e-6:
            estimate = next_estimate
            break
        estimate = next_estimate

    if not math.isfinite(hessian) or hessian >= 0.0:
        return estimate, float("nan")

    sigma = math.sqrt(1.0 / (-hessian))
    return estimate, 1.96 * sigma


def build_match_cmd(
    *,
    python_bin: str,
    engine_script: Path,
    engine_name: str,
    tex_bin: str,
    latex_timeout: float,
    search_depth: int,
    move_jitter: int,
    random_seed: int,
    stockfish_cmd: str,
    opponent: Opponent,
    move_time: float,
    time_margin_ms: int,
    games: int,
    concurrency: int,
    max_moves: int,
    seed: int,
    pgn_file: Path,
    min_movetime_depth2_ms: int,
    openings_file: Path | None,
    openings_format: str,
    openings_order: str,
    openings_ply: int,
    use_adjudication: bool,
) -> list[str]:
    cmd: list[str] = [
        "cutechess-cli",
        "-srand",
        str(seed),
        "-engine",
        f"name={engine_name}",
        f"cmd={python_bin}",
        f"arg={engine_script}",
        "arg=--name",
        f"arg={engine_name}",
        "arg=--tex-bin",
        f"arg={tex_bin}",
        "arg=--latex-timeout",
        f"arg={max(1.0, latex_timeout):.3f}",
        "arg=--min-movetime-depth2-ms",
        f"arg={max(1000, min(60_000, min_movetime_depth2_ms))}",
        f"option.SearchDepth={max(1, min(2, search_depth))}",
        f"option.MoveJitter={max(0, min(500, move_jitter))}",
        f"option.RandomSeed={max(0, min(2_147_483_000, random_seed))}",
        "-engine",
        f"name={opponent.name}",
        f"cmd={stockfish_cmd}",
        "option.UCI_LimitStrength=true",
        f"option.UCI_Elo={opponent.anchor_elo}",
        "-each",
        "proto=uci",
        f"st={max(0.01, move_time):.3f}",
        f"timemargin={max(0, time_margin_ms)}",
        "-games",
        str(max(2, games)),
        "-rounds",
        "1",
        "-repeat",
        "-concurrency",
        str(max(1, concurrency)),
        "-maxmoves",
        str(max(20, max_moves)),
    ]

    if openings_file is not None:
        cmd.extend(
            [
                "-openings",
                f"file={openings_file}",
                f"format={openings_format}",
                f"order={openings_order}",
                f"plies={max(1, openings_ply)}",
            ]
        )

    if use_adjudication:
        cmd.extend(
            [
                "-draw",
                "movenumber=40",
                "movecount=8",
                "score=20",
                "-resign",
                "movecount=4",
                "score=900",
            ]
        )

    cmd.extend(["-pgnout", str(pgn_file), "fi"])
    return cmd


def aggregate_inverse_variance(matches: list[MatchEstimate]) -> tuple[float, float]:
    weighted_sum = 0.0
    weight_total = 0.0
    for item in matches:
        sigma = item.ci95 / 1.96
        variance = sigma * sigma
        if variance <= 0.0:
            continue
        weight = 1.0 / variance
        weighted_sum += item.estimated_elo * weight
        weight_total += weight
    if weight_total <= 0.0:
        return float("nan"), float("nan")
    mean = weighted_sum / weight_total
    ci95 = 1.96 * math.sqrt(1.0 / weight_total)
    return mean, ci95


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run cutechess gauntlet vs Stockfish anchors and estimate Elo."
    )
    parser.add_argument("--engine-script", type=Path, default=Path("engine/latex_uci_engine.py"))
    parser.add_argument("--python-bin", default=sys.executable)
    parser.add_argument("--tex-bin", default="pdflatex")
    parser.add_argument("--latex-timeout", type=float, default=8.0)
    parser.add_argument("--stockfish-cmd", default="stockfish")
    parser.add_argument("--engine-name", default="LaTeXPicker")

    parser.add_argument("--games-per-opponent", type=int, default=40)
    parser.add_argument("--move-time", type=float, default=1.0, help="Seconds per move.")
    parser.add_argument("--time-margin-ms", type=int, default=1200)
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--max-moves", type=int, default=200)
    parser.add_argument("--search-depth", type=int, default=1, choices=[1, 2])
    parser.add_argument("--move-jitter", type=int, default=0)
    parser.add_argument("--engine-random-seed", type=int, default=0)
    parser.add_argument("--min-movetime-depth2-ms", type=int, default=9500)

    parser.add_argument(
        "--opponent",
        action="append",
        type=parse_opponent,
        help="Add an opponent as NAME:ELO (repeatable). Example: --opponent sf1450:1450",
    )

    parser.add_argument("--seed", type=int, default=int(time.time()) & 0x7FFFFFFF)
    parser.add_argument("--run-id", default="", help="Stable id for outputs; default is timestamp.")
    parser.add_argument("--out-dir", type=Path, default=Path("results"))
    parser.add_argument("--resume", action="store_true", help="Reuse existing PGNs/logs for a run-id.")
    parser.add_argument("--dry-run", action="store_true", help="Print commands without running matches.")

    parser.add_argument("--openings-file", type=Path, default=None)
    parser.add_argument("--openings-format", default="epd", choices=["epd", "pgn"])
    parser.add_argument("--openings-order", default="random", choices=["random", "sequential"])
    parser.add_argument("--openings-ply", type=int, default=16)
    parser.add_argument(
        "--no-adjudication",
        action="store_true",
        help="Disable cutechess draw/resign adjudication.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    if not args.dry_run:
        check_binary("cutechess-cli")
        check_binary(args.stockfish_cmd)
        check_binary(args.python_bin)

    engine_script = args.engine_script.resolve()
    if not engine_script.exists():
        raise FileNotFoundError(f"Engine script not found: {engine_script}")

    openings_path: Path | None = None
    if args.openings_file is not None:
        openings_path = args.openings_file.resolve()
        if not openings_path.exists():
            raise FileNotFoundError(f"Openings file not found: {openings_path}")

    opponents = args.opponent if args.opponent else default_opponents()
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    run_id = args.run_id or time.strftime("%Y%m%d-%H%M%S")
    start_time = time.time()
    estimates: list[MatchEstimate] = []

    for index, opponent in enumerate(opponents):
        match_seed = (args.seed + (1009 * index)) & 0x7FFFFFFF
        prefix = f"{run_id}_{index:02d}_{opponent.name}"
        pgn_file = out_dir / f"{prefix}.pgn"
        log_file = out_dir / f"{prefix}.log"

        cmd = build_match_cmd(
            python_bin=args.python_bin,
            engine_script=engine_script,
            engine_name=args.engine_name,
            tex_bin=args.tex_bin,
            latex_timeout=args.latex_timeout,
            search_depth=args.search_depth,
            move_jitter=args.move_jitter,
            random_seed=args.engine_random_seed,
            stockfish_cmd=args.stockfish_cmd,
            opponent=opponent,
            move_time=args.move_time,
            time_margin_ms=args.time_margin_ms,
            games=args.games_per_opponent,
            concurrency=args.concurrency,
            max_moves=args.max_moves,
            seed=match_seed,
            pgn_file=pgn_file,
            min_movetime_depth2_ms=args.min_movetime_depth2_ms,
            openings_file=openings_path,
            openings_format=args.openings_format,
            openings_order=args.openings_order,
            openings_ply=args.openings_ply,
            use_adjudication=not args.no_adjudication,
        )

        command_text = shlex.join(str(part) for part in cmd)
        print(f"[RUN] {opponent.name} ({opponent.anchor_elo})")
        print(f"      {command_text}")

        if args.dry_run:
            continue

        should_run = True
        if args.resume and pgn_file.exists() and log_file.exists():
            should_run = False
            print(f"[SKIP] Reusing existing files for {opponent.name}")

        if should_run:
            rc, output = run_command(cmd, cwd=out_dir)
            log_file.write_text(output, encoding="utf-8")
            if rc != 0:
                print(f"[ERROR] Match failed vs {opponent.name}. See {log_file}", file=sys.stderr)
                return rc

        if not pgn_file.exists():
            print(f"[ERROR] Missing PGN file for {opponent.name}: {pgn_file}", file=sys.stderr)
            return 2

        games = parse_pgn_tag_games(pgn_file)
        wins, losses, draws, ignored = classify_results_for_engine(games, args.engine_name)
        played = wins + losses + draws
        if played <= 0:
            print(
                f"[ERROR] Could not parse playable games vs {opponent.name} from {pgn_file}",
                file=sys.stderr,
            )
            return 3

        score_points = wins + (0.5 * draws)
        score_fraction = score_points / played
        elo_diff, ci95 = elo_diff_from_score(score_points, played)
        estimated_elo = opponent.anchor_elo + elo_diff

        estimates.append(
            MatchEstimate(
                opponent=opponent.name,
                opponent_elo=opponent.anchor_elo,
                wins=wins,
                losses=losses,
                draws=draws,
                ignored_games=ignored,
                games=played,
                score_points=score_points,
                score_fraction=score_fraction,
                elo_diff=elo_diff,
                estimated_elo=estimated_elo,
                ci95=ci95,
                seed=match_seed,
                command=command_text,
                log_file=str(log_file),
                pgn_file=str(pgn_file),
            )
        )

    if args.dry_run:
        return 0

    inv_mean, inv_ci95 = aggregate_inverse_variance(estimates)
    mle_elo, mle_ci95 = mle_engine_elo(estimates)
    elapsed_sec = time.time() - start_time

    summary = {
        "run_id": run_id,
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "elapsed_sec": elapsed_sec,
        "config": {
            "engine_script": str(engine_script),
            "python_bin": args.python_bin,
            "tex_bin": args.tex_bin,
            "latex_timeout": args.latex_timeout,
            "stockfish_cmd": args.stockfish_cmd,
            "engine_name": args.engine_name,
            "games_per_opponent": args.games_per_opponent,
            "move_time": args.move_time,
            "time_margin_ms": args.time_margin_ms,
            "concurrency": args.concurrency,
            "max_moves": args.max_moves,
            "search_depth": args.search_depth,
            "move_jitter": args.move_jitter,
            "engine_random_seed": args.engine_random_seed,
            "min_movetime_depth2_ms": args.min_movetime_depth2_ms,
            "seed": args.seed,
            "openings_file": str(openings_path) if openings_path else None,
            "openings_format": args.openings_format,
            "openings_order": args.openings_order,
            "openings_ply": args.openings_ply,
            "adjudication_enabled": (not args.no_adjudication),
        },
        "matches": [asdict(item) for item in estimates],
        "aggregate_inverse_variance_elo": inv_mean,
        "aggregate_inverse_variance_ci95": inv_ci95,
        "aggregate_mle_elo": mle_elo,
        "aggregate_mle_ci95": mle_ci95,
    }

    json_path = out_dir / f"{run_id}_elo_summary.json"
    json_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    csv_path = out_dir / f"{run_id}_elo_matches.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "opponent",
                "opponent_elo",
                "wins",
                "losses",
                "draws",
                "ignored_games",
                "games",
                "score_points",
                "score_fraction",
                "elo_diff",
                "estimated_elo",
                "ci95",
                "seed",
                "pgn_file",
                "log_file",
            ],
        )
        writer.writeheader()
        for item in estimates:
            writer.writerow(
                {
                    "opponent": item.opponent,
                    "opponent_elo": item.opponent_elo,
                    "wins": item.wins,
                    "losses": item.losses,
                    "draws": item.draws,
                    "ignored_games": item.ignored_games,
                    "games": item.games,
                    "score_points": f"{item.score_points:.1f}",
                    "score_fraction": f"{item.score_fraction:.4f}",
                    "elo_diff": f"{item.elo_diff:.2f}",
                    "estimated_elo": f"{item.estimated_elo:.2f}",
                    "ci95": f"{item.ci95:.2f}",
                    "seed": item.seed,
                    "pgn_file": item.pgn_file,
                    "log_file": item.log_file,
                }
            )

    print("Match-by-match estimates:")
    for item in estimates:
        print(
            f"- {item.opponent} ({item.opponent_elo}): "
            f"{item.wins}-{item.losses}-{item.draws} "
            f"score={item.score_fraction:.3f} "
            f"Elo={item.estimated_elo:.1f} +/- {item.ci95:.1f}"
        )
    print(f"Aggregate Elo (inverse variance): {inv_mean:.1f} +/- {inv_ci95:.1f}")
    print(f"Aggregate Elo (MLE): {mle_elo:.1f} +/- {mle_ci95:.1f}")
    print(f"Saved JSON summary: {json_path}")
    print(f"Saved CSV summary:  {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
