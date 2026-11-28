WITH

accounts AS (
    SELECT * FROM {{ ref('stg_billing__accounts') }}
),

final AS (
    SELECT
        -- keys
        account_id,
        customer_id,

        -- attributes
        account_number,
        region_code,
        fuel_mix,
        payment_method,
        property_type,
        COALESCE(closed_date <= CURRENT_DATE, FALSE) AS is_closed,  -- as of the build

        -- dates and timestamps
        opened_date,
        closed_date,  -- exclusive: first day no longer supplied
        created_at,
        updated_at
    FROM accounts
)

SELECT * FROM final
