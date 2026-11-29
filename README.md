# colossal-squid-billing-project
## Overview
This is a dbt project to demonstrate dbt, CI (GitHub Actions), and agentic AI skills.

### Status
- **Done:** synthetic data generator, staging models, dimensions (date, customer, account, tariff), custom data quality test
- **In progress:** fact tables (`fct_bills`, `fct_payments`)
- **Next:** fan-out test, ERD, GitHub Actions CI

#### Goals
1. Create a synthetic dataset using python
2. Create a model based on two fact tables and three dimensional tables. Stg first, then mart. 
3. Run dbt's built-in tests plus a custom test to check for fan-outs
4. Document the work, stating each fact table's grain, with an ERD made in DBML, dbdiagram.io
5. Tools are dbt Core and DuckDB
6. A GitHub Actions workflow that runs dbt build on each pull request. (stretch)
7. Airflow schedule for ingestion of new data into fact tables (stretch)

## Running it locally
Needs Python 3.13. From the repo root, in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -r requirements.txt

python scripts/generate_data.py       # writes data/raw/*.csv, as of yesterday
dbt deps                              # installs dbt_utils
dbt build                             # builds models and runs tests in DuckDB (data/warehouse.duckdb)
```

The generated data isn't committed: the script produces the same data for the same `--seed` and `--as-of`. Run `python scripts/generate_data.py --help` for options.

`stg_billing__payments` is incremental: it only adds rows. If you regenerate data for an earlier `--as-of` date than the one you last built with, run `dbt build --full-refresh`. Otherwise payments after that date stay in the table.
