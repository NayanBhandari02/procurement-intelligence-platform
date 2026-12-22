-- Where paying the trailing benchmark would have cost less. This is an upper bound on savings, not a forecast:
-- some of the gap will have good reasons (rush orders, small lots, freight included in the price).
select
    i.item_description,
    i.product_group,
    f.brand,
    f.fulfill_via,
    f.price_gap_type,
    count(*)                                         as lines_above_benchmark,
    sum(f.line_value_usd)                            as spend_usd,
    sum(f.above_benchmark_usd)                       as opportunity_usd,
    sum(f.above_benchmark_usd) / sum(f.line_value_usd) as opportunity_pct,
    max(f.scheduled_date)                            as latest_line
from {{ ref('fct_shipment_lines') }} f
join {{ ref('dim_item') }} i using (item_key)
-- Small differences are rounding and exchange-rate noise.
where f.price_vs_benchmark_pct > 0.02
group by all
