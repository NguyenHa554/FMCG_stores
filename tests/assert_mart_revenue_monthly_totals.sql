select
    SalesMonth
from {{ ref('mart_revenue') }}
group by SalesMonth
having
    -- Each category and the monthly total are rounded separately to four decimals.
    abs(sum(category_revenue) - max(monthly_revenue)) > (count(*) + 1) * 0.00005 + 0.000001
    or min(monthly_revenue) <> max(monthly_revenue)
    or abs(sum(category_quantity) - max(monthly_quantity)) > 0.0001
    or min(monthly_quantity) <> max(monthly_quantity)
    or sum(category_transactions) <> max(monthly_transactions)
    or min(monthly_transactions) <> max(monthly_transactions)
