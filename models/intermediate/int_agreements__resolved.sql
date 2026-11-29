WITH

agreements AS (
    SELECT * FROM {{ ref('stg_billing__agreements') }}
),

with_next AS (
    SELECT
        *,
        LEAD(valid_from) OVER (
            PARTITION BY account_id, fuel_type
            ORDER BY valid_from, agreement_id
        ) AS next_valid_from
    FROM agreements
),

-- About 1% of agreements run past the start of the next one for the same
-- account and fuel. The later agreement wins: end the earlier one on the day
-- the next starts. Keep the original end date so the fix stays visible.
resolved AS (
    SELECT
        *,
        CASE
            WHEN next_valid_from IS NOT NULL AND (valid_to IS NULL OR valid_to > next_valid_from)
                THEN next_valid_from
            ELSE valid_to
        END AS resolved_valid_to
    FROM with_next
),

final AS (
    SELECT
        -- keys
        agreement_id,
        account_id,
        tariff_code,

        -- attributes
        fuel_type,
        next_valid_from IS NOT NULL AS has_next_agreement,
        resolved_valid_to IS DISTINCT FROM valid_to AS is_trimmed,

        -- dates and timestamps: applies over [valid_from, valid_to)
        valid_from,
        resolved_valid_to AS valid_to,
        valid_to AS source_valid_to,
        created_at,
        updated_at,

        -- measures: null if the source agreement was open-ended (no end date to trim from)
        CASE
            WHEN resolved_valid_to IS NOT DISTINCT FROM valid_to THEN 0
            ELSE valid_to - resolved_valid_to
        END AS days_trimmed
    FROM resolved
)

SELECT * FROM final
