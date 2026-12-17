# Sales Operations Data Readiness Lab

Independent, AI-assisted work sample prepared for Clipboard's Sales Operations Analyst role. A fictional healthcare staffing account pipeline illustrates account assignment, CRM hygiene, sync quality, exception handling, reproducible reporting and AI oversight. All records are synthetic. No Clipboard data, credentials, Salesforce tenant, production API, external AI model, or live sales action is used.

## Run locally (Python 3.10+, standard library only)

```bash
python sales_ops.py --output output
python -m unittest -v
```

Review `output/report.json`, `output/classified.csv`, `output/exceptions.csv` and `output/mock_agent_draft.json`. Checked-in `expected_output/` has the actual default fixture results, including the 22-test run. Input stays unchanged. All report files are local; no CRM records are updated.

## Decision & evidence

| Metric | Default fixture |
|---|---:|
| Source rows | 15 |
| Ready for analyst review | 6 (40%) |
| Held for human resolution | 9 (60%) |
| Open opportunity amount on ready records | $68,000 |
| Closed-won amount on ready records | $32,000 |

The amounts are fictional CRM pipeline values, not recognized revenue, not a forecast, and not necessarily the full pipeline. The hold policy deliberately excludes suspect rows, including both duplicate candidates. A real analyst would resolve holds before any business decision. Python totals are independently compared to SQLite SQL totals on the same classified input.

## Workflow

1. Read a fixed synthetic snapshot; fail closed on malformed input schema.
2. Normalize company domain and site; hold all duplicate candidates (never auto-merge). Same parent domain at a separate site can be a distinct facility.
3. Validate source ID, account name, region, proposed territory owner, stage, amount and sync timestamp. Use integer cents for exact aggregation.
4. Route issues to proposed review-owner roles with next actions. Owner recommendations do not modify assignments.
5. Compare SQL and Python totals, then build a minimized packet containing aggregate metrics and synthetic source IDs/reason codes.
6. Simulate a structured AI draft; exact schema/evidence/count matching rejects changed figures, missing evidence and unauthorized actions. Human approval remains mandatory.

### Live change practice

Change the illustrative approved freshness threshold using the CLI, then compare results:

```bash
python sales_ops.py --max-age-days 21 --output output_threshold_demo
```

The stale Oak Meadow record moves from HOLD to READY_FOR_REVIEW. Ready rows increase from 6 to 7 and open pipeline from $68,000 to $90,000. This sensitivity test illustrates why business rules must be approved and documented before change; it does not recommend weakening a real freshness rule.

### Why not auto-merge or auto-assign?

A duplicate domain can represent separate facilities, and ownership may require account hierarchy, contract, capacity and rep-context checks. This lab flags exact domain + normalized site as candidates only. Real Salesforce administrators and Sales Operations owners must authorize merges/assignment changes. A future approved pilot would use read-only exports, source-system IDs, least-privilege access, schema contracts, real timestamps, a sandbox, logging and rollback; adaptive assignment/load balancing and scheduled jobs need additional design and monitoring.

### AI boundary

An AI tool helped develop this independent work sample. The agent stage uses a deterministic stand-in (no network call); it does not demonstrate model response quality or deployed integrations. The prompt specification in `agent_spec.md` describes a proposed model-facing contract. Production validation would additionally require authentication, privacy review, safe ingestion, adversarial tests, monitoring and accountable human review. Per-file replacement is atomic; the four report files are not one transactional bundle. A production workflow would use a versioned report directory and atomic release manifest.

## Repository contents

- `sales_ops.py` - self-contained fixture processing, QA and SQL reconciliation
- `data/accounts.csv` - 15 fictional facility/opportunity rows (domains use .test)
- `test_sales_ops.py` - 22 executable checks (normalization, identity, ownership, data validity, replay, verification and change)
- `queries.sql` - illustrative analyst queries against the staging schema, plus exception reporting contract
- `agent_spec.md` - proposed spec, data minimization, response schema and acceptance criteria
- `expected_output/` - actual default run outputs and test log

Role context: https://jobs.ashbyhq.com/clipboard/5981222f-7c67-410f-a898-f9eb525c2cc3
Clipboard's hiring approach: https://www.clipboardworks.com/blog/our-philosophy-on-hiring

Independent sample; not affiliated with or endorsed by Clipboard.
