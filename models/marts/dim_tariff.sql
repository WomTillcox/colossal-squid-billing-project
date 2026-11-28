WITH

tariffs AS (
    SELECT * FROM {{ ref('stg_billing__tariffs') }}
),

final AS (
    SELECT
        -- keys
        tariff_code,

        -- attributes
        product_code,
        product_name,
        fuel_type,
        tariff_type,
        contract_months,

        -- dates: on sale over [available_from, available_to)
        available_from,
        available_to
    FROM tariffs
)

SELECT * FROM final
