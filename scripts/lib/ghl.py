"""Read-only GoHighLevel client. GET only, plus POST /contacts/search (a read).

Tokens: GHL_VANTIVE_PIT for VANTIVE's own location; GHL_TOKEN_<locationId> for a
client sub-account. No write path exists here.
"""
import os
import time

import requests

from .common import redact

BASE = "https://services.leadconnectorhq.com"
VANTIVE_LOCATION = "GY3BivehAQfb1KXvTJtM"
READ_POSTS = {"/contacts/search"}


class GhlError(RuntimeError):
    pass


def token_for(location_id):
    t = os.environ.get(f"GHL_TOKEN_{location_id}", "").strip()
    if not t and location_id == VANTIVE_LOCATION:
        t = os.environ.get("GHL_VANTIVE_PIT", "").strip()
    return t or None


class Ghl:
    def __init__(self, location_id, token=None):
        self.loc = location_id
        self.token = token or token_for(location_id)
        if not self.token:
            raise GhlError("no token for this client")
        self.s = requests.Session()

    def req(self, method, path, params=None, body=None, tries=3):
        if method == "POST" and path not in READ_POSTS:
            raise GhlError("refusing non-read POST")
        if method not in ("GET", "POST"):
            raise GhlError("refusing write method")
        headers = {"Authorization": "Bearer " + self.token, "Version": "2021-07-28", "Accept": "application/json"}
        for attempt in range(tries):
            try:
                r = self.s.request(method, BASE + path, params=params, json=body, headers=headers, timeout=20)
            except requests.RequestException as e:
                if attempt == tries - 1:
                    raise GhlError(f"network error: {type(e).__name__}")
                time.sleep(1 + attempt)
                continue
            if r.status_code in (401, 403):
                raise GhlError("GHL token rejected")
            if r.status_code == 429 or r.status_code >= 500:
                if attempt == tries - 1:
                    raise GhlError(f"HTTP {r.status_code}")
                time.sleep(min(float(r.headers.get("Retry-After") or 2 + 2 * attempt), 10))
                continue
            if r.status_code >= 400:
                raise GhlError(redact(f"GHL {r.status_code} on {path}")[:160])
            return r.json()
        raise GhlError("unreachable")

    def get(self, path, params=None):
        return self.req("GET", path, params=params)

    def search_contacts(self, body):
        return self.req("POST", "/contacts/search", body=body)
