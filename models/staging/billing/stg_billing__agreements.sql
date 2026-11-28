WITH

agreements AS (
    SELECT * FROM {{ source('billing', 'raw_agreements') }}
),

final AS (
    SELECT
        -- keys
        CAST(agreement_id AS BIGINT) AS agreement_id,
        CAST(account_id AS BIGINT) AS account_id,
        CAST(tariff_code AS VARCHAR) AS tariff_code,

        -- attributes
        CAST(fuel_type AS VARCHAR) AS fuel_type,

        -- dates and timestamps: agreement applies over [valid_from, valid_to)
        CAST(valid_from AS DATE) AS valid_from,
        CAST(valid_to AS DATE) AS valid_to,
        CAST(created_at AS TIMESTAMP) AS created_at,
        CAST(updated_at AS TIMESTAMP) AS updated_at,

        -- metadata
        CAST(_loaded_at AS TIMESTAMP) AS _loaded_at
    FROM agreements
)

SELECT * FROM final
