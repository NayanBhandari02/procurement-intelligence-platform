-- Compare each price with the median paid for the same item and brand, through the same channel, over the year
-- before. Only earlier dates count, so the benchmark is one a buyer could have known at the time.
-- The country version of the same figure separates a fixed country price tier from a one-off high price.
with priced as (
    select line_id, item_description, brand, fulfill_via, country, scheduled_date, pack_price_usd
    from {{ ref('stg_shipment_lines') }}
    -- Prices under $0.50 a pack are placeholders on samples and test shipments.
    where pack_price_usd >= 0.5
)

select
    line_id,
    median(pack_price_usd) over all_countries as benchmark_price_usd,
    count(*) over all_countries               as benchmark_lines,
    median(pack_price_usd) over same_country  as country_benchmark_usd,
    count(*) over same_country                as country_benchmark_lines
from priced
window
    all_countries as (
        partition by item_description, brand, fulfill_via
        order by scheduled_date
        range between interval 365 days preceding and interval 1 day preceding
    ),
    same_country as (
        partition by item_description, brand, fulfill_via, country
        order by scheduled_date
        range between interval 365 days preceding and interval 1 day preceding
    )
