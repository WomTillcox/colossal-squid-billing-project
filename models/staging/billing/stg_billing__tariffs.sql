WITH

tariffs AS (
    SELECT * FROM {{ source('billing', 'raw_tariffs') }}
),

final AS (
    SELECT
        -- keys
        CAST(tariff_code AS VARCHAR) AS tariff_code,

        -- attributes
        CAST(product_code AS VARCHAR) AS product_code,
        CAST(product_name AS VARCHAR) AS product_name,
        CAST(fuel_type AS VARCHAR) AS fuel_type,
        CAST(tariff_type AS VARCHAR) AS tariff_type,
        CAST(contract_months AS INTEGER) AS contract_months,

        -- dates: on sale over [available_from, available_to)
        CAST(available_from AS DATE) AS available_from,
        CAST(available_to AS DATE) AS available_to,

        -- metadata
        CAST(_loaded_at AS TIMESTAMP) AS _loaded_at
    FROM tariffs
)

SELECT * FROM final
