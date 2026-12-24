"""Read the private website delivery scope. Never infer control from the URL."""


def website_owner(client):
    if client.get("slug") == "cynthia":
        return "external"
    value = client.get("website_owner")
    return value if value in ("external", "vantive") else "unknown"


def website_handoff(client):
    owner = website_owner(client)
    if owner == "external":
        return "external", ["Public audit only. Keep site edits and form delivery outside Vantive sign-off."]
    if owner == "unknown":
        return "unknown", ["Confirm website ownership before edits. Continue independent Google checks."]
    qa = client.get("website_qa") or {}
    checks = {
        "mobile_cta": "Verify mobile call and quote controls with chat open",
        "desktop_cta": "Verify desktop navigation and contact controls",
        "form_failure": "Verify offline and rejected forms preserve the enquiry",
        "form_delivery": "Verify receipt, opportunity and alert with an approved test",
    }
    if not client.get("website_url") or qa.get("url") != client.get("website_url"):
        return "managed", ["Record QA against the current live website address"]
    if not client.get("ghl_location_id") or qa.get("location") != client.get("ghl_location_id"):
        return "managed", ["Verify the website's HighLevel destination"]
    return "managed", [text for key, text in checks.items() if qa.get(key) is not True]
