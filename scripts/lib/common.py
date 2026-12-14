"""Common helpers: paths, dated JSON output, secret redaction, UK dates."""
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Real client records can live outside the checkout. Unset keeps the old paths.
PRIVATE = os.environ.get("VANTIVE_PRIVATE_DIR", "").strip() or ROOT
DATA = os.path.join(PRIVATE, "data")
CLIENTS_FILE = os.path.join(PRIVATE, "clients.json")
UK = ZoneInfo("Europe/London")

SECRET_ENVS = ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GBP_REFRESH_TOKEN", "DATAFORSEO_LOGIN",
               "DATAFORSEO_PASSWORD", "GHL_VANTIVE_PIT", "STRIPE_SECRET_KEY", "SUPABASE_CONNECTION_STRING"]
SECRET_ENVS.extend(["STRIPE_RESTRICTED_KEY", "SUPABASE_READONLY_URL", "VERCEL_TOKEN",
                    "META_ACCESS_TOKEN", "GODADDY_API_SECRET", "GODADDY_API_KEY",
                    "OPENROUTER_API_KEY", "APIFY_API_TOKEN", "GROQ_API_KEY", "WAVESPEED_API_KEY", "KIE_API_KEY"])
_EXTRA_SECRETS = []


def stripe_key():
    return os.getenv("STRIPE_RESTRICTED_KEY", "").strip() or os.getenv("STRIPE_SECRET_KEY", "").strip()


def onboarding_url():
    return os.getenv("SUPABASE_READONLY_URL", "").strip() or os.getenv("SUPABASE_CONNECTION_STRING", "").strip()


def add_secret(value):
    """Register a runtime secret (e.g. an access token) so redact() hides it."""
    if value and len(value) > 6:
        _EXTRA_SECRETS.append(value)


def redact(text):
    s = str(text)
    vals = [os.environ.get(k, "") for k in SECRET_ENVS] + _EXTRA_SECRETS
    vals += [v for k, v in os.environ.items() if k.startswith("GHL_TOKEN_")]
    for v in vals:
        if v and len(v) > 6:
            s = s.replace(v, "[redacted]")
    s = re.sub(r"(Bearer|Basic)\s+[A-Za-z0-9._\-+/=]{10,}", r"\1 [redacted]", s)
    s = re.sub(r"ya29\.[A-Za-z0-9._\-]+", "[redacted]", s)
    return s


def die(msg, code=1):
    print(redact(msg))
    sys.exit(code)


def uk_today():
    return datetime.now(UK).date()


def london_day(dt):
    """Aware datetime -> YYYY-MM-DD in Europe/London."""
    return dt.astimezone(UK).date().isoformat()


def london_midnight(day):
    """YYYY-MM-DD -> aware UTC datetime of London midnight."""
    d = date.fromisoformat(day)
    return datetime(d.year, d.month, d.day, tzinfo=UK).astimezone(timezone.utc)


def parse_dt(v):
    if v in (None, ""):
        return None
    try:
        if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
            n = float(v)
            if n > 1e11:
                n /= 1000.0
            return datetime.fromtimestamp(n, tz=timezone.utc)
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc)
    except Exception:
        return None


def add_days(day, n):
    return (date.fromisoformat(day) + timedelta(days=n)).isoformat()


def days_inclusive(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days + 1


def out_dir(script, slug):
    p = os.path.join(DATA, script, slug or "_all")
    os.makedirs(p, exist_ok=True)
    return p


def save_json(script, slug, payload, day=None, ext="json"):
    """Write data/<script>/<slug>/<date>.json. Never overwrites: adds -2, -3... if taken."""
    day = day or uk_today().isoformat()
    d = out_dir(script, slug)
    path = os.path.join(d, f"{day}.{ext}")
    n = 2
    while os.path.exists(path):
        path = os.path.join(d, f"{day}-{n}.{ext}")
        n += 1
    payload = dict(payload)
    payload.setdefault("_meta", {})
    payload["_meta"].update({"script": script, "client": slug, "generated_at": datetime.now(UK).isoformat(timespec="seconds")})
    text = redact(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def sibling_path(json_path, ext):
    """Path next to a saved JSON with another extension (e.g. .png), same stem."""
    return os.path.splitext(json_path)[0] + "." + ext


def latest_json(script, slug):
    d = os.path.join(DATA, script, slug)
    if not os.path.isdir(d):
        return None
    files = sorted((f for f in os.listdir(d) if f.endswith(".json")), key=lambda f: os.path.getmtime(os.path.join(d, f)))
    return os.path.join(d, files[-1]) if files else None


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def norm_phone(v):
    """Groundwork normalisePhone: digits, 44 -> 0, last 10 digits (None if under 10)."""
    if not v:
        return None
    d = re.sub(r"\D", "", str(v))
    if d.startswith("44"):
        d = "0" + d[2:]
    return d[-10:] if len(d) >= 10 else None


def fmt_int(n):
    return f"{int(n):,}" if n is not None else "-"


def ordinal(n):
    n = int(n)
    if 11 <= n % 100 <= 13:
        return f"{n}th"
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }"


def gbp_date(day):
    d = date.fromisoformat(day)
    return f"{d.day} {d.strftime('%b')}"
