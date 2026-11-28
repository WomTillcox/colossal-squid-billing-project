# CLAUDE.md

A dbt Core project on DuckDB modelling synthetic UK energy billing, debt and payments data as facts and dimensions. It is a portfolio project for an Analytics Engineer application, so every modelling choice should be one the author can explain. **Raise modelling decisions (grain, keys, join logic, handling of bad data) with the user before implementing them, and say which choices you made yourself.**

## Commands (Windows, PowerShell, from the repo root)

```powershell
.\.venv\Scripts\python.exe scripts/generate_data.py --as-of 2026-11-27   # fixed date = reproducible data
.\.venv\Scripts\dbt.exe build --select <model>+    # build a model, its children, and their tests
.\.venv\Scripts\dbt.exe build                      # everything
.\.venv\Scripts\dbt.exe show --select <model> --limit 20
.\.venv\Scripts\dbt.exe source freshness
```

Run `dbt build` on whatever you changed, and confirm it passes. Then complete the verification below before saying the work is done.

## Verification (required for every change)

A first passing build is not enough. Once it passes, re-examine and retest everything that changed:

1. **Re-read every changed file line by line**, against this file's conventions. Check logic, edge cases (nulls, ties, open-ended date ranges, empty inputs), that comments and descriptions match the code, and portability to Postgres and Databricks (e.g. integer division).
2. **Rebuild the whole project from scratch** with `dbt build --full-refresh`.
3. **Rebuild on other datasets:** clean data (`--clean`, no injected issues) and an early snapshot (e.g. `--as-of 2024-06-30`, little history). Restore the normal dataset afterwards.
4. **Prove each new test catches what it is for.** Run it where it should fail, e.g. against the upstream model or with a lowered threshold, confirm it fails, then revert the temporary change.
5. **For incremental models**, load day by day and compare with a full rebuild: row count and checksum must match.
6. **Report** what was checked and every problem found, including ones already fixed.

## Layers

| Layer | Folder | Materialisation | Purpose |
|---|---|---|---|
| Sources | `models/staging/billing/_billing__sources.yml` | n/a | Raw CSVs in `data/raw/`, read directly by dbt-duckdb |
| Staging | `models/staging/billing/` | view; incremental where the work is heavy (`stg_billing__payments`) | One model per source table: rename, cast, clean. No joins, no business logic. |
| Intermediate | `models/intermediate/` | view | Joins and reshaping that more than one mart needs, or that would make a mart hard to read |
| Marts | `models/marts/` | table | Facts and dimensions for analysis |

Staging may remove re-delivered duplicate rows but must not change the table's grain. Choosing a payment's latest status changes the grain from status change to payment, so it belongs in intermediate or the mart.

## Naming

- Staging: `stg_billing__<entity>` (plural entity, e.g. `stg_billing__payments`). Intermediate: `int_<entity>__<verb>` (e.g. `int_payments__latest_status`). Marts: `fct_<event>` and `dim_<entity>`.
- YAML per folder: `_billing__sources.yml`, `_billing__models.yml`, `_marts__models.yml`.
- Columns are snake_case:
  - keys: `<entity>_id`, using the source's own natural ID
  - timestamps: `<event>_at`, in UTC
  - dates: `<event>_date`
  - booleans: `is_` or `has_` prefix
  - money: integer pence with a `_pence` suffix
  - other quantities carry their unit, e.g. `consumption_kwh` or `unit_rate_p_per_kwh`

## Performance at scale

The project runs on a laptop in DuckDB, but it models a large supplier's billing and payments: assume billions of payment rows and millions of accounts, on a warehouse such as Databricks. Performance at scale is an important consideration in every design.

- When proposing a design, say how it behaves at production scale. If a choice only works because the data is small, flag it, and say what you would do at scale.
- Do expensive work once and store the result. Don't repeat heavy transforms (type conversion, deduplication, window functions over full history) in views that many models read. Large, append-only facts should be incremental.
- Keep window functions and deduplication bounded. At scale, process only new rows plus a lookback window wide enough for late-arriving data.
- Filter early, and select only the columns you need after the import CTEs. Columnar engines skip unread columns, but not after a `SELECT *` has been carried through every CTE.
- Join on integer or date keys where possible, and never introduce a join that can fan out.
- Note the partitioning or clustering a large table would need, for example by date and `account_id`, even where DuckDB doesn't need it.
- Don't hash a surrogate key just to give a uniqueness test one column. Test the compound key with `dbt_utils.unique_combination_of_columns`, and add a key only when something joins to it.
- Known shortcuts at this size: sources read as text and most staging built as views, both of which re-run on every read; full daily snapshot extracts instead of change data capture (CDC); and tests that scan whole tables, which at scale would be limited to recent data with a `where` filter on `_loaded_at`.

## Money

All money in staging and the marts is **integer pence**, suffixed `_pence`. Sources are read as text (`all_varchar`), so convert raw payments with `CAST(CAST(amount_gbp AS DECIMAL(12, 2)) * 100 AS BIGINT)` in staging. Never use DOUBLE for money. Rates (`unit_rate_p_per_kwh`, `standing_charge_p_per_day`) are prices, not amounts: keep them `DECIMAL(8, 2)`, and round to whole pence once per bill line. Divide by 100 only for presentation.

## Keys

Use the source's natural keys (`account_id`, `bill_id`, `tariff_code`, `payment_id`) as fact and dimension keys. Build a key with `dbt_utils.generate_surrogate_key` only where no single source ID identifies a row (e.g. tariff code x region x valid_from).

## Testing (minimum for every model)

- The model's YAML description starts with its grain: `One row per <...>.`
- The primary key has `unique` and `not_null`, or `dbt_utils.unique_combination_of_columns` for a compound key.
- Facts have `relationships` tests to each dimension they reference.
- Any join that could fan out (for example, date-range joins to agreements or tariff rates) is covered by the fan-out test.
- Put tests in the folder's `_models.yml`. Singular tests go in `tests/`, and generic test macros in `tests/generic/`.

## SQL style

- Uppercase SQL keywords and functions (`SELECT`, `CAST`, `COALESCE`); lowercase identifiers. Four-space indents, trailing commas.
- Every model follows the same order:
  1. Import CTEs, one per `ref()` or `source()` and nothing else: `payments AS (SELECT * FROM {{ ref('stg_billing__payments') }})`.
  2. Logical CTEs, one transformation step each.
  3. A `final` CTE that lists its columns explicitly, grouped: keys, attributes, dates/timestamps, measures, metadata.
  4. `SELECT * FROM final` as the last line.
- Refer to other models with `ref()` and to raw tables with `source()`. Never hard-code table names.
- Date ranges are half-open: join with `x >= valid_from AND (x < valid_to OR valid_to IS NULL)`.
- Intermediate models are views by default. Make one a table only when it is slow or several marts reuse it.

## Data

- Generated data is not committed. `scripts/generate_data.py` rebuilds the same data for the same `--seed` and `--as-of`, and its docstring documents conventions and deliberate data-quality issues.
- When changing the generator, keep the as-of/since property: simulate everything to `--horizon`, then cut. Data as of one day must never change when the script runs for a later day.

## Git

Work on a feature branch, one branch and PR per stage. Commit or push only when asked. The GitHub CLI isn't installed, so give the user the PR link and a description to paste.
