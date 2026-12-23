# dreadpiraterobots.ca

The Dread Pirate Robots blog as a static [Hugo](https://gohugo.io) site, deployed to GitHub Pages.
It was migrated from WordPress.com in December 2026.

## Writing

```sh
brew install hugo                       # once
hugo server                             # preview at http://localhost:1313, live reload
hugo new content posts/my-new-post.md   # then edit the front matter (see below)
git commit -am "New post" && git push   # GitHub Actions builds and deploys
```

Post front matter:

```yaml
---
title: My new post
date: 2027-01-05T09:00:00-05:00
url: /2027/01/my-new-post/          # keeps the WordPress-style /YYYY/MM/slug/ shape
description: One-line summary used for cards, RSS and social previews.
categories: [Technology, Linux]     # include parent categories so parent archive pages list it
leaf_categories: [Linux]            # what's shown above the title
tags: [Bash]
image: /images/2027/my-photo.jpg    # featured image (put the file under static/)
image_caption: Optional caption
draft: true                         # remove when ready to publish
---
```

Markdown is the default. You can still write raw HTML for things like `<figure>` with a caption, because
`markup.goldmark.renderer.unsafe` is on. Recipes go in a `recipe:` front matter block, rendered where you
put `{{</* recipe */>}}`. `content/posts/overnight-oats-are-delicious-and-easy.md` is a full example, and
it also produces schema.org `Recipe` data for search engines.

## Tests

`tests/check_site.py` checks the built site and runs on every deploy; if it fails, nothing is
published. Run it locally before pushing:

```sh
hugo --gc --minify && python3 tests/check_site.py
```

It checks that internal links, images and `srcset` entries resolve; Newer/Older links and home
pagination follow post dates; every post/page is on its category and tag pages (and every old
WordPress term still lists what it did); old WordPress URLs still work; feeds and the sitemap are
valid; pages are indexable with canonical URLs on the real domain; images have alt and dimensions;
structured data parses; and post URLs match their dates.

## This repo is public

Anything pushed is readable on GitHub, even posts Hugo doesn't publish. Keep unfinished posts local
(`hugo server -D` previews drafts). A pre-push hook in `.githooks/` refuses to push while any file has
`draft: true`. After a fresh clone, turn it on with `git config core.hooksPath .githooks`.

## Layout

| Path | What |
|---|---|
| `content/posts/` | Blog posts (Markdown) |
| `content/*.md` | Standalone pages (FAQ, disclaimer, …) |
| `layouts/` | The theme. No third-party theme dependency. |
| `assets/css/main.css` | All styles, light and dark mode |
| `static/wp-content/uploads/` | Images, kept at their WordPress paths so old image links still work |
| `wp-export/` | Raw WordPress REST export and the one-off converter (`uv run wp-export/convert.py`) |

## Old URLs

* Posts and pages keep their exact WordPress URLs.
* `/category/<parent>/<child>/` redirects to `/category/<child>/`.
* `/feed/` serves the RSS feed (copied at deploy time). `/index.xml` is the canonical feed.
* `404.html` redirects `/?p=123` shortlinks, date archives (`/2022/09/`), attachment pages and `/…/feed/`
  using a small script, because GitHub Pages has no server-side redirects.
