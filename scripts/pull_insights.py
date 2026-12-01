#!/usr/bin/env python3
"""Read-only Meta Ads pull using async report jobs (safe on the lowest API access tier).

Pulls ad set and ad level insights by day, with 7-day click / 1-day view attribution,
plus the live structure (campaigns, ad sets, ads) and the account activity log.
Purchases are read from the omni_purchase action. Budgets are converted from minor units.

Token: env META_ACCESS_TOKEN (never a file path). Account: --account act_<id>.
Standard library only.
"""
import argparse, datetime as dt, json, os, socket, sys, time, urllib.error, urllib.parse, urllib.request

API = os.environ.get("META_API_VERSION", "v21.0")
GRAPH = f"https://graph.facebook.com/{API}/"


def die(msg):
    sys.exit("ERROR: " + msg)


def dns_check():
    """graph.facebook.com must resolve. A bad router once returned a look-alike host."""
    try:
        ips = sorted({a[4][0] for a in socket.getaddrinfo("graph.facebook.com", 443)})
    except socket.gaierror as e:
        die(f"DNS lookup failed: {e}")
    print("graph.facebook.com resolves to:", ", ".join(ips))
    print("  Compare with `dig +short graph.facebook.com @1.1.1.1`. If they differ, fix DNS first.")
    return ips


def explain(err):
    code = err.get("code"); sub = err.get("error_subcode")
    if code == 17 or code == 80004:
        return "Rate limit (code %s). Stop, wait, and use fewer, larger async jobs." % code
    if code == 190:
        return "Token invalid or expired (code 190%s). Get a new token and exchange it for a long-lived one." % (
            ", subcode 460: session invalidated, e.g. password change" if sub == 460 else "")
    if code == 100:
        return "Bad parameter (code 100). Check field names and the API version."
    return ""


class Api:
    def __init__(self, token):
        self.token = token

    def call(self, path, params=None, post=False, full_url=None):
        params = dict(params or {})
        if not full_url:
            params["access_token"] = self.token
        q = urllib.parse.urlencode({k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in params.items()})
        url = full_url or (GRAPH + path + ("" if post else "?" + q))
        req = urllib.request.Request(url, data=q.encode() if post else None, method="POST" if post else "GET")
        try:
            return json.load(urllib.request.urlopen(req, timeout=120))
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")
            try:
                err = json.loads(body)["error"]
            except Exception:
                die(f"{path}: HTTP {e.code} {body[:300]}")
            die(f"{path}: {err.get('message')} {explain(err)}")

    def paged(self, path, params):
        out, d = [], self.call(path, params)
        while True:
            out += d.get("data", [])
            nxt = d.get("paging", {}).get("next")
            if not nxt:
                return out
            d = self.call(None, full_url=nxt)

    def report_job(self, account, level, fields, since, until, filtering=None):
        params = {
            "level": level, "fields": fields, "time_increment": 1, "limit": 500,
            "time_range": {"since": since, "until": until},
            "action_attribution_windows": ["7d_click", "1d_view"],
        }
        if filtering:
            params["filtering"] = filtering
        run = self.call(account + "/insights", params, post=True)["report_run_id"]
        print(f"  {level} job {run} started")
        while True:
            s = self.call(run, {"fields": "async_status,async_percent_completion"})
            if s["async_status"] == "Job Completed":
                break
            if s["async_status"] in ("Job Failed", "Job Skipped"):
                die(f"{level} report job ended: {s['async_status']}")
            time.sleep(5)
        return self.paged(run + "/insights", {"limit": 500})


def purchases(row):
    """omni_purchase covers web, app and offline purchases without double counting."""
    n = sum(float(a["value"]) for a in row.get("actions", []) if a["action_type"] == "omni_purchase")
    v = sum(float(a["value"]) for a in row.get("action_values", []) if a["action_type"] == "omni_purchase")
    return n, v


def to_major(minor):
    return None if minor in (None, "") else int(minor) / 100


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--account", required=True, help="ad account id, e.g. act_<ACCOUNT_ID>")
    p.add_argument("--days", type=int, default=8, help="days back including today (default 8)")
    p.add_argument("--since", help="YYYY-MM-DD, overrides --days")
    p.add_argument("--until", help="YYYY-MM-DD (default today)")
    p.add_argument("--prefix", action="append", default=[],
                   help="keep only campaigns whose name starts with this (repeatable)")
    p.add_argument("--parts", default="adset,ad,struct,acts",
                   help="comma list of: adset, ad, struct, acts (default all)")
    p.add_argument("--out", default="pull-" + dt.date.today().isoformat(), help="output folder")
    a = p.parse_args()

    token = os.environ.get("META_ACCESS_TOKEN") or die("set META_ACCESS_TOKEN in the environment")
    if not a.account.startswith("act_"):
        die("--account must look like act_<digits>")
    until = a.until or dt.date.today().isoformat()
    since = a.since or (dt.date.fromisoformat(until) - dt.timedelta(days=a.days - 1)).isoformat()
    parts = set(a.parts.split(","))
    os.makedirs(a.out, exist_ok=True)
    dns_check()
    api = Api(token)

    # Name-prefix filter is applied server side so the job stays small.
    # With several prefixes, filter locally instead (server filters are ANDed).
    filt = ([{"field": "campaign.name", "operator": "STARTS_WITH", "value": a.prefix[0]}]
            if len(a.prefix) == 1 else None)
    keep = (lambda name: any(name.startswith(x) for x in a.prefix)) if a.prefix else (lambda name: True)
    F = "campaign_id,campaign_name,adset_id,adset_name,spend,impressions,clicks,actions,action_values"

    def save(name, rows):
        with open(os.path.join(a.out, name), "w") as f:
            json.dump(rows, f, indent=1, ensure_ascii=False)
        print(f"  wrote {name} ({len(rows)} rows)")

    if "adset" in parts:
        rows = [r for r in api.report_job(a.account, "adset", F, since, until, filt) if keep(r["campaign_name"])]
        for r in rows:
            r["purchases"], r["purchase_value"] = purchases(r)
        save("adset_daily.json", rows)
    if "ad" in parts:
        rows = [r for r in api.report_job(a.account, "ad", F + ",ad_id,ad_name", since, until, filt) if keep(r["campaign_name"])]
        for r in rows:
            r["purchases"], r["purchase_value"] = purchases(r)
        save("ad_daily.json", rows)
    if "struct" in parts:
        active = [{"field": "effective_status", "operator": "IN", "value": ["ACTIVE"]}]
        camps = [c for c in api.paged(a.account + "/campaigns", {
            "fields": "id,name,status,effective_status,daily_budget,lifetime_budget,bid_strategy",
            "filtering": active, "limit": 200}) if keep(c["name"])]
        sets = [s for s in api.paged(a.account + "/adsets", {
            "fields": "id,name,campaign{name},campaign_id,effective_status,daily_budget,lifetime_budget,"
                      "bid_strategy,bid_constraints,updated_time",
            "filtering": active, "limit": 200}) if keep(s.get("campaign", {}).get("name", ""))]
        for o in camps + sets:
            o["daily_budget_major"] = to_major(o.get("daily_budget"))  # API stores paise / cents
            floor = (o.get("bid_constraints") or {}).get("roas_average_floor")
            if floor:
                o["roas_floor"] = int(floor) / 10000  # API stores ROAS x 10,000
        save("campaigns.json", camps)
        save("adsets.json", sets)
        save("ads_with_issues.json", api.paged(a.account + "/ads", {
            "fields": "id,name,adset_id,effective_status,ad_review_feedback,issues_info",
            "filtering": [{"field": "effective_status", "operator": "IN", "value": ["DISAPPROVED", "WITH_ISSUES"]}],
            "limit": 100}))
    if "acts" in parts:
        # Who else changed what: read this before changing anything.
        save("activities.json", api.paged(a.account + "/activities", {
            "fields": "event_type,translated_event_type,event_time,actor_name,object_id,object_name,extra_data",
            "since": since, "limit": 200}))
    print("done:", a.out)


if __name__ == "__main__":
    main()
