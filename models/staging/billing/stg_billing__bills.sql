WITH

bills AS (
    SELECT * FROM {{ source('billing', 'raw_bills') }}
),

final AS (
    SELECT
        -- keys
        CAST(bill_id AS BIGINT) AS bill_id,
        CAST(account_id AS BIGINT) AS account_id,

        -- attributes
        CAST(bill_number AS VARCHAR) AS bill_number,

        -- dates and timestamps: billing period is inclusive at both ends
        CAST(billing_period_start AS DATE) AS billing_period_start_date,
        CAST(billing_period_end AS DATE) AS billing_period_end_date,
        CAST(due_date AS DATE) AS due_date,
        CAST(issued_at AS TIMESTAMP) AS issued_at,

        -- measures
        CAST(net_pence AS BIGINT) AS net_pence,
        CAST(vat_pence AS BIGINT) AS vat_pence,
        CAST(total_pence AS BIGINT) AS total_pence,

        -- metadata
        CAST(_loaded_at AS TIMESTAMP) AS _loaded_at
    FROM bills
)

SELECT * FROM final
