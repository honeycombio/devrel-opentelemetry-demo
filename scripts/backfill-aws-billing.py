#!/usr/bin/env python3
"""One-time backfill of AWS billing estimates into Honeycomb.

Reads the CloudWatch `AWS/Billing` `EstimatedCharges` metric (month-to-date
USD, for the account total and for each AWS service) over the last 14 days,
and sends one event per published data point to Honeycomb with the Events
batch API.

The live feed is the CloudWatch metric stream described in
deploy/aws-cost-to-honeycomb.md. That stream doesn't backfill, so this fills
in history. Its events have a different shape, so they go to their own
dataset.

Usage:
  HONEYCOMB_INGEST_KEY=... AWS_PROFILE=really-devrel-sandbox \
    scripts/backfill-aws-billing.py [--dry-run]

Environment:
  HONEYCOMB_INGEST_KEY  required unless --dry-run
  HONEYCOMB_API         default https://api-dogfood.honeycomb.io
  HONEYCOMB_DATASET     default aws-billing-backfill
  BACKFILL_DAYS         default 14 (CloudWatch keeps 1-hour points for 15 days)
"""
import json
import os
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

API = os.environ.get("HONEYCOMB_API", "https://api-dogfood.honeycomb.io")
DATASET = os.environ.get("HONEYCOMB_DATASET", "aws-billing-backfill")
DAYS = int(os.environ.get("BACKFILL_DAYS", "14"))
DRY_RUN = "--dry-run" in sys.argv


def aws(*args):
    out = subprocess.run(
        ["aws", "--region", "us-east-1", "--output", "json", *args],
        check=True, capture_output=True, text=True,
    ).stdout
    return json.loads(out)


def billing_metrics():
    """Each EstimatedCharges metric: the account total and one per service."""
    metrics = aws("cloudwatch", "list-metrics", "--namespace", "AWS/Billing",
                  "--metric-name", "EstimatedCharges")["Metrics"]
    return [{d["Name"]: d["Value"] for d in m["Dimensions"]} for m in metrics]


def datapoints(dims, start, end):
    dim_args = [f"Name={k},Value={v}" for k, v in dims.items()]
    resp = aws("cloudwatch", "get-metric-statistics", "--namespace", "AWS/Billing",
               "--metric-name", "EstimatedCharges", "--dimensions", *dim_args,
               "--start-time", start.isoformat(), "--end-time", end.isoformat(),
               "--period", "3600", "--statistics", "Maximum")
    return sorted(resp["Datapoints"], key=lambda p: p["Timestamp"])


def events_for(dims, points):
    service = dims.get("ServiceName", "total")
    events, prev = [], None
    for p in points:
        charges = p["Maximum"]
        ts = datetime.fromisoformat(p["Timestamp"])
        # Month-to-date resets at the start of each month.
        new_month = prev is not None and ts.month != prev[0].month
        since_last = None if prev is None else (charges if new_month else charges - prev[1])
        data = {
            "aws.account.id": "657166037864",
            "aws.billing.service": service,
            "aws.billing.is_total": service == "total",
            "aws.billing.currency": dims.get("Currency", "USD"),
            "aws.billing.estimated_charges_mtd": charges,
            "aws.billing.month": ts.strftime("%Y-%m"),
            "source": "backfill-aws-billing.py",
        }
        if since_last is not None:
            data["aws.billing.charges_since_last_update"] = round(since_last, 4)
            data["aws.billing.hours_since_last_update"] = round(
                (ts - prev[0]).total_seconds() / 3600, 2)
        events.append({"time": ts.astimezone(timezone.utc).isoformat(), "data": data})
        prev = (ts, charges)
    return events


def send(events, key):
    for i in range(0, len(events), 500):
        chunk = events[i:i + 500]
        req = urllib.request.Request(
            f"{API}/1/batch/{DATASET}", data=json.dumps(chunk).encode(),
            headers={"X-Honeycomb-Team": key, "Content-Type": "application/json"},
            method="POST")
        with urllib.request.urlopen(req) as resp:
            results = json.load(resp)
        bad = [r for r in results if r.get("status") != 202]
        print(f"sent {len(chunk)} events, {len(bad)} rejected"
              + (f": {bad[:3]}" if bad else ""))


def main():
    key = os.environ.get("HONEYCOMB_INGEST_KEY")
    if not key and not DRY_RUN:
        sys.exit("HONEYCOMB_INGEST_KEY is not set")
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=DAYS)
    events = []
    for dims in billing_metrics():
        evs = events_for(dims, datapoints(dims, start, end))
        print(f"{dims.get('ServiceName', 'total'):28} {len(evs):4} points")
        events.extend(evs)
    print(f"{len(events)} events for {API}/1/batch/{DATASET}")
    if DRY_RUN:
        print(json.dumps(events[:2], indent=2))
    else:
        send(events, key)


if __name__ == "__main__":
    main()
