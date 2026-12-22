-- Direct suppliers only. Lines shipped from the regional distribution centers name no outside vendor.
with base as (
    select d.supplier_parent, f.*
    from {{ ref('fct_shipment_lines') }} f
    join {{ ref('dim_supplier') }} d using (supplier_key)
    where not d.is_internal
),

agg as (
    select
        supplier_parent,
        count(*)                                                    as lines,
        count(distinct country)                                     as countries,
        sum(line_value_usd)                                         as spend_usd,
        avg(is_late::int)                                           as late_rate,
        avg(case when is_late then days_late end)                   as avg_days_late_when_late,
        median(planned_lead_days)                                   as median_lead_days,
        sum(above_benchmark_usd)                                    as above_benchmark_usd,
        sum(case when price_vs_benchmark_pct is not null then line_value_usd end)
                                                                    as benchmarked_spend_usd,
        min(scheduled_date)                                         as first_delivery,
        max(scheduled_date)                                         as last_delivery
    from base
    group by supplier_parent
)

select
    *,
    spend_usd / sum(spend_usd) over ()                              as spend_share,
    above_benchmark_usd / nullif(benchmarked_spend_usd, 0)          as above_benchmark_pct,
    lines >= 30                                                     as has_enough_history,
    case
        when lines < 30 then 'Not enough history'
        when late_rate >= 0.10 then 'Act: late deliveries'
        when above_benchmark_usd / nullif(benchmarked_spend_usd, 0) >= 0.05 then 'Act: price'
        else 'On track'
    end                                                             as status
from agg
