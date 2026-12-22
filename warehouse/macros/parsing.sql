{# Source dates come in two layouts (2-Jun-06 and 6/2/06) mixed with text such as "Date Not Captured". #}
{% macro parse_date(col) -%}
    cast(coalesce(try_strptime({{ col }}, '%d-%b-%y'), try_strptime({{ col }}, '%m/%d/%y')) as date)
{%- endmacro %}

{% macro clean_text(col) -%}
    nullif(trim(regexp_replace({{ col }}, '\s+', ' ', 'g')), '')
{%- endmacro %}

{# Freight and weight cells can point at another row: "See ASN-93 (ID#:1281)" -> 1281 #}
{% macro referenced_line_id(col) -%}
    try_cast(nullif(regexp_extract({{ col }}, 'ID#:(\d+)', 1), '') as integer)
{%- endmacro %}
