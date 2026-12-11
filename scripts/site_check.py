#!/usr/bin/env python3
"""Website health per client: up, HTTPS, SSL days left, response time, title/description, tel link,
chat widget present (read-only HTTP GET + TLS handshake).
Optional --psi runs Google PageSpeed Insights (mobile, free public API, no key) for a speed score.
Usage:
  venv/bin/python scripts/site_check.py [--client slug] [--psi]
Writes data/site_check/<slug>/<date>.json.
"""
import argparse
import os
import re
import socket
import ssl
import sys
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients  # noqa: E402
from lib.common import add_secret, save_json

add_secret(os.environ.get("PAGESPEED_API_KEY", ""))  # noqa: E402

UA = {"User-Agent": "Mozilla/5.0 (VANTIVE site check)"}


def ssl_days(host):
    ctx = ssl.create_default_context()
    with socket.create_connection((host, 443), timeout=10) as s, ctx.wrap_socket(s, server_hostname=host) as t:
        exp = datetime.strptime(t.getpeercert()["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
    return (exp - datetime.now(timezone.utc)).days


def check(url, psi=False):
    out = {"url": url, "problems": []}
    host = urlparse(url).netloc
    try:
        t0 = time.time()
        r = requests.get(url, headers=UA, timeout=20, allow_redirects=True)
        out.update(status=r.status_code, final_url=r.url, seconds=round(time.time() - t0, 2), kb=round(len(r.content) / 1024))
    except requests.RequestException as e:
        try:
            r = requests.get(url.replace("http://", "https://"), headers=UA, timeout=20)
            out.update(status=r.status_code, final_url=r.url, seconds=None, kb=round(len(r.content) / 1024), note=f"http failed ({type(e).__name__}), https ok")
            out["problems"].append("http:// does not redirect to https")
        except requests.RequestException as e2:
            out.update(status=None, error=type(e2).__name__)
            out["problems"].append("site down")
            return out
    html = r.text
    out["https"] = out["final_url"].startswith("https://")
    out["title"] = (re.search(r"(?is)<title[^>]*>(.*?)</title>", html) or [None, None])[1]
    out["title"] = out["title"].strip()[:90] if out["title"] else None
    out["meta_description"] = bool(re.search(r'(?i)<meta[^>]+name="description"[^>]+content="[^"]{20,}', html))
    out["tel_link"] = "tel:" in html
    out["chat_widget"] = bool(re.search(r"leadconnectorhq|msgsndr|chat-widget|widgets\.leadconnector", html, re.I))
    out["js_app"] = len(re.sub(r"<[^>]+>|\s+", " ", re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", html))) < 1500
    try:
        out["ssl_days_left"] = ssl_days(urlparse(out["final_url"]).netloc or host)
    except Exception as e:
        out["ssl_days_left"] = None
        out["problems"].append(f"SSL check failed ({type(e).__name__})")
    if out["status"] and out["status"] >= 400:
        out["problems"].append(f"HTTP {out['status']}")
    if not out["https"]:
        out["problems"].append("not on https")
    if out.get("ssl_days_left") is not None and out["ssl_days_left"] < 14:
        out["problems"].append(f"SSL expires in {out['ssl_days_left']} days")
    if out.get("seconds") and out["seconds"] > 4:
        out["problems"].append(f"slow ({out['seconds']}s)")
    if not out["title"]:
        out["problems"].append("no page title")
    if not out["meta_description"] and not out["js_app"]:
        out["problems"].append("no meta description")
    if psi:
        try:
            prm = {"url": out["final_url"], "strategy": "mobile"}
            if os.environ.get("PAGESPEED_API_KEY"):
                prm["key"] = os.environ["PAGESPEED_API_KEY"]
            j = requests.get("https://www.googleapis.com/pagespeedonline/v5/runPagespeed", params=prm, timeout=90).json()
            if "error" in j:
                raise RuntimeError(f"PageSpeed HTTP {j['error'].get('code')} (keyless daily quota; set PAGESPEED_API_KEY)" if j["error"].get("code") == 429 else f"PageSpeed HTTP {j['error'].get('code')}")
            out["psi_mobile"] = round(100 * j["lighthouseResult"]["categories"]["performance"]["score"])
            if out["psi_mobile"] < 50:
                out["problems"].append(f"mobile speed score {out['psi_mobile']}")
        except Exception as e:
            out["psi_mobile"] = None
            out["psi_error"] = str(e)[:120]
            out["problems"].append("speed not measured: " + out["psi_error"])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client")
    ap.add_argument("--psi", action="store_true")
    a = ap.parse_args()
    cs = [clients.get(a.client)] if a.client else clients.active()
    print("Website check" + (" (with PageSpeed)" if a.psi else ""))
    for c in cs:
        if not c.get("website"):
            print(f"  {c['name']}: no website on file")
            continue
        r = check(c["website"], a.psi)
        r["client"] = c["slug"]
        save_json("site_check", c["slug"], r)
        bits = [f"{r.get('status')}", f"{r.get('seconds')}s" if r.get("seconds") else "", f"SSL {r.get('ssl_days_left')}d" if r.get("ssl_days_left") is not None else "",
                "chat seen" if r.get("chat_widget") else "chat not seen in HTML", f"speed {r['psi_mobile']}" if r.get("psi_mobile") is not None else ""]
        print(f"  {c['name']}: {' '.join(b for b in bits if b)}{' | ' + '; '.join(r['problems']) if r['problems'] else ' | ok'}")


if __name__ == "__main__":
    main()
