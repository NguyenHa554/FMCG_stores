{% macro daily_sales(metrics, start_day=none, stop_day=none) %}
select
    cast(SalesDate as date) as SalesDay,
    count(*) as total_transactions,
    sum(Quantity) as total_quantity,
    -- Sum in fixed point so parallel aggregation order cannot change rounding.
    cast(round(sum(cast(Revenue as decimal(38, 12))), 4) as double) as total_revenue,
    count(distinct CustomerID) as total_customers
from {{ metrics }}
where SalesDate is not null
{% if start_day is not none %}
    and SalesDate >= date '{{ start_day }}'
    and SalesDate < date '{{ stop_day }}'
{% endif %}
group by SalesDay
{% endmacro %}
