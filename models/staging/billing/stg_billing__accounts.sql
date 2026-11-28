WITH

accounts AS (
    SELECT * FROM {{ source('billing', 'raw_accounts') }}
),

final AS (
    SELECT
        -- keys
        CAST(account_id AS BIGINT) AS account_id,
        CAST(customer_id AS BIGINT) AS customer_id,

        -- attributes
        CAST(account_number AS VARCHAR) AS account_number,
        CAST(region_code AS VARCHAR) AS region_code,
        CAST(fuel_mix AS VARCHAR) AS fuel_mix,
        CAST(payment_method AS VARCHAR) AS payment_method,
        CAST(property_type AS VARCHAR) AS property_type,

        -- dates and timestamps
        CAST(opened_at AS DATE) AS opened_date,
        CAST(closed_at AS DATE) AS closed_date,  -- exclusive: first day no longer supplied
        CAST(created_at AS TIMESTAMP) AS created_at,
        CAST(updated_at AS TIMESTAMP) AS updated_at,

        -- metadata
        CAST(_loaded_at AS TIMESTAMP) AS _loaded_at
    FROM accounts
)

SELECT * FROM final
