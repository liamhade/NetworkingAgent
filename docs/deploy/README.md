# Deploying the container

Plan and design notes: [plan.md](plan.md).

One container serves the frontend and the API on one origin. Anyone can create an account
(kept in Supabase), but only emails you approve can use the app
([sign-in plan](../sign-in-refactor/plan.md)).

## Before the first deploy (Supabase dashboard)

1. **Turn off public sign-ups:** Authentication -> Sign In / Providers -> turn off "Allow
   new users to sign up". Otherwise anyone with the project's public anon key can create an
   account directly. The app still won't let them in until you approve the email, but this
   keeps Supabase tidy. The app creates accounts with the admin API, which keeps working with
   this off.
2. Email + password sign-in must stay enabled (it is by default). No email templates are
   needed: accounts are created already confirmed, and you decide who gets in.

## Google sign-in (Google Cloud console)

"Continue with Google" shows once `GCP_OAUTH_CLIENT_ID`, `GCP_OAUTH_SECRET` and
`APP_BASE_URL` are set ([plan](../google-sign-in/plan.md)). Supabase's own Google provider
stays **off**.

1. **APIs & Services -> OAuth consent screen:** user type *External*, app name, support email.
   Only the `openid`, `email` and `profile` scopes are used. Set the publishing status to
   **In production**; in *Testing*, only listed test users can sign in.
2. **Credentials -> Create credentials -> OAuth client ID -> Web application**, with these
   authorised redirect URIs (exact match):
   - `https://www.enishi.network/api/auth/google/callback` (i.e. `{APP_BASE_URL}/api/auth/google/callback`)
   - `http://localhost:3000/api/auth/google/callback` (local: also set
     `APP_BASE_URL=http://localhost:3000` in `.env`, and open the app on that address)
3. Copy the client ID and secret into the two variables.

Google sign-in uses the Supabase account with the same email, or creates one, and still needs
approval. The first time it reaches an account that isn't approved, that account's password is
replaced, in case someone else had registered the address. Approved accounts keep theirs.

## Build and run locally

```powershell
# from the repo root
docker build -t networking-agent .                                    # slim (~470 MB), default
docker build -t networking-agent --build-arg INSTALL_BROWSER=true .  # + Chromium (~1.5 GB)
docker run -p 8000:8000 --env-file .env -v networking-agent-data:/data networking-agent
# http://localhost:8000  (frontend and /api on one origin; /api/health for checks)
```

## Approving access requests

1. Someone creates an account, signs in and clicks **Request access**. Creating an account
   alone asks for nothing.
2. The app emails `PERMISSION_REQUEST_RECIPIENT` (through Resend, from `DIGEST_FROM_EMAIL`)
   with **Confirm** and **Deny** links. Each opens a page with a button; the decision is made
   only when you press it. A link works once, for 7 days, and stops working if you decide by
   hand or a newer email is sent. One email per person per 24 hours, 20 a day in all.
3. The email and the **Admin** tab say whether Google verified the address. **Unverified**
   means they signed up with a password, so anyone could have typed it: confirm only if you
   know it's them.

A denied (or removed) email can't request again; restore it from the Admin tab or the shell.
If the email can't be sent, the person is told, and the request is still on the Admin tab
(signed in as `OWNER_EMAIL`). From a shell:

```powershell
railway ssh -- python -m auth.access list               # pending requests first
railway ssh -- python -m auth.access approve a@x.com    # lets them in
railway ssh -- python -m auth.access deny a@x.com       # refuse, or cut off an approved user
railway ssh -- python -m auth.access reset-password a@x.com  # prints a temporary password
```

`approve` (Admin tab: **Add to whitelist**) also works before someone has an account: they get
in as soon as they sign up. Pre-approve only people who will sign up soon, since the first
person to create a password account with that address gets in. The Admin tab's **Remove** is `deny`. `OWNER_EMAIL` is always let
in and can't be removed, so sign up with it first.

**Passwords** (no email is sent; plan: `docs/password-reset/plan.md`): on the Admin tab,
**Reset password** gives a whitelisted user a temporary password to pass on. Anyone signed in can
**Change password** from the top bar. Forgot your own (owner) password? Run
`reset-password you@x.com` above, sign in with the printed password, then change it.
Other hosts: run the same `python -m auth.access ...` in their shell (`docker exec <container>`,
Render's Shell tab, `fly ssh console`). Requests are stored in `/data/database/access.json`.
Accounts made with the old invite codes stay approved.

Locally without Docker: `cd backend\src` then `..\.venv\Scripts\python.exe -m auth.access ...`.

## Railway, step by step

1. New Project -> Deploy from GitHub repo -> pick this repo.
2. Railway finds the root `Dockerfile` and builds it. Leave Settings -> Source -> Root
   Directory empty (if it was set to `networking-agent` before, clear it).
3. Service -> Variables: add the variables in the table below (paste from `.env`; `.env.example` lists them), plus
   `MAX_CONCURRENT_SEARCHES=5`. Railway sets `PORT` itself.
4. Right-click the service (or Command Palette) -> **Add Volume**, mount path **`/data`**.
5. Settings -> Networking -> **Generate Domain** (HTTPS). Optional: Settings -> Deploy ->
   Healthcheck Path `/api/health`.
6. Deploys run on every push to `main`. Approve people from your machine with the Railway
   CLI: `railway ssh -- python -m auth.access approve a@x.com` (see above).

## Cloud host (Render, Railway, Fly.io...)

- Build from the root `Dockerfile`. The app listens on `$PORT` (default 8000).
- **Persistent volume at `/data`** (1 GB is plenty): user data (`/data/database`, including
  access requests) and the LLM usage log (`/data/logs`). Without it, every deploy wipes it.
- **One instance only.** Running searches live in the process's memory; don't scale out.
- **HTTPS:** the host's URL is HTTPS, and session cookies are marked `Secure` automatically
  (from `X-Forwarded-Proto`).
- Health check path: `/api/health`.
- Environment variables (set in the host's dashboard, never in the image; quotes around
  values are fine):

| Name | Needed | Notes |
|---|---|---|
| `ANTHROPIC_KEY` | yes | |
| `SERPER_API_KEY` | yes | The Chrome fallback needs desktop Chrome, which the image doesn't have |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY` | yes | Accounts. Without all three, everyone is `TEST_USER` and no sign-in is asked for: never deploy like that |
| `PERMISSION_REQUEST_RECIPIENT` | yes | Who is emailed when someone requests access. Unset: requests only show on the Admin tab |
| `GCP_OAUTH_CLIENT_ID`, `GCP_OAUTH_SECRET` | for Google | "Continue with Google" (see above). Unset: the button is hidden |
| `OWNER_EMAIL` | yes | Your account email: always approved, and the only account that sees the **Admin** tab (whitelist, every user's LLM usage) |
| `USAJOBS_API_KEY`, `USAJOBS_EMAIL` | optional | Federal jobs board |
| `APOLLO_API_KEY` | optional | **Get email** on people. The key must be allowed to call `api/v1/people/match` (or be a master key); lookups spend your Apollo credits |
| `APOLLO_MAX_LOOKUPS_PER_DAY` | optional | Default `25` per user |
| `RESEND_API_KEY`, `DIGEST_FROM_EMAIL` | yes | Access request emails and scheduled digests, both sent from `DIGEST_FROM_EMAIL`. Verify a domain at resend.com, then set the sender, e.g. `Enishi <digest@yourdomain.com>`. HTTPS API, so it works on Railway plans that block SMTP |
| `APP_BASE_URL` | off Railway | Public address for links in emails (including Confirm / Deny) and Google's redirect. On Railway it defaults to `RAILWAY_PUBLIC_DOMAIN`; set it if you use a custom domain |
| `MAX_CONCURRENT_SEARCHES` | recommended | Default 2: a 3rd simultaneous search gets "too many searches". Measured 2026-11-24: 5 at once took 70-90 s each (vs ~66 s alone), peaking at 229 MB RAM and 0.8 CPU core, so `5` fits a 512 MB instance |
| `LLM_MODEL` | optional | Default `anthropic:claude-haiku-5-5` |
| `COOKIE_SECURE` | optional | `auto` (default), `true` or `false` |

## Why the frontend is in the container (and not on Vercel)

The frontend calls `/api/...` on its own origin and the session lives in `SameSite=Lax`
cookies, so it must be served from the same site as the API. The container already does
that, with nothing to configure. Putting it on Vercel would need a `vercel.json` rewrite of
`/api/*` to the backend, and Vercel's proxy can cut off the ~60-70 s search progress stream.
A CDN buys little for a few testers; revisit when the backend moves to Supabase.
