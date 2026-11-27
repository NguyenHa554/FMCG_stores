{{ config(materialized='table') }}

{{ daily_sales(ref('int_sales_metrics')) }}
