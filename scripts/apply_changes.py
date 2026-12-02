#!/usr/bin/env python3
"""Apply planned Meta Ads changes safely: dry run, check live value, apply, read back, log.

Input is a JSON plan file (list of changes). Each change targets an object by ID, never by name:

  [
    {"id": "<adset or campaign id>", "field": "daily_budget", "expected": 1500, "new": 1800,
     "why": "3-day trend rising, spent full budget yesterday"},
    {"id": "<ad id>", "field": "status", "expected": "ACTIVE", "new": "PAUSED",
     "why": "7-day sales/spend below break-even and falling"},
    {"id": "<adset id>", "field": "roas_average_floor", "expected": 4.0, "new": 3.5,
     "why": "floor too tight, set under-delivering"}
  ]

Money is written in major units (rupees, dollars). The script converts to minor units
(paise, cents: x100) for daily_budget / lifetime_budget, and ROAS floors to x10,000.

Without --go nothing is written (dry run). With --go each change is applied only if the
live value equals "expected"; otherwise it is skipped and reported. After every write the
object is read back, and everything is appended to changes-<date>.json.

Token: env META_ACCESS_TOKEN (needs ads_management). Account: --account act_<id>.
"""
import argparse, datetime as dt, json, os, sys, urllib.error, urllib.parse, urllib.request

GRAPH = "https://graph.facebook.com/%s/" % os.environ.get("META_API_VERSION", "v21.0")
MONEY = {"daily_budget", "lifetime_budget"}
SUPPORTED = MONEY | {"status", "roas_average_floor", "bid_amount"}


def call(token, path, params=None, post=False):
    params = dict(params or {}); params["access_token"] = token
    q = urllib.parse.urlencode({k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in params.items()})
    req = urllib.request.Request(GRAPH + path + ("" if post else "?" + q),
                                 data=q.encode() if post else None, method="POST" if post else "GET")
    try:
        return json.load(urllib.request.urlopen(req, timeout=60))
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        try:
            err = json.loads(body)["error"]
        except Exception:
            return {"error": {"message": body[:300]}}
        if err.get("code") == 190:
            sys.exit("ERROR: token invalid or expired (190, subcode %s). Stop and get a new token." % err.get("error_subcode"))
        return {"error": err}


def read_live(token, oid, field):
    """Return (live value in major units, account id the object belongs to)."""
    if field == "roas_average_floor":
        d = call(token, oid, {"fields": "bid_constraints,account_id,name"})
        raw = (d.get("bid_constraints") or {}).get("roas_average_floor")
        return (None if raw is None else int(raw) / 10000), d.get("account_id"), d
    d = call(token, oid, {"fields": f"{field},account_id,name"})
    raw = d.get(field)
    if field in MONEY or field == "bid_amount":
        raw = None if raw in (None, "") else int(raw) / 100
    return raw, d.get("account_id"), d


def payload(field, new):
    if field in MONEY or field == "bid_amount":
        return {field: int(round(float(new) * 100))}
    if field == "roas_average_floor":
        return {"bid_constraints": {"roas_average_floor": int(round(float(new) * 10000))}}
    return {field: new}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--account", required=True, help="ad account id, e.g. act_<ACCOUNT_ID>")
    p.add_argument("--plan", required=True, help="JSON plan file (see above)")
    p.add_argument("--go", action="store_true", help="really apply (default is a dry run)")
    p.add_argument("--log-dir", default=".", help="where changes-<date>.json is written")
    a = p.parse_args()

    token = os.environ.get("META_ACCESS_TOKEN") or sys.exit("ERROR: set META_ACCESS_TOKEN")
    acct = a.account.replace("act_", "")
    plan = json.load(open(a.plan))
    log_path = os.path.join(a.log_dir, f"changes-{dt.date.today().isoformat()}.json")
    log = json.load(open(log_path)) if os.path.exists(log_path) else []

    for c in plan:
        oid, field = str(c["id"]), c["field"]
        if field not in SUPPORTED:
            print(f"SKIP {oid}: field {field} not supported"); continue
        live, owner, raw = read_live(token, oid, field)
        if "error" in raw:
            print(f"SKIP {oid}: read failed: {raw['error'].get('message')}"); continue
        if owner and owner != acct:
            print(f"SKIP {oid}: belongs to account {owner}, not {acct}"); continue
        name = raw.get("name", "")
        line = f"{oid} {name!r} {field}: live={live} expected={c.get('expected')} new={c['new']} | {c.get('why', '')}"
        entry = {"time": dt.datetime.now().isoformat(timespec="seconds"), "id": oid, "name": name,
                 "field": field, "live_before": live, "expected": c.get("expected"), "new": c["new"], "why": c.get("why")}
        if "expected" in c and str(live) != str(c["expected"]) and not (
                isinstance(live, (int, float)) and float(live) == float(c["expected"])):
            print("SKIP (live value differs, someone may have changed it; check the activity log)", line)
            entry["result"] = "skipped_live_differs"; log.append(entry); continue
        if not a.go:
            print("DRY RUN", line); continue
        res = call(token, oid, payload(field, c["new"]), post=True)
        after, _, _ = read_live(token, oid, field)
        same = str(after) == str(c["new"]) or (
            isinstance(after, (int, float)) and float(after) == float(c["new"]))
        ok = "error" not in res and same
        print("APPLIED" if ok else "CHECK", line, "| read back:", after, res.get("error", {}).get("message", ""))
        entry.update(result="applied" if ok else "readback_mismatch", read_back=after, response=res)
        log.append(entry)

    if a.go or any(e.get("result") == "skipped_live_differs" for e in log):
        with open(log_path, "w") as f:
            json.dump(log, f, indent=1, ensure_ascii=False)
        print("log:", log_path)
    if not a.go:
        print("Dry run only. Re-run with --go to apply.")


if __name__ == "__main__":
    main()
