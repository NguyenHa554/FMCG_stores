{% macro generate_schema_name(custom_schema_name, node) -%}
    {# Each warehouse file has fixed schema names for its model layers. #}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
