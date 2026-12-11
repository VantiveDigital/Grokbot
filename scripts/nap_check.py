#!/usr/bin/env python3
"""Website vs Google profile: name, phone and postcode (port of Groundwork nap-check.ts).

Fetches the client's site (home page + up to 6 same-site pages, contact/about first), strips HTML,
and checks: profile name appears (case-insensitive), profile phone digits appear (UK 44->0 handled),
postcode appears (spaces ignored) when the profile shows an address. Also lists phone numbers found
on the site. HTTP GET only. Phone/name/postcode come live from the GBP API.
Usage:
  venv/bin/python scripts/nap_check.py --client aec-wood-flooring [--url https://...] [--all]
Writes data/nap_check/<slug>/<date>.json.
"""
import argparse
import html as h
import os
import re
import sys
from urllib.parse import urljoin, urlparse

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import clients, google  # noqa: E402
from lib.common import redact, save_json  # noqa: E402

UA = {"User-Agent": "Mozilla/5.0 (VANTIVE NAP check)"}
UK_PHONE = re.compile(r"(?:\+44\s?\(?0?\)?\s?|\b0)(?:\d[\s-]?){9,10}\b")


def text_of(page):
    page = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", page)
    links = " ".join(re.findall(r'href="tel:([^"]+)"', page))
    return h.unescape(re.sub(r"<[^>]+>", " ", page)) + " " + links


def digits(s):
    d = re.sub(r"\D", "", s or "")
    return "0" + d[2:] if d.startswith("44") else d


def crawl(url, limit=7):
    pages, seen, queue = [], set(), [url]
    host = urlparse(url).netloc.replace("www.", "")
    while queue and len(pages) < limit:
        u = queue.pop(0)
        if u in seen:
            continue
        seen.add(u)
        try:
            r = requests.get(u, headers=UA, timeout=15, allow_redirects=True)
        except requests.RequestException as e:
            pages.append({"url": u, "error": type(e).__name__})
            continue
        if r.status_code >= 400 or "html" not in r.headers.get("content-type", ""):
            pages.append({"url": u, "status": r.status_code})
            continue
        pages.append({"url": r.url, "status": r.status_code, "text": text_of(r.text)})
        links = [urljoin(r.url, x) for x in re.findall(r'href="([^"#]+)"', r.text)]
        links = [x.split("?")[0] for x in links if urlparse(x).netloc.replace("www.", "") == host and not re.search(r"\.(jpg|png|pdf|webp|svg|css|js)$", x, re.I)]
        links.sort(key=lambda x: 0 if re.search(r"contact|about", x, re.I) else 1)
        queue += [x for x in links if x not in seen]
    return pages


def render_js(urls):
    from playwright.sync_api import sync_playwright
    out = []
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        pg = b.new_page()
        for u in urls:
            pg.goto(u, timeout=20000, wait_until="networkidle")
            out.append(pg.inner_text("body"))
            out.append(" ".join(a.get_attribute("href") or "" for a in pg.query_selector_all("a[href^='tel:']")))
        b.close()
    return " ".join(out)


def check(c, url):
    loc = google.get_location(c["gbp_location_id"], "title,phoneNumbers,storefrontAddress,websiteUri,serviceArea")
    name = loc.get("title") or c["name"]
    phone = (loc.get("phoneNumbers") or {}).get("primaryPhone") or c.get("gbp_phone")
    pc = (loc.get("storefrontAddress") or {}).get("postalCode")
    hidden = (loc.get("serviceArea") or {}).get("businessType") == "CUSTOMER_LOCATION_ONLY"
    url = url or loc.get("websiteUri") or c.get("website")
    if not url:
        return {"client": c["slug"], "error": "no website on the profile or in clients.json"}
    pages = crawl(url)
    if not any(p.get("text") for p in pages) and url.startswith("http://"):
        url = "https://" + url[7:]
        pages += crawl(url)
    text = " ".join(p.get("text", "") for p in pages)
    rendered = False
    if any(p.get("text") for p in pages) and len(re.sub(r"\s+", " ", text)) < 3000:
        # JavaScript-built site (e.g. Vite/React): render a few pages in headless Chrome.
        try:
            text += " " + render_js([p["url"] for p in pages if p.get("text")][:4])
            rendered = True
        except Exception:
            pass
    if not any(p.get("text") for p in pages):
        return {"client": c["slug"], "url": url, "error": "site unreachable: " + ", ".join(str(p.get("error") or p.get("status")) for p in pages[:2]),
                "status": "site_down", "pages": pages}
    found_phones = sorted({digits(m.group(0)) for m in UK_PHONE.finditer(text) if len(digits(m.group(0))) in (10, 11)})
    res = {"client": c["slug"], "url": url, "profile": {"name": name, "phone": phone, "postcode": pc, "address_hidden": hidden},
           "name_match": name.lower() in text.lower(),
           "phone_match": (digits(phone) in digits(text)) if phone else None,
           "postcode_match": (re.sub(r"\s", "", pc).upper() in re.sub(r"\s", "", text).upper()) if pc else None,
           "phones_on_site": found_phones, "js_rendered": rendered, "pages": [{k: v for k, v in p.items() if k != "text"} for p in pages]}
    res["problems"] = [k for k in ("name_match", "phone_match", "postcode_match") if res[k] is False]
    res["status"] = "needs_fix" if res["problems"] else "ok"
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client")
    ap.add_argument("--url")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    cs = clients.active() if a.all or not a.client else [clients.get(a.client)]
    for c in cs:
        if not c.get("gbp_location_id"):
            continue
        try:
            r = check(c, a.url)
        except Exception as e:
            print(f"{c['name']}: ERROR {redact(e)[:120]}")
            continue
        if "error" in r:
            if r.get("status") == "site_down":
                save_json("nap_check", c["slug"], r)
            print(f"{c['name']}: {r['error']}")
            continue
        path = save_json("nap_check", c["slug"], r)
        yn = lambda v: "n/a" if v is None else ("ok" if v else "MISSING")
        other = [p for p in r["phones_on_site"] if p != digits(r["profile"]["phone"] or "")]
        print(f"{c['name']}: name {yn(r['name_match'])}, phone {yn(r['phone_match'])}, postcode {yn(r['postcode_match'])} "
              f"({len([p for p in r['pages'] if p.get('status') == 200])} pages){'; other numbers on site: ' + ', '.join(other[:3]) if other else ''}")
        if len(cs) == 1:
            print(f"  saved {path}")


if __name__ == "__main__":
    main()
