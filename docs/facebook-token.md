# Facebook token for the news feed

The workflow reads the posts of the Facebook page with the Graph API. It needs a **Page access
token** that does not expire, stored as repository secret `FB_PAGE_TOKEN`.
`tools/facebook_token.py` gets the token, checks it, stores it and starts the workflow. Only two
things stay manual, because Meta has no API for them:

- creating the Meta app, once (about 5 minutes),
- logging in to Facebook and clicking "Allow" each time the script runs.

You don't need App Review, business verification or a paid account. The app stays in
development mode, because only you, as its admin, use it on your own pages.

## Requirements

- A Facebook account that is an **admin of the page(s) with full control**.
- Python 3 and the GitHub CLI `gh`, logged in (`gh auth login`).
- Both repositories cloned next to each other, if you do both pages in one go.

## Once: create the Meta app

1. Open <https://developers.facebook.com/>, log in with the page admin's account, and click
   **Get started** to register as a developer (confirm phone or email, accept the terms).
2. **My Apps → Create app**. Name e.g. `Website feed`, contact email: yours.
3. Use case: filter **Content management**, pick **Manage everything on your Page**
   (German UI: "Alles auf deiner Seite verwalten").
4. Business portfolio: **"I don't want to connect a business portfolio yet"**. One app serves
   both pages. Then Next → Create app, which accepts Meta's platform terms.
5. In the app: **Use cases → Manage everything on your Page → Customize**, and click **Add** for
   `pages_read_engagement` and `pages_read_user_content` (`pages_show_list` is there already).
6. Leave the app in **Development** mode: do not publish it. No redirect address has to be
   entered: in development mode Meta accepts `http://localhost` redirects automatically (and
   refuses to save them).

Meta changes these dialogs now and then. If a name differs, look for the closest equivalent:
the app needs the Pages use case with the three permissions.

## Each time: run the script

```sh
cd aalbachtal-express
tools/facebook_token.py . ../aalbachtaler-musikverein
```

The steps:

1. On the first run it asks for the **App ID** and **App secret** (App settings → Basic) and keeps
   them in `~/.config/facebook-page-token/app.json` (only readable by you).
2. It opens the Facebook login in your browser: log in, **select both pages**, and click **Allow**.
3. It turns the login into Page tokens that do not expire. For each repository, it takes the page
   from `facebook_page_id` in `tools/fetch_facebook.json` and checks the token's type, expiry,
   permissions and access to posts.
4. It stores the token as secret `FB_PAGE_TOKEN` and starts the workflow.

The run summary of the workflow must then say *Feed source: Facebook Graph API*. The bot commits
`data/facebook.json` and `static/feed/`, and the News page shows the current posts with dates.
The script never writes a token to disk or to the screen.

Options: `--no-run` stores the secret without starting the workflow. `--paste` is for when the
browser login does not work. Get a user token in the
[Graph API Explorer](https://developers.facebook.com/tools/explorer/) instead: choose your app,
add the permissions `pages_show_list`, `pages_read_engagement` and `pages_read_user_content`,
click "Generate Access Token", select the pages, and paste the token into the script within
the hour.

## When the token stops working

The token has no expiry date, but it becomes invalid when one of these happens:

- the person who created it changes their Facebook password,
- that person loses the admin role on the page,
- that person removes the app from their Facebook account,
- Meta logs the person out for security reasons.

The script also shows a "data access until" date. Meta ends an app's data access after 90 days
without use; Page tokens are normally not affected, but if the feed stops around that date,
this is the cause.

In every case the site keeps showing the last feed, and the workflow opens an issue "Facebook
feed update fails". Run the script again, and the next run closes the issue.

Optional repository variables (Settings → Secrets and variables → Actions → Variables):
`FB_PAGE_ID` (default: the token's own page), `FB_POST_LIMIT` (default 6), `FB_GRAPH_VERSION`
(e.g. `v23.0`; default: the app's version).
