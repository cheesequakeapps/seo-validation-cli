"""Read built HTML files into Page objects."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit


def display_width(text: str) -> int:
    """Approximate width in search results: CJK counts as 2, invisible marks as 0."""
    width = 0
    for char in text:
        if unicodedata.category(char) in ("Mn", "Me", "Cf"):
            continue
        width += 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
    return width


def normalize_path(path: str) -> str:
    """Give /a, /a/, /a.html and /a/index.html the same key."""
    path = unquote(path) or "/"
    if path.endswith("/index.html"):
        path = path[: -len("index.html")]
    elif path.endswith(".html"):
        path = path[: -len(".html")]
    return path.rstrip("/") or "/"


@dataclass
class Page:
    file: str
    lang: str = ""
    titles: list[str] = field(default_factory=list)
    descriptions: list[str] = field(default_factory=list)
    h1: list[str] = field(default_factory=list)
    canonicals: list[str] = field(default_factory=list)
    alternates: list[tuple[str, str]] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    images_without_alt: list[str] = field(default_factory=list)
    noindex: bool = False
    redirect: bool = False

    @property
    def url_path(self) -> str:
        path = "/" + self.file
        if path.endswith("/index.html"):
            path = path[: -len("index.html")]
        return quote(path)

    @property
    def key(self) -> str:
        return normalize_path(self.url_path)

    @property
    def indexable(self) -> bool:
        return not (self.noindex or self.redirect or self.key == "/404")


class _Parser(HTMLParser):
    def __init__(self, page: Page) -> None:
        super().__init__(convert_charrefs=True)
        self.page = page
        self._capture: str | None = None
        self._text: list[str] = []
        self._svg_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {name: value or "" for name, value in attrs}
        page = self.page
        if tag == "svg":
            self._svg_depth += 1
        elif tag == "html":
            page.lang = a.get("lang", "").strip()
        elif tag == "h1" or (tag == "title" and not self._svg_depth):
            self._finish()
            self._capture, self._text = tag, []
        elif tag == "meta":
            self._meta(a)
        elif tag == "link":
            rel = a.get("rel", "").lower().split()
            href = a.get("href", "").strip()
            if "canonical" in rel:
                page.canonicals.append(href)
            elif "alternate" in rel and "hreflang" in a:
                page.alternates.append((a["hreflang"].strip(), href))
        elif tag == "a" and a.get("href", "").strip():
            page.links.append(a["href"].strip())
        elif tag == "img" and "alt" not in a:
            page.images_without_alt.append(a.get("src", ""))
        if tag == "img" and self._capture == "h1":
            self._text.append(a.get("alt", ""))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag == "svg":
            self._svg_depth -= 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "svg" and self._svg_depth:
            self._svg_depth -= 1
        elif tag == self._capture:
            self._finish()

    def handle_data(self, data: str) -> None:
        if self._capture:
            self._text.append(data)

    def close(self) -> None:
        super().close()
        self._finish()

    def _finish(self) -> None:
        if self._capture:
            text = " ".join("".join(self._text).split())
            (self.page.h1 if self._capture == "h1" else self.page.titles).append(text)
        self._capture = None

    def _meta(self, a: dict[str, str]) -> None:
        name = a.get("name", "").lower()
        content = " ".join(a.get("content", "").split())
        if name == "description":
            self.page.descriptions.append(content)
        elif name in ("robots", "googlebot"):
            rules = {part.strip() for part in content.lower().split(",")}
            self.page.noindex |= bool(rules & {"noindex", "none"})
        elif a.get("http-equiv", "").lower() == "refresh" and "url=" in content.lower():
            self.page.redirect = True


def parse_page(html: str, file: str) -> Page:
    page = Page(file=file)
    parser = _Parser(page)
    parser.feed(html)
    parser.close()
    return page


@dataclass
class Site:
    pages: list[Page]
    files: set[str]
    origin: str

    @classmethod
    def load(cls, root: Path, origin: str | None = None) -> Site:
        paths = sorted(p for p in root.rglob("*") if p.is_file())
        files = {p.relative_to(root).as_posix() for p in paths}
        pages = [
            parse_page(p.read_text(encoding="utf-8", errors="replace"), p.relative_to(root).as_posix())
            for p in paths
            if p.suffix.lower() == ".html"
        ]
        return cls(pages, files, (origin or _guess_origin(pages)).rstrip("/"))

    def has(self, path: str) -> bool:
        """True if a URL path is served by some file of the build."""
        rel = unquote(path).lstrip("/")
        if rel in self.files:
            return True
        rel = rel.rstrip("/")
        return any(name in self.files for name in (f"{rel}/index.html".lstrip("/"), f"{rel}.html"))


def _guess_origin(pages: list[Page]) -> str:
    counts: dict[str, int] = {}
    for page in pages:
        for url in page.canonicals:
            parts = urlsplit(url)
            if parts.scheme in ("http", "https") and parts.netloc:
                origin = f"{parts.scheme}://{parts.netloc}"
                counts[origin] = counts.get(origin, 0) + 1
    return max(counts, key=lambda o: counts[o]) if counts else ""
