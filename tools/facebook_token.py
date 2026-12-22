#!/usr/bin/env python3
"""Turn a short-lived Facebook user token into a Page access token that does not expire.

Steps and background: docs/facebook-token.md. Asks for the app ID, the app secret and the user
token from the Graph API Explorer (secrets are read without echo, never from the command line),
then:
  1. exchanges the user token for a long-lived one (60 days),
  2. lists the pages that token manages; their Page tokens do not expire,
  3. checks the chosen Page token: expiry, permissions, and that /{page}/posts can be read,
  4. stores it as repository secret FB_PAGE_TOKEN with `gh secret set`, if you agree.

Usage: tools/facebook_token.py [--repo OWNER/NAME]   (default: the repository of the current folder)
"""
import argparse
import getpass
import json
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

GRAPH = "https://graph.facebook.com/"
NEEDED = {"pages_show_list", "pages_read_engagement", "pages_read_user_content"}


def get(path, **params):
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
        sys.exit(f"Graph API error for /{path}: {msg}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", help="repository for the secret, OWNER/NAME")
    args = ap.parse_args()

    app_id = input("App ID: ").strip()
    app_secret = getpass.getpass("App secret (hidden): ").strip()
    user_token = getpass.getpass("User token from the Graph API Explorer (hidden): ").strip()
    if not (app_id and app_secret and user_token):
        sys.exit("All three values are needed.")

    long_user = get("oauth/access_token", grant_type="fb_exchange_token", client_id=app_id,
                    client_secret=app_secret, fb_exchange_token=user_token)["access_token"]
    print("Long-lived user token: ok")

    pages = get("me/accounts", access_token=long_user, fields="id,name,access_token,tasks", limit=100)
    pages = pages.get("data", [])
    if not pages:
        sys.exit("The token manages no pages. In the Explorer, choose the page when you grant the "
                 "permissions, and check that you are an admin of the page with full control.")
    for i, p in enumerate(pages, 1):
        print(f"  {i}. {p['name']} (ID {p['id']})")
    choice = input(f"Page [1-{len(pages)}]: ").strip() if len(pages) > 1 else "1"
    try:
        page = pages[int(choice) - 1]
    except (ValueError, IndexError):
        sys.exit("No such page.")
    token = page["access_token"]

    info = get("debug_token", input_token=token, access_token=f"{app_id}|{app_secret}")["data"]
    expires = info.get("expires_at", 0)
    scopes = set(info.get("scopes", []))
    print(f"Type: {info.get('type')}, expires: {'never' if not expires else expires}")
    missing = NEEDED - scopes
    if missing:
        print("WARNING: missing permissions: " + ", ".join(sorted(missing)))
    if info.get("type") != "PAGE" or expires:
        sys.exit("This is not a non-expiring Page token; see docs/facebook-token.md.")
    posts = get(f"{page['id']}/posts", access_token=token, fields="id,created_time", limit=1)
    newest = (posts.get("data") or [{}])[0].get("created_time", "no posts")
    print(f"Reading posts: ok (newest: {newest})")

    if not shutil.which("gh"):
        print("\n`gh` is not installed. Store this value as repository secret FB_PAGE_TOKEN:")
        print(token)
        return
    target = args.repo or "the repository of the current folder"
    if input(f"Store it as secret FB_PAGE_TOKEN in {target}? [y/N] ").strip().lower() != "y":
        print("Not stored. The token:")
        print(token)
        return
    cmd = ["gh", "secret", "set", "FB_PAGE_TOKEN"] + (["--repo", args.repo] if args.repo else [])
    subprocess.run(cmd, input=token, text=True, check=True)
    print("Stored. Start the workflow (Actions → Build and deploy → Run workflow) "
          "or: gh workflow run pages.yml" + (f" --repo {args.repo}" if args.repo else ""))


if __name__ == "__main__":
    main()
