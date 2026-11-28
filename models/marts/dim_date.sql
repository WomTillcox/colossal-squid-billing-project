WITH

date_spine AS (
    -- From a fixed start to 31 December, dim_date_years_ahead years from now.
    -- date_spine excludes end_date, so the end is 1 January of the year after.
    {{ dbt_utils.date_spine(
        datepart="day",
        start_date="CAST('" ~ var('dim_date_start') ~ "' AS DATE)",
        end_date="CAST(DATE_TRUNC('year', CURRENT_DATE) + INTERVAL "
            ~ (var('dim_date_years_ahead') + 1) ~ " YEAR AS DATE)",
    ) }}
),

dates AS (
    SELECT CAST(date_day AS DATE) AS calendar_date
    FROM date_spine
),

final AS (
    SELECT
        -- keys
        calendar_date,

        -- attributes
        CAST(YEAR(calendar_date) AS INTEGER) AS calendar_year,
        CAST(QUARTER(calendar_date) AS INTEGER) AS calendar_quarter,
        CAST(MONTH(calendar_date) AS INTEGER) AS calendar_month,
        MONTHNAME(calendar_date) AS month_name,
        CAST(DAY(calendar_date) AS INTEGER) AS day_of_month,
        CAST(ISODOW(calendar_date) AS INTEGER) AS day_of_week,  -- 1 = Monday, 7 = Sunday
        DAYNAME(calendar_date) AS day_name,
        ISODOW(calendar_date) IN (6, 7) AS is_weekend,

        -- dates
        CAST(DATE_TRUNC('week', calendar_date) AS DATE) AS week_start_date,  -- Monday
        CAST(DATE_TRUNC('month', calendar_date) AS DATE) AS month_start_date,
        CAST(LAST_DAY(calendar_date) AS DATE) AS month_end_date,
        CAST(DATE_TRUNC('quarter', calendar_date) AS DATE) AS quarter_start_date
    FROM dates
)

SELECT * FROM final
