#!/usr/bin/env python3
"""Check the links in a built Hugo site: each page, file and #anchor that they point to.

Hugo examines that a linked page exists, but not that its #anchor exists. This script reads each HTML file of
the built site and reports each internal reference that has no target. It examines <a href> links, <link href>
resources, SVG <use> icons and the destination of an alias page.

With --published-urls, the script also compares the site with a list of all published page URLs. It reports a
listed URL that the site does not have, and a page that is not in the list.

Usage:
  scripts/check-docs-links.py docs/public --hugo-config docs/hugo.toml \
      --published-urls docs/published-urls.txt
  scripts/check-docs-links.py docs/public --base-url https://doug.sh/docs/obsbot-tiny2/
The exit status is 0 if each internal reference has a target and the list is correct, and 1 if not.
"""

import argparse
import re
import sys
import tomllib
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

# The content of a meta refresh is "<seconds>; url=<destination>". The url part can have quotes.
_REFRESH_DESTINATION = re.compile(r"""^\s*\d*\s*[;,]\s*url\s*=\s*['"]?([^'"]+?)['"]?\s*$""", re.IGNORECASE)


class _PageScanner(HTMLParser):
    """Collect the ids that a page or SVG file defines, and the targets that it refers to."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.defined_ids = set()
        self.references = []

    def handle_starttag(self, tag, attrs):
        attribute_values = dict(attrs)
        if attribute_values.get("id"):
            self.defined_ids.add(attribute_values["id"])
        if tag == "a" and attribute_values.get("name"):
            self.defined_ids.add(attribute_values["name"])
        if tag in ("a", "link") and attribute_values.get("href"):
            self.references.append(attribute_values["href"])
        if tag == "use":
            use_target = attribute_values.get("href") or attribute_values.get("xlink:href")
            if use_target:
                self.references.append(use_target)
        if tag == "meta" and (attribute_values.get("http-equiv") or "").lower() == "refresh":
            refresh_match = _REFRESH_DESTINATION.match(attribute_values.get("content") or "")
            if refresh_match:
                self.references.append(refresh_match.group(1))

    # A self-closing tag, such as <use .../> in SVG, can also hold a reference.
    handle_startendtag = handle_starttag


def _scan_file(file_path):
    scanner = _PageScanner()
    scanner.feed(file_path.read_text(encoding="utf-8", errors="replace"))
    return scanner


def _with_trailing_slash(url):
    # Without a final slash, urljoin removes the last path segment of the base URL.
    return url if url.endswith("/") else url + "/"


def _page_url(site_root, html_path, base_url):
    relative_path = html_path.relative_to(site_root).as_posix()
    if relative_path.endswith("index.html"):
        relative_path = relative_path[: -len("index.html")]
    return urljoin(base_url, relative_path)


def _file_for_url_path(site_root, base_path, url_path):
    """Return the file of the built site for url_path. Return None if url_path is outside the site."""
    if not url_path.startswith(base_path):
        return None
    site_relative_path = unquote(url_path[len(base_path):])
    candidate = site_root / site_relative_path
    if site_relative_path == "" or site_relative_path.endswith("/"):
        return candidate / "index.html"
    if candidate.is_dir():
        return candidate / "index.html"
    return candidate


def _fragment_is_defined(fragment, target_file, scanned_files):
    target_scan = scanned_files.get(target_file.resolve())
    if target_scan is None:
        return False
    if fragment in target_scan.defined_ids:
        return True
    # A browser goes to the top of a page for #top, also without such an id.
    return target_file.suffix == ".html" and fragment.lower() == "top"


def find_broken_links(site_root, base_url):
    """Find each internal reference that has no target file or anchor.

    Return a list of (page, href, problem) tuples. The page path is relative to site_root.
    """
    site_root = Path(site_root)
    base_url = _with_trailing_slash(base_url)
    base_parts = urlsplit(base_url)
    base_path = base_parts.path
    html_files = sorted(site_root.rglob("*.html"))
    svg_files = sorted(site_root.rglob("*.svg"))
    scanned_files = {file_path.resolve(): _scan_file(file_path) for file_path in html_files + svg_files}
    broken_links = []
    for html_path in html_files:
        page_url = _page_url(site_root, html_path, base_url)
        page_name = html_path.relative_to(site_root).as_posix()
        for href in scanned_files[html_path.resolve()].references:
            absolute_url = urlsplit(urljoin(page_url, href))
            if absolute_url.scheme not in ("http", "https"):
                continue
            if (absolute_url.scheme, absolute_url.netloc) != (base_parts.scheme, base_parts.netloc):
                continue
            target_file = _file_for_url_path(site_root, base_path, absolute_url.path)
            if target_file is None:
                continue
            if not target_file.is_file():
                problem = "no such page" if target_file.suffix == ".html" else "no such file"
                broken_links.append((page_name, href, problem))
                continue
            fragment = unquote(absolute_url.fragment)
            if not fragment or target_file.suffix not in (".html", ".svg"):
                continue
            if not _fragment_is_defined(fragment, target_file, scanned_files):
                broken_links.append((page_name, href, f"no anchor #{fragment}"))
    return broken_links


def read_published_urls(list_path):
    """Return the page URLs in the list, for example /faq/. Ignore empty lines and # comments."""
    published_urls = []
    for list_line in Path(list_path).read_text(encoding="utf-8").splitlines():
        published_url = list_line.strip()
        if not published_url or published_url.startswith("#"):
            continue
        if not (published_url.startswith("/") and published_url.endswith("/")):
            raise ValueError(f"{list_path}: {published_url!r} must start and end with a slash")
        published_urls.append(published_url)
    return published_urls


def compare_published_urls(site_root, published_urls):
    """Return the listed URLs that the site does not have, and the pages that are not in the list.

    An alias page is also a page, because the old URL continues to operate.
    """
    site_root = Path(site_root)
    built_urls = set()
    for index_path in site_root.rglob("index.html"):
        page_directory = index_path.parent.relative_to(site_root).as_posix()
        built_urls.add("/" if page_directory == "." else f"/{page_directory}/")
    return sorted(set(published_urls) - built_urls), sorted(built_urls - set(published_urls))


def base_url_from_hugo_config(config_path):
    """Return the baseURL of a Hugo TOML configuration file."""
    with open(config_path, "rb") as config_file:
        hugo_config = tomllib.load(config_file)
    # The letter case of a Hugo configuration key is not important.
    for config_key, config_value in hugo_config.items():
        if config_key.lower() == "baseurl" and isinstance(config_value, str) and config_value:
            return config_value
    raise ValueError(f"{config_path} sets no baseURL")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Check the internal links, resources and anchors of a built Hugo site."
    )
    parser.add_argument("site_root", help="the built site, for example docs/public")
    base_url_source = parser.add_mutually_exclusive_group(required=True)
    base_url_source.add_argument(
        "--hugo-config", help="the Hugo configuration file that sets baseURL, for example docs/hugo.toml"
    )
    base_url_source.add_argument(
        "--base-url", help="the baseURL of the site"
    )
    parser.add_argument(
        "--published-urls", help="the list of all published page URLs, for example docs/published-urls.txt"
    )
    arguments = parser.parse_args(argv)
    site_root = Path(arguments.site_root)
    if not (site_root / "index.html").is_file():
        print(f"ERROR: {site_root} has no index.html. Build the site first.", file=sys.stderr)
        return 1
    if arguments.hugo_config:
        try:
            base_url = base_url_from_hugo_config(arguments.hugo_config)
        except (OSError, ValueError) as config_error:
            print(f"ERROR: {config_error}", file=sys.stderr)
            return 1
    else:
        base_url = arguments.base_url
    gone_urls, unlisted_urls = [], []
    if arguments.published_urls:
        try:
            published_urls = read_published_urls(arguments.published_urls)
        except (OSError, ValueError) as list_error:
            print(f"ERROR: {list_error}", file=sys.stderr)
            return 1
        gone_urls, unlisted_urls = compare_published_urls(site_root, published_urls)
    for gone_url in gone_urls:
        print(
            f"{gone_url}: the site does not have this published page. "
            "Add the URL to `aliases:` of the page that replaces it."
        )
    for unlisted_url in unlisted_urls:
        print(f"{unlisted_url}: the list does not have this page. Add the URL to {arguments.published_urls}.")
    broken_links = find_broken_links(site_root, base_url)
    for page_name, href, problem in broken_links:
        print(f"{page_name}: {href}: {problem}")
    if broken_links:
        print(f"{len(broken_links)} broken internal link(s).", file=sys.stderr)
    if gone_urls or unlisted_urls:
        print(
            f"{len(gone_urls)} published URL(s) not in the site, {len(unlisted_urls)} page(s) not in the list.",
            file=sys.stderr,
        )
    if broken_links or gone_urls or unlisted_urls:
        return 1
    print("Each internal link, resource and anchor has a target.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
