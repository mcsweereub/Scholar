"""Claude through your own Claude Code (your Claude plan, no API key).

Runs `claude -p` with every tool and MCP server switched off, so it can only read the prompt and
reply, and asks for the answer in a JSON schema (--json-schema). ANTHROPIC_API_KEY is removed from
its environment, so it always uses your Claude login rather than the API. The working folder is an
empty temp folder, so no project files or CLAUDE.md are picked up.

The model is HUB_CLAUDE_MODEL (set by MyHub per module) when given, else Scholar's setting, else
DEFAULT_MODEL. CLAUDE_CLI points at claude.exe if it isn't found; SCHOLAR_CLAUDE_TIMEOUT (seconds,
default 600) bounds one call. Each call's token counts go to HUB_USAGE_FILE for MyHub's usage meter.

Same approach as TheInformant's llm/backends/claude_code.py: keep the two in step.
"""

from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_TIMEOUT = 600.0
MODEL_RX = re.compile(r"^[A-Za-z0-9._:\[\]-]{1,100}$")
MODELS = [  # offered in Settings; any valid model id can be typed instead
    ("claude-opus-5-5", "Opus 5.5 (most thorough)"),
    ("claude-sonnet-5-5", "Sonnet 5.5 (faster)"),
    ("claude-fable-5-2", "Fable 5.2"),
    ("claude-haiku-5-5", "Haiku 5.5 (fastest)"),
]


@dataclass
class Result:
    value: BaseModel | None
    model: str
    error: str | None = None
    seconds: float = 0.0
    usage: dict[str, Any] = field(default_factory=dict)


def hub_model() -> str | None:
    m = (os.environ.get("HUB_CLAUDE_MODEL") or "").strip()
    return m if MODEL_RX.fullmatch(m) else None


def choose_model(setting: str | None) -> str:
    """MyHub's choice for this module, else the setting, else the default."""
    if hub_model():
        return hub_model()  # type: ignore[return-value]
    s = (setting or "").strip()
    return s if MODEL_RX.fullmatch(s) else DEFAULT_MODEL


def find_cli() -> str | None:
    """CLAUDE_CLI, then `claude` on PATH, the native installer, then the newest VS Code extension's binary."""
    env = os.environ.get("CLAUDE_CLI")
    if env and Path(env).is_file():
        return env
    on_path = shutil.which("claude")
    if on_path:
        return on_path
    home = Path.home()
    exe = "claude.exe" if sys.platform == "win32" else "claude"
    native = home / ".local" / "bin" / exe
    if native.is_file():
        return str(native)
    found: list[str] = []
    for ext_dir in (".vscode", ".vscode-insiders", ".cursor"):
        found += glob.glob(str(home / ext_dir / "extensions" / "anthropic.claude-code-*" / "resources" / "native-binary" / exe))

    def version(p: str) -> tuple[int, ...]:
        m = re.search(r"claude-code-(\d+)\.(\d+)\.(\d+)", p)
        return tuple(int(x) for x in m.groups()) if m else (0,)

    return max(found, key=version) if found else None


def _sandbox() -> Path:
    d = Path(tempfile.gettempdir()) / "scholar-claude-code"
    d.mkdir(exist_ok=True)
    return d


def _timeout() -> float:
    try:
        return max(30.0, float(os.environ.get("SCHOLAR_CLAUDE_TIMEOUT") or DEFAULT_TIMEOUT))
    except ValueError:
        return DEFAULT_TIMEOUT


def report_hub_usage(data: dict, model: str, feature: str) -> None:
    """Note one call in the file MyHub names in HUB_USAGE_FILE. Token counts and cost only: never
    the prompt or the answer."""
    path = os.environ.get("HUB_USAGE_FILE")
    usage = data.get("usage")
    if not path or not isinstance(usage, dict):
        return

    def n(key: str) -> int:
        try:
            return max(0, int(usage.get(key) or 0))
        except (TypeError, ValueError):
            return 0

    cost = data.get("total_cost_usd")
    line = {"at": datetime.now(UTC).isoformat(), "model": model, "feature": feature,
            "input_tokens": n("input_tokens"), "output_tokens": n("output_tokens"),
            "cache_read_tokens": n("cache_read_input_tokens"), "cache_write_tokens": n("cache_creation_input_tokens"),
            "cost_usd": cost if isinstance(cost, int | float) else None}
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")
    except OSError:
        pass


class Cancelled(Exception):
    pass


def _cancellable_run(cancelled: Callable[[], bool]):
    """subprocess.run, except that it ends the process within a second of `cancelled()` turning true."""
    def run(args, *, input, capture_output, timeout, **kw):  # noqa: A002 - subprocess.run's own names
        deadline = time.monotonic() + timeout
        proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)
        pending = input
        while True:
            try:
                out, err = proc.communicate(pending, timeout=0.4)
                return subprocess.CompletedProcess(args, proc.returncode, out, err)
            except subprocess.TimeoutExpired:
                pending = None  # already handed over: communicate() carries on from where it was
                stop = cancelled()
                if stop or time.monotonic() > deadline:
                    proc.kill()
                    if stop:
                        raise Cancelled from None
                    raise
    return run


def complete(system: str, user: str, schema: type[BaseModel], *, model: str, feature: str = "scholar",
             cli: str | None = None, run=subprocess.run, cancelled: Callable[[], bool] | None = None) -> Result:
    """One structured call: Result.value is an instance of `schema`, or None with Result.error.
    `cancelled` is polled while Claude works; when it turns true the call is stopped."""
    if cancelled and run is subprocess.run:
        run = _cancellable_run(cancelled)
    cli = cli or find_cli()
    if not cli:
        return Result(None, model, "Claude Code isn't installed (or set CLAUDE_CLI to the path of claude.exe).")
    env = {k: v for k, v in os.environ.items()
           if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "HUB_TOKEN", "HUB_ORIGIN")}
    args = [cli, "-p", "--output-format", "json", "--tools", "", "--strict-mcp-config",
            "--no-session-persistence", "--model", model, "--system-prompt", system,
            "--json-schema", json.dumps(schema.model_json_schema(), separators=(",", ":"))]
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0  # type: ignore[attr-defined]
    timeout = _timeout()
    started = time.monotonic()
    try:
        proc = run(args, input=user, capture_output=True, text=True, encoding="utf-8", timeout=timeout,
                   cwd=str(_sandbox()), env=env, creationflags=flags)
    except Cancelled:
        return Result(None, model, "Stopped.", time.monotonic() - started)
    except subprocess.TimeoutExpired:
        return Result(None, model, f"Claude Code didn't answer within {timeout / 60:.0f} minutes.", time.monotonic() - started)
    except OSError as e:
        return Result(None, model, f"Couldn't start Claude Code ({e.__class__.__name__}).")
    elapsed = time.monotonic() - started

    out = (proc.stdout or "").strip()
    try:
        data = json.loads(out.splitlines()[-1]) if out else {}
    except json.JSONDecodeError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    report_hub_usage(data, model, feature)
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    if proc.returncode != 0 or data.get("is_error"):
        detail = str(data.get("result") or (proc.stderr or "").strip()[:300] or f"exit code {proc.returncode}")
        if re.search(r"log(?:ged)? ?in|auth|sign(?:ed)? ?in", detail, re.I):
            detail += " (open Claude Code once and sign in with your Claude account)"
        return Result(None, model, f"Claude Code failed: {detail}", elapsed, usage)

    answer = data.get("structured_output")
    if answer is None:  # older Claude Code: the JSON comes back as the reply text
        text = str(data.get("result") or "")
        m = re.search(r"\{.*\}", text, re.S)
        try:
            answer = json.loads(m.group(0)) if m else None
        except json.JSONDecodeError:
            answer = None
    if answer is None:
        return Result(None, model, "Claude Code didn't return the expected JSON.", elapsed, usage)
    try:
        return Result(schema.model_validate(answer), model, None, elapsed, usage)
    except ValidationError:
        return Result(None, model, "Claude Code's answer didn't match the expected shape.", elapsed, usage)
