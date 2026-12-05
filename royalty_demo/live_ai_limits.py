"""Live AI usage caps for the Streamlit apps (session count is tracked by the app).

Daily counts live in logs/live_ai_usage.json (gitignored), keyed by ISO date.
Limits are overridable via LIVE_AI_SESSION_LIMIT and LIVE_AI_DAILY_LIMIT.
A limit of 0 blocks all live calls. CLI scripts do not use this module.
"""

from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from datetime import date
from pathlib import Path

DEFAULT_SESSION_LIMIT = 2
DEFAULT_DAILY_LIMIT = 20
USAGE_FILENAME = "live_ai_usage.json"
LIMIT_STATUS = (
    "Live AI limit reached for this demo; showing the most recent saved AI results."
)


def parse_limit(raw: str | None, default: int) -> int:
    """Parse a secret or env value into a non-negative int; otherwise return default."""
    if raw is None:
        return default
    text = str(raw).strip()
    if not text:
        return default
    try:
        value = int(text)
    except ValueError:
        return default
    return value if value >= 0 else default


def session_limit_reached(used: int, limit: int) -> bool:
    return used >= limit


def daily_count(log_dir: Path, day: str | None = None) -> int:
    day = day or date.today().isoformat()
    data = _read(Path(log_dir) / USAGE_FILENAME)
    try:
        return int(data.get(day, 0))
    except (TypeError, ValueError):
        return 0


def try_claim_daily(log_dir: Path, daily_limit: int, day: str | None = None) -> bool:
    """Increment today's count if it is still under the daily limit. Return True if claimed."""
    day = day or date.today().isoformat()
    if daily_limit <= 0:
        return False
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / USAGE_FILENAME
    lock_path = log_dir / (USAGE_FILENAME + ".lock")
    try:
        with _exclusive_lock(lock_path):
            data = _read(path)
            try:
                current = int(data.get(day, 0))
            except (TypeError, ValueError):
                current = 0
            if current >= daily_limit:
                return False
            data[day] = current + 1
            _prune(data, day)
            _write_atomic(path, data)
            return True
    except TimeoutError:
        return False


def _read(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_atomic(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _prune(data: dict, today: str, keep_days: int = 14) -> None:
    try:
        cutoff = date.fromisoformat(today).toordinal() - keep_days
    except ValueError:
        return
    stale = []
    for key in data:
        try:
            if date.fromisoformat(str(key)).toordinal() < cutoff:
                stale.append(key)
        except ValueError:
            continue
    for key in stale:
        data.pop(key, None)


@contextmanager
def _exclusive_lock(lock_path: Path, timeout: float = 5.0, stale_after: float = 30.0):
    deadline = time.monotonic() + timeout
    fd = None
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            try:
                age = time.time() - lock_path.stat().st_mtime
            except OSError:
                age = stale_after
            if age >= stale_after:
                try:
                    lock_path.unlink()
                    continue
                except FileNotFoundError:
                    continue
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Could not lock {lock_path}")
            time.sleep(0.05)
    try:
        yield
    finally:
        if fd is not None:
            os.close(fd)
        try:
            lock_path.unlink()
        except FileNotFoundError:
            pass
