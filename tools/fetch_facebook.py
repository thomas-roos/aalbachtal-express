#!/usr/bin/env python3
"""Update the Facebook feed shown on the News page.

Writes data/facebook.json and downloads the post images to static/feed/
(Facebook image URLs expire after a few days, so the site serves its own copies).
Images no longer used by any post are deleted. Settings: tools/fetch_facebook.json.

Sources, in this order
  1. Facebook Graph API, when FB_PAGE_TOKEN holds a Page access token.
     Optional: FB_PAGE_ID (default "me" = the page the token belongs to),
     FB_POST_LIMIT (default 6), FB_GRAPH_VERSION (default: none, the app's version).
  2. Otherwise the old WordPress front page (wordpress_url in tools/fetch_facebook.json), as long
     as WordPress still serves it: the feed the plugin "Feed Them Social" renders there.
     --from-wordpress forces this source.
  Without either source nothing changes and the exit code is 3, so the committed feed stays online.

Exit codes: 0 feed updated or unchanged; 1 error, nothing written; 2 the Graph API failed and the
feed came from WordPress instead; 3 no source available. A summary goes to $GITHUB_STEP_SUMMARY.
"""
import hashlib
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data", "facebook.json")
IMGDIR = os.path.join(ROOT, "static", "feed")
with open(os.path.join(ROOT, "tools", "fetch_facebook.json"), encoding="utf-8") as f:
    CFG = json.load(f)
UA = {"User-Agent": "Mozilla/5.0 (site feed updater)"}


def http(url, binary=False):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    return data if binary else data.decode("utf-8")


def store_image(url, keep):
    """Download url once into static/feed/, keyed by its path (the query part changes on every call)."""
    if not url:
        return ""
    parts = urllib.parse.urlsplit(url)
    ext = os.path.splitext(parts.path)[1].lower()
    if ext not in (".jpg", ".jpeg", ".png", ".gif", ".webp") or "dst-jpg" in parts.query or "dst-jpegr" in parts.query:
        ext = ".jpg"
    name = hashlib.sha1((parts.netloc.split(".")[-2] + parts.path).encode()).hexdigest()[:16] + ext
    path = os.path.join(IMGDIR, name)
    if not os.path.exists(path):
        os.makedirs(IMGDIR, exist_ok=True)
        data = http(url, binary=True)
        with open(path + ".tmp", "wb") as f:
            f.write(data)
        os.replace(path + ".tmp", path)
    keep.add(name)
    return "feed/" + name


# Facebook's text for a shared post whose original is not public (or deleted)
UNAVAILABLE = ("Dies passiert, wenn der Eigentümer", "This content isn't available", "Dieser Inhalt ist momentan nicht verfügbar",
               "This happens when the owner", "Dieser Inhalt ist derzeit nicht verfügbar")


def extra_images(post_id, permalink, keep):
    """Fallback images from the repository for a post for which Facebook hands out no picture:
    "post_images" in tools/fetch_facebook.json maps a post ID to files under static/."""
    out = []
    for f in (CFG.get("post_images") or {}).get(post_id, []):
        if os.path.exists(os.path.join(ROOT, "static", f)):
            out.append({"src": f, "link": permalink})
    return out


def video_embed(url):
    return "https://www.facebook.com/plugins/video.php?href=" + urllib.parse.quote(url, safe="") + "&show_text=false"


def html_to_text(fragment):
    fragment = re.sub(r"<br\s*/?>\s*", "\n", fragment)
    fragment = re.sub(r'<div class="fts-clear"></div>', "", fragment)
    fragment = re.sub(r"<[^>]+>", "", fragment)
    return html.unescape(fragment).strip()


# --------------------------------------------------------------------------- WordPress seed

class NoSource(Exception):
    pass


class GraphError(Exception):
    pass


def summary(text):
    print(text)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")


def from_wordpress(keep):
    doc = http(CFG["wordpress_url"])
    if not re.search(r'<meta name="generator" content="WordPress', doc) or "fts-jal-fb-group-display" not in doc:
        # After the domain moves to GitHub Pages this URL serves this very site: no source.
        raise NoSource(f"{CFG['wordpress_url']} is no WordPress page with a Feed Them Social feed")
    feed = doc[doc.index("fts-jal-fb-group-display"):doc.index('<div id="fb-root">')]
    chunks = re.split(r"<div class=['\"](?:fts-fb-photo-post-wrap )?fts-jal-single-fb-post(?: fts-fb-video-post-wrap)?['\"]\s*>", feed)[1:]
    tz = ZoneInfo(CFG.get("timezone", "Europe/Berlin"))
    page, posts = {}, []
    for c in chunks:
        m = re.search(r'fts-jal-fb-user-thumb"><a href="([^"]+)"[^>]*><img[^>]*alt="([^"]*)" src="([^"]+)"', c)
        if m and not page:
            page = {"link": m.group(1), "name": html.unescape(m.group(2)),
                    "picture": store_image(html.unescape(m.group(3)), keep)}
        msg = re.search(r'<div class="fts-jal-fb-message">(.*?)<div class="fts-clear"></div></div>', c, re.S)
        desc = re.search(r'<div class="fts-jal-fb-description">(.*?)</div>', c, re.S)
        name = re.search(r'<a href="([^"]+)"[^>]*class="fts-jal-fb-name">(.*?)</a>', c, re.S)
        images = []
        for href, src in re.findall(r'<a href="([^"]+)"[^>]*class="fts-jal-fb-picture[^"]*"><img[^>]*src="([^"]+)"', c):
            images.append({"link": html.unescape(href), "src": store_image(html.unescape(src), keep)})
        for href, src in re.findall(r'<a href="([^"]+)"[^>]*style="background:url\(([^)]+)\);"', c):
            images.append({"link": html.unescape(href), "src": store_image(html.unescape(src), keep)})
        extra = re.search(r'<div class="fts-image-count"><span>\+</span>(\d+)</div>', c)
        count = len(images) + (int(extra.group(1)) if extra else 0)
        see_more = re.search(r'<a href="([^"]+)"[^>]*class="[^"]*fts-jal-fb-see-more"', c)
        permalink = html.unescape(see_more.group(1)) if see_more else ""
        video = None
        vid = re.search(r'<img[^>]*class="fts-jal-fb-vid-image"[^>]*src="([^"]+)"', c)
        if vid:
            dims = re.search(r'data-width="(\d+)" data-height="(\d+)"', c)
            video = {"image": store_image(html.unescape(vid.group(1)), keep), "embed": video_embed(permalink),
                     "width": int(dims.group(1)) if dims else 0, "height": int(dims.group(2)) if dims else 0}
        time_text = re.search(r'fts-jal-fb-post-time">([^<]*)<', c).group(1)
        created = None
        if CFG.get("wordpress_time_format"):
            try:
                created = datetime.strptime(time_text, CFG["wordpress_time_format"]).replace(tzinfo=tz) \
                    .astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000")
            except ValueError:
                pass

        def number(cls):
            m = re.search(r'<span class="fts-count-wrap ' + cls + r'">(?:<span[^>]*>)?<i[^>]*></i>(\d+)', c)
            return int(m.group(1)) if m else 0

        posts.append({
            "id": "",
            "permalink": permalink,
            "created_time": created,
            "time_text": None if created else time_text,
            "message": html_to_text(msg.group(1)) if msg else "",
            "description": html_to_text(desc.group(1)) if desc else "",
            "name_link": {"text": html_to_text(name.group(2)), "url": html.unescape(name.group(1))} if name else None,
            "images": images,
            "photo_count": count,
            "video": video,
            "likes": number("fts-likes-wrap"),
            "comments": number("fts-comments-wrap"),
            "shares": number("fts-shares-wrap"),
        })
    return {"source": "wordpress", "page": page, "posts": posts}


# --------------------------------------------------------------------------- Graph API

FIELDS = ("id,created_time,message,permalink_url,full_picture,"
          "attachments{media_type,type,url,title,description,media,target,"
          "subattachments.limit(100){media,url,target,type}},"
          "reactions.summary(total_count).limit(0),comments.summary(total_count).limit(0),shares")


def graph(path, token, version, **params):
    params["access_token"] = token
    base = "https://graph.facebook.com/" + (version + "/" if version else "")
    url = f"{base}{path}?{urllib.parse.urlencode(params)}"
    try:
        return json.loads(http(url))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise GraphError(f"Graph API error {e.code} for /{path}: {body}")
    except urllib.error.URLError as e:
        raise GraphError(f"Graph API not reachable: {e}")


def from_graph(token, keep):
    page_id = os.environ.get("FB_PAGE_ID") or "me"
    version = os.environ.get("FB_GRAPH_VERSION", "")
    limit = int(os.environ.get("FB_POST_LIMIT") or 6)
    info = graph(page_id, token, version, fields="id,name,link,picture.type(square){url}")
    page = {
        "link": f"https://www.facebook.com/{info['id']}",
        "name": info.get("name", ""),
        "picture": store_image(info.get("picture", {}).get("data", {}).get("url"), keep),
    }
    data = graph(f"{info['id']}/posts", token, version, fields=FIELDS, limit=limit)
    posts = []
    for p in data.get("data", []):
        message = p.get("message", "")
        permalink = p.get("permalink_url", "")
        att = ((p.get("attachments") or {}).get("data") or [{}])[0]
        images, description, name_link, video = [], "", None, None
        subs = (att.get("subattachments") or {}).get("data") or []
        count = 0
        if subs:
            count = len(subs)
            for s in subs[:4]:
                src = (s.get("media") or {}).get("image", {}).get("src")
                if src:
                    images.append({"src": store_image(src, keep), "link": s.get("url") or permalink})
            if count < 4:
                name_link = {"text": f"Fotos von {page['name']}s Beitrag", "url": permalink}
        else:
            img = (att.get("media") or {}).get("image", {})
            if att.get("media_type") == "video":
                video = {"image": store_image(img.get("src"), keep), "embed": video_embed(att.get("url") or permalink),
                         "width": img.get("width", 0), "height": img.get("height", 0)}
            elif img.get("src"):
                images.append({"src": store_image(img["src"], keep), "link": att.get("url") or permalink})
                count = 1
            if att.get("type") == "share" and att.get("title"):
                name_link = {"text": att["title"], "url": att.get("url", "")}
            description = att.get("description", "") if att.get("description") != message else ""
        if description.startswith(UNAVAILABLE) or att.get("type") == "unavailable":
            description = ""
        if not images and not video:
            # a shared post whose original is not public: Facebook's preview picture of the post,
            # or else a picture kept in the repository for it (post_images)
            if p.get("full_picture"):
                images = [{"src": store_image(p["full_picture"], keep), "link": permalink}]
            else:
                images = extra_images(p["id"], permalink, keep)
            count = len(images)
        posts.append({
            "id": p["id"],
            "permalink": permalink,
            "created_time": p.get("created_time"),
            "time_text": None,
            "message": message,
            "description": description,
            "name_link": name_link,
            "images": images,
            "photo_count": count,
            "video": video,
            "likes": (p.get("reactions") or {}).get("summary", {}).get("total_count", 0),
            "comments": (p.get("comments") or {}).get("summary", {}).get("total_count", 0),
            "shares": (p.get("shares") or {}).get("count", 0),
        })
    return {"source": "graph", "page": page, "posts": posts}


def main():
    keep = set()
    token = os.environ.get("FB_PAGE_TOKEN")
    status = 0
    try:
        feed = None
        if token and "--from-wordpress" not in sys.argv:
            try:
                feed = from_graph(token, keep)
                summary("**Feed source:** Facebook Graph API")
            except GraphError as e:
                summary(f"**Facebook Graph API failed:** {e}")
                keep.clear()
                status = 2
        if feed is None:
            feed = from_wordpress(keep)
            summary(f"**Feed source:** WordPress page {CFG['wordpress_url']}"
                    + ("" if token else " (no `FB_PAGE_TOKEN` secret yet)"))
    except NoSource as e:
        summary(f"**No feed source:** {e}. The committed feed stays online.")
        return 3
    except (urllib.error.URLError, ValueError) as e:
        summary(f"**Feed update failed:** {e}. The committed feed stays online.")
        return 1
    if not feed["posts"]:
        summary("**Feed update failed:** the source returned no posts. The committed feed stays online.")
        return 1

    old = {}
    if os.path.exists(DATA):
        with open(DATA, encoding="utf-8") as f:
            old = json.load(f)
    feed["updated"] = old.get("updated")
    if {k: v for k, v in old.items() if k != "updated"} != {k: v for k, v in feed.items() if k != "updated"}:
        feed["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        os.makedirs(os.path.dirname(DATA), exist_ok=True)
        with open(DATA, "w", encoding="utf-8") as f:
            json.dump(feed, f, ensure_ascii=False, indent=2)
            f.write("\n")
        summary(f"Feed updated: {len(feed['posts'])} posts.")
    else:
        summary(f"Feed unchanged ({len(feed['posts'])} posts).")

    for name in os.listdir(IMGDIR) if os.path.isdir(IMGDIR) else []:
        if name not in keep:
            os.remove(os.path.join(IMGDIR, name))
            print("removed", name)
    return status


if __name__ == "__main__":
    sys.exit(main())
