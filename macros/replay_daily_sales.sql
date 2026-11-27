{% macro replay_daily_sales(start_date, end_date) %}
    {% set start_day = modules.datetime.date.fromisoformat(start_date) %}
    {% set end_day = modules.datetime.date.fromisoformat(end_date) %}
    {% if start_day > end_day %}
        {{ exceptions.raise_compiler_error('start_date must be on or before end_date') }}
    {% endif %}
    {% set stop_day = end_day + modules.datetime.timedelta(days=1) %}
    {% set metrics = ref('int_sales_metrics') %}
    {% set daily = ref('int_sales_daily') %}

    {% do run_query('begin transaction') %}

    {% set range_check %}
        select cast(min(SalesDate) as date), cast(max(SalesDate) as date),
               count(*) filter (
                   where SalesDate >= date '{{ start_day }}'
                     and SalesDate < date '{{ stop_day }}'
               )
        from {{ metrics }}
    {% endset %}
    {% set bounds = run_query(range_check).rows[0] %}
    {% if bounds[0] is none or start_day < bounds[0] or end_day > bounds[1] %}
        {{ exceptions.raise_compiler_error('Replay dates must be within the published sales range') }}
    {% endif %}

    {% set stage %}
        create temporary table replay_daily_result as
        {{ daily_sales(metrics, start_day, stop_day) }}
    {% endset %}
    {% do run_query(stage) %}
    {% set count_check = run_query('select coalesce(sum(total_transactions), 0) from replay_daily_result') %}
    {% if count_check.rows[0][0] != bounds[2] %}
        {{ exceptions.raise_compiler_error('Daily replay transaction count does not match source') }}
    {% endif %}

    {% set delete_range %}
        delete from {{ daily }}
        where SalesDay >= date '{{ start_day }}' and SalesDay < date '{{ stop_day }}'
    {% endset %}
    {% do run_query(delete_range) %}
    {% set insert_result %}
        insert into {{ daily }} (SalesDay, total_transactions, total_quantity, total_revenue, total_customers)
        select SalesDay, total_transactions, total_quantity, total_revenue, total_customers
        from replay_daily_result
    {% endset %}
    {% do run_query(insert_result) %}
    {% do run_query('commit') %}
    {{ log('Replayed ' ~ bounds[2] ~ ' transactions from ' ~ start_day ~ ' through ' ~ end_day, info=true) }}
{% endmacro %}
