-- Reference SQL for the SQLite staging schema in sales_ops.py.
-- No CRM changes or actual data. All values stored in integer cents.
SELECT COUNT(*) AS input_rows,
       SUM(CASE WHEN status = 'READY_FOR_REVIEW' THEN 1 ELSE 0 END) AS ready_rows,
       SUM(CASE WHEN status = 'HOLD' THEN 1 ELSE 0 END) AS held_rows,
       COALESCE(SUM(CASE WHEN status = 'READY_FOR_REVIEW'
           AND stage IN ('Discovery', 'Qualified', 'Proposal') THEN amount_cents ELSE 0 END), 0) AS open_pipeline_cents,
       COALESCE(SUM(CASE WHEN status = 'READY_FOR_REVIEW'
           AND stage = 'Closed Won' THEN amount_cents ELSE 0 END), 0) AS closed_won_cents
FROM staging;

-- Analyst drill-down; filter held records before using stage totals.
SELECT stage, COUNT(*) AS ready_records, SUM(amount_cents) AS stage_amount_cents
FROM staging
WHERE status = 'READY_FOR_REVIEW'
GROUP BY stage
ORDER BY stage;

-- Identify rows held out of the reviewed snapshot. Full reasons/owner
-- actions are in exceptions.csv; SOURCE ID alone is not a safe deduplication key.
SELECT row_number, source_id, stage, amount_cents
FROM staging
WHERE status = 'HOLD'
ORDER BY row_number;
