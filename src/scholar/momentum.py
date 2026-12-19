"""The study plan's link to Momentum (the user's habit tracker), only through Momentum's own CLI.

Scholar never opens Momentum's database: it runs `uv run -q --project <momentum_dir> momentum --json --source cli ...`
like any other client, so Momentum's own checks and history apply. The runner is injectable (tests pass a fake).
"""
from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

Runner = Callable[[list[str]], Any]  # args after `momentum` -> parsed JSON output; raises MomentumError

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class MomentumError(Exception):
    pass


def check_dir(path: str) -> Path:
    """Momentum's project folder: it must hold a pyproject.toml naming momentum."""
    p = Path(path).expanduser()
    try:
        text = (p / "pyproject.toml").read_text(encoding="utf-8")
    except OSError as e:
        raise MomentumError("That folder has no pyproject.toml: point it at Momentum's project folder.") from e
    if 'name = "momentum"' not in text:
        raise MomentumError("That folder isn't Momentum's project (its pyproject.toml doesn't name momentum).")
    return p


def cli_runner(momentum_dir: str, timeout: float = 60) -> Runner:
    root = check_dir(momentum_dir)

    def run(args: list[str]) -> Any:
        env = {k: v for k, v in os.environ.items() if k not in ("HUB_TOKEN", "ANTHROPIC_API_KEY")}
        env["PYTHONIOENCODING"] = "utf-8"
        cmd = ["uv", "run", "-q", "--project", str(root), "momentum", "--json", "--source", "cli", *args]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                               env=env, cwd=str(root), stdin=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except FileNotFoundError as e:
            raise MomentumError("uv isn't on PATH, so Momentum's CLI can't run.") from e
        except subprocess.TimeoutExpired as e:
            raise MomentumError("Momentum didn't answer in time.") from e
        if r.returncode != 0:
            msg = (r.stderr or r.stdout).strip().splitlines()
            raise MomentumError("Momentum: " + (msg[-1].removeprefix("error: ") if msg else f"exit {r.returncode}"))
        try:
            return json.loads(r.stdout)
        except ValueError as e:
            raise MomentumError("Momentum's answer wasn't JSON.") from e

    return run


def days_arg(days: list[str]) -> str:
    """['mon',..,'fri'] -> 'weekdays'; all seven -> '' (every day)."""
    picked = [d for d in DAYS if d in days]
    if not picked or len(picked) == 7:
        return ""
    if picked == list(DAYS[:5]):
        return "weekdays"
    if picked == list(DAYS[5:]):
        return "weekends"
    return ",".join(picked)


def habit_name(topic_name: str) -> str:
    return f"Study {topic_name.strip()}"[:60]


def add_habit(run: Runner, topic: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    """Create a duration habit for the plan ('Study <topic>', target = the plan's minutes on its days)."""
    args = ["add-habit", habit_name(topic["name"]), "--kind", "duration", "--target", f"{int(plan.get('minutes') or 20)}m",
            "--category", "Learning"]
    if d := days_arg(plan.get("days") or []):
        args += ["--days-due", d]
    where = " ".join(x for x in (plan.get("when", ""), plan.get("where", "")) if x).strip()
    args += ["--description", ("Scholar study plan" + (f": {where}" if where else ""))[:200]]
    out = run(args)
    if not isinstance(out, dict) or not isinstance(out.get("id"), int):
        raise MomentumError("Momentum didn't say which habit it created.")
    return {"habit_id": out["id"], "habit_name": out.get("name") or habit_name(topic["name"])}


def log_minutes(run: Runner, habit_id: int, minutes: int, note: str = "") -> dict[str, Any]:
    if minutes < 1:
        raise MomentumError("Nothing to log: give at least a minute.")
    args = ["log", f"#{habit_id}={int(minutes)}m"]
    if note:
        args += ["--note", note[:200]]
    out = run(args)
    first = out[0] if isinstance(out, list) and out else {}
    return {"habit_id": habit_id, "minutes": minutes, "progress": first.get("progress", ""), "streak": first.get("streak")}
