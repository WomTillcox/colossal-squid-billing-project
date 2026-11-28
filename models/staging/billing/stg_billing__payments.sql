{{
    config(
        materialized='incremental',
        incremental_strategy='append',
        on_schema_change='fail',
    )
}}

{#-
    Incremental and append-only. A status change never changes once it has happened,
    so each run only ADDS status changes not already in the table:
      1. Read raw rows landed in the last `lookback` days (default 7). Late duplicates
         land 1-7 days after the original, so a new duplicate and its original are both
         in this window.
      2. Deduplicate within that batch.
      3. Drop any status change already in the table. Only the table's last 2 x lookback
         days are checked: far enough back to find the original of any duplicate in the
         batch, but bounded however large the history grows.
    Re-running a day adds nothing. After regenerating data for an EARLIER --as-of,
    rebuild with `dbt build --full-refresh`, or rows from the later date will remain.
-#}
{%- set lookback = var('payments_lookback_days', 7) %}

WITH

payments AS (
    SELECT * FROM {{ source('billing', 'raw_payments') }}
    {% if is_incremental() %}
    WHERE CAST(_loaded_at AS TIMESTAMP) > (
        SELECT MAX(_loaded_at) - INTERVAL {{ lookback }} DAY FROM {{ this }}
    )
    {% endif %}
),

{% if is_incremental() %}
already_loaded AS (
    SELECT payment_id, status, updated_at
    FROM {{ this }}
    WHERE _loaded_at > (
        SELECT MAX(_loaded_at) - INTERVAL {{ 2 * lookback }} DAY FROM {{ this }}
    )
),
{% endif %}

cleaned AS (
    SELECT
        CAST(payment_id AS VARCHAR) AS payment_id,
        CAST(account_id AS BIGINT) AS account_id,
        CAST(bill_id AS BIGINT) AS bill_id,
        CAST(payment_method AS VARCHAR) AS payment_method,
        CAST(payment_type AS VARCHAR) AS payment_type,
        LOWER(TRIM(CAST(status AS VARCHAR))) AS status,
        CAST(failure_reason AS VARCHAR) AS failure_reason,
        CAST(currency AS VARCHAR) AS currency,
        CAST(created_at AS TIMESTAMP) AS created_at,
        CAST(updated_at AS TIMESTAMP) AS updated_at,
        CAST(CAST(amount_gbp AS DECIMAL(12, 2)) * 100 AS BIGINT) AS amount_pence,  -- exact: text to decimal to pence
        CAST(_loaded_at AS TIMESTAMP) AS _loaded_at
    FROM payments
),

-- Re-delivered rows repeat a status change with a later _loaded_at.
-- Keep the first copy to land. The grain (one row per status change) is unchanged.
deduplicated AS (
    SELECT *
    FROM cleaned
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY payment_id, status, updated_at
        ORDER BY _loaded_at
    ) = 1
),

new_status_changes AS (
    SELECT *
    FROM deduplicated
    {% if is_incremental() %}
    WHERE NOT EXISTS (
        SELECT 1
        FROM already_loaded
        WHERE already_loaded.payment_id = deduplicated.payment_id
            AND already_loaded.status = deduplicated.status
            AND already_loaded.updated_at = deduplicated.updated_at
    )
    {% endif %}
),

final AS (
    SELECT
        -- keys: payment_id + status + updated_at identifies a row
        payment_id,
        account_id,
        bill_id,  -- only set for pay-on-receipt payments against a specific bill

        -- attributes
        payment_method,
        payment_type,
        status,
        failure_reason,
        currency,

        -- timestamps
        created_at,
        updated_at,  -- when this status took effect; order by this, not _loaded_at

        -- measures
        amount_pence,  -- always positive; payment_type says whether money came in or went out

        -- metadata
        _loaded_at
    FROM new_status_changes
)

SELECT * FROM final
