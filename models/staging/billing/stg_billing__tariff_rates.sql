WITH

tariff_rates AS (
    SELECT * FROM {{ source('billing', 'raw_tariff_rates') }}
),

final AS (
    SELECT
        -- keys: no single source ID, so build one from the natural compound key
        {{ dbt_utils.generate_surrogate_key(['tariff_code', 'region_code', 'valid_from']) }} AS tariff_rate_id,
        CAST(tariff_code AS VARCHAR) AS tariff_code,

        -- attributes
        CAST(region_code AS VARCHAR) AS region_code,

        -- dates: rate applies over [valid_from, valid_to)
        CAST(valid_from AS DATE) AS valid_from,
        CAST(valid_to AS DATE) AS valid_to,

        -- measures: prices per unit, in pence to 2 decimal places
        CAST(unit_rate_p_per_kwh AS DECIMAL(8, 2)) AS unit_rate_p_per_kwh,
        CAST(standing_charge_p_per_day AS DECIMAL(8, 2)) AS standing_charge_p_per_day,

        -- metadata
        CAST(_loaded_at AS TIMESTAMP) AS _loaded_at
    FROM tariff_rates
)

SELECT * FROM final
