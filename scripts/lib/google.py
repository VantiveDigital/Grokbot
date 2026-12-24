"""Google OAuth (refresh token) + read-only GET helper for GBP / Gmail.

Only GET is allowed, except Gmail modify (labels/archive), which callers must
request explicitly through gmail_modify(). No PATCH/DELETE paths exist here.
"""
import os
import time

import requests

from .common import add_secret, redact

TOKEN_URL = "https://oauth2.googleapis.com/token"
ACCOUNTS = "https://mybusinessaccountmanagement.googleapis.com/v1"
INFO = "https://mybusinessbusinessinformation.googleapis.com/v1"
PERFORMANCE = "https://businessprofileperformance.googleapis.com/v1"
V4 = "https://mybusiness.googleapis.com/v4"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"

_TOKEN = {"value": None, "exp": 0}
_S = requests.Session()


class GoogleError(RuntimeError):
    pass


def access_token():
    if _TOKEN["value"] and time.time() < _TOKEN["exp"] - 60:
        return _TOKEN["value"]
    cid, sec, rt = (os.environ.get(k, "").strip() for k in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GBP_REFRESH_TOKEN"))
    if not (cid and sec and rt):
        raise GoogleError("Google credentials missing (GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET / GBP_REFRESH_TOKEN)")
    r = _S.post(TOKEN_URL, data={"client_id": cid, "client_secret": sec, "refresh_token": rt, "grant_type": "refresh_token"}, timeout=20)
    if r.status_code != 200:
        raise GoogleError(redact(f"token refresh failed: HTTP {r.status_code} {r.text[:120]}"))
    j = r.json()
    _TOKEN["value"] = j["access_token"]
    _TOKEN["exp"] = time.time() + int(j.get("expires_in", 3600))
    add_secret(_TOKEN["value"])
    return _TOKEN["value"]


def _req(method, url, params=None, body=None, tries=3):
    for attempt in range(tries):
        try:
            r = _S.request(method, url, params=params, json=body, timeout=30,
                           headers={"Authorization": "Bearer " + access_token()})
        except requests.RequestException as e:
            if attempt == tries - 1:
                raise GoogleError(f"network error: {type(e).__name__}")
            time.sleep(1 + attempt)
            continue
        if r.status_code == 429 or r.status_code >= 500:
            if attempt == tries - 1:
                raise GoogleError(f"HTTP {r.status_code}")
            time.sleep(2 + 2 * attempt)
            continue
        if r.status_code >= 400:
            msg = ""
            try:
                msg = r.json().get("error", {}).get("message", "")
            except Exception:
                pass
            raise GoogleError(redact(f"HTTP {r.status_code} {msg}".strip())[:200])
        return r.json() if r.text else {}
    raise GoogleError("unreachable")


def get(url, params=None):
    return _req("GET", url, params=params)


def gmail_modify(path, body):
    """The only write: Gmail label add/remove. Callers guard this behind --apply.
    Refuses anything that touches TRASH/SPAM or is not a modify endpoint."""
    if not path.endswith("/modify"):
        raise GoogleError("refusing non-modify Gmail write")
    for k in ("addLabelIds", "removeLabelIds"):
        for lid in body.get(k, []) or []:
            if lid in ("TRASH", "SPAM"):
                raise GoogleError("refusing to trash/spam")
    if any(x != "INBOX" for x in body.get("removeLabelIds", []) or []):
        raise GoogleError("refusing: only INBOX may be removed (archive)")
    if set(body) - {"addLabelIds", "removeLabelIds"}:
        raise GoogleError("refusing unknown modify fields")
    return _req("POST", GMAIL + path, body=body, tries=1)


def list_accounts():
    out, tok = [], None
    while True:
        j = get(f"{ACCOUNTS}/accounts", {"pageSize": 20, **({"pageToken": tok} if tok else {})})
        out += j.get("accounts", [])
        tok = j.get("nextPageToken")
        if not tok:
            return out


LOCATION_MASK = "name,title,storeCode,phoneNumbers,categories,storefrontAddress,websiteUri,serviceArea,metadata,latlng,openInfo,profile,serviceItems,labels"


def list_locations(account, read_mask=LOCATION_MASK):
    out, tok = [], None
    while True:
        p = {"readMask": read_mask, "pageSize": 100}
        if tok:
            p["pageToken"] = tok
        j = get(f"{INFO}/{account}/locations", p)
        out += j.get("locations", [])
        tok = j.get("nextPageToken")
        if not tok:
            return out


def get_location(location, read_mask=LOCATION_MASK):
    return get(f"{INFO}/{location}", {"readMask": read_mask})
