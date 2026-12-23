#!/usr/bin/env python3
"""Checks for the built site (public/). Standard library only.

Usage (from repo root):
    hugo --gc --minify && python3 tests/check_site.py

Runs in CI after the build and before deploy; any failure stops the deploy.
Each check prints one line; failures list the offending pages/values.
"""
from __future__ import annotations

import json
import re
import sys
import tomllib
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent
PUB = ROOT / "public"
CONFIG = tomllib.loads((ROOT / "hugo.toml").read_text())
BASE = CONFIG["baseURL"].rstrip("/")
HOST = urlparse(BASE).netloc
PAGER = CONFIG["pagination"]["pagerSize"]

failures: list[str] = []


def check(name: str, problems: list[str]) -> None:
    if problems:
        failures.append(name)
        print(f"FAIL  {name} ({len(problems)})")
        for p in problems[:25]:
            print(f"        - {p}")
        if len(problems) > 25:
            print(f"        ... and {len(problems) - 25} more")
    else:
        print(f"ok    {name}")


# ------------------------------------------------------------------ parsing helpers

class Page(HTMLParser):
    """Collects the bits of a built page the checks need."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.refs: list[tuple[str, str]] = []   # (attribute, url)
        self.ids: list[str] = []
        self.imgs: list[dict] = []
        self.meta: dict[str, str] = {}
        self.canonical = ""
        self.jsonld: list[str] = []
        self.links: list[tuple[str, str, str]] = []  # (href, class of enclosing nav, text)
        self._in_jsonld = False
        self._buf = ""
        self._nav_stack: list[str] = []
        self._a: tuple[str, str] | None = None
        self._a_text = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.append(a["id"])
        for attr in ("href", "src"):
            if a.get(attr):
                self.refs.append((attr, a[attr]))
        if a.get("srcset"):
            for cand in a["srcset"].split(","):
                self.refs.append(("srcset", cand.strip().split(" ")[0]))
        for u in re.findall(r"url\(['\"]?([^'\")]+)", a.get("style", "")):
            self.refs.append(("style", u))
        if tag == "img":
            self.imgs.append(a)
        if tag == "meta":
            key = a.get("name") or a.get("property")
            if key:
                self.meta[key] = a.get("content", "")
        if tag == "link" and a.get("rel") == "canonical":
            self.canonical = a.get("href", "")
        if tag == "script" and a.get("type") == "application/ld+json":
            self._in_jsonld, self._buf = True, ""
        if tag == "nav":
            self._nav_stack.append(a.get("class", ""))
        if tag == "a" and a.get("href"):
            self._a, self._a_text = (a["href"], self._nav_stack[-1] if self._nav_stack else ""), ""

    def handle_endtag(self, tag):
        if tag == "script" and self._in_jsonld:
            self.jsonld.append(self._buf)
            self._in_jsonld = False
        if tag == "nav" and self._nav_stack:
            self._nav_stack.pop()
        if tag == "a" and self._a:
            self.links.append((self._a[0], self._a[1], self._a_text.strip()))
            self._a = None

    def handle_data(self, data):
        if self._in_jsonld:
            self._buf += data
        if self._a:
            self._a_text += data


def parse(path: Path) -> Page:
    p = Page()
    p.feed(path.read_text(errors="replace"))
    return p


def is_redirect(path: Path) -> bool:
    return 'http-equiv=refresh' in path.read_text(errors="replace")[:600]


def resolve(url_path: str) -> Path | None:
    """Map a site path to the file GitHub Pages would serve, or None."""
    p = unquote(url_path).split("#")[0].split("?")[0]
    f = PUB / p.lstrip("/")
    if f.is_file():
        return f
    if (f / "index.html").is_file():
        return f / "index.html"
    return None


def local_path(url: str) -> str | None:
    """Site-relative path for internal URLs; None for external/special ones."""
    if url.startswith(("mailto:", "tel:", "data:", "javascript:", "#")):
        return None
    u = urlparse(url)
    if u.scheme and u.netloc != HOST:
        return None
    if url.startswith("//"):
        return None
    return u.path or "/"


def front_matter(md: Path) -> dict:
    text = md.read_text()
    m = re.match(r"---\n(.*?)\n---", text, re.S)
    fm = {}
    for line in (m.group(1) if m else "").splitlines():
        mm = re.match(r"^(\w+): ?(.*)$", line)
        if mm:
            fm[mm.group(1)] = mm.group(2).strip().strip("'\"")
    return fm


# ------------------------------------------------------------------ load site

if not (PUB / "index.html").exists():
    sys.exit("public/ is empty: run `hugo --gc --minify` first")

html_files = sorted(PUB.rglob("*.html"))
def is_xml(path: Path) -> bool:  # e.g. feed/index.html, an RSS copy for the old WordPress feed URL
    return path.read_text(errors="replace").lstrip().startswith("<?xml")


content_pages = [f for f in html_files if not is_redirect(f) and not is_xml(f)]
parsed = {f: parse(f) for f in content_pages if f.suffix == ".html"}

posts = {}  # url -> {date, title, categories, tags}  (blog posts only)
pages = {}  # url -> {categories, tags}                  (standalone pages, e.g. FAQ)
for md in (ROOT / "content").glob("*.md"):
    fm = front_matter(md)
    if fm.get("url") and fm.get("draft") != "true":
        text = md.read_text()
        def plist(key, text=text):
            m = re.search(rf"^{key}:\n((?:- .*\n)+)", text, re.M)
            return [x[2:].strip().strip("'\"") for x in m.group(1).splitlines()] if m else []
        pages[fm["url"]] = {"categories": plist("categories"), "tags": plist("tags")}
for md in (ROOT / "content/posts").glob("*.md"):
    fm = front_matter(md)
    if fm.get("draft") == "true":
        continue
    text = md.read_text()
    def listval(key):
        m = re.search(rf"^{key}:\n((?:- .*\n)+)", text, re.M)
        return [x[2:].strip().strip("'\"") for x in m.group(1).splitlines()] if m else []
    try:
        pdate = datetime.fromisoformat(fm["date"])
    except (KeyError, ValueError):
        continue  # reported by the front-matter check
    if pdate.tzinfo and pdate > datetime.now().astimezone():
        continue  # future-dated: Hugo does not build it yet (reported by the front-matter check)
    posts[fm["url"]] = {"date": pdate, "title": fm["title"],
                        "categories": listval("categories"), "tags": listval("tags"), "md": md.name}

# ------------------------------------------------------------------ checks

# 1. Every internal link, image, srcset candidate and CSS url() resolves.
problems = []
for f, page in parsed.items():
    for attr, url in page.refs:
        path = local_path(url)
        if path is None:
            continue
        if not resolve(path):
            problems.append(f"{f.relative_to(PUB)}: {attr} -> {url}")
        frag = urlparse(url).fragment
        if frag and attr == "href" and urlparse(url).path in ("", None):
            if frag not in page.ids:
                problems.append(f"{f.relative_to(PUB)}: #{frag} has no matching id")
check("internal links, images and srcset resolve", sorted(set(problems)))

# 2. Same-page anchors and duplicate ids.
problems = []
for f, page in parsed.items():
    dupes = [i for i in set(page.ids) if page.ids.count(i) > 1]
    if dupes:
        problems.append(f"{f.relative_to(PUB)}: duplicate id(s) {dupes}")
check("no duplicate element ids", problems)

# 3. Newer/Older links point the right way in time.
problems = []
for url, info in posts.items():
    f = resolve(url)
    if not f:
        problems.append(f"{url}: post not built")
        continue
    for href, nav, label in parsed[f].links:
        if "post-nav" not in nav:
            continue
        other = posts.get(href)
        if not other:
            problems.append(f"{url}: post-nav links to non-post {href}")
            continue
        if label.startswith("Newer") and not other["date"] > info["date"]:
            problems.append(f"{url}: 'Newer' -> {href} ({other['date']:%Y-%m-%d})")
        if label.startswith("Older") and not other["date"] < info["date"]:
            problems.append(f"{url}: 'Older' -> {href} ({other['date']:%Y-%m-%d})")
newest, oldest = max(posts, key=lambda u: posts[u]["date"]), min(posts, key=lambda u: posts[u]["date"])
for url, banned in ((newest, "Newer"), (oldest, "Older")):
    f = resolve(url)
    if f not in parsed:
        continue
    labels = [t for h, n, t in parsed[f].links if "post-nav" in n]
    if any(t.startswith(banned) for t in labels):
        problems.append(f"{url}: should have no '{banned}' link")
check("Newer/Older post links follow dates", problems)

# 4. Home pagination: newest first, pagerSize per page, every post exactly once.
problems, seen, n, prev_date = [], [], 1, None
while True:
    f = PUB / ("index.html" if n == 1 else f"page/{n}/index.html")
    if not f.exists() or is_redirect(f):
        break
    cards = [h for h, nav, t in parsed.get(f, parse(f)).links if h in posts]
    cards = list(dict.fromkeys(cards))  # card links appear twice (image + title)
    titles = re.findall(r"class=card-title><a href=([^>]+)>", f.read_text())
    if len(titles) > PAGER:
        problems.append(f"page {n} has {len(titles)} posts (pagerSize {PAGER})")
    for u in titles:
        d = posts.get(u, {}).get("date")
        if d is None:
            problems.append(f"page {n}: card links to unknown post {u}")
        elif prev_date and d > prev_date:
            problems.append(f"page {n}: {u} is out of date order")
        prev_date = d or prev_date
        seen.append(u)
    n += 1
missing = set(posts) - set(seen)
dup = [u for u in set(seen) if seen.count(u) > 1]
problems += [f"post missing from home pages: {u}" for u in sorted(missing)]
problems += [f"post listed twice: {u}" for u in dup]
check("home pages list every post once, newest first", problems)

# 5. Every post appears on each of its category and tag pages.
def term_page_urls(base: str) -> set[str]:
    found, n = set(), 1
    while True:
        f = PUB / base.lstrip("/") / ("index.html" if n == 1 else f"page/{n}/index.html")
        if not f.exists():
            return found
        found |= set(re.findall(r"class=card-title><a href=([^>]+)>", f.read_text()))
        n += 1

problems = []
term_dirs = {"categories": "category", "tags": "tag"}
for url, info in {**posts, **pages}.items():
    for tax, prefix in term_dirs.items():
        for term in info[tax]:
            # find the term page by title (slugs can differ from names, e.g. Tor -> tor-onion)
            hits = [d for d in (PUB / prefix).iterdir() if d.is_dir() and (d / "index.html").exists()
                    and not is_redirect(d / "index.html")
                    and re.search(rf"class=banner-title>{re.escape(term)}<", (d / "index.html").read_text())]
            if not hits:
                problems.append(f"{url}: no {prefix} page for '{term}'")
            elif url not in term_page_urls(f"/{prefix}/{hits[0].name}/"):
                problems.append(f"{url}: missing from /{prefix}/{hits[0].name}/")
check("posts and pages appear on their category and tag pages", problems)

# 6. Every old WordPress URL still works (page, alias redirect, or handled by 404 script).
problems = []
raw = ROOT / "wp-export/raw"
if raw.exists():
    load = lambda n: json.loads((raw / f"{n}-1.json").read_text())
    old = {urlparse(p["link"]).path for p in load("posts") + load("pages") if p["slug"] != "home-2"}
    cats = {c["id"]: c for c in load("categories")}
    def cat_path(cid):
        chain = []
        while cid:
            chain.insert(0, cats[cid]["slug"]); cid = cats[cid]["parent"]
        return "/category/" + "/".join(chain) + "/"
    old |= {cat_path(c["id"]) for c in cats.values() if c["count"]}
    old |= {f"/tag/{t['slug']}/" for t in load("tags") if t["count"]}
    old |= {"/page/2/", "/home-2/", "/disclaimer/", "/faq/"}
    for u in sorted(old):
        if not resolve(u):
            problems.append(f"{u} -> 404")
    # /feed/ is copied in by the deploy workflow; only check it when present
    if (PUB / "feed").exists() and not resolve("/feed/"):
        problems.append("/feed/ -> 404")
check("old WordPress URLs still resolve", problems)

# 6b. Every WordPress tag/category still lists the same posts and pages it did on WordPress.
problems = []
if raw.exists():
    items = load("posts") + load("pages")
    children = defaultdict(set)
    for c in cats.values():
        if c["parent"]:
            children[c["parent"]].add(c["id"])
    def with_descendants(cid):
        out, todo = {cid}, [cid]
        while todo:
            for k in children[todo.pop()]:
                out.add(k); todo.append(k)
        return out
    for t in load("tags"):
        if t["count"]:
            want = {urlparse(i["link"]).path for i in items if t["id"] in i.get("tags", [])}
            got = term_page_urls(f"/tag/{t['slug']}/")
            if want - got:
                problems.append(f"/tag/{t['slug']}/ is missing {sorted(want - got)}")
    for c in cats.values():
        if c["count"]:
            ids = with_descendants(c["id"])  # WordPress category archives include subcategories
            want = {urlparse(i["link"]).path for i in items if ids & set(i.get("categories", []))}
            got = term_page_urls(f"/category/{c['slug']}/")
            if want - got:
                problems.append(f"/category/{c['slug']}/ is missing {sorted(want - got)}")
check("tag and category pages list everything WordPress did", problems)

# 7. Feeds and sitemap are well-formed; feed items point at real posts.
problems = []
for f in [PUB / "index.xml", PUB / "sitemap.xml", *sorted(PUB.glob("category/*/index.xml")), *sorted(PUB.glob("tag/*/index.xml"))]:
    try:
        tree = ET.parse(f)
    except ET.ParseError as e:
        problems.append(f"{f.relative_to(PUB)}: {e}")
        continue
    if f.name == "index.xml":
        for link in tree.getroot().iter("link"):
            if link.text and link.text.startswith(BASE) and not resolve(urlparse(link.text).path):
                problems.append(f"{f.relative_to(PUB)}: link {link.text} -> 404")
home_items = len(ET.parse(PUB / "index.xml").getroot().findall("./channel/item"))
if home_items != min(len(posts), CONFIG.get("services", {}).get("rss", {}).get("limit", 20)):
    problems.append(f"index.xml has {home_items} items for {len(posts)} posts")
check("feeds and sitemap are valid", problems)

# 8. Production hygiene: canonical URLs on the real domain, indexable, no dev URLs.
problems = []
for f, page in parsed.items():
    rel = f.relative_to(PUB)
    if f.name == "404.html":
        continue
    if not page.canonical.startswith(BASE + "/"):
        problems.append(f"{rel}: canonical {page.canonical!r}")
    if "noindex" in page.meta.get("robots", "") and "dreadpiraterobots.ca" in BASE:
        problems.append(f"{rel}: has noindex")
    og = page.meta.get("og:image", "")
    if og and not og.startswith("https://"):
        problems.append(f"{rel}: og:image not absolute https ({og})")
for f in html_files + sorted(PUB.rglob("*.xml")):
    if re.search(r"localhost:\d+|127\.0\.0\.1", f.read_text(errors="replace")):
        problems.append(f"{f.relative_to(PUB)}: contains a localhost URL")
check("production URLs and indexing", problems)

# 9. Images have alt attributes and dimensions (prevents layout shift).
problems = []
for f, page in parsed.items():
    for img in page.imgs:
        src = img.get("src", "?")
        if "alt" not in img:
            problems.append(f"{f.relative_to(PUB)}: {src} has no alt attribute")
        if not (img.get("width") and img.get("height")):
            problems.append(f"{f.relative_to(PUB)}: {src} has no width/height")
check("images have alt text attribute and dimensions", problems)

# 10. Structured data parses; recipes carry the fields search engines need.
problems = []
for f, page in parsed.items():
    for blob in page.jsonld:
        try:
            data = json.loads(blob)
        except json.JSONDecodeError as e:
            problems.append(f"{f.relative_to(PUB)}: JSON-LD does not parse ({e})")
            continue
        if data.get("@type") == "Recipe":
            for key in ("name", "image", "recipeIngredient", "recipeInstructions"):
                if not data.get(key):
                    problems.append(f"{f.relative_to(PUB)}: Recipe missing {key}")
check("structured data is valid", problems)

# 11. Post front matter: the mistakes a new post is likely to make.
problems = []
known_cats = {front_matter(f).get("title") for f in (ROOT / "content/categories").glob("*/_index.md")}
all_tags = defaultdict(set)   # normalised tag -> spellings used
now = datetime.now().astimezone()
seen_urls, seen_titles = {}, {}
for md in sorted((ROOT / "content/posts").glob("*.md")):
    fm, text, name = front_matter(md), md.read_text(), md.name
    if fm.get("draft") == "true":
        continue
    def lst(key):
        m = re.search(rf"^{key}:\n((?:- .*\n)+)", text, re.M)
        return [x[2:].strip().strip("'\"") for x in m.group(1).splitlines()] if m else []
    for key in ("title", "date", "url", "description"):
        if not fm.get(key):
            problems.append(f"{name}: missing {key}")
    url, title = fm.get("url", ""), fm.get("title", "")
    try:
        date = datetime.fromisoformat(fm.get("date", ""))
    except ValueError:
        problems.append(f"{name}: date {fm.get('date')!r} is not ISO 8601 (e.g. 2027-01-05T09:00:00-05:00)")
        continue
    if date.tzinfo is None:
        problems.append(f"{name}: date has no timezone offset (add e.g. -05:00)")
    elif date > now:
        problems.append(f"{name}: date {date:%Y-%m-%d %H:%M} is in the future, so Hugo will not publish it yet")
    m = re.fullmatch(r"/(\d{4})/(\d{2})/[a-z0-9-]+/", url)
    if not m:
        problems.append(f"{name}: url {url!r} should look like /YYYY/MM/lowercase-slug/")
    elif (int(m.group(1)), int(m.group(2))) != (date.year, date.month):
        problems.append(f"{name}: url {url} does not match date {date:%Y-%m}")
    if url in seen_urls:
        problems.append(f"{name}: url {url} is also used by {seen_urls[url]}")
    seen_urls[url] = name
    if title.lower() in seen_titles:
        problems.append(f"{name}: title duplicates {seen_titles[title.lower()]}")
    seen_titles[title.lower()] = name
    desc = fm.get("description", "")
    if len(desc) > 300:
        problems.append(f"{name}: description is {len(desc)} chars; keep it under 300 for cards and previews")
    cats, leaf = lst("categories"), lst("leaf_categories")
    if not cats:
        problems.append(f"{name}: no categories")
    for c in cats + leaf:
        if c not in known_cats:
            problems.append(f"{name}: unknown category {c!r} (typo? to add a new one, create content/categories/<slug>/_index.md)")
    for c in leaf:
        if c not in cats:
            problems.append(f"{name}: leaf_categories {c!r} is not in categories")
    for t in lst("tags"):
        all_tags[re.sub(r"[^a-z0-9]", "", t.lower())].add(t)
    img = fm.get("image")
    if img:
        if not (ROOT / "static" / img.lstrip("/")).is_file() and not (ROOT / "assets" / img.lstrip("/")).is_file():
            problems.append(f"{name}: image {img} does not exist under static/")
        if not fm.get("image_alt") and not fm.get("wp_id"):  # migrated posts are grandfathered
            problems.append(f"{name}: image has no image_alt (describe it for screen readers)")
for key, spellings in all_tags.items():
    if len(spellings) > 1:
        problems.append(f"tag spelled more than one way: {sorted(spellings)} (pick one)")
check("post front matter is complete and consistent", problems)

print()
if failures:
    print(f"{len(failures)} check(s) failed: {', '.join(failures)}")
    sys.exit(1)
print(f"all checks passed ({len(parsed)} pages, {len(posts)} posts)")
