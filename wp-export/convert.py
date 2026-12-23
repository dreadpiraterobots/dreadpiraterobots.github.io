# /// script
# requires-python = ">=3.11"
# dependencies = ["beautifulsoup4>=4.12", "markdownify>=0.13", "pyyaml>=6"]
# ///
"""One-shot converter: WordPress REST API export (wp-export/raw/*.json) -> Hugo content.

Usage (from repo root):  uv run wp-export/convert.py

Writes content/posts/*.md, content/<page>.md, content/categories/*/_index.md and
reports any image references that are not present under static/wp-content/uploads.
Safe to re-run; it overwrites the files it generates.
"""
from __future__ import annotations

import html
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import yaml
from bs4 import BeautifulSoup, NavigableString, Tag
from markdownify import MarkdownConverter

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "wp-export" / "raw"
CONTENT = ROOT / "content"
STATIC = ROOT / "static"
SITE = "dreadpiraterobots.ca"
SKIP_PAGES = {"home-2"}  # leftover theme demo page
KEEP_COMMENTS = False  # the site's old WordPress comments are not carried over

# Content bugs already present on the WordPress site, fixed during conversion.
FIXUPS = {
    # WordPress stripped the backslashes from the embedded tweet's one-liner.
    "suddenly-shellcode-part-1-a-puzzle-on-twitter-led-me-assembly": [
        ("yes $'xebxfc'|tr -d 'n')", "yes $'\\xeb\\xfc'|tr -d '\\n')"),
    ],
}

missing_media: set[str] = set()


def load(name: str) -> list[dict]:
    out = []
    for f in sorted(RAW.glob(f"{name}-*.json")):
        out += json.loads(f.read_text())
    return out


# ---------------------------------------------------------------- URLs


def local_upload(url: str | None) -> str | None:
    """Map any wp-content/uploads URL (incl. i0.wp.com proxy, -WxH variants) to a local path."""
    if not url:
        return None
    url = html.unescape(url)
    m = re.search(r"/wp-content/uploads/([^?#\s\"]+)", url)
    if not m:
        return None
    rel = m.group(1)
    if (STATIC / "wp-content/uploads" / rel).exists():
        return f"/wp-content/uploads/{rel}"
    # strip WordPress size suffix e.g. IMG_8587-1024x768.jpg -> IMG_8587.jpg
    orig = re.sub(r"-\d+x\d+(\.\w+)$", r"\1", rel)
    if (STATIC / "wp-content/uploads" / orig).exists():
        return f"/wp-content/uploads/{orig}"
    missing_media.add(url)
    return f"/wp-content/uploads/{rel}"


def local_link(url: str) -> str:
    """Make links to this site relative; leave everything else alone."""
    u = urlparse(html.unescape(url))
    if u.netloc in (SITE, "www." + SITE):
        up = local_upload(url)
        if up:
            return up
        path = u.path or "/"
        return path + (f"#{u.fragment}" if u.fragment else "")
    return url


def best_img_src(img: Tag) -> str | None:
    return local_upload(img.get("data-orig-file")) or local_upload(img.get("src"))


# ---------------------------------------------------------------- block -> clean HTML

def esc(s: str) -> str:
    return html.escape(s, quote=True)


def inner_html(el: Tag | None) -> str:
    if el is None:
        return ""
    fix_links(el)
    return "".join(str(c) for c in el.contents).strip()


def fix_links(el: Tag) -> None:
    for a in el.find_all("a", href=True):
        a["href"] = local_link(a["href"])
        for attr in ("target", "rel", "data-type", "data-id", "class"):
            if attr == "rel" and "me" in (a.get("rel") or []):
                continue
            a.attrs.pop(attr, None)
    for s in el.find_all("span"):
        s.unwrap()


def sc_arg(name: str, value: str) -> str:
    """Shortcode argument as a raw (backtick) string so quotes and HTML pass through untouched."""
    value = value.replace("`", "'")
    return f" {name}=`{value}`" if value else ""


def figure_html(img: Tag, caption: str = "", cls: str = "", gallery: bool = False) -> str:
    """Emit the `img` shortcode, which renders a responsive, captioned <figure>."""
    src = best_img_src(img)
    return ("{{< img" + sc_arg("src", src) + sc_arg("alt", img.get("alt", "")) + sc_arg("caption", caption)
            + sc_arg("class", cls) + (' gallery="true"' if gallery else "") + " >}}")


def img_caption(fig: Tag, img: Tag) -> str:
    """Only captions WordPress actually displayed (a <figcaption>), not hidden media-library captions."""
    fc = fig.find("figcaption")
    return inner_html(fc) if fc else ""


def conv_image(fig: Tag) -> str:
    img = fig.find("img")
    if not img:
        return ""
    cls = "aligncenter" if "aligncenter" in fig.get("class", []) else ""
    return figure_html(img, img_caption(fig, img), cls)


def conv_gallery(el: Tag) -> str:
    items = []
    for fig in el.find_all("figure"):
        if "wp-block-gallery" in fig.get("class", []):
            continue
        img = fig.find("img")
        if img:
            items.append(figure_html(img, img_caption(fig, img), gallery=True))
    cap = el.find("figcaption", class_="blocks-gallery-caption")
    capt = f"<p class=\"gallery-caption\">{inner_html(cap)}</p>" if cap else ""
    return f'<div class="gallery">{"".join(items)}</div>{capt}'


def conv_embed(fig: Tag) -> str:
    cap = fig.find("figcaption", recursive=False)
    capt = f"<figcaption>{inner_html(cap)}</figcaption>" if cap else ""
    bq = fig.find("blockquote")
    if bq and "twitter-tweet" in bq.get("class", []):
        fix_links(bq)
        body = "".join(str(c) for c in bq.contents).strip()
        return f'<figure class="embed tweet"><blockquote>{body}</blockquote>{capt}</figure>'
    iframe = fig.find("iframe")
    src = iframe.get("src", "") if iframe else ""
    wrapper = fig.find(class_="wp-block-embed__wrapper")
    raw = wrapper.get_text(" ", strip=True) if wrapper else ""
    m = re.search(r"(?:youtube(?:-nocookie)?\.com/(?:embed/|watch\?v=)|youtu\.be/)([\w-]{11})", src + " " + raw)
    if m:
        vid = m.group(1)
        return (f'<figure class="embed video"><iframe src="https://www.youtube-nocookie.com/embed/{vid}" '
                f'title="YouTube video" loading="lazy" allowfullscreen></iframe>{capt}</figure>')
    url = src or raw
    print(f"  ! embed fallback to link: {url}", file=sys.stderr)
    return f'<figure class="embed"><p><a href="{esc(url)}">{esc(url)}</a></p>{capt}</figure>'


def conv_pullquote(fig: Tag) -> str:
    bq = fig.find("blockquote")
    return f'<figure class="pullquote"><blockquote>{inner_html(bq)}</blockquote></figure>'


def conv_alert(div: Tag) -> str:
    t = div.find(class_="wp-block-coblocks-alert__title")
    x = div.find(class_="wp-block-coblocks-alert__text")
    title = f'<p class="alert-title">{inner_html(t)}</p>' if t else ""
    return f'<aside class="alert">{title}<p>{inner_html(x)}</p></aside>'


# ---------------------------------------------------------------- recipes (WP Recipe Maker)

def txt(el: Tag | None) -> str:
    return el.get_text(" ", strip=True) if el else ""


def conv_recipe(box: Tag) -> dict:
    r: dict = {}
    r["name"] = txt(box.select_one(".wprm-recipe-name"))
    r["summary"] = txt(box.select_one(".wprm-recipe-summary"))
    img = box.select_one(".wprm-recipe-image img")
    if img:
        r["image"] = best_img_src(img)
    for key in ("course", "cuisine"):
        v = txt(box.select_one(f".wprm-recipe-{key}"))
        if v:
            r[key] = v
    times = []
    for tc in box.select(".wprm-recipe-time-container"):
        label = txt(tc.select_one(".wprm-recipe-time-label"))
        t = tc.select_one(".wprm-recipe-time")
        # time text contains value+unit spans; screen-reader dupes live in .sr-only
        for sr in t.select(".sr-only, .wprm-screen-reader-text") if t else []:
            sr.decompose()
        times.append({"label": label, "value": re.sub(r"\s+", " ", txt(t))})
        # machine-readable ISO-8601 duration for JSON-LD
        mins = 0
        for part, mult in (("days", 1440), ("hours", 60), ("minutes", 1)):
            p = t.select_one(f"[class*='-{part}']:not([class*='unit'])") if t else None
            if p and re.fullmatch(r"\d+", txt(p)):
                mins += int(txt(p)) * mult
        if mins:
            times[-1]["iso"] = f"PT{mins // 60}H{mins % 60}M" if mins >= 60 else f"PT{mins}M"
    if times:
        r["times"] = times
    s = box.select_one(".wprm-recipe-servings")
    if s:
        r["servings"] = txt(s) + (" " + txt(box.select_one(".wprm-recipe-servings-unit"))).rstrip()
    cal = box.select_one(".wprm-recipe-calories")
    if cal:
        r["calories"] = f"{txt(cal)} {txt(box.select_one('.wprm-recipe-calories-unit')) or 'kcal'}"
    au = box.select_one(".wprm-recipe-author")
    if au:
        r["author"] = txt(au)
    eq = []
    for e in box.select(".wprm-recipe-equipment-item"):
        notes_el = e.select_one(".wprm-recipe-equipment-notes")
        n = txt(notes_el)
        if notes_el:
            notes_el.extract()  # notes are nested inside the name element in some templates
        item = {"name": txt(e.select_one(".wprm-recipe-equipment-name"))}
        a = txt(e.select_one(".wprm-recipe-equipment-amount"))
        if a and not item["name"].startswith(a):
            item["name"] = f"{a} {item['name']}"
        if n:
            item["notes"] = n
        eq.append(item)
    if eq:
        r["equipment"] = eq

    def groups(kind: str, item_sel: str, parse):
        out = []
        for g in box.select(f".wprm-recipe-{kind}-group"):
            name = txt(g.select_one(f".wprm-recipe-group-name"))
            items = [parse(i) for i in g.select(item_sel)]
            out.append({"name": name, "items": items} if name else {"items": items})
        return out

    def ingredient(i: Tag) -> dict:
        d = {}
        for k in ("amount", "unit", "name", "notes"):
            v = txt(i.select_one(f".wprm-recipe-ingredient-{k}"))
            if v:
                d[k] = v
        return d

    def instruction(i: Tag) -> dict:
        t = i.select_one(".wprm-recipe-instruction-text")
        d = {"text": inner_html(t) if t else ""}
        uses = i.select_one(".wprm-recipe-instruction-ingredients")
        if uses:
            d["uses"] = re.sub(r"\s+", " ", uses.get_text("", strip=False)).strip().rstrip(",")
        im = i.select_one(".wprm-recipe-instruction-media img")
        if im:
            d["image"] = best_img_src(im)
        return d

    r["ingredients"] = groups("ingredient", ".wprm-recipe-ingredient", ingredient)
    r["instructions"] = groups("instruction", ".wprm-recipe-instruction", instruction)
    notes = box.select_one(".wprm-recipe-notes")
    if notes:
        r["notes"] = inner_html(notes)
    return r


# ---------------------------------------------------------------- markdown

def protect_text(soup: BeautifulSoup) -> None:
    """Stop prose being reinterpreted as Markdown/HTML once converted.

    - `<` in text (e.g. "<Windows key>") would become a raw HTML tag, so keep it as an entity.
    - A paragraph starting "1)" / "1." / "#" / "-" would become a list or heading, so escape it.
    """
    for node in soup.find_all(string=True):
        if node.find_parent(["code", "pre"]) or "XRAWBLOCK" in node:
            continue
        if "<" in node:
            node.replace_with(NavigableString(node.replace("<", "&lt;")))
    for block in soup.find_all(["p", "li", "td", "th"]):
        first = next((n for n in block.descendants if isinstance(n, NavigableString) and n.strip()), None)
        if first is None or first.find_parent(["code", "pre"]) or "XRAWBLOCK" in first:
            continue
        m = re.match(r"^(\s*)(\d+)([.)])(?=\s|$)", first)
        if m:
            first.replace_with(NavigableString(f"{m.group(1)}{m.group(2)}\\{m.group(3)}{first[m.end():]}"))
            continue
        m = re.match(r"^(\s*)([#>+\-*=])(?=\s|$)", first)
        if m:
            first.replace_with(NavigableString(f"{m.group(1)}\\{m.group(2)}{first[m.end():]}"))

class MD(MarkdownConverter):
    def convert_del(self, el, text, *a, **kw):
        return f"~~{text}~~" if text.strip() else ""

    convert_s = convert_del

    def convert_cite(self, el, text, *a, **kw):
        return f"<cite>{text}</cite>" if text.strip() else ""


def to_markdown(content_html: str, post_slug: str) -> tuple[str, dict | None]:
    soup = BeautifulSoup(content_html, "html.parser")
    for bad in soup.select("script, style, small.shcb-language, .wprm-recipe-jump, .wprm-recipe-snippet"):
        bad.decompose()

    blocks: list[str] = []
    recipe = None

    def stash(el: Tag, raw: str) -> None:
        blocks.append(raw)
        el.replace_with(BeautifulSoup(f"<p>XRAWBLOCK{len(blocks) - 1}X</p>", "html.parser"))

    for box in soup.select(".wprm-recipe-container"):
        recipe = conv_recipe(box)
        stash(box, "{{< recipe >}}")
    for pre in soup.select("pre.wp-block-code, pre"):
        lang = pre.get("data-shcb-language-slug") or ""
        code = pre.find("code")
        if not lang and code:
            m = re.search(r"language-([\w+-]+)", " ".join(code.get("class", [])))
            lang = m.group(1) if m else ""
        lang = {"plaintext": "text", "shell": "bash"}.get(lang, lang)
        body = (code or pre).get_text().rstrip("\n")
        fence = "````" if "```" in body else "```"
        stash(pre, f"{fence}{lang}\n{body}\n{fence}")
    for el in soup.select("div.wp-block-jetpack-tiled-gallery, figure.wp-block-gallery"):
        stash(el, conv_gallery(el))
    for el in soup.select("figure.wp-block-embed"):
        stash(el, conv_embed(el))
    for el in soup.select("figure.wp-block-pullquote"):
        stash(el, conv_pullquote(el))
    for el in soup.select("div.wp-block-coblocks-alert"):
        stash(el, conv_alert(el))
    for el in soup.select("figure.wp-block-image, figure"):
        if el.find("img"):
            stash(el, conv_image(el))
    for img in soup.find_all("img"):  # stray inline images
        src = best_img_src(img)
        img.attrs = {"src": src, "alt": img.get("alt", "")}

    fix_links(soup)
    protect_text(soup)
    md = MD(heading_style="ATX", newline_style="backslash", bullets="-", escape_underscores=False, escape_asterisks=False,
            code_language="").convert_soup(soup)

    def unstash(m):
        raw = blocks[int(m.group(1))]
        if not raw.startswith(("```", "{{<")):
            raw = re.sub(r"\n\s*\n", "\n", raw)  # HTML blocks must not contain blank lines
        return f"\n\n{raw}\n\n"

    md = re.sub(r"XRAWBLOCK(\d+)X", unstash, md)
    md = re.sub(r"[ \t]+\n", "\n", md)  # (line breaks are backslash-style, so this is safe)
    md = re.sub(r"\n{3,}", "\n\n", md).strip() + "\n"
    return md, recipe


# ---------------------------------------------------------------- front matter

def iso(local: str, gmt: str) -> str:
    dl, dg = datetime.fromisoformat(local), datetime.fromisoformat(gmt)
    off = int((dl - dg).total_seconds() // 60)
    sign = "+" if off >= 0 else "-"
    return f"{local}{sign}{abs(off) // 60:02d}:{abs(off) % 60:02d}"


def plain(h: str) -> str:
    t = BeautifulSoup(h, "html.parser").get_text(" ", strip=True)
    t = re.sub(r"\s*(\[…\]|\[\.\.\.\]|Continue reading.*)$", "", t)
    return html.unescape(re.sub(r"\s+", " ", t)).strip()


def hugo_urlize(name: str) -> str:
    """Approximate Hugo's urlize: the directory a term's _index.md must live in to attach to it.
    The WordPress slug goes in front matter (`slug:`) so the public URL keeps the old shape."""
    return re.sub(r"[^\w.\-#+~]", "", name.strip().lower().replace(" ", "-"))


def write(path: Path, fm: dict, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    y = yaml.safe_dump(fm, sort_keys=False, allow_unicode=True, width=1000)
    path.write_text(f"---\n{y}---\n\n{body}")


def main() -> None:
    posts, pages = load("posts"), load("pages")
    cats = {c["id"]: c for c in load("categories")}
    tags = {t["id"]: t for t in load("tags")}
    media = {m["id"]: m for m in load("media")}
    comments = load("comments")
    users = {u["id"]: u["name"] for u in load("users")}

    def with_ancestors(ids):
        out = []
        for i in ids:
            chain = []
            while i:
                chain.insert(0, cats[i]["name"])
                i = cats[i]["parent"]
            for n in chain:
                if n not in out:
                    out.append(n)
        return [c for c in out if c != "Uncategorized"]

    for p in posts + pages:
        if p["slug"] in SKIP_PAGES:
            continue
        body, recipe = to_markdown(p["content"]["rendered"], p["slug"])
        for old, new in FIXUPS.get(p["slug"], []):
            assert old in body, f"fixup no longer applies in {p['slug']}: {old}"
            body = body.replace(old, new)
        fm: dict = {
            "title": html.unescape(p["title"]["rendered"]),
            "date": iso(p["date"], p["date_gmt"]),
            "lastmod": iso(p["modified"], p["modified_gmt"]),
            "slug": p["slug"],
            "url": urlparse(p["link"]).path,
        }
        if p.get("author") in users:
            fm["author"] = users[p["author"]]
        desc = plain(p["excerpt"]["rendered"])
        if desc:
            fm["description"] = desc
        # Pages can carry categories/tags too (e.g. FAQ and Disclaimer are tagged "About Me").
        if p.get("categories"):
            fm["categories"] = with_ancestors(p["categories"])
            fm["leaf_categories"] = [cats[i]["name"] for i in p["categories"] if cats[i]["slug"] != "uncategorized"]
        if p.get("tags"):
            fm["tags"] = [html.unescape(tags[t]["name"]) for t in p["tags"]]
        if p.get("featured_media") and p["featured_media"] in media:
            m = media[p["featured_media"]]
            fm["image"] = local_upload(m["source_url"])
            cap = plain(m.get("caption", {}).get("rendered", ""))
            if cap:
                fm["image_caption"] = cap
            alt = m.get("alt_text")
            if alt:
                fm["image_alt"] = alt
        if recipe:
            fm["recipe"] = recipe
        cs = [c for c in comments if c["post"] == p["id"]] if KEEP_COMMENTS else []
        if cs:
            fm["legacy_comments"] = [{
                "id": c["id"], "parent": c["parent"], "author": c["author_name"],
                "author_url": c["author_url"] or None,
                "date": iso(c["date"], c["date_gmt"]),
                "content": c["content"]["rendered"].strip(),
            } for c in sorted(cs, key=lambda c: c["date"])]
        fm["wp_id"] = p["id"]
        dest = CONTENT / ("posts" if p["type"] == "post" else "") / f"{p['slug']}.md"
        write(dest, fm, body)
        print(f"wrote {dest.relative_to(ROOT)}")

    # Category term pages: keep WP slugs and redirect nested WP URLs (/category/a/b/ -> /category/b/)
    for c in cats.values():
        if c["count"] == 0 and not any(x["parent"] == c["id"] for x in cats.values()):
            continue
        chain, i = [], c["id"]
        while i:
            chain.insert(0, cats[i]["slug"])
            i = cats[i]["parent"]
        fm = {"title": html.unescape(c["name"]), "slug": c["slug"]}
        if c.get("description"):
            fm["description"] = c["description"]
        if len(chain) > 1:
            fm["aliases"] = ["/category/" + "/".join(chain) + "/"]
        write(CONTENT / "categories" / hugo_urlize(c["name"]) / "_index.md", fm, "")
    for t in tags.values():
        fm = {"title": html.unescape(t["name"]), "slug": t["slug"]}
        if t.get("description"):
            fm["description"] = t["description"]
        if t["slug"] == "about-me":  # WordPress author archives -> the About tag page
            fm["aliases"] = [f"/author/{u['slug']}/" for u in load("users")]
        if t["count"]:
            write(CONTENT / "tags" / hugo_urlize(html.unescape(t["name"])) / "_index.md", fm, "")

    if missing_media:
        print("\nMISSING MEDIA (download these):", file=sys.stderr)
        for u in sorted(missing_media):
            print("  " + u, file=sys.stderr)


if __name__ == "__main__":
    main()
