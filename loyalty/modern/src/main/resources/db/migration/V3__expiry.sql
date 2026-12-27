-- Expiry. An expiry entry is a ledger entry with a month, so an earlier program that adds up the
-- ledger still gets the right balances.

CREATE TABLE expiry_runs (
    month      text COLLATE "C" PRIMARY KEY CHECK (month ~ '^[0-9]{4}-[0-9]{2}$'),
    run_date   date        NOT NULL,
    members    integer     NOT NULL,
    points     bigint      NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- event_time stays empty in entries that were there before, and in entries of an earlier
-- program: the ledger refuses updates. An expiry run refuses to start while one is empty.
ALTER TABLE ledger_entries
    ADD COLUMN event_time timestamptz,
    ADD COLUMN expiry_month text COLLATE "C" REFERENCES expiry_runs (month),
    ADD CONSTRAINT ledger_one_expiry_per_member_and_month UNIQUE (member_id, expiry_month),
    ADD CONSTRAINT ledger_expiry_form CHECK (
        (entry_type = 'EXPIRY') = (expiry_month IS NOT NULL)
        AND (expiry_month IS NULL OR (points < 0 AND transaction_id IS NULL)));

-- The one definition of a balance. A reversal and an expiry are not activity.
CREATE VIEW balances AS
SELECT member_id,
       CAST(sum(points) AS bigint) AS points,
       max(CAST(event_time AT TIME ZONE 'UTC' AS date))
           FILTER (WHERE entry_type IN ('EARN', 'REDEEM')) AS last_activity
FROM ledger_entries
GROUP BY member_id;
