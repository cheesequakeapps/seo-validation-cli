"""Submit sitemap URLs to IndexNow (Bing, Yandex, Seznam, Naver and others)."""

from __future__ import annotations

import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit

ENDPOINT = "https://api.indexnow.org/indexnow"
BATCH = 10_000
_KEY = re.compile(r"^[A-Za-z0-9-]{8,128}$")


def sitemap_urls(root: Path, since: str | None = None) -> list[str]:
    """Page URLs from every sitemap*.xml in the build; `since` filters by lastmod (YYYY-MM-DD)."""
    urls: dict[str, None] = {}
    for path in sorted(root.rglob("sitemap*.xml")):
        for node in ET.parse(path).getroot().iterfind("{*}url"):
            loc = (node.findtext("{*}loc") or "").strip()
            lastmod = (node.findtext("{*}lastmod") or "").strip()
            if loc and (since is None or lastmod[:10] >= since):
                urls[loc] = None
    return list(urls)


def find_key(root: Path) -> str | None:
    """Find the IndexNow key file: <key>.txt whose content is the key itself."""
    for path in sorted(root.glob("*.txt")):
        if _KEY.match(path.stem) and path.read_text(encoding="utf-8", errors="replace").strip() == path.stem:
            return path.stem
    return None


def build_payloads(urls: list[str], key: str) -> list[dict[str, object]]:
    hosts = {urlsplit(url).netloc for url in urls}
    if len(hosts) != 1:
        raise ValueError(f"expected URLs of one host, got: {', '.join(sorted(hosts)) or 'none'}")
    if not _KEY.match(key):
        raise ValueError("key must be 8-128 characters: letters, digits, hyphens")
    host = hosts.pop()
    return [{"host": host, "key": key, "urlList": urls[i:i + BATCH]} for i in range(0, len(urls), BATCH)]


def submit(payload: dict[str, object], endpoint: str = ENDPOINT) -> int:
    request = urllib.request.Request(
        endpoint, data=json.dumps(payload).encode(), method="POST",
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return int(response.status)
