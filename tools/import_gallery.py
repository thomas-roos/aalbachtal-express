#!/usr/bin/env python3
"""Build the photo gallery (/fotos/) from the local photo archive.

    tools/import_gallery.py [--dry-run] [--jobs N]

Settings: tools/import_gallery.json
  source       archive folder; each album is a folder "<date> <name>" with the photos to publish
               in its subfolder "online", including subfolders there (only "online" is read;
               videos are skipped)
  keep_years   keep only the newest N years that have albums (e.g. 1), or
  from_year    keep all albums from this year on (used when keep_years is not set)
  to_year      and only up to this year (e.g. the years whose albums are not on Facebook)
  logo         optional image put on every photo, bottom right (null: none; the photos may
               already carry one); logo_width = its width as a share of the photo width
  max_size     longest side of the large image in pixels; smaller photos are not enlarged
  thumb_size   edge of the square thumbnails
  quality      WebP quality
  titles       optional {"<album folder>": "<title>"} for folder names that make poor titles

Writes content/fotos/<album>.md (JSON front matter: title, date, images) and
static/fotos/<album>/{<photo>.webp,t/<photo>.webp}. Photos are rotated upright and lose all
metadata (camera, GPS). Only new or changed photos are converted; albums and photos that left
the archive or the year range are removed from the site. content/fotos/_index.md (page title,
menu entry, intro text) is created once and then left alone.
Needs ImageMagick 7 (`magick`).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "tools" / "import_gallery.json").read_text())
CONTENT = ROOT / "content" / "fotos"
STATIC = ROOT / "static" / "fotos"
PHOTO_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".tif", ".tiff"}
MARK = "tools/import_gallery.py"

# "2026-07-06 Kiliani", "2026-04-18Schwanfeld", "2026-10-02_03 Revenahe", "2006-05-19.-21. Merzhausen",
# "2011-07Bläserklasse", "2016kommunion"
NAME_RE = re.compile(r"^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?(?:[._-]+-?(\d{2})\.?)?[\s_.-]*(.*)$")


def parse_album(folder):
    m = NAME_RE.match(folder)
    if not m:
        return None
    y, mo, d, d2, rest = m.groups()
    y = int(y)
    if mo and not 1 <= int(mo) <= 12:          # "2014-25 Jahre AMV": no month after all
        rest, mo, d, d2 = f"{mo}{('-' + d) if d else ''} {rest}".strip(), None, None, None
    mo, d = int(mo) if mo else None, int(d) if d else None
    if d and not 1 <= d <= 31:
        d = None
    title = CFG.get("titles", {}).get(folder) or nice_title(rest) or str(y)
    if d:
        text = f"{d:02d}.{mo:02d}.{y}"
        if d2 and int(d2) > d:
            text = f"{d:02d}.–{int(d2):02d}.{mo:02d}.{y}"
    elif mo:
        text = f"{mo:02d}/{y}"
    else:
        text = str(y)
    key = f"{y}-{mo:02d}-{d:02d}" if d else f"{y}-{mo:02d}" if mo else str(y)
    return {"year": y, "date": date(y, mo or 1, d or 1), "title": title, "date_text": text, "key": key}


def taken_at(f):
    """When a photo was taken: EXIF DateTimeOriginal (or DateTime), else the file's modification time."""
    try:
        from PIL import Image
        with Image.open(f) as im:
            exif = im.getexif()
            t = exif.get_ifd(0x8769).get(36867) or exif.get(306)
        if t:
            return datetime.strptime(str(t).strip()[:19], "%Y:%m:%d %H:%M:%S").timestamp()
    except Exception:
        pass
    return f.stat().st_mtime


def nice_title(s):
    s = re.sub(r"(?<=[a-zäöüß])(?=[A-ZÄÖÜ])", " ", s)          # KilianiWürzburg -> Kiliani Würzburg
    s = re.sub(r"(?<=[A-Za-zäöüß])(?=\d)|(?<=\d)(?=[A-Za-zÄÖÜ])", " ", s)
    s = re.sub(r"[_]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" -–")
    return s[:1].upper() + s[1:]


def slugify(s):
    s = s.replace("ß", "ss").replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
    s = s.replace("Ä", "Ae").replace("Ö", "Oe").replace("Ü", "Ue")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def find_albums():
    src = Path(os.path.expanduser(CFG["source"]))
    if not src.is_dir():
        sys.exit(f"source not found: {src}")
    albums, skipped = [], []
    for d in sorted(src.iterdir()):
        online = d / "online"
        if not (d.is_dir() and online.is_dir()):
            continue
        info = parse_album(d.name)
        if not info:
            skipped.append(d.name)
            continue
        every = [f for f in online.rglob("*") if f.is_file() and not f.name.startswith(".")]
        files = sorted((f for f in every if f.suffix.lower() in PHOTO_EXT),
                       key=lambda f: (len(f.relative_to(online).parts), str(f.relative_to(online)).lower()))
        others = len(every) - len(files)
        files = [(f, f.relative_to(online)) for f in sorted(files, key=taken_at)]   # in the order they were taken
        if files:
            albums.append({**info, "folder": d.name, "files": files, "others": others})
    if skipped:
        print("Not an album name (no leading year), skipped: " + ", ".join(skipped))
    if CFG.get("keep_years"):
        years = sorted({a["year"] for a in albums}, reverse=True)[: int(CFG["keep_years"])]
        albums = [a for a in albums if a["year"] in years]
    elif CFG.get("from_year"):
        albums = [a for a in albums if a["year"] >= int(CFG["from_year"])]
    if CFG.get("to_year"):
        albums = [a for a in albums if a["year"] <= int(CFG["to_year"])]
    slugs = {}
    for a in albums:
        base = slugify(f"{a['key']} {a['title']}")
        slug, n = base, 2
        while slug in slugs:
            slug, n = f"{base}-{n}", n + 1
        slugs[slug] = a
        a["slug"] = slug
    return albums


def convert(src, large, thumb):
    size, ts, q = int(CFG.get("max_size", 1600)), int(CFG.get("thumb_size", 360)), str(CFG.get("quality", 82))
    cmd = ["magick", str(src) + "[0]", "-auto-orient", "-resize", f"{size}x{size}>"]
    logo = CFG.get("logo")
    if logo:
        share = float(CFG.get("logo_width", 0.3))
        cmd += ["(", os.path.expanduser(logo), "-resize", f"%[fx:u[0].w*{share}]x", ")",
                "-gravity", "SouthEast", "-compose", "Over", "-composite"]
    cmd += ["-strip", "-colorspace", "sRGB", "-quality", q, "-write", str(large),
            "-thumbnail", f"{ts}x{ts}^", "-gravity", "center", "-extent", f"{ts}x{ts}", "-quality", q, str(thumb)]
    subprocess.run(cmd, check=True, capture_output=True)


def size_of(path):
    out = subprocess.run(["magick", "identify", "-format", "%w %h", str(path)], check=True,
                         capture_output=True, text=True).stdout.split()
    return int(out[0]), int(out[1])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="only list what would change")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    args = ap.parse_args()
    if not shutil.which("magick"):
        sys.exit("ImageMagick 7 (magick) is needed")

    albums = find_albums()
    wanted = {a["slug"] for a in albums}
    old = {p.stem for p in CONTENT.glob("*.md") if p.name != "_index.md" and f'"generated": "{MARK}"' in p.read_text()}
    for slug in sorted(old - wanted):
        print(f"remove album {slug}")
        if not args.dry_run:
            (CONTENT / f"{slug}.md").unlink()
            shutil.rmtree(STATIC / slug, ignore_errors=True)

    total = converted = 0
    for a in albums:
        out = STATIC / a["slug"]
        names = {}
        for f, rel in a["files"]:
            stem = slugify(str(rel.with_suffix(""))) or "foto"
            n, s = 2, stem
            while s in names:
                s, n = f"{stem}-{n}", n + 1
            names[s] = f
        todo = [(f, out / f"{s}.webp", out / "t" / f"{s}.webp") for s, f in names.items()
                if not (out / f"{s}.webp").exists() or (out / f"{s}.webp").stat().st_mtime < f.stat().st_mtime
                or not (out / "t" / f"{s}.webp").exists()]
        stale = [p for p in out.glob("*.webp") if p.stem not in names] if out.exists() else []
        total += len(names)
        converted += len(todo)
        note = f", {a['others']} other files (videos?) skipped" if a["others"] else ""
        print(f"{a['slug']}: {len(names)} photos, {len(todo)} to convert, {len(stale)} to remove{note}")
        if args.dry_run:
            continue
        (out / "t").mkdir(parents=True, exist_ok=True)
        for p in stale:
            p.unlink()
            (out / "t" / p.name).unlink(missing_ok=True)
        with ThreadPoolExecutor(args.jobs) as pool:
            list(pool.map(lambda t: convert(*t), todo))
        images = []
        for s in names:
            w, h = size_of(out / f"{s}.webp")
            images.append([s, w, h])
        front = {"title": a["title"], "date": a["date"].isoformat(), "date_text": a["date_text"],
                 "year": a["year"], "source": a["folder"], "images": images, "generated": MARK}
        CONTENT.mkdir(parents=True, exist_ok=True)
        text = json.dumps(front, ensure_ascii=False, indent=1)
        text = text.replace('"images": []', '"images": [\n ]')
        rows = ",\n".join("  " + json.dumps(i) for i in images)   # one photo per line
        text = re.sub(r'"images": \[.*?\n \]', lambda m: '"images": [\n' + rows + '\n ]', text, flags=re.S)
        (CONTENT / f"{a['slug']}.md").write_text(text + "\n")

    index = CONTENT / "_index.md"
    if not index.exists() and not args.dry_run:
        index.write_text(json.dumps({"title": "Fotos", "menus": {"main": {
            "weight": int(CFG.get("menu_weight", 25)), "params": {"wpid": "fotos"}}}},
            ensure_ascii=False, indent=1) + "\n")
    mb = sum(p.stat().st_size for p in STATIC.rglob("*.webp")) / 1e6 if STATIC.exists() else 0
    print(f"{len(albums)} albums, {total} photos, {converted} converted; static/fotos: {mb:.0f} MB")


if __name__ == "__main__":
    main()
