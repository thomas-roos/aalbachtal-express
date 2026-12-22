#!/usr/bin/env python3
"""Build the photo gallery (/fotos/) from the photo albums of the Facebook page.

Runs in the deploy workflow after tools/fetch_facebook.py, with the same Page token
(FB_PAGE_TOKEN, optional FB_PAGE_ID and FB_GRAPH_VERSION). Settings: "albums" in
tools/fetch_facebook.json:
  enabled      false (or missing): do nothing, exit 0
  types        Facebook album types to show, default ["normal"]: the albums created on the
               page; Facebook's own albums (profile, cover, wall = timeline photos, mobile
               uploads, app) are left out
  from_year    only albums whose event year is this or later (older ones are removed)
  max_size     longest side of the large image; thumb_size: edge of the square thumbnails
  quality      WebP quality

Every such album with photos becomes content/fotos/<event date>-<name>.md (JSON front matter, the album
description as text) and static/fotos/<album>/{<photo id>.webp,t/<photo id>.webp}. Photos
already on the site are not downloaded again; albums and photos deleted on Facebook disappear.
The event date comes from the album name when it starts with one ("2009-05-15_18 Musikfest"),
otherwise it is the upload date; a renamed album moves to its new address. Needs Pillow (pip install pillow).

Exit codes: 0 done (or disabled); 1 error, nothing changed on disk is guaranteed only for
the album being processed; 3 no FB_PAGE_TOKEN.
"""
import io
import json
import os
import re
import shutil
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
FCFG = json.loads((ROOT / "tools" / "fetch_facebook.json").read_text())
CFG = FCFG.get("albums") or {}
CONTENT = ROOT / "content" / "fotos"
STATIC = ROOT / "static" / "fotos"
MARK = "tools/fetch_facebook_albums.py"
TZ = ZoneInfo(FCFG.get("timezone", "Europe/Berlin"))
UA = {"User-Agent": "Mozilla/5.0 (site build)"}


def graph(path, token, **params):
    version = os.environ.get("FB_GRAPH_VERSION", "")
    url = path if path.startswith("https://") else (
        "https://graph.facebook.com/" + (version + "/" if version else "") + path + "?"
        + urllib.parse.urlencode({**params, "access_token": token}))
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"Graph API error {e.code} for /{path.split('?')[0]}: {e.read().decode('utf-8', 'replace')[:400]}")


def all_pages(path, token, **params):
    data = graph(path, token, **params)
    while True:
        yield from data.get("data", [])
        nxt = data.get("paging", {}).get("next")
        if not nxt:
            return
        data = graph(nxt, token)


NAME_RE = re.compile(r"^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?(?:\s*(?:[-_+]|bis)\s*(\d{2})(?!\d)\.?)?\s*(?:[-–:]\s+)?(.*)$", re.S)


def event_date(name, created):
    """The event date from an album name like "2009-05-15_18 Musikfest" (Facebook's own date
    is the upload date, often years later). Returns (date, date_text, year, title, key)."""
    m = NAME_RE.match(name)
    if m:
        y, mo, d, d2, rest = m.groups()
        y = int(y)
        if mo and not 1 <= int(mo) <= 12:          # "2014-25 Jahre": no month after all
            rest, mo, d, d2 = f"{mo}{('-' + d) if d else ''} {rest}".strip(), None, None, None
        mo, d = int(mo) if mo else None, int(d) if d else None
        if d and not 1 <= d <= 31:
            d = None
        if 1990 <= y <= created.year + 1:
            if d:
                text = f"{d:02d}.{mo:02d}.{y}"
                if d2 and d < int(d2) <= 31:
                    text = f"{d:02d}.–{int(d2):02d}.{mo:02d}.{y}"
            elif mo:
                text = f"{mo:02d}/{y}"
            else:
                text = str(y)
            key = f"{y}-{mo:02d}-{d:02d}" if d else f"{y}-{mo:02d}" if mo else str(y)
            return f"{y}-{mo or 1:02d}-{d or 1:02d}", text, y, rest.strip() or str(y), key
    return created.strftime("%Y-%m-%d"), created.strftime("%d.%m.%Y"), created.year, name, created.strftime("%Y-%m-%d")


def slugify(s):
    for a, b in (("ß", "ss"), ("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("Ä", "Ae"), ("Ö", "Oe"), ("Ü", "Ue")):
        s = s.replace(a, b)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:80].strip("-")


def save_photo(src_url, large, thumb):
    from PIL import Image, ImageOps
    with urllib.request.urlopen(urllib.request.Request(src_url, headers=UA), timeout=120) as r:
        img = Image.open(io.BytesIO(r.read()))
    img = ImageOps.exif_transpose(img).convert("RGB")
    size, ts, q = int(CFG.get("max_size", 1600)), int(CFG.get("thumb_size", 360)), int(CFG.get("quality", 82))
    big = img.copy()
    big.thumbnail((size, size), Image.LANCZOS)
    big.save(large, "WEBP", quality=q, method=5)
    ImageOps.fit(img, (ts, ts), Image.LANCZOS).save(thumb, "WEBP", quality=q, method=5)
    return big.size


def existing_albums():
    """The albums this script made, by Facebook album ID. Several files for one album (left by
    an older version of this script) are merged: the copy with the most photos stays."""
    found = {}
    for p in CONTENT.glob("*.md"):
        text = p.read_text()
        if f'"generated": "{MARK}"' not in text:
            continue
        try:
            front = json.loads(text[: text.index("\n}\n") + 2])
        except ValueError:
            continue
        found.setdefault(front.get("facebook_id"), []).append((p.stem, front))
    out = {}
    for fid, copies in found.items():
        copies.sort(key=lambda c: -len(list((STATIC / c[0]).glob("*.webp"))))
        out[fid] = copies[0]
        for slug, _ in copies[1:]:
            (CONTENT / f"{slug}.md").unlink()
            shutil.rmtree(STATIC / slug, ignore_errors=True)
            print(f"{slug}: removed (duplicate of {copies[0][0]})")
    return out


def write_album(slug, front, description):
    text = json.dumps(front, ensure_ascii=False, indent=1)
    rows = ",\n".join("  " + json.dumps(i, ensure_ascii=False) for i in front["images"])
    text = re.sub(r'"images": \[.*?\n \]', lambda m: '"images": [\n' + rows + "\n ]", text, flags=re.S)
    body = ""
    if description:
        # plain text from Facebook: keep line breaks, no Markdown surprises
        body = "\n" + "  \n".join(re.sub(r"([\\`*_{}\[\]<>#|])", r"\\\1", line) for line in description.splitlines()) + "\n"
    (CONTENT / f"{slug}.md").write_text(text + "\n" + body)


def main():
    if not CFG.get("enabled"):
        print("Facebook albums disabled (tools/fetch_facebook.json: albums.enabled).")
        return 0
    token = os.environ.get("FB_PAGE_TOKEN", "").strip()
    if not token:
        print("No FB_PAGE_TOKEN: the gallery stays as committed.")
        return 3
    page = os.environ.get("FB_PAGE_ID") or "me"
    types = set(CFG.get("types", ["normal"]))
    CONTENT.mkdir(parents=True, exist_ok=True)
    known = existing_albums()
    used_slugs = {p.stem for p in CONTENT.glob("*.md")}
    seen, report, new_photos = set(), [], 0

    albums = list(all_pages(f"{page}/albums", token, fields="id,name,type,created_time,description,link,count", limit=100))
    for al in albums:
        if al.get("type") not in types or not al.get("count"):
            continue
        created = datetime.fromisoformat(al["created_time"].replace("+0000", "+00:00")).astimezone(TZ)
        name = (al.get("name") or "").strip() or "Fotos"
        date, date_text, year, title, key = event_date(name, created)
        if CFG.get("from_year") and year < int(CFG["from_year"]):
            continue
        old = known[al["id"]][0] if al["id"] in known else None
        used_slugs.discard(old)
        base = slugify(f"{key} {title}") or al["id"]
        slug, n = base, 2
        while slug in used_slugs:
            slug, n = f"{base}-{n}", n + 1
        used_slugs.add(slug)
        if old and old != slug:                     # name changed (or older naming): move it
            (CONTENT / f"{old}.md").unlink(missing_ok=True)
            if (STATIC / old).exists() and not (STATIC / slug).exists():
                (STATIC / old).rename(STATIC / slug)
            report.append(f"{old} -> {slug}")
            print(report[-1], flush=True)
        seen.add(al["id"])
        out = STATIC / slug
        (out / "t").mkdir(parents=True, exist_ok=True)
        old_sizes = {i[0]: (i[1], i[2]) for i in known.get(al["id"], (None, {}))[1].get("images", [])}
        images, added, uploaded = [], 0, {}
        for ph in all_pages(f"{al['id']}/photos", token, fields="id,images,name,created_time", limit=100):
            pid = ph["id"]
            large, thumb = out / f"{pid}.webp", out / "t" / f"{pid}.webp"
            if large.exists() and thumb.exists() and pid in old_sizes:
                w, h = old_sizes[pid]
            else:
                best = max(ph.get("images") or [{}], key=lambda i: i.get("width", 0) * i.get("height", 0))
                if not best.get("source"):
                    continue
                w, h = save_photo(best["source"], large, thumb)
                added += 1
            images.append([pid, w, h])
            uploaded[pid] = ph.get("created_time", "")
        images.sort(key=lambda i: (uploaded.get(i[0], ""), int(i[0]) if i[0].isdigit() else 0))  # in upload order, oldest first
        keep = {i[0] for i in images}
        for p in list(out.glob("*.webp")):
            if p.stem not in keep:
                p.unlink()
                (out / "t" / p.name).unlink(missing_ok=True)
        if not images:
            continue
        front = {"title": title, "date": date, "date_text": date_text, "year": year, "facebook_id": al["id"], "facebook": al.get("link", ""),
                 "images": images, "generated": MARK}
        write_album(slug, front, al.get("description", ""))
        new_photos += added
        report.append(f"{slug}: {len(images)} photos ({added} new)")
        print(report[-1], flush=True)

    for fid, (slug, _) in known.items():
        if fid not in seen:
            (CONTENT / f"{slug}.md").unlink()
            shutil.rmtree(STATIC / slug, ignore_errors=True)
            report.append(f"{slug}: removed (no longer on Facebook)")
            print(report[-1], flush=True)

    index = CONTENT / "_index.md"
    if not index.exists():
        index.write_text(json.dumps({"title": "Fotos", "menus": {"main": {
            "weight": int(CFG.get("menu_weight", 25)), "params": {"wpid": "fotos"}}}}, ensure_ascii=False, indent=1) + "\n")
    mb = sum(p.stat().st_size for p in STATIC.rglob("*.webp")) / 1e6 if STATIC.exists() else 0
    msg = f"Facebook albums: {len(seen)} albums, {new_photos} new photos; static/fotos {mb:.0f} MB"
    print(msg)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(f"\n**{msg}**\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
