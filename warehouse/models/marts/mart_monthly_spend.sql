with months as (
    select distinct month_start from {{ ref('dim_date') }}
),

spend as (
    select
        cast(date_trunc('month', scheduled_date) as date) as month_start,
        count(*)                                          as lines,
        sum(line_value_usd)                               as spend_usd,
        sum(freight_usd)                                  as freight_usd,
        -- Freight ratio uses only lines whose freight is known.
        sum(case when freight_usd is not null then line_value_usd end) as spend_with_freight_usd,
        avg(is_late::int)                                 as late_rate
    from {{ ref('fct_shipment_lines') }}
    group by 1
)

select
    m.month_start,
    coalesce(s.lines, 0)                          as lines,
    coalesce(s.spend_usd, 0)                      as spend_usd,
    coalesce(s.freight_usd, 0)                    as freight_usd,
    s.freight_usd / nullif(s.spend_with_freight_usd, 0) as freight_pct_of_spend,
    s.late_rate,
    b.brent_usd_per_bbl,
    m.month_start <= date '{{ var("last_complete_month") }}'            as is_complete
from months m
left join spend s using (month_start)
left join {{ ref('stg_brent_monthly') }} b using (month_start)
where m.month_start >= date '2006-05-01'
