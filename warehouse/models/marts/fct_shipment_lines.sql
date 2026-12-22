{{ config(
    materialized='incremental',
    incremental_strategy='delete+insert',
    unique_key='line_id',
    on_schema_change='fail'
) }}

-- Grain: one row per shipment line. The table every report and model starts from.
--
-- Incremental runs rewrite more than the rows that arrived, because one line can change its neighbours:
--   * freight is shared across a shipment, so every line in that shipment is redone
--   * a price feeds later benchmarks, so every line for that item, brand and channel is redone
-- Both the old and the new version of a corrected row count, in case it moved between groups.
{% if is_incremental() %}
with changed as (
    select line_id
    from {{ ref('stg_shipment_lines') }}
    where loaded_at > (select coalesce(max(loaded_at), timestamp '1900-01-01') from {{ this }})
),

price_groups as (
    select md5(item_description) as item_key, brand, fulfill_via
    from {{ ref('stg_shipment_lines') }} where line_id in (select line_id from changed)
    union
    select item_key, brand, fulfill_via
    from {{ this }} where line_id in (select line_id from changed)
),

shipments as (
    select anchor_line_id
    from {{ ref('int_freight_allocated') }} where line_id in (select line_id from changed)
    union
    select anchor_line_id
    from {{ this }} where line_id in (select line_id from changed)
),

affected as (
    select s.line_id
    from {{ ref('stg_shipment_lines') }} s
    join price_groups g
        on md5(s.item_description) = g.item_key and s.brand = g.brand and s.fulfill_via = g.fulfill_via
    union
    select line_id
    from {{ ref('int_freight_allocated') }} where anchor_line_id in (select anchor_line_id from shipments)
)
{% endif %}

select
    s.line_id,
    f.anchor_line_id,
    s.loaded_at,
    s.order_number,
    s.shipment_number,
    s.project_code,
    md5(s.vendor_name)       as supplier_key,
    md5(s.item_description)  as item_key,
    s.brand,
    s.country,
    s.fulfill_via,
    s.is_from_rdc,
    s.inco_term,
    s.shipment_mode,
    s.manufacturing_site,
    s.is_first_line,
    s.quote_date,
    s.po_date,
    s.scheduled_date,
    s.delivered_date,
    date_diff('day', s.scheduled_date, s.delivered_date)   as days_late,
    s.delivered_date > s.scheduled_date                    as is_late,
    -- A few lines have order dates after the scheduled delivery. Those lead times are not usable.
    case when s.po_date <= s.scheduled_date
         then date_diff('day', s.po_date, s.scheduled_date) end as planned_lead_days,
    s.quantity_packs,
    s.pack_price_usd,
    s.line_value_usd,
    f.freight_usd,
    f.freight_basis,
    s.insurance_usd,
    s.weight_kg_reported,
    b.benchmark_price_usd,
    b.benchmark_lines,
    case when b.benchmark_lines >= 5
         then s.pack_price_usd / b.benchmark_price_usd - 1 end as price_vs_benchmark_pct,
    case when b.benchmark_lines >= 5
         then greatest(s.pack_price_usd - b.benchmark_price_usd, 0) * s.quantity_packs end
                                                           as above_benchmark_usd,
    case
        when b.benchmark_lines < 5 or b.benchmark_lines is null then null
        when s.pack_price_usd <= b.benchmark_price_usd * 1.02 then 'At or below benchmark'
        when b.country_benchmark_lines >= 3
             and s.pack_price_usd <= b.country_benchmark_usd * 1.02 then 'Usual price for this country'
        when b.country_benchmark_lines >= 3 then 'Above what this country usually pays'
        else 'Too little country history'
    end                                                    as price_gap_type
from {{ ref('stg_shipment_lines') }} s
left join {{ ref('int_freight_allocated') }} f using (line_id)
left join {{ ref('int_price_benchmark') }} b using (line_id)
{% if is_incremental() %}
where s.line_id in (select line_id from affected)
{% endif %}
