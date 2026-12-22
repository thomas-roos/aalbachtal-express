#!/usr/bin/env python3
"""Get a non-expiring Facebook Page token and store it as repository secret FB_PAGE_TOKEN.

    tools/facebook_token.py [REPO_DIR ...]        default: the current repository

Give several repository folders to do them in one go, e.g.
    tools/facebook_token.py . ../aalbachtal-express

What it does (guide: docs/facebook-token.md):
  1. App ID and App secret of your Meta app: asked once, then kept in
     ~/.config/facebook-page-token/app.json (mode 600). FB_APP_ID / FB_APP_SECRET override it.
  2. Opens the Facebook login in your browser; you log in and click "Allow". The answer comes back
     to this script on http://localhost:8765/callback.
     --paste: instead, paste a user token from the Graph API Explorer.
  3. Exchanges the user token for a long-lived one; the Page tokens it gives do not expire.
  4. For each repository: takes the page from facebook_page_id in tools/fetch_facebook.json, checks
     the Page token (type, expiry, permissions, reading posts), stores it with `gh secret set` and
     starts the workflow (--no-run: don't).
No token is written to disk or printed.
"""
import argparse
import getpass
import http.server
import json
import os
import secrets
import subprocess
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

GRAPH = "https://graph.facebook.com/"
SCOPES = ["pages_show_list", "pages_read_engagement", "pages_read_user_content"]
PORT = 8765
REDIRECT = f"http://localhost:{PORT}/callback"
APP_FILE = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "facebook-page-token" / "app.json"


def die(msg):
    sys.exit(f"ERROR: {msg}")


def graph(path, **params):
    url = GRAPH + path + "?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            err = json.load(e).get("error", {})
            msg = f"{err.get('message')} (code {err.get('code')})"
        except ValueError:
            msg = str(e)
        die(f"Graph API, /{path}: {msg}")
    except urllib.error.URLError as e:
        die(f"Graph API not reachable: {e}")


def app_credentials():
    app_id, secret = os.environ.get("FB_APP_ID"), os.environ.get("FB_APP_SECRET")
    if app_id and secret:
        return app_id, secret
    if APP_FILE.exists():
        d = json.loads(APP_FILE.read_text())
        return d["app_id"], d["app_secret"]
    print("App ID and App secret: developers.facebook.com → My Apps → your app → App settings → Basic.")
    app_id = input("App ID: ").strip()
    secret = getpass.getpass("App secret (hidden): ").strip()
    if not (app_id and secret):
        die("both values are needed")
    graph("oauth/access_token", client_id=app_id, client_secret=secret, grant_type="client_credentials")
    APP_FILE.parent.mkdir(parents=True, exist_ok=True)
    APP_FILE.touch(mode=0o600)
    APP_FILE.chmod(0o600)
    APP_FILE.write_text(json.dumps({"app_id": app_id, "app_secret": secret}))
    print(f"Saved to {APP_FILE}")
    return app_id, secret


def browser_login(app_id, secret):
    state = secrets.token_urlsafe(16)
    result = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            q = urllib.parse.parse_qs(url.query)
            if url.path != "/callback" or q.get("state", [""])[0] != state:
                self.send_response(404)
                self.end_headers()
                return
            result.update({k: v[0] for k, v in q.items()})
            ok = "code" in result
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            text = ("Done. You can close this tab and go back to the terminal." if ok else
                    "Facebook did not grant access: " + result.get("error_description", "unknown"))
            self.wfile.write(f"<!DOCTYPE html><p style='font:1.2em sans-serif'>{text}</p>".encode())
            threading.Thread(target=server.shutdown, daemon=True).start()

        def log_message(self, *args):
            pass

    try:
        server = http.server.HTTPServer(("127.0.0.1", PORT), Handler)
    except OSError as e:
        die(f"port {PORT} is busy ({e}); use --paste")
    url = "https://www.facebook.com/dialog/oauth?" + urllib.parse.urlencode({
        "client_id": app_id, "redirect_uri": REDIRECT, "state": state,
        "scope": ",".join(SCOPES), "response_type": "code", "auth_type": "rerequest"})
    print("\nOpening the Facebook login in your browser. Log in, select the page(s) and click Allow.")
    print(f"If no browser opens, open this address:\n  {url}\n")
    webbrowser.open(url)
    server.timeout = 600
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    t.join(600)
    server.server_close()
    if "code" not in result:
        die("no login within 10 minutes" if not result else
            f"Facebook: {result.get('error_description') or result.get('error')}")
    return graph("oauth/access_token", client_id=app_id, client_secret=secret,
                 redirect_uri=REDIRECT, code=result["code"])["access_token"]


def repo_target(folder):
    cfg = folder / "tools" / "fetch_facebook.json"
    if not cfg.exists():
        die(f"{cfg} not found")
    page_id = str(json.loads(cfg.read_text()).get("facebook_page_id") or "")
    if not page_id:
        die(f"{cfg} has no facebook_page_id")
    r = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
                       cwd=folder, capture_output=True, text=True)
    if r.returncode:
        die(f"gh cannot find the GitHub repository of {folder}: {r.stderr.strip()}")
    return page_id, r.stdout.strip()


def when(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d") if ts else "never"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folders", nargs="*", default=["."], help="repository folders (default: .)")
    ap.add_argument("--paste", action="store_true", help="paste a Graph API Explorer user token instead")
    ap.add_argument("--no-run", action="store_true", help="don't start the workflow afterwards")
    args = ap.parse_args()

    if subprocess.run(["gh", "auth", "status"], capture_output=True).returncode:
        die("the GitHub CLI is not logged in: run `gh auth login` first")
    targets = [repo_target(Path(f).resolve()) for f in args.folders]
    for page_id, repo in targets:
        print(f"{repo}: page {page_id}")

    app_id, secret = app_credentials()
    if args.paste:
        user = getpass.getpass("User token from the Graph API Explorer (hidden): ").strip()
    else:
        user = browser_login(app_id, secret)
    long_user = graph("oauth/access_token", grant_type="fb_exchange_token", client_id=app_id,
                      client_secret=secret, fb_exchange_token=user)["access_token"]
    pages = {p["id"]: p for p in graph("me/accounts", access_token=long_user,
                                       fields="id,name,access_token", limit=100).get("data", [])}
    print("Pages listed for you: " + (", ".join(p["name"] for p in pages.values()) or "none")
          + " (pages of a business portfolio may be missing here and are asked for directly)")

    failed = []
    for page_id, repo in targets:
        print(f"\n== {repo}")
        page = pages.get(page_id)
        if not page:
            # Pages owned by a business portfolio are not always listed in /me/accounts,
            # but the token can be requested from the page itself.
            url = GRAPH + page_id + "?" + urllib.parse.urlencode(
                {"fields": "id,name,access_token", "access_token": long_user})
            try:
                with urllib.request.urlopen(url, timeout=30) as r:
                    page = json.load(r)
                if "access_token" not in page:
                    page = None
            except urllib.error.HTTPError as e:
                print(f"  /{page_id}: {e.read().decode('utf-8', 'replace')[:300]}")
                page = None
        if not page:
            print(f"  page {page_id} is missing: you must be its admin and select it in the login dialog")
            failed.append(repo)
            continue
        token = page["access_token"]
        info = graph("debug_token", input_token=token, access_token=f"{app_id}|{secret}")["data"]
        missing = set(SCOPES) - set(info.get("scopes", []))
        print(f"  {page['name']}: type {info.get('type')}, expires {when(info.get('expires_at'))}, "
              f"data access until {when(info.get('data_access_expires_at'))}")
        if info.get("type") != "PAGE" or info.get("expires_at") or missing:
            print("  not usable" + (": missing " + ", ".join(sorted(missing)) if missing else ""))
            failed.append(repo)
            continue
        posts = graph(f"{page_id}/posts", access_token=token, fields="created_time", limit=1)
        print(f"  reading posts ok, newest {(posts.get('data') or [{}])[0].get('created_time', '-')}")
        subprocess.run(["gh", "secret", "set", "FB_PAGE_TOKEN", "--repo", repo],
                       input=token, text=True, check=True, capture_output=True)
        print("  secret FB_PAGE_TOKEN stored")
        if not args.no_run:
            subprocess.run(["gh", "workflow", "run", "pages.yml", "--repo", repo], check=True,
                           capture_output=True)
            print(f"  workflow started: https://github.com/{repo}/actions")

    if failed:
        die("not done for " + ", ".join(failed))
    print("\nAll done.")


if __name__ == "__main__":
    main()
