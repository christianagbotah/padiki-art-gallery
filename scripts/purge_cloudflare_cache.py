"""Purge the Padiki Cloudflare zone after receiving scoped Cloudflare API credentials.

Required environment (private, server-only):
  PADIKI_CLOUDFLARE_ZONE_ID
  PADIKI_CLOUDFLARE_API_TOKEN (zone Cache Purge permission)
Never log or print tokens.
"""
import json
import os
import re
import sys
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

zone = os.getenv("PADIKI_CLOUDFLARE_ZONE_ID", "").strip()
token = os.getenv("PADIKI_CLOUDFLARE_API_TOKEN", "").strip()
if not re.fullmatch(r"[0-9a-fA-F]{32}", zone) or not token:
    raise SystemExit("Cloudflare cache purge not run: a zone ID and scoped purge API token are required.")
url = f"https://api.cloudflare.com/client/v4/zones/{zone}/purge_cache"
body = json.dumps({"purge_everything": True}).encode()
req = Request(url, data=body, method="POST", headers={
    "Authorization": "Bearer " + token,
    "Content-Type": "application/json",
    "Accept": "application/json",
})
try:
    with urlopen(req, timeout=20) as response:
        data = json.loads(response.read(100_000))
except (HTTPError, URLError, ValueError) as exc:
    raise SystemExit("Cloudflare purge API call was unsuccessful: " + type(exc).__name__)
if not data.get("success"):
    raise SystemExit("Cloudflare did not confirm cache purge.")
print("Cloudflare confirmed a cache purge for the Padiki Art Gallery zone.")
