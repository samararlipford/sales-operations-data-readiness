"""Local, read-only sales operations readiness lab. Synthetic data only."""
import argparse
import csv
import json
import re
import sqlite3
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import NamedTemporaryFile

FIELDS = ("source_id", "account_name", "domain", "site", "region", "owner",
          "stage", "amount_usd", "last_sync")
TERRITORIES = {"east": "E-01", "central": "C-01", "west": "W-01"}
OPEN_STAGES = {"Discovery", "Qualified", "Proposal"}
STAGES = OPEN_STAGES | {"Closed Won", "Closed Lost"}
AS_OF = date(2026, 12, 16)
MAX_SYNC_AGE_DAYS = 7
# These are proposed review-owner roles, not names or actual company assignments.
ACTIONS = {
    "missing_id": ("Data steward", "Recover authoritative source ID"),
    "duplicate_id": ("Data steward", "Compare source records; retain lineage"),
    "missing_name": ("Data steward", "Verify account name"),
    "invalid_domain": ("Data steward", "Verify company website domain"),
    "missing_site": ("Data steward", "Confirm facility/site identifier"),
    "duplicate_site": ("CRM data steward", "Compare IDs; confirm same facility before merge"),
    "unknown_region": ("Sales operations", "Confirm approved territory mapping"),
    "owner_mismatch": ("Sales operations", "Confirm intended owner; obtain approval"),
    "invalid_stage": ("Sales manager", "Confirm approved opportunity stage"),
    "invalid_amount": ("Finance / sales operations", "Verify amount at source"),
    "invalid_sync_date": ("Data engineering", "Investigate timestamp or schema error"),
    "future_sync": ("Data engineering", "Investigate clock/source timestamp"),
    "stale_sync": ("Data engineering", "Reconcile last successful sync"),
}

def load_rows(path):
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None or set(reader.fieldnames) != set(FIELDS) or len(reader.fieldnames) != len(FIELDS):
            raise ValueError("Unexpected input schema; hold the run, inspect headers")
        rows = []
        for row in reader:
            if None in row or any(row[key] is None for key in FIELDS):
                raise ValueError("Malformed input row; hold the run")
            rows.append({key: row[key].strip() for key in FIELDS})
        return rows

def site_key(row):
    domain = row["domain"].strip().lower()
    site = " ".join(row["site"].lower().split())
    if not domain or not site:
        return None
    return domain, site

def amount_cents(value, stage):
    try:
        amount = Decimal(value)
        if not amount.is_finite() or amount < 0 or amount > Decimal("1000000000"):
            return None
        if amount != amount.quantize(Decimal("0.01")):
            return None
        if stage in OPEN_STAGES | {"Closed Won"} and amount == 0:
            return None
        return int(amount * 100)
    except (InvalidOperation, ValueError, TypeError):
        return None

def classify(rows, as_of=AS_OF, max_age=MAX_SYNC_AGE_DAYS):
    if not isinstance(max_age, int) or isinstance(max_age, bool) or max_age < 0:
        raise ValueError("Max sync age must be a nonnegative integer")
    ids = Counter(r["source_id"] for r in rows if r["source_id"])
    keys = Counter(k for r in rows if (k := site_key(r)) is not None)
    result = []
    for line, r in enumerate(rows, start=2):
        reasons = []
        key = site_key(r)
        candidate_owner = TERRITORIES.get(r["region"].lower(), "")
        if not r["source_id"]:
            reasons.append("missing_id")
        elif ids[r["source_id"]] > 1:
            reasons.append("duplicate_id")
        if not r["account_name"]:
            reasons.append("missing_name")
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*\.[a-z]{2,}", r["domain"].lower()):
            reasons.append("invalid_domain")
        if not r["site"]:
            reasons.append("missing_site")
        if key and keys[key] > 1:
            reasons.append("duplicate_site")
        if not candidate_owner:
            reasons.append("unknown_region")
        elif r["owner"] != candidate_owner:
            reasons.append("owner_mismatch")
        if r["stage"] not in STAGES:
            reasons.append("invalid_stage")
        cents = amount_cents(r["amount_usd"], r["stage"])
        if cents is None:
            reasons.append("invalid_amount")
        try:
            stamp = date.fromisoformat(r["last_sync"])
            age = (as_of - stamp).days
            if age < 0:
                reasons.append("future_sync")
            elif age > max_age:
                reasons.append("stale_sync")
        except ValueError:
            reasons.append("invalid_sync_date")
        result.append({
            "row_number": line, "source_id": r["source_id"],
            "account_name": r["account_name"], "normalized_site": " / ".join(key) if key else "",
            "region": r["region"].lower(), "current_owner": r["owner"],
            "proposed_owner": candidate_owner, "stage": r["stage"],
            "amount_cents": cents, "last_sync": r["last_sync"],
            "status": "HOLD" if reasons else "READY_FOR_REVIEW",
            "reasons": reasons
        })
    return result

def reference_metrics(results):
    ready = [r for r in results if r["status"] == "READY_FOR_REVIEW"]
    held = [r for r in results if r["status"] == "HOLD"]
    return {"input_rows": len(results), "ready_rows": len(ready), "held_rows": len(held),
            "open_pipeline_cents": sum(r["amount_cents"] for r in ready if r["stage"] in OPEN_STAGES),
            "closed_won_cents": sum(r["amount_cents"] for r in ready if r["stage"] == "Closed Won")}

def sql_metrics(results):
    # Independent aggregation using SQL over the same classified snapshot.
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE staging(row_number INTEGER PRIMARY KEY, source_id TEXT, status TEXT, stage TEXT, amount_cents INTEGER)")
        db.executemany("INSERT INTO staging VALUES(?,?,?,?,?)",
                       [(r["row_number"], r["source_id"], r["status"], r["stage"], r["amount_cents"]) for r in results])
        row = db.execute("""
            SELECT COUNT(*),
                COALESCE(SUM(CASE WHEN status='READY_FOR_REVIEW' THEN 1 ELSE 0 END),0),
                COALESCE(SUM(CASE WHEN status='HOLD' THEN 1 ELSE 0 END),0),
                COALESCE(SUM(CASE WHEN status='READY_FOR_REVIEW' AND stage IN ('Discovery','Qualified','Proposal') THEN amount_cents ELSE 0 END),0),
                COALESCE(SUM(CASE WHEN status='READY_FOR_REVIEW' AND stage='Closed Won' THEN amount_cents ELSE 0 END),0)
            FROM staging
        """).fetchone()
    return dict(zip(("input_rows", "ready_rows", "held_rows", "open_pipeline_cents", "closed_won_cents"), row))

def make_packet(results, as_of=AS_OF, max_age=MAX_SYNC_AGE_DAYS):
    metrics = sql_metrics(results)
    if metrics != reference_metrics(results) or metrics["ready_rows"] + metrics["held_rows"] != metrics["input_rows"]:
        raise ValueError("Reconciliation failed; no report released")
    # Minimized agent input: counts and synthetic IDs only; no names, domains, contacts or raw text.
    return {"as_of": as_of.isoformat(), "max_sync_age_days": max_age, "metrics": metrics,
            "held_evidence": [{"row_number": r["row_number"], "source_id": r["source_id"], "reasons": r["reasons"]}
                              for r in results if r["status"] == "HOLD"]}

def mock_agent(packet):
    """Deterministic stand-in for an AI drafting step, NOT a model invocation."""
    return {"metrics": dict(packet["metrics"]),
            "held_evidence": json.loads(json.dumps(packet["held_evidence"])),
            "recommendation": "HUMAN_REVIEW_REQUIRED"}

def validate_agent(candidate, packet):
    # Exact structured schema, integer counts only, matching evidence, no extra prose.
    expected = mock_agent(packet)
    if type(candidate) is not dict or set(candidate) != set(expected):
        return False
    m = candidate["metrics"]
    if type(m) is not dict or set(m) != set(expected["metrics"]):
        return False
    if any(type(v) is not int or v < 0 for v in m.values()):
        return False
    held = candidate["held_evidence"]
    if type(held) is not list:
        return False
    for entry in held:
        if type(entry) is not dict or set(entry) != {"row_number", "source_id", "reasons"}:
            return False
        if type(entry["row_number"]) is not int or type(entry["source_id"]) is not str:
            return False
        if type(entry["reasons"]) is not list or any(type(v) is not str for v in entry["reasons"]):
            return False
    return candidate == expected

def exception_queue(results):
    return [
        {"row_number": r["row_number"], "source_id": r["source_id"], "reason": reason,
         "review_owner": ACTIONS[reason][0], "next_action": ACTIONS[reason][1],
         "decision": "HOLD_FOR_APPROVAL"}
        for r in results for reason in r["reasons"]
    ]

def run(input_path, output_dir, as_of=AS_OF, max_age=MAX_SYNC_AGE_DAYS):
    # No writes until complete input validation and independent metric reconciliation.
    results = classify(load_rows(input_path), as_of, max_age)
    packet = make_packet(results, as_of, max_age)
    draft = mock_agent(packet)
    if not validate_agent(draft, packet):
        raise ValueError("AI draft verification failed; hold report")
    bad = json.loads(json.dumps(draft))
    bad["metrics"]["open_pipeline_cents"] += 10000
    status = {"valid_mock_accepted": validate_agent(draft, packet),
              "altered_amount_rejected": not validate_agent(bad, packet),
              "release_state": "HUMAN_REVIEW_REQUIRED"}
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    # Local report files only. Never update source CSV or a CRM.
    def write(name, data):
        with NamedTemporaryFile("w", encoding="utf-8", dir=out, delete=False) as f:
            f.write(json.dumps(data, indent=2) + "\n")
            temp = Path(f.name)
        temp.replace(out / name)
    write("report.json", {**packet, "agent_guard": status})
    write("mock_agent_draft.json", draft)
    queue = exception_queue(results)
    for name, records, fields in [
        ("classified.csv", results, ["row_number","source_id","account_name","normalized_site","region","current_owner","proposed_owner","stage","amount_cents","last_sync","status","reasons"]),
        ("exceptions.csv", queue, ["row_number","source_id","reason","review_owner","next_action","decision"])
    ]:
        with NamedTemporaryFile("w", encoding="utf-8", newline="", dir=out, delete=False) as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            for row in records:
                writer.writerow({**row, **({"reasons": ";".join(row["reasons"])} if "reasons" in row else {})})
            temp = Path(f.name)
        temp.replace(out / name)
    return packet, status

if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, default=here / "data/accounts.csv")
    p.add_argument("--output", type=Path, default=here / "output")
    p.add_argument("--as-of", type=date.fromisoformat, default=AS_OF)
    p.add_argument("--max-age-days", type=int, default=MAX_SYNC_AGE_DAYS)
    args = p.parse_args()
    packet, status = run(args.input, args.output, args.as_of, args.max_age_days)
    print(json.dumps({"metrics": packet["metrics"], "guard": status}, indent=2))
