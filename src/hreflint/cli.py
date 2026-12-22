"""Command line interface."""

from __future__ import annotations

import argparse
import datetime
import json
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from . import __version__
from .checks import RULES, Issue, Options, run_checks
from .indexnow import build_payloads, find_key, sitemap_urls, submit
from .page import Site


def _date(value: str) -> str:
    try:
        return datetime.date.fromisoformat(value).isoformat()
    except ValueError:
        raise argparse.ArgumentTypeError("expected a date like 2026-01-31") from None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hreflint", description="SEO linter for static, multilingual websites.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    check = commands.add_parser("check", help="check a build folder")
    check.add_argument("root", type=Path, help="build folder, for example dist")
    check.add_argument("--site", help="site origin, for example https://example.com (default: from canonicals)")
    check.add_argument("--format", choices=("text", "json", "github"), default="text")
    check.add_argument("--strict", action="store_true", help="exit with 1 on warnings too")
    check.add_argument("--disable", action="append", default=[], metavar="RULE", choices=list(RULES),
                       help="turn a rule off (repeatable)")
    check.add_argument("--ignore-link", action="append", default=[], metavar="GLOB",
                       help="URL path pattern not to report as broken, for example '/api/*' (repeatable)")
    check.add_argument("--title-max", type=int, default=60)
    check.add_argument("--description-min", type=int, default=100)
    check.add_argument("--description-max", type=int, default=160)

    commands.add_parser("rules", help="list all rules")

    now = commands.add_parser("indexnow", help="submit sitemap URLs to IndexNow")
    now.add_argument("root", type=Path, help="build folder with sitemap*.xml")
    now.add_argument("--key", help="IndexNow key (default: found in <key>.txt in the build folder)")
    now.add_argument("--since", type=_date, metavar="YYYY-MM-DD", help="only URLs with lastmod on or after this date")
    now.add_argument("--dry-run", action="store_true", help="print the URLs and send nothing")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "rules":
        for name, (severity, text) in RULES.items():
            print(f"{name:24} {severity:8} {text}")
        return 0
    if not args.root.is_dir():
        return _fail(f"not a folder: {args.root}")
    return _check(args) if args.command == "check" else _indexnow(args)


def _fail(message: str) -> int:
    print(f"hreflint: {message}", file=sys.stderr)
    return 2


def _check(args: argparse.Namespace) -> int:
    if args.site and not args.site.startswith(("http://", "https://")):
        return _fail("--site must start with http:// or https://")
    site = Site.load(args.root, args.site)
    if not site.pages:
        return _fail(f"no .html files in {args.root}")
    options = Options(args.title_max, args.description_min, args.description_max,
                      frozenset(args.disable), tuple(args.ignore_link))
    issues = run_checks(site, options)
    counts = Counter(issue.severity for issue in issues)
    if args.format == "json":
        print(json.dumps({
            "pages": len(site.pages), "errors": counts["error"], "warnings": counts["warning"],
            "issues": [{"rule": i.rule, "severity": i.severity, "file": i.file, "message": i.message}
                       for i in issues],
        }, ensure_ascii=False, indent=2))
    else:
        (_print_github if args.format == "github" else _print_text)(issues, args.root)
        print(f"{len(site.pages)} pages, {counts['error']} errors, {counts['warning']} warnings")
    return 1 if counts["error"] or (args.strict and counts["warning"]) else 0


def _print_text(issues: list[Issue], root: Path) -> None:
    current = None
    for issue in issues:
        if issue.file != current:
            print(f"{chr(10) if current else ''}{issue.file}")
            current = issue.file
        print(f"  {issue.severity:7}  {issue.rule:22}  {issue.message}")
    if issues:
        print()


def _print_github(issues: list[Issue], root: Path) -> None:
    def escape(text: str, prop: bool = False) -> str:
        text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        return text.replace(":", "%3A").replace(",", "%2C") if prop else text

    for i in issues:
        file = escape((root / i.file).as_posix(), prop=True)
        print(f"::{i.severity} file={file},title={i.rule}::{escape(i.message)}")


def _indexnow(args: argparse.Namespace) -> int:
    try:
        urls = sitemap_urls(args.root, args.since)
    except ET.ParseError as error:
        return _fail(f"cannot read sitemap: {error}")
    if not urls:
        print("no URLs to submit")
        return 0
    if args.dry_run:
        print("\n".join(urls))
        print(f"{len(urls)} URLs, nothing sent")
        return 0
    key = args.key or find_key(args.root)
    if not key:
        return _fail("no IndexNow key: pass --key or put <key>.txt in the build folder")
    try:
        for payload in build_payloads(urls, key):
            print(f"sent {len(payload['urlList'])} URLs: HTTP {submit(payload)}")  # type: ignore[arg-type]
    except (ValueError, OSError) as error:
        return _fail(str(error))
    return 0
