{#-
    Fails if the share of rows matching `condition` exceeds `max_share`.

    Use alongside a row-level warning test: the warning lists every problem row
    for investigation, and this test fails the build only when problems are
    widespread enough to suggest something is broken. A share, not a row count,
    so the threshold holds as data grows.

    Arguments:
      condition  SQL that is true for a problem row. Refer to the tested model's
                 columns as model_rows.<column>.
      max_share  Highest acceptable share, e.g. 0.005 for 0.5%.
      scope      Optional SQL limiting which rows count at all (the denominator),
                 e.g. only agreements that have a successor. Defaults to all rows.

    A row where `condition` is NULL does not count as a problem, so handle NULLs
    explicitly in the condition when they matter. An empty model passes.
-#}
{% test share_of_rows_below(model, condition, max_share, scope='TRUE') %}

WITH

rows_in_scope AS (
    SELECT
        CASE WHEN {{ condition }} THEN 1 ELSE 0 END AS is_problem
    FROM {{ model }} AS model_rows
    WHERE {{ scope }}
),

share AS (
    SELECT
        SUM(is_problem) AS problem_rows,
        COUNT(*) AS rows_in_scope,
        -- Cast before dividing: integer division would round the share down to 0
        -- on Postgres and some other warehouses, and the test would never fail.
        CAST(SUM(is_problem) AS {{ dbt.type_float() }}) / NULLIF(COUNT(*), 0) AS problem_share
    FROM rows_in_scope
)

SELECT *
FROM share
WHERE problem_share > {{ max_share }}

{% endtest %}
