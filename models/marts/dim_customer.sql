WITH

customers AS (
    SELECT * FROM {{ ref('stg_billing__customers') }}
),

accounts AS (
    SELECT * FROM {{ ref('stg_billing__accounts') }}
),

accounts_per_customer AS (
    SELECT
        customer_id,
        COUNT(*) AS number_of_accounts,
        -- Same definition as dim_account.is_closed: open unless closed on or before today.
        COUNT(*) FILTER (WHERE closed_date IS NULL OR closed_date > CURRENT_DATE) AS number_of_open_accounts,
        MIN(opened_date) AS first_opened_date
    FROM accounts
    GROUP BY customer_id
),

final AS (
    -- Personal data (names, email) deliberately stays in staging.
    SELECT
        -- keys
        customers.customer_id,

        -- attributes
        customers.is_priority_services_register,
        customers.is_marketing_opted_in,

        -- dates and timestamps
        accounts_per_customer.first_opened_date,
        customers.created_at,

        -- measures
        COALESCE(accounts_per_customer.number_of_accounts, 0) AS number_of_accounts,
        COALESCE(accounts_per_customer.number_of_open_accounts, 0) AS number_of_open_accounts
    FROM customers
    LEFT JOIN accounts_per_customer
        ON customers.customer_id = accounts_per_customer.customer_id
)

SELECT * FROM final
