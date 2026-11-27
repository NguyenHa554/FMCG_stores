# Sales of FMCG Stores - Business Analytics Project

## Project Overview

This project analyzes a relational FMCG grocery sales dataset and turns it into SQL summary tables and Power BI dashboards for management reporting.

The dataset contains transactional sales records, products, product categories, customers, employees, cities, and countries. The main business goal is to understand revenue performance, product portfolio efficiency, customer behavior, salesperson performance, and geographic market contribution.

## Dataset Structure

Source files are stored in `Dataset/`.

| Table | Purpose |
|---|---|
| `sales` | Main transaction table |
| `products` | Product details, price, category, class |
| `categories` | Product category names |
| `customers` | Customer profile and city |
| `employees` | Salesperson profile |
| `cities` | City and country relationship |
| `countries` | Country information |

Main relationship flow:

```text
sales.ProductID      -> products.ProductID
products.CategoryID  -> categories.CategoryID
sales.CustomerID     -> customers.CustomerID
customers.CityID     -> cities.CityID
cities.CountryID     -> countries.CountryID
sales.SalesPersonID  -> employees.EmployeeID
```

## Important Data Notes

- `sales.TotalPrice` is not reliable because the raw value is `0` for the sales records.
- Actual revenue is calculated as:

```sql
Quantity * Price * (1 - Discount)
```

- Some sales records have missing `SalesDate`, so time-based analysis uses only rows where `SalesDate IS NOT NULL`.
- May 2018 is a partial month because the dataset only includes sales up to `2018-05-09`.
- Geographic analysis is mainly city/region based because all mapped sales are in the United States.
- US region mapping is approximate because the dataset contains `CityName` but does not contain `State`.

## dbt + DuckDB Warehouse

The transformation warehouse is **dbt on DuckDB** (migrated from MySQL). All summary tables are dbt models materialized into a single local file, `fmcg.duckdb`:

```text
Dataset/*.csv  --scripts/load_raw.py-->  fmcg.duckdb (raw schema)
                                              |
             dbt schemas: staging (views) -> intermediate (views/tables) -> marts (5 tables)
```

The dbt build creates the warehouse models and runs their data tests.

### Setup

```bash
py -3.12 -m venv .venv-duckdb
.venv-duckdb/Scripts/pip install -r requirements.txt
```

Copy `profiles.yml.example` to `~/.dbt/profiles.yml`. The profile is
`fmcg_sales` / target `duckdb_dev` and points at `fmcg.duckdb` in the project
root by default. Set `FMCG_DB_PATH` to use a different database path.

### Run

```bash
# 1. Load raw CSVs into fmcg.duckdb (idempotent, ~4s for 6.8M rows)
.venv-duckdb/Scripts/python scripts/load_raw.py

# 2. Build all models + tests
.venv-duckdb/Scripts/dbt build

# 3. Or rebuild the five marts and their upstream models
.venv-duckdb/Scripts/dbt run --select +path:models/marts
.venv-duckdb/Scripts/dbt test
```

Notes:

- The `raw` schema holds the source tables, such as `raw.sales`.
- `staging` holds source-facing views such as `staging.stg_sales`.
- `intermediate` holds joins, calculations, and reusable aggregates such as
  `intermediate.int_sales_daily`.
- `marts` holds the five tables published for Power BI, such as
  `marts.mart_revenue`.
- DuckDB allows one writer at a time: don't run two `dbt build`s concurrently, and avoid refreshing Power BI while building.
- `fmcg.duckdb` / `*.duckdb.wal` are gitignored; rebuild them any time with the two commands above.
- To migrate an existing `fmcg.duckdb`, run `dbt build` against that file. Then
  refresh the database navigator and select the five Power BI tables under
  `marts`. dbt leaves existing relations in `main` when a model moves.
- The legacy manual pipeline in `sql/` and the MySQL server are kept for reference/rollback only (see tag `mysql-baseline`).

### Daily sales time series

The seven CSV files form one historical source snapshot. `sales.csv` provides
the transaction timestamp in `SalesDate`. The other six files provide product,
category, customer, employee, city, and country attributes through the existing
staging and dimension models.

`intermediate.int_sales_daily` has one row per calendar day with dated sales.
It contains transaction count (one row per `SalesID`), units sold, corrected
revenue, and distinct customers. A missing `SalesDate` stays in the transaction
model and is excluded from daily metrics. Days without recorded sales are
absent. For a customer count across multiple days, count distinct customers
from the transaction model over that date range.

```sql
select SalesDay, total_transactions, total_quantity, total_revenue, total_customers
from intermediate.int_sales_daily
order by SalesDay;
```

### Run the Airflow DAGs locally

Start Docker Desktop in Linux container mode, then run this from the project root.

```powershell
docker compose -f airflow/compose.yaml up --build -d
```

Open the local Airflow UI at `http://localhost:8080`. This Compose configuration
grants admin access on the loopback-only UI for local development.

1. Unpause and trigger `fmcg_build_warehouse`. It loads the seven files in
   `Dataset/`, runs dbt and validates the resulting warehouse before publishing
   `airflow/warehouse/fmcg.duckdb`. Check the `load_raw` task log for source file
   errors. Point the DuckDB connection used by Power BI at the published file.
2. Unpause and trigger `fmcg_replay_daily_sales`. Supply inclusive ISO dates in
   `start_date` and `end_date`, such as `2018-01-01` and `2018-01-03`. Use the
   same date twice for a single day. Replay replaces the selected rows in
   `intermediate.int_sales_daily` in one transaction. Run the build DAG when new CSVs
   need to refresh all five Power BI marts.

The `duckdb_writer` Airflow pool serializes access to the published file. End
external write sessions and pause Power BI refreshes during publication or replay
if file locks interfere. Logs and retryable build files are stored by DAG run
under `airflow/warehouse/`. Remove old run directories once no task needs to
retry them.

To try the DAGs with the small fixture and an independent warehouse, run the
following in a fresh PowerShell session. Fixture dates span
`2018-01-05` through `2018-03-01`.

```powershell
$env:FMCG_DATASET_DIR = '../ci/fixtures'
$env:FMCG_WAREHOUSE_DIR = './warehouse/fixture'
$env:AIRFLOW_PORT = '18082'
docker compose -p fmcg-airflow-smoke -f airflow/compose.yaml up --build -d
```

Open `http://localhost:18082` for the fixture stack. Its DuckDB file is
`airflow/warehouse/fixture/fmcg.duckdb`.

## CI/CD with GitHub Actions

The workflow in `.github/workflows/ci-cd.yml` has three stages:

1. Every pull request and push to `main` runs two parallel jobs with
   `ci/fixtures/`. **Validate dbt project** builds the warehouse, validates
   fixture metrics, tests replay twice on a temporary warehouse copy, and
   generates dbt documentation. **Airflow smoke test** runs both DAGs through
   Docker Compose and checks the published fixture after each run. Both jobs
   use synthetic data and run without repository secrets.
2. After **Validate dbt project** succeeds on `main`, the enabled release job
   downloads the full CSV dataset, verifies its
   SHA-256 checksum, builds a fresh DuckDB warehouse, and uploads the database
   with build metadata as a seven-day workflow artifact.
3. The same successful release publishes the generated dbt documentation to
   GitHub Pages. A failed release does not replace the currently published site.

The release uses the shared Google Drive ZIP and its pinned SHA-256 in the
workflow by default. Set the Actions repository variable
`FMCG_RELEASE_ENABLED` to `true` to enable releases on `main`. In
**Settings → Pages**, select **GitHub Actions** as the Pages source.

To use a different archive, set the Actions repository secret
`FMCG_DATASET_URL` to its direct HTTPS download URL and the repository variable
`FMCG_DATASET_SHA256` to that archive's checksum. On Windows, compute it with
`Get-FileHash dataset.zip -Algorithm SHA256`. The ZIP must contain
`sales.csv`, `products.csv`, `categories.csv`, `customers.csv`, `cities.csv`,
`countries.csv`, and `employees.csv` at its root.

The release can also be rerun manually from the Actions tab on `main`. Because
this repository is public, users with repository read access can download its
workflow artifacts. Only enable the release after confirming that distributing
the resulting warehouse is permitted.

For branch protection, require the `CI/CD / Validate dbt project` status check
before merging into `main`. To reproduce the validation locally in PowerShell:

```powershell
. .venv-duckdb/Scripts/Activate.ps1
$env:FMCG_DB_PATH = "$PWD/fmcg-ci.duckdb"
python scripts/load_raw.py --csv-dir ci/fixtures
dbt build --profiles-dir ci
python scripts/assert_ci_results.py --db-path $env:FMCG_DB_PATH
python scripts/validate_warehouse.py --db-path $env:FMCG_DB_PATH
python scripts/assert_ci_replay.py --db-path $env:FMCG_DB_PATH
dbt docs generate --profiles-dir ci --static
```

## SQL Summary Pipeline (legacy, MySQL)

> Superseded by the dbt + DuckDB pipeline above; kept for reference.

The project uses summary tables instead of querying the full sales table directly in Power BI. This improves performance and avoids timeout issues on the 6.7M+ row sales table.

Recommended script order:

```text
sql/01.monthly_revenue.sql
sql/01.revenue_change.sql
sql/02.create_montly_category_revenue_sumary.sql
sql/02.monthly_category_contribution_summary.sql

sql/2.1.Sales_products_agg.sql
sql/2.2.Product_perfomance_summary.sql
sql/2.3.Product class sumary.sql

sql/3.1.customer_behavior_summary.sql
sql/3.2.customer_repeat_summary.sql
sql/3.3.customer_segment_summary.sql

sql/4.1.salesperson_monthly_summary.sql
sql/4.2.salesperson_performance_summary.sql

sql/5.1.geographic_revenue_summary.sql
sql/5.2.geographic_region_summary.sql
```

## Dashboard Pages

Power BI dashboards are stored in `dashboards/`.

| Dashboard | Power BI table | Business focus |
|---|---|---|
| `revenue change.pbix` | `marts.mart_revenue` | Revenue trend and category contribution |
| `Product Allocation and Classification.pbix` | `marts.mart_product` | Product ranking, product class, and quantity vs revenue |
| `Customer_behavior.pbix` | `marts.mart_customer` | Customer segmentation, repeat customers, AOV, basket size |
| `Salepersons summary.pbix` | `marts.mart_salesperson` | Salesperson revenue, transactions, and monthly trend |
| `Geographic_summary.pbix` | `marts.mart_geography` | City, region, and market concentration analysis |

Dashboard screenshots are available in `dashboards/screenshots/`.

### Power BI measures

Create measures from the additive columns instead of summing stored ratio or
monthly-total columns. Suggested DAX measures are:

```DAX
-- mart_revenue
Revenue = SUM(mart_revenue[category_revenue])
Revenue Growth % = MAX(mart_revenue[growth_rate_pct])
Category Contribution % =
    DIVIDE(
        [Revenue],
        CALCULATE([Revenue], REMOVEFILTERS(mart_revenue[CategoryName]))
    )

-- mart_product
Product Revenue = SUM(mart_product[total_revenue])
Product Revenue per Unit =
    DIVIDE([Product Revenue], SUM(mart_product[total_quantity]))

-- mart_customer
Customer Count = DISTINCTCOUNT(mart_customer[CustomerID])
Customer Revenue = SUM(mart_customer[total_revenue])
Customer AOV =
    DIVIDE([Customer Revenue], SUM(mart_customer[total_transactions]))
Customer Share % =
    DIVIDE(
        [Customer Count],
        CALCULATE(
            [Customer Count],
            REMOVEFILTERS(mart_customer[customer_segment])
        )
    )
Customer Revenue Share % =
    DIVIDE(
        [Customer Revenue],
        CALCULATE(
            [Customer Revenue],
            REMOVEFILTERS(mart_customer[customer_segment])
        )
    )

-- mart_salesperson
Salesperson Revenue = SUM(mart_salesperson[total_revenue])
Salesperson Average Revenue per Transaction =
    DIVIDE(
        [Salesperson Revenue],
        SUM(mart_salesperson[total_transactions])
    )

-- mart_geography
Geographic Revenue = SUM(mart_geography[total_revenue])
Geographic Revenue per Customer =
    DIVIDE([Geographic Revenue], SUM(mart_geography[total_customers]))
Geographic Revenue Share % =
    DIVIDE(
        [Geographic Revenue],
        CALCULATE(
            [Geographic Revenue],
            REMOVEFILTERS(mart_geography[USRegion])
        )
    )
Top 3 City Revenue =
    VAR TopCities =
        TOPN(
            3,
            ALLSELECTED(mart_geography[CityID]),
            CALCULATE([Geographic Revenue]),
            DESC
        )
    RETURN
        CALCULATE([Geographic Revenue], KEEPFILTERS(TopCities))
Top 3 City Revenue % =
    DIVIDE([Top 3 City Revenue], [Geographic Revenue])
```

`monthly_revenue`, `monthly_quantity`, and `monthly_transactions` repeat on
each category row in `mart_revenue`. Use `MAX` when displaying one of those
stored monthly totals, or sum the corresponding category columns. Use
`is_partial_month` to exclude or label the final incomplete month.

The top-three city measures respect report slicers through `ALLSELECTED`, so a
country or region selection recalculates the ranking inside that selection.

### Migrating dashboards to DuckDB

Use a DuckDB warehouse built with the schema layout above for the Power BI connection.

1. Install the DuckDB ODBC driver (Windows x64) from `github.com/duckdb/duckdb-odbc` releases.
2. Create a System DSN (ODBC Data Sources (64-bit)) named e.g. `FMCG DuckDB`, pointing at the project's `fmcg.duckdb`.
3. In each PBIX, replace the MySQL source in Power Query using `Get Data -> ODBC -> FMCG DuckDB`, then map the dashboard to its `marts.mart_*` table listed above.
4. Caveat: DuckDB is single-writer. Close/finish dashboard refreshes before running `dbt build`, or export marts to Parquet and point Power BI at the files instead.

## Business Insights

### 1. Revenue Performance Over Time

Revenue is stable across the complete months from January to April 2018, with March being the strongest month. February declines compared with January, then March recovers, while April shows a smaller decrease.

May 2018 should not be interpreted as a true business decline because it only contains partial data up to `2018-05-09`. Trend conclusions should focus mainly on January to April.

Category contribution over time shows which product groups drive monthly revenue. A 100% stacked column chart is the best visual for this mission because it compares each category's share across months.

### 2. Product Allocation and Classification

Product performance is analyzed using product-level revenue, quantity, transaction count, average discount, and revenue per unit.

Top products by revenue identify the main revenue drivers that should be prioritized in inventory planning. Bottom products highlight items that may need promotion, pricing review, or lower stocking priority.

Quantity vs revenue analysis is more useful when combined with `revenue_per_unit`, because many products have similar quantity ranges. This helps separate high-demand low-value products from high-value products.

Product `Class` has a measurable effect on portfolio performance. Revenue, quantity, average revenue per product, and revenue per unit should be compared together rather than relying on total revenue alone.

### 3. Customer Behavior and Segmentation

Customer segmentation is based on two key metrics:

```text
Average Order Value (AOV)
Purchase Frequency
```

The four customer segments are:

| Segment | Meaning |
|---|---|
| VIP Customers | High AOV and high purchase frequency |
| Premium Occasional Customers | High AOV but lower purchase frequency |
| Loyal Low-Value Customers | Lower AOV but high purchase frequency |
| Regular Customers | Lower AOV and lower purchase frequency |

VIP customers are the most valuable CRM target because they contribute a larger share of revenue than their customer count share.

All customers in the dataset are repeat customers, so one-time buyer analysis is limited. Basket size is interpreted as average quantity per transaction, not a true multi-product basket, because `TransactionNumber` behaves like a row-level transaction identifier.

### 4. Salesperson Performance

Salesperson revenue is relatively balanced, so ranking employees only by revenue does not show the full performance picture.

A better evaluation combines:

```text
Total revenue
Total transactions
Average revenue per transaction
Monthly consistency
```

Top performers are the employees with high revenue and high transaction volume. If revenue differences are small, salesperson segmentation should also consider transaction volume and average revenue per transaction to distinguish high-volume operators from high-value sellers.

The monthly trend table contains about 115 rows because it stores one row per salesperson per month:

```text
23 salespeople x 5 sales months = 115 rows
```

### 5. Geographic Revenue Analysis

All mapped sales belong to the United States, so country-level comparison is not meaningful. The analysis therefore focuses on cities and approximate US regions.

The main geographic comparisons are:

```text
Top cities by revenue
Top cities by quantity
Revenue by US region
Revenue per customer by region
Top 3 city revenue concentration
```

The top 3 city revenue concentration ratio measures how much revenue is generated by the three biggest cities:

```text
Top 3 city revenue / Total revenue
```

If this ratio is low, revenue is well distributed across many cities. If it is high, the market is concentrated and depends heavily on a few cities.

## Recommended Presentation Flow

1. Explain the data model and revenue correction.
2. Show overall revenue trend and category contribution.
3. Discuss product winners, weak products, and product class performance.
4. Explain customer segmentation and CRM implications.
5. Evaluate salesperson performance using revenue, transactions, and trend consistency.
6. End with geographic market concentration and regional strategy insights.

## Key Takeaway

The dataset supports a complete management analytics workflow. The strongest business value comes from using corrected revenue, summary tables for performance, and dashboards that connect each metric to a practical decision: inventory planning, CRM targeting, salesperson evaluation, and regional market prioritization.
