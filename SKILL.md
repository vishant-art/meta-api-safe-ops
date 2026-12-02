---
name: meta-api-safe-ops
description: Read and change a Meta (Facebook/Instagram) ad account through the Marketing API without hitting rate limits or making wrong edits. Async report-job pulls, budget and ROAS-floor unit traps, dry run then check-live then apply then read-back, change logs, token and DNS checks. Use when asked to "pull Meta insights", "change ad budgets by API", "pause ads via API", or when you hit error 17, 190 or 100.
---

# Meta API safe operations

A checklist and two scripts for working on a Meta ad account through the Graph API (Marketing API), written for apps on the lowest access tier. Written from running daily ad rounds by API for D2C brands.

## When to use

- You need daily ad set or ad numbers for a date range.
- You need to change budgets, ROAS floors or status on a live account.
- You are creating ads or ad sets by copying settings from existing ones.
- You hit a rate limit, a token error or strange network errors.

## Inputs needed

- An access token in the env var `META_ACCESS_TOKEN`. Reads need `ads_read`; writes need `ads_management`.
- Optional: `META_API_VERSION` (for example `v24.0`). The scripts default to `v21.0`; Meta retires Marketing API versions on a schedule, so set this to a current version from the Marketing API changelog.
- The ad account id (`act_<digits>`).
- For changes: a plan with object IDs, the value you expect to find, the new value and the reason.

## Method

### 1. Check the network and the token

1. Check DNS: `dig +short graph.facebook.com` and compare with `dig +short graph.facebook.com @1.1.1.1`. Both should point at Meta addresses.
   Why: a home router once answered with a look-alike host. Every call failed in confusing ways. If they differ, use `curl --resolve graph.facebook.com:443:<IP from 1.1.1.1>` (TLS checks stay on) until DNS is fixed. `pull_insights.py` prints the resolved address at start.
2. Check the token: `GET /me?fields=id,name` and `GET /debug_token`. Note which app the token belongs to, its scopes and its expiry.
   Why: read and write tokens often come from different apps with different scopes. Use your own token only. Never borrow a colleague's token, even for a "validate only" test.
3. If someone pastes a short-lived token, exchange it at once:
   `GET /oauth/access_token?grant_type=fb_exchange_token&client_id=<app id>&client_secret=<app secret>&fb_exchange_token=<short token>`.
   Why: short tokens die in about an hour, often mid-round.

### 2. Pull data with async report jobs

Run `scripts/pull_insights.py`:

```
export META_ACCESS_TOKEN=...
python3 scripts/pull_insights.py --account act_<ACCOUNT_ID> --days 8
python3 scripts/pull_insights.py --account act_<ACCOUNT_ID> --since 2026-11-01 --until 2026-11-14 --prefix "SALE |"
```

It starts one report job per level (`POST act_<id>/insights`), polls `report_run_id` until `Job Completed`, then pages the results. It pulls ad set daily and ad daily rows with `action_attribution_windows` of 7-day click and 1-day view, the active structure (budgets converted from minor units, ROAS floors divided by 10,000), ads with issues, and the activity log.

Why async jobs: on the lowest access tier, a loop of one call per ad hits error code 17 (user request limit) within minutes. One job per level costs a handful of calls whatever the account size.

### 3. Read the activity log before deciding

Open `activities.json`. Look for changes made today by anyone else.
Why: other people edit the same account. Do not stack your raise on top of a raise someone made today, and do not "restore" a value someone changed on purpose.

### 4. Write the plan, then dry run

Write a plan file that targets objects by ID:

```json
[
  {"id": "<ad set id>", "field": "daily_budget", "expected": 1500, "new": 1800, "why": "Example: 3-day trend rising, spent full budget yesterday"},
  {"id": "<ad id>", "field": "status", "expected": "ACTIVE", "new": "PAUSED", "why": "Example: 7-day sales/spend below break-even and falling"}
]
```

Then `python3 scripts/apply_changes.py --account act_<ACCOUNT_ID> --plan plan.json` (dry run: it reads live values, so it needs the token, but writes nothing to the account. If a live value differs from `expected`, it logs that skip in `changes-<date>.json`).

### 5. Apply with live check and read-back

`python3 scripts/apply_changes.py --account act_<ACCOUNT_ID> --plan plan.json --go`

For each change the script:
1. reads the live value right now,
2. skips the change if the live value differs from `expected` (and logs the skip),
3. skips it if the object belongs to another account,
4. writes the new value (converted to minor units or x10,000 where needed),
5. reads the object back and checks the new value stuck,
6. appends a line to `changes-<date>.json` with before, after, reason and the API response.

## Rules and why

- **Target by ID, never by name.** Two campaigns can share a name. A name lookup once hit an old paused copy, and the "fix" then overwrote the live campaign's budget.
- **Budgets are in minor units.** `daily_budget` and `lifetime_budget` are paise or cents. `150000` means 1,500.00. Divide by 100 to read, multiply by 100 to write. `bid_amount` is also in minor units.
- **ROAS floors are x10,000.** `bid_constraints.roas_average_floor` of `40000` means ROAS 4.0.
- **Purchases are `omni_purchase`.** Read purchases and revenue from `actions` and `action_values` with `action_type == "omni_purchase"`. Adding `purchase`, `offsite_conversion.fb_pixel_purchase` and `omni_purchase` together double counts.
- **Set the attribution window explicitly.** Pass `action_attribution_windows` so your numbers match what you compare them with. Unset, the account default applies and can change.
- **Avoid per-object lookups at scale.** `?ids=a,b,c` multi-id reads still count each id against your rate limit. Fetch objects one by one only when there are few; otherwise use edges (`act_<id>/adsets`) with filters, or report jobs.
- **Use `curl -g` for URLs with `{}` field expansions** such as `creative{id,body}`. Without `-g`, curl treats braces as globs.
- **Lifetime budgets pace.** Raising a lifetime budget tells Meta to spend the difference over the days left. Changing it is a pacing instruction, not a cap.
- **Today's numbers lag.** Attribution keeps adding purchases to today and yesterday. Judge on full days.

## New-creative and copy traps

- **`standard_enhancements` is refused.** When you copy `degrees_of_freedom_spec` from an old creative, drop the old `standard_enhancements*` keys. The API rejects them on new creatives. List the individual features instead and set each to `OPT_OUT` (see the [`meta-ad-hygiene`](https://github.com/vishant-art/meta-ad-hygiene) skill).
- **Some feature keys are not accepted by every account.** If a create call fails on the full feature list, retry with the core list (text, image, video and CTA features) and then read back which features are on.
- **Copied targeting fails with `subscriber_universe`.** Ad set targeting read from an existing ad set can include `subscriber_universe` (for example, WhatsApp subscriber audiences). Remove it before creating the new ad set, or the call fails with code 3 or 100.
- **Explore placements come in pairs.** If you list `explore_home` in `instagram_positions`, also include `explore`. The API refuses `explore_home` on its own.
- **Image ads need `image_hash`, not both.** When cloning a video or link creative that carries both `image_url` and `image_hash`, keep one.
- **Create paused, then check.** Create new ad sets and ads with `status: PAUSED`, read back the creative and preview link, then activate.
- **An API refusal is not always final.** Some creator posts with licensed music fail through the API but publish in Ads Manager. Try Ads Manager before telling anyone an ad cannot run.

## Error codes

| Code | Meaning | What to do |
|---|---|---|
| 17, 80004 | Request limit reached | Stop. Wait 5 to 15 minutes. Switch to async jobs and fewer, larger calls. |
| 190 | Token invalid or expired | Get a new token. Subcode 460 means the session was invalidated (password change or security reset). Subcode 463 means expired. |
| 100 | Invalid parameter | Check field names, units and API version. Also seen for `subscriber_universe` and lone `explore_home`. |
| 200, 10 | Permission missing | The token lacks a scope or the user lacks a role on the account or page. |
| 2 | Temporary error | Retry once after a short wait. |

## Worked example

Example: a round on an account with 12 active ad sets.

1. DNS check passes. `/me` shows the token belongs to your write app with `ads_management`.
2. `pull_insights.py --days 8` runs 2 report jobs plus 4 structure and log calls. About 20 calls in total, counting job polls and pages.
3. The activity log shows a colleague raised one ad set from 1,000 to 1,200 this morning. You drop your planned raise on that set.
4. The plan raises one set from 1,500 to 1,800 and pauses one ad. Dry run prints both with live values matching.
5. `--go` applies both. Read-back shows `daily_budget` 180000 (1,800.00) and status PAUSED. `changes-<date>.json` has both entries.

## What good output looks like

- A pull folder with `adset_daily.json`, `ad_daily.json`, `campaigns.json`, `adsets.json`, `ads_with_issues.json`, `activities.json`.
- A dry-run printout where every line shows ID, name, live value, expected value, new value and reason.
- A `changes-<date>.json` where every applied change has a read-back value equal to the new value, and every skip says why.
- A short report in plain words: what changed, from what to what, and why.

## Related public skills

Meta's `devtools` skills (`debug-access-token`, `api-health`, `search-docs`) help with token checks and API docs. This skill adds the unit traps and the safe apply loop.
