-- Fails if more than 5% of agreements that have a successor had to be trimmed.
-- A few overlaps are a known source issue (about 1%), resolved in
-- int_agreements__resolved. A jump past 5% suggests the source has broken.
-- A rate, not a row count, so the threshold holds as the data grows.

WITH

agreements AS (
    SELECT * FROM {{ ref('int_agreements__resolved') }}
),

-- Only an agreement followed by another can overlap it, so that's the denominator.
with_successor_flag AS (
    SELECT
        is_trimmed,
        LEAD(agreement_id) OVER (
            PARTITION BY account_id, fuel_type
            ORDER BY valid_from, agreement_id
        ) IS NOT NULL AS has_successor
    FROM agreements
),

trim_rate AS (
    SELECT
        COUNT(*) FILTER (WHERE is_trimmed) AS trimmed,
        COUNT(*) FILTER (WHERE has_successor) AS with_successor,
        -- Cast before dividing: integer division would round the share down to 0
        -- on Postgres and some other warehouses, and the test would never fail.
        CAST(COUNT(*) FILTER (WHERE is_trimmed) AS DOUBLE)
            / NULLIF(COUNT(*) FILTER (WHERE has_successor), 0) AS share_trimmed
    FROM with_successor_flag
)

SELECT *
FROM trim_rate
WHERE share_trimmed > 0.05
