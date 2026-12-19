# /// script
# dependencies = ["beautifulsoup4"]
# ///
"""Parity audit: WordPress REST export (source) vs Hugo build output (public/).

Usage (from repo root):  hugo --gc --minify && uv run wp-export/audit.py .
Reports per post/page text diffs, element-count and link differences, taxonomy membership
vs WordPress counts, and media that no page uses."""
import difflib, html, json, re, sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse, unquote
from bs4 import BeautifulSoup

ROOT = Path(sys.argv[1]); RAW = ROOT / "wp-export/raw"; PUB = ROOT / "public"
load = lambda n: json.loads((RAW / f"{n}-1.json").read_text())
posts, pages, cats, tags, media = load("posts"), load("pages"), load("categories"), load("tags"), load("media")

def words(el):
    t = el.get_text(" ", strip=True)
    t = html.unescape(t).replace(" ", " ")
    return re.findall(r"[\w'’]+|[^\w\s]", t)

def norm_href(h):
    h = html.unescape(h)
    u = urlparse(h)
    if u.netloc in ("dreadpiraterobots.ca", "www.dreadpiraterobots.ca", ""):
        p = u.path
        m = re.search(r"/wp-content/uploads/(.+)", p)
        if m: p = "/wp-content/uploads/" + re.sub(r"-\d+x\d+(\.\w+)$", r"\1", m.group(1))
        return p + ("#" + u.fragment if u.fragment else "")
    return h.split("?ref_src")[0]

TAGS = ["a", "img", "h2", "h3", "h4", "h5", "li", "pre", "blockquote", "table", "sup", "sub", "mark", "kbd",
        "iframe", "video", "audio", "em", "strong", "del", "s", "br", "hr", "figcaption", "details", "abbr", "u"]

def counts(el):
    c = Counter()
    for t in TAGS:
        c[t] = len(el.find_all(t))
    c["em"] += len(el.find_all("i")); c["strong"] += len(el.find_all("b"))
    return c

issues = 0
for p in posts + pages:
    if p["slug"] == "home-2": continue
    path = urlparse(p["link"]).path
    out = PUB / path.lstrip("/") / "index.html"
    if not out.exists():
        print(f"\n### {path}: NOT BUILT"); issues += 1; continue
    src = BeautifulSoup(p["content"]["rendered"], "html.parser")
    for x in src.select("script, style, small.shcb-language, .wprm-recipe-jump, .wprm-recipe-snippet, .wprm-recipe-print, .wprm-recipe-pin, .sr-only, .wprm-screen-reader-text"): x.decompose()
    dst = BeautifulSoup(out.read_text(), "html.parser").select_one(".entry-content")
    for x in dst.select(".recipe-print"): x.decompose()
    report = []
    # text diff
    a, b = words(src), words(dst)
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal": continue
        lost, gained = " ".join(a[i1:i2]), " ".join(b[j1:j2])
        if len(lost) + len(gained) < 3: continue
        report.append(f"  text {op}: -[{lost[:160]}] +[{gained[:160]}]")
    # structure
    cs, cd = counts(src), counts(dst)
    diffs = {t: (cs[t], cd[t]) for t in TAGS if cs[t] != cd[t]}
    if diffs: report.append(f"  elements (src, new): {diffs}")
    # links
    hs = Counter(norm_href(x["href"]) for x in src.find_all("a", href=True))
    hd = Counter(norm_href(x["href"]) for x in dst.find_all("a", href=True))
    lost = hs - hd; gained = hd - hs
    if lost: report.append(f"  links lost: {dict(lost)}")
    if gained: report.append(f"  links added: {dict(gained)}")
    ratio = sm.ratio()
    print(f"\n### {path}  text similarity {ratio:.4f}  words {len(a)}→{len(b)}")
    print("\n".join(report) if report else "  OK")
    issues += bool(report)

# taxonomy membership vs WP counts (WP counts include pages)
print("\n### Taxonomy membership")
def term_items(base):
    items, n = [], 1
    while True:
        f = PUB / base.lstrip("/") / ("index.html" if n == 1 else f"page/{n}/index.html")
        if not f.exists(): break
        items += re.findall(r"class=card-title><a href=([^>]+)>", f.read_text()); n += 1
    return items
for kind, terms in (("category", cats), ("tag", tags)):
    for t in terms:
        if not t["count"]: continue
        got = term_items(f"/{kind}/{t['slug']}/")
        if len(got) != t["count"]:
            print(f"  {kind}/{t['slug']}: WP {t['count']} vs new {len(got)}")

# media not referenced by any built page
print("\n### Media library items not used on any page")
built = " ".join(f.read_text(errors="ignore") for f in PUB.rglob("*.html"))
for m in media:
    rel = m["source_url"].split("/wp-content/uploads/")[1]
    stem = re.sub(r"\.\w+$", "", rel)
    if stem not in built:
        print(f"  {rel}  (attached to post {m['post']}, title '{m['title']['rendered']}')")
print(f"\n{issues} items with differences")
