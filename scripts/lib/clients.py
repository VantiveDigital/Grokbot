"""Client registry: /home/box/vantive/clients.json."""
import json

from .common import CLIENTS_FILE


def load_all():
    with open(CLIENTS_FILE, encoding="utf-8-sig") as f:
        return json.load(f)["clients"]


def get(slug):
    for c in load_all():
        if c["slug"] == slug:
            return c
    names = ", ".join(c["slug"] for c in load_all())
    raise SystemExit(f"unknown client '{slug}'. Known: {names}")


def active():
    return [c for c in load_all() if c.get("is_client", True)
            and c.get("status") not in ("churned", "paused", "dormant")
            and c.get("billing_status") not in ("canceled", "cancelled")
            and c.get("slug") not in ("tarbuck-and-son-window-and-exterior-cleaning", "local-plumber")]
