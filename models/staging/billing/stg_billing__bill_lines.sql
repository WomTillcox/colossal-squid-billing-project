WITH

bill_lines AS (
    SELECT * FROM {{ source('billing', 'raw_bill_lines') }}
),

final AS (
    SELECT
        -- keys
        CAST(bill_line_id AS BIGINT) AS bill_line_id,
        CAST(bill_id AS BIGINT) AS bill_id,
        CAST(tariff_code AS VARCHAR) AS tariff_code,

        -- attributes
        CAST(fuel_type AS VARCHAR) AS fuel_type,

        -- dates: line period is inclusive at both ends
        CAST(line_start AS DATE) AS line_start_date,
        CAST(line_end AS DATE) AS line_end_date,

        -- measures
        CAST(days AS INTEGER) AS billed_days,
        CAST(consumption_kwh AS DECIMAL(10, 1)) AS consumption_kwh,
        CAST(unit_rate_p_per_kwh AS DECIMAL(8, 2)) AS unit_rate_p_per_kwh,
        CAST(standing_charge_p_per_day AS DECIMAL(8, 2)) AS standing_charge_p_per_day,
        CAST(energy_charge_pence AS BIGINT) AS energy_charge_pence,
        CAST(standing_charge_pence AS BIGINT) AS standing_charge_pence,
        CAST(line_net_pence AS BIGINT) AS net_pence,  -- excludes VAT, which is on the bill

        -- metadata
        CAST(_loaded_at AS TIMESTAMP) AS _loaded_at
    FROM bill_lines
)

SELECT * FROM final
