WITH

customers AS (
    SELECT * FROM {{ source('billing', 'raw_customers') }}
),

final AS (
    SELECT
        -- keys
        CAST(customer_id AS BIGINT) AS customer_id,

        -- attributes (first_name, last_name and email are personal data: do not carry into marts)
        CAST(first_name AS VARCHAR) AS first_name,
        CAST(last_name AS VARCHAR) AS last_name,
        LOWER(TRIM(CAST(email AS VARCHAR))) AS email,
        CAST(priority_services_register AS BOOLEAN) AS is_priority_services_register,
        CAST(marketing_opt_in AS BOOLEAN) AS is_marketing_opted_in,

        -- timestamps
        CAST(created_at AS TIMESTAMP) AS created_at,

        -- metadata
        CAST(_loaded_at AS TIMESTAMP) AS _loaded_at
    FROM customers
)

SELECT * FROM final
