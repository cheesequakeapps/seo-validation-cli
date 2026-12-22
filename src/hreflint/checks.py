"""The rules. Each check yields Issue objects; none of them touches the network."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from fnmatch import fnmatch
from urllib.parse import urljoin, urlsplit

from .page import Page, Site, display_width, normalize_path

RULES: dict[str, tuple[str, str]] = {
    "title-missing": ("error", "Page has no <title>"),
    "title-multiple": ("error", "Page has more than one <title>"),
    "title-long": ("warning", "Title is wider than --title-max"),
    "title-duplicate": ("warning", "Several pages share one title"),
    "description-missing": ("error", "Page has no meta description"),
    "description-multiple": ("error", "Page has more than one meta description"),
    "description-length": ("warning", "Description is outside --description-min/max"),
    "description-duplicate": ("warning", "Several pages share one description"),
    "h1-count": ("error", "Page does not have exactly one non-empty <h1>"),
    "lang-missing": ("error", "<html> has no lang attribute"),
    "canonical-missing": ("error", "Page has no canonical link"),
    "canonical-multiple": ("error", "Page has more than one canonical link"),
    "canonical-relative": ("error", "Canonical is not an absolute URL"),
    "canonical-broken": ("error", "Canonical points to a page that is not in the build"),
    "canonical-elsewhere": ("warning", "Canonical points to a different page"),
    "hreflang-invalid": ("error", "hreflang value is not a valid language code"),
    "hreflang-duplicate": ("error", "One hreflang value points to several URLs"),
    "hreflang-relative": ("error", "hreflang link is not an absolute URL"),
    "hreflang-self": ("error", "hreflang set does not include the page itself"),
    "hreflang-x-default": ("warning", "hreflang set has no x-default"),
    "hreflang-broken": ("error", "hreflang points to a page that is not in the build"),
    "hreflang-no-return": ("error", "The linked language version does not link back"),
    "hreflang-lang-mismatch": ("warning", "hreflang differs from the target page's lang"),
    "link-broken": ("error", "Internal link leads to a missing page or file"),
    "image-alt": ("warning", "Image has no alt attribute"),
}

# language[-Script][-REGION]; UN region codes such as es-419 are not supported by Google
_HREFLANG = re.compile(r"^(x-default|[a-z]{2}(-[a-z]{4})?(-[a-z]{2})?)$", re.IGNORECASE)
_COMMON_MISTAKES = {"uk-ua": "", "en-uk": "use en-GB", "jp": "use ja", "cz": "use cs", "kr": "use ko",
                    "cn": "use zh-Hans", "ua": "use uk", "gr": "use el", "dk": "use da"}


@dataclass(frozen=True)
class Issue:
    rule: str
    file: str
    message: str

    @property
    def severity(self) -> str:
        return RULES[self.rule][0]


@dataclass(frozen=True)
class Options:
    title_max: int = 60
    description_min: int = 100
    description_max: int = 160
    disabled: frozenset[str] = frozenset()
    ignore_links: tuple[str, ...] = ()


def run_checks(site: Site, options: Options = Options()) -> list[Issue]:
    issues: list[Issue] = []
    by_key = {page.key: page for page in site.pages}
    for page in site.pages:
        issues += _links(page, site, options)
        if page.redirect:
            continue
        issues += _images(page)
        if page.indexable:
            issues += _head(page, options)
            issues += _canonical(page, site)
            issues += _hreflang(page, site, by_key)
    issues += _duplicates(site)
    found = {issue for issue in issues if issue.rule not in options.disabled}
    return sorted(found, key=lambda i: (i.file, i.severity, i.rule, i.message))


def _is_absolute(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme in ("http", "https") and bool(parts.netloc)


def _local_path(url: str, site: Site) -> str | None:
    """URL path if the absolute URL belongs to the checked site, otherwise None."""
    if not site.origin:
        return None
    return (urlsplit(url).path or "/") if _host(url) == _host(site.origin) else None


def _host(url: str) -> str:
    return urlsplit(url).netloc.lower()


def _canonical_to_self(page: Page) -> bool:
    return not page.canonicals or normalize_path(urlsplit(page.canonicals[0]).path) == page.key


def _head(page: Page, o: Options) -> Iterator[Issue]:
    if not any(page.titles):
        yield Issue("title-missing", page.file, "no <title>")
    elif len(page.titles) > 1:
        yield Issue("title-multiple", page.file, f"{len(page.titles)} <title> tags")
    elif (width := display_width(page.titles[0])) > o.title_max:
        yield Issue("title-long", page.file, f"title width {width}, maximum {o.title_max}: {page.titles[0]!r}")
    if not any(page.descriptions):
        yield Issue("description-missing", page.file, "no meta description")
    elif len(page.descriptions) > 1:
        yield Issue("description-multiple", page.file, f"{len(page.descriptions)} meta descriptions")
    else:
        width = display_width(page.descriptions[0])
        if not o.description_min <= width <= o.description_max:
            yield Issue("description-length", page.file,
                        f"description width {width}, expected {o.description_min}-{o.description_max}")
    if len(page.h1) != 1:
        yield Issue("h1-count", page.file, f"{len(page.h1)} <h1> tags, expected 1")
    elif not page.h1[0]:
        yield Issue("h1-count", page.file, "<h1> is empty")
    if not page.lang:
        yield Issue("lang-missing", page.file, "<html> has no lang")


def _canonical(page: Page, site: Site) -> Iterator[Issue]:
    if not any(page.canonicals):
        yield Issue("canonical-missing", page.file, "no canonical link")
        return
    if len(page.canonicals) > 1:
        yield Issue("canonical-multiple", page.file, f"{len(page.canonicals)} canonical links")
        return
    url = page.canonicals[0]
    if not _is_absolute(url):
        yield Issue("canonical-relative", page.file, f"canonical is not absolute: {url}")
        return
    path = _local_path(url, site)
    if path is not None and not site.has(path):
        yield Issue("canonical-broken", page.file, f"canonical target is not in the build: {url}")
    elif path is None or normalize_path(path) != page.key:
        yield Issue("canonical-elsewhere", page.file, f"canonical points to another page: {url}")


def _hreflang(page: Page, site: Site, by_key: dict[str, Page]) -> Iterator[Issue]:
    if not page.alternates:
        return
    codes: dict[str, set[str]] = defaultdict(set)
    has_self = False
    for code, url in page.alternates:
        codes[code.lower()].add(url)
        hint = _COMMON_MISTAKES.get(code.lower(), "")
        if hint or not _HREFLANG.match(code):
            yield Issue("hreflang-invalid", page.file, f"invalid hreflang {code!r}" + (f", {hint}" if hint else ""))
        if not _is_absolute(url):
            yield Issue("hreflang-relative", page.file, f"hreflang {code} is not absolute: {url}")
            continue
        path = _local_path(url, site)
        if path is None:
            continue  # another domain: cannot be verified offline
        key = normalize_path(path)
        if key == page.key:
            has_self = True
            target = page
        elif key in by_key:
            target = by_key[key]
            if not any(_local_path(u, site) is not None and normalize_path(urlsplit(u).path) == page.key
                       for _, u in target.alternates):
                yield Issue("hreflang-no-return", page.file, f"{target.file} ({code}) does not link back")
        else:
            yield Issue("hreflang-broken", page.file, f"hreflang {code} target is not in the build: {url}")
            continue
        if code.lower() != "x-default" and target.lang and _primary(code) != _primary(target.lang):
            yield Issue("hreflang-lang-mismatch", page.file,
                        f"hreflang {code} points to {target.file} with lang={target.lang!r}")
    for code, urls in codes.items():
        if len(urls) > 1:
            yield Issue("hreflang-duplicate", page.file, f"hreflang {code} has {len(urls)} different URLs")
    if not has_self:
        yield Issue("hreflang-self", page.file, "hreflang set does not include this page")
    if "x-default" not in codes:
        yield Issue("hreflang-x-default", page.file, "no x-default")


def _primary(code: str) -> str:
    return code.lower().replace("_", "-").split("-")[0]


def _links(page: Page, site: Site, o: Options) -> Iterator[Issue]:
    base = (site.origin or "http://site.invalid") + page.url_path
    for href in page.links:
        try:
            url = urljoin(base, href)
            parts = urlsplit(url)
        except ValueError:
            yield Issue("link-broken", page.file, f"malformed link: {href}")
            continue
        if parts.scheme not in ("http", "https") or _host(url) != _host(base):
            continue
        path = parts.path or "/"
        if not site.has(path) and not any(fnmatch(path, pattern) for pattern in o.ignore_links):
            yield Issue("link-broken", page.file, f"broken link: {href}")


def _images(page: Page) -> Iterator[Issue]:
    for src in page.images_without_alt:
        shown = src if len(src) <= 80 else src[:77] + "..."
        yield Issue("image-alt", page.file, f"image without alt: {shown}")


def _duplicates(site: Site) -> Iterator[Issue]:
    for rule, attribute in (("title-duplicate", "titles"), ("description-duplicate", "descriptions")):
        groups: dict[str, list[Page]] = defaultdict(list)
        for page in site.pages:
            values = getattr(page, attribute)
            if page.indexable and values and values[0] and _canonical_to_self(page):
                groups[values[0]].append(page)
        for pages in groups.values():
            for page in pages[1:]:
                yield Issue(rule, page.file, f"same {attribute[:-1]} as {pages[0].file}")
