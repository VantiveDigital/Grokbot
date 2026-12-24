"""Canonical JSON, hashing, time and atomic persistence. Standard library only."""
import hashlib
import json
import math
import os
import re
import subprocess
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")
COORD_DP = 6


class EngineError(RuntimeError):
    """A recoverable, per-client failure. Never contains secrets or raw payloads."""


def _clean(value):
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise EngineError("non-finite number in canonical data")
        return round(value, 9)
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    return value


def canonical(value):
    """Deterministic JSON text: sorted keys, no spaces, fixed float precision."""
    return json.dumps(_clean(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def sha256_of(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def short_id(prefix, value, n=12):
    return f"{prefix}_{sha256_of(value)[:n]}"


def coord(x):
    return round(float(x), COORD_DP)


def parse_instant(v):
    """ISO text or datetime to an aware UTC datetime. Naive input is rejected."""
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        d = v
    else:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise EngineError(f"naive timestamp rejected: {v}")
    return d.astimezone(timezone.utc)


def iso(d):
    return d.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z") if d else None


def london_date(d):
    return d.astimezone(UK).date().isoformat()


def age_hours(then, now):
    return (now - then).total_seconds() / 3600.0


def norm_text(s):
    s = str(s or "").lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9' ]+", " ", s)
    s = s.replace("'", "")
    return re.sub(r"\s+", " ", s).strip()


def norm_phone(v):
    """UK number to its last 10 national digits, matching lib.common.norm_phone."""
    if not v:
        return None
    d = re.sub(r"\D", "", str(v))
    if d.startswith("44"):
        d = "0" + d[2:]
    return d[-10:] if len(d) >= 10 else None


def norm_domain(v):
    if not v:
        return None
    s = str(v).strip().lower()
    s = re.sub(r"^[a-z]+://", "", s)
    s = s.split("/")[0].split("?")[0].split(":")[0]
    return s[4:] if s.startswith("www.") else (s or None)


def code_revision(root):
    try:
        out = subprocess.run(["git", "-C", root, "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5)
        rev = out.stdout.strip()
        dirty = subprocess.run(["git", "-C", root, "status", "--porcelain", "--", "scripts"],
                               capture_output=True, text=True, timeout=5).stdout.strip()
        return (rev + ("+dirty" if dirty else "")) if rev else "unknown"
    except Exception:
        return "unknown"


def atomic_write_json(path, payload, validate=None):
    """Write to a temporary sibling, validate the bytes read back, then rename into place."""
    text = json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n"
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    tmp = os.path.join(directory, f".{os.path.basename(path)}.tmp-{os.getpid()}")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    try:
        with open(tmp, encoding="utf-8") as f:
            back = json.load(f)
        if validate:
            validate(back)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return path


def write_text_atomic(path, text):
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    tmp = os.path.join(directory, f".{os.path.basename(path)}.tmp-{os.getpid()}")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return path
