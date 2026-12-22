#!/usr/bin/env python3
"""Importer: mirror a WordPress site (theme Twenty Seventeen) into this Hugo repo.

Usage: python3 tools/import_wordpress.py        (settings: tools/import_wordpress.json)

It writes, overwriting earlier imports:
  content/**.html                      page bodies (WordPress "entry-content") with front matter
  config/_default/menus.toml           the top menu
  config/_default/params.toml          header image, logo, icons, front page panels, ...
  layouts/_partials/wp/head.html       stylesheets and scripts of <head>, in WordPress order
  layouts/_partials/wp/footer.html     scripts at the end of <body>
  layouts/_partials/wp/svg-icons.html  the Twenty Seventeen SVG sprite
  static/css/wp-blocks.css             inline block styles WordPress prints only on some pages
  static/wp-content/..., static/wp-includes/...   every referenced theme, plugin and upload file

Edit content/ and the generated config afterwards as you like, but note that running the
importer again overwrites them. The Facebook feed is imported by tools/fetch_facebook.py.
"""
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, "tools", "import_wordpress.json"), encoding="utf-8") as f:
    CFG = json.load(f)
SITE = CFG["site"].rstrip("/")
HOST_RE = r"(?:https?:)?//(?:www\.)?" + re.escape(urllib.parse.urlsplit(SITE).hostname.removeprefix("www."))
# Other addresses the same uploads were served from (regex -> replaced by /wp-content/uploads/).
UPLOAD_ALIASES = CFG.get("upload_aliases", [])
# Files too large for git (GitHub refuses > 100 MB): path -> URL they stay linked at.
EXTERNAL = CFG.get("external", {})
# Scripts/styles in <head> or the footer to leave out, matched against the tag (plugins that need a server).
DROP = [re.compile(p) for p in CFG.get("drop_assets", [])]
# Files maintained in this repository (e.g. optimized): path -> reason. Never downloaded again.
KEEP = CFG.get("keep", {})
# page id -> slug to use instead of the WordPress slug
SLUGS = {int(k): v for k, v in CFG.get("slug_overrides", {}).items()}
UA = {"User-Agent": "Mozilla/5.0 (site mirror)"}


def get(url, binary=False):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=120) as r:
        data = r.read()
    return data if binary else data.decode("utf-8")


def save(path, data):
    full = os.path.join(ROOT, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    if isinstance(data, bytes):
        with open(full, "wb") as f:
            f.write(data)
    else:
        with open(full, "w", encoding="utf-8") as f:
            f.write(data)


def mirror(path, seen):
    """Download SITE+path to static/path. Follows url() references in CSS."""
    path = urllib.parse.unquote(path.split("?")[0].split("#")[0])
    if path in seen or path in EXTERNAL or path in KEEP or "*" in path or "/js/dist/" in path or not path.startswith("/wp-"):
        return
    seen.add(path)
    try:
        data = get(SITE + urllib.parse.quote(path), binary=True)
    except urllib.error.HTTPError as e:
        print(f"  WARNING: {path}: {e} (referenced, but missing on the server too)")
        return
    print("  mirror", path)
    save("static" + path, data)
    if path.endswith(".css"):
        css = data.decode("utf-8", "replace")
        for ref in re.findall(r"url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", css):
            if not ref.startswith(("data:", "http:", "https:", "//", "#")):
                mirror(urllib.parse.urljoin(path, ref), seen)


def make_normalizer(page_paths):
    def normalize(text):
        for alias in UPLOAD_ALIASES:
            text = re.sub(alias, "/wp-content/uploads/", text)
        # ?page_id=N / ?p=N (plain permalinks) -> page path
        text = re.sub(r"(?:" + HOST_RE + r")?/(?:index\.php)?\?(?:page_id|p)=(\d+)(?:&(?:amp;|#038;)?[^\"'\s<]*)?",
                      lambda m: page_paths.get(int(m.group(1)), m.group(0)), text)
        text = re.sub(HOST_RE + r"(?=[/\"'\s<?])", "", text)
        text = re.sub(r"((?:href|src)=[\"'])(?=[\"'])", r"\1/", text)  # bare host -> "/"
        text = re.sub(r"\.(css|js)\?ver=[^\"'&]*", r".\1", text)
        for local, url in EXTERNAL.items():
            text = text.replace('"' + local + '"', '"' + url + '"')
        return text
    return normalize


def strip_dropped(chunk):
    def keep(m):
        return "" if any(p.search(m.group(0)) for p in DROP) else m.group(0)
    chunk = re.sub(r"<script\b[^>]*>.*?</script>\s*", keep, chunk, flags=re.S)
    chunk = re.sub(r"<style\b[^>]*>.*?</style>\s*", keep, chunk, flags=re.S)
    chunk = re.sub(r"<link\b[^>]*>\s*", keep, chunk)
    return chunk


def toml_str(s):
    return json.dumps(s, ensure_ascii=False)


def go_raw(s):
    """s as a Go template raw string literal."""
    return "`" + s.replace("`", "` + \"`\" + `") + "`"


def parse_menu(doc):
    """Top menu from the rendered HTML: list of dicts (wpid, name, href, target, children)."""
    ul = re.search(r'<ul id="top-menu" class="menu">(.*?)</ul></div>', doc, re.S).group(1)
    items, stack = [], []
    for m in re.finditer(r'<li id="menu-item-(\d+)"[^>]*><a([^>]*)>(.*?)(?:<svg.*?</svg>)?</a>|(<ul class="sub-menu">)|(</ul>)', ul, re.S):
        if m.group(4):
            stack.append((stack[-1]["children"] if stack else items)[-1])
            continue
        if m.group(5):
            stack.pop()
            continue
        attrs = m.group(2)
        href = html.unescape(re.search(r'href="([^"]*)"', attrs).group(1))
        target = re.search(r'target="([^"]*)"', attrs)
        item = {"wpid": int(m.group(1)), "name": html.unescape(m.group(3)).strip(), "href": href,
                "target": target.group(1) if target else "", "children": []}
        (stack[-1]["children"] if stack else items).append(item)
    return items


def main():
    pages = json.loads(get(SITE + "/index.php?rest_route=/wp/v2/pages&per_page=100"))
    by_id = {p["id"]: p for p in pages}
    front_id = next(p["id"] for p in pages if p["link"].rstrip("/") == SITE)

    def page_path(p):
        if p["id"] == front_id:
            return "/"
        slugs = []
        while p:
            slugs.insert(0, SLUGS.get(p["id"], p["slug"]))
            p = by_id.get(p["parent"])
        return "/" + "/".join(slugs) + "/"

    paths = {p["id"]: page_path(p) for p in pages}
    normalize = make_normalizer(paths)
    seen, uploads, style_pages = set(), set(), {}

    for p in pages:
        path = paths[p["id"]]
        print("page", path)
        doc = get(p["link"])
        for sid, css in re.findall(r'<style id="([^"]+)"[^>]*>(.*?)</style>', doc[:doc.find("<body")], re.S):
            style_pages.setdefault(sid, {}).setdefault(css.strip(), set()).add(p["id"])
        start = doc.index('<div class="entry-content">') + len('<div class="entry-content">')
        body = doc[start:doc.index("<!-- .entry-content -->")].rsplit("</div>", 1)[0].strip()
        body = normalize(body)
        uploads.update(re.findall(r"(/wp-content/uploads/[^\"'\s,)?#]+)", normalize(doc)))
        if p["id"] == front_id:
            body = ""  # the Facebook feed is rendered by layouts/_partials/facebook-feed.html
        segs = [s for s in path.split("/") if s]
        if not segs:
            target = "content/_index.html"
        elif any(q["parent"] == p["id"] for q in pages):
            target = "content/" + "/".join(segs) + "/_index.html"
        else:
            target = "content/" + "/".join(segs) + ".html"
        fm = {"title": html.unescape(p["title"]["rendered"]), "wp_id": p["id"], "weight": p.get("menu_order", 0)}
        save(target, "---\n" + "".join(f"{k}: {toml_str(v)}\n" for k, v in fm.items()) + "---\n" + body + "\n")

    front = get(SITE + "/")
    head = front[:front.index("</head>")]
    # Inline styles that every page has, identically, stay inline (in order); the others go to wp-blocks.css.
    global_styles = {sid for sid, variants in style_pages.items()
                     if len(variants) == 1 and len(next(iter(variants.values()))) == len(pages)}
    blocks = "/* Inline styles WordPress prints only on some pages (tools/import_wordpress.py) */\n"
    for sid in sorted(set(style_pages) - global_styles):
        for css in sorted(style_pages[sid]):
            blocks += f"\n/* {sid} */\n{css}\n"
    save("static/css/wp-blocks.css", blocks)

    h = head[head.index("</title>") + len("</title>"):]
    h = re.sub(r"<style id=\"([^\"]+)\"[^>]*>.*?</style>\s*",
               lambda m: m.group(0) if m.group(1) in global_styles else "", h, flags=re.S)
    h = re.sub(r"<link rel=['\"](?:alternate|https://api\.w\.org/|EditURI|canonical|shortlink|pingback)['\"][^>]*>\s*", "", h)
    h = re.sub(r"<meta name=['\"](?:generator|robots|follow\.it[^'\"]*)['\"][^>]*>\s*", "", h)
    h = h.replace("<link rel='stylesheet'", "<link rel='stylesheet' id='wp-blocks-css' href='/css/wp-blocks.css' media='all' />\n<link rel='stylesheet'", 1)
    h = re.sub(r"\n?//# sourceURL=[^\n]*", "", strip_dropped(h))
    h = normalize(h).strip()
    save("layouts/_partials/wp/head.html",
         "{{- /* Generated by tools/import_wordpress.py from the WordPress <head>. */ -}}\n"
         "{{- partial \"fix-urls.html\" " + go_raw("\n" + h + "\n") + " -}}\n")

    foot = front[front.index("<!-- #page -->") + len("<!-- #page -->"):front.index("</body>")]
    sprite = re.search(r'<svg style="position: absolute; width: 0; height: 0; overflow: hidden;".*?</svg>', foot, re.S).group(0)
    foot = foot.replace(sprite, "")
    foot = re.sub(r"<script type=\"(?:speculationrules|importmap|module)\".*?</script>\s*", "", foot, flags=re.S)
    foot = re.sub(r"<script[^>]*type=\"module\"[^>]*></script>\s*|<link rel=\"modulepreload\"[^>]*>\s*", "", foot)
    foot = re.sub(r"<script id=\"wp-emoji-settings\".*?</script>\s*", "", foot, flags=re.S)
    foot = re.sub(r"\n?//# sourceURL=[^\n]*", "", strip_dropped(foot))
    foot = normalize(foot).strip()
    save("layouts/_partials/wp/footer.html",
         "{{- /* Generated by tools/import_wordpress.py from the end of the WordPress <body>. */ -}}\n"
         "{{- partial \"fix-urls.html\" " + go_raw("\n" + foot + "\n") + " -}}\n")
    save("layouts/_partials/wp/svg-icons.html", sprite + "\n")

    for d in (head, foot):
        for ref in re.findall(r"(?:src|href)=[\"'](/wp-(?:content|includes)/[^\"']+)", normalize(d)):
            mirror(ref, seen)

    # --- params: header image, logo, icons, panels, body classes
    nf = normalize(front)
    body_cls = re.search(r'<body class="([^"]*)"', nf).group(1).split()
    std = set("home wp-singular page-template-default page wp-embed-responsive wp-theme-twentyseventeen "
              "twentyseventeen-front-page has-header-image page-one-column title-tagline-hidden colors-light".split())
    extra_cls = [c for c in body_cls if c not in std and not c.startswith("page-id-")]
    hdr = re.search(r'<div id="wp-custom-header" class="wp-custom-header"><img src="([^"]+)" width="(\d+)" height="(\d+)" alt="" srcset="([^"]*)"', nf)
    logo = re.search(r'<a href="/" class="custom-logo-link"[^>]*><img width="(\d+)" height="(\d+)" src="([^"]+)" class="custom-logo" alt="([^"]*)"[^>]*?(?:srcset="([^"]*)")?\s*(?:sizes="([^"]*)")?\s*/?>', nf)
    icon32 = re.search(r'<link rel="icon" href="([^"]+)" sizes="32x32"', nf).group(1)
    icon192 = re.search(r'<link rel="icon" href="([^"]+)" sizes="192x192"', nf).group(1)
    apple = re.search(r'<link rel="apple-touch-icon" href="([^"]+)"', nf).group(1)
    tile = re.search(r'<meta name="msapplication-TileImage" content="([^"]+)"', nf).group(1)
    panels = [paths[int(i)] for i in re.findall(r'<article id="panel\d+" class="twentyseventeen-panel\s+post-(\d+)', nf)]
    desc = html.unescape(re.search(r'<p class="site-description">([^<]*)</p>', nf).group(1))
    menu_container = re.search(r'<div class="(menu-[a-z-]+-container)"><ul id="top-menu"', nf).group(1)
    footer_widgets = re.search(r'(<aside class="widget-area".*?</aside><!-- .widget-area -->)', nf, re.S)

    lines = [
        "# Generated by tools/import_wordpress.py",
        f"description = {toml_str(desc)}",
        "# Pages shown below the News feed on the front page (Twenty Seventeen \"front page panels\")",
        f"frontPanels = {json.dumps([p.rstrip('/') or '/' for p in panels], ensure_ascii=False)}",
        f"bodyClass = {toml_str(' '.join(extra_cls))}",
        f"menuContainerClass = {toml_str(menu_container)}",
        f"footerWidgets = {toml_str(footer_widgets.group(1) if footer_widgets else '')}",
        "",
        "[headerImage]",
        f"  src = {toml_str(hdr.group(1).lstrip('/'))}",
        f"  width = {hdr.group(2)}",
        f"  height = {hdr.group(3)}",
        f"  srcset = {toml_str(hdr.group(4))}",
        "",
        "[siteIcon]",
        f"  icon32 = {toml_str(icon32.lstrip('/'))}",
        f"  icon192 = {toml_str(icon192.lstrip('/'))}",
        f"  appleTouch = {toml_str(apple.lstrip('/'))}",
        f"  tile = {toml_str(tile.lstrip('/'))}",
    ]
    if logo:
        lines += ["", "[customLogo]",
                  f"  width = {logo.group(1)}", f"  height = {logo.group(2)}",
                  f"  src = {toml_str(logo.group(3).lstrip('/'))}", f"  alt = {toml_str(html.unescape(logo.group(4)))}",
                  f"  srcset = {toml_str(logo.group(5) or '')}", f"  sizes = {toml_str(logo.group(6) or '')}"]
        mirror(logo.group(3), seen)
        for part in (logo.group(5) or "").split(","):
            if part.strip():
                mirror(part.split()[0], seen)
    save("config/_default/params.toml", "\n".join(lines) + "\n")

    # --- menu
    page_by_path = {v: k for k, v in paths.items()}
    out = ["# Generated by tools/import_wordpress.py: the WordPress top menu.", ""]
    weight = 0

    def emit(item, parent=None):
        nonlocal weight
        weight += 10
        out.append("[[main]]")
        out.append(f"  identifier = {toml_str('m' + str(item['wpid']))}")
        if parent:
            out.append(f"  parent = {toml_str('m' + str(parent))}")
        out.append(f"  name = {toml_str(item['name'])}")
        local = normalize('href="' + html.escape(item["href"]) + '"')[6:-1]
        if local in page_by_path:
            out.append(f"  pageRef = {toml_str(local.rstrip('/') or '/')}")
        else:
            out.append(f"  url = {toml_str(item['href'])}")
        out.append(f"  weight = {weight}")
        out.append("  [main.params]")
        out.append(f"    wpid = {item['wpid']}")
        if item["target"]:
            out.append(f"    target = {toml_str(item['target'])}")
        out.append("")
        for c in item["children"]:
            emit(c, item["wpid"])

    for it in parse_menu(front):
        emit(it)
    save("config/_default/menus.toml", "\n".join(out))

    for u in sorted(uploads):
        mirror(u, seen)
    for ref in (hdr.group(1), icon32, icon192, apple, tile):
        mirror(ref, seen)
    for part in hdr.group(4).split(","):
        mirror(part.split()[0], seen)
    print("done:", len(pages), "pages,", len(seen), "files")


if __name__ == "__main__":
    sys.exit(main())
