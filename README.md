# colossal-squid-billing-project
## Overview
This is a dbt project to demonstrate dbt, CI (GitHub Actions), and agentic AI skills.
#### Goals
1. Create a synthetic dataset using python
2. Create a model based on two fact tables and three dimensional tables. Stg first, then mart. 
3. Run dbt's built-in tests plus a custom test to check for fan-outs
4. Document the work, stating each fact table's grain, with an ERD made in DBML, dbdiagram.io
5. Tools are dbt Core and DuckDB
6. A GitHub Actions workflow that runs dbt build on each pull request. (stretch)
7. Airflow schedule for ingestion of new data into fact tables (stretch)