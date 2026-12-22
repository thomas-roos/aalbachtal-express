# Facebook token for the news feed

The workflow reads the posts of the Facebook page with the Graph API. It needs a **Page access
token** that does not expire, stored as repository secret `FB_PAGE_TOKEN`. It takes about 15 minutes, once
per page. You don't need App Review, business verification or a paid account. The app can stay in
development mode, because only you, as its admin, use it on your own page.

You need:

- a Facebook account that is an **admin of the page with full control** (Page → Settings →
  Page setup → Page access; "Facebook access" with full control),
- for step 5 with the helper script: Python 3 and, optionally, the GitHub CLI `gh` (logged in).

## 1. Register as a Meta developer (once)

Open <https://developers.facebook.com/>, log in with the page admin's Facebook account, and click
**Get started**. Confirm the account (phone or email) and accept the terms.

## 2. Create an app (once, for both pages)

1. **My Apps → Create app**.
2. App name, e.g. `Website feed`; contact email: yours.
3. Use case: **Other**, then app type **Business**. (If the dialog offers no "Other", pick
   "Manage everything on your Page".) No business portfolio is needed: choose "I don't want
   to connect a business portfolio yet".
4. Create the app. Leave it in **Development** mode: do not publish it.
5. **App settings → Basic**: note the **App ID** and the **App secret** (click "Show").
   Treat the secret like a password.

## 3. Get a user token in the Graph API Explorer

1. Open <https://developers.facebook.com/tools/explorer/>.
2. Right-hand panel: **Meta App** = your app; **User or Page** = "User Token".
3. **Permissions**: add
   - `pages_show_list`
   - `pages_read_engagement`
   - `pages_read_user_content`
4. Click **Generate Access Token**. In the Facebook dialog, choose **"Opt in to current Pages
   only"** / edit the selection, tick the page(s) (Aalbachtaler Musikverein, Aalbachtal-Express),
   and allow everything.
5. Copy the token from the "Access Token" field. It is only valid for about an hour, so do
   step 4 next.

## 4. Turn it into a Page token that does not expire

### With the helper script (recommended)

In a clone of the repository:

```sh
tools/facebook_token.py --repo thomas-roos/aalbachtal-express
```

It asks for the App ID, App secret and the user token (hidden input). Then it does
the following:

1. Exchanges the user token for a long-lived one.
2. Lists your pages and asks which one to use.
3. Checks that the Page token never expires, has the three permissions and can read posts.
4. Asks before storing the token as secret `FB_PAGE_TOKEN` via `gh`.

For the second page, run it again with `--repo thomas-roos/aalbachtaler-musikverein`. The user token
from step 3 can be used for both runs while it is valid (about an hour).

### By hand

1. In the Explorer, run
   `oauth/access_token?grant_type=fb_exchange_token&client_id=<App ID>&client_secret=<App secret>&fb_exchange_token=<user token>`.
   The result is a long-lived user token (60 days).
2. Put that token into the "Access Token" field and run `me/accounts`. Every page there has
   its own `access_token`; a Page token obtained from a long-lived user token **does not expire**.
3. Check it in the [Access Token Debugger](https://developers.facebook.com/tools/debug/accesstoken/):
   Type "Page", Expires "Never", Scopes contain the three permissions.
4. Store it in GitHub: repository → **Settings → Secrets and variables → Actions → New
   repository secret**, name `FB_PAGE_TOKEN`, value = the Page token.

## 5. Test

Actions → **Build and deploy** → **Run workflow** (or `gh workflow run pages.yml --repo …`).
The run summary must say *Feed source: Facebook Graph API*. The bot then commits
`data/facebook.json` and `static/feed/`, and the News page shows the current posts with dates.

## When the token stops working

A Page token without expiry still becomes invalid when one of these happens:

- the person who created it changes their Facebook password,
- that person loses the admin role on the page,
- that person removes the app from their Facebook account,
- Meta logs the person out for security reasons,
- the app is deleted.

The site then keeps showing the last feed, and the workflow opens an issue "Facebook feed
update fails". Repeat steps 3–4 (the app stays) and the next run closes the issue.

Optional repository variables (Settings → Secrets and variables → Actions → Variables):
`FB_PAGE_ID` if the token should read another page than its own, `FB_POST_LIMIT` (default 6),
`FB_GRAPH_VERSION` (e.g. `v23.0`; default: the app's version).
