-- About a quarter of lines carry no freight figure of their own; the cell points at another line on the same
-- shipment that holds the total. Reading those as zero (or dropping them) misstates freight per line, so the
-- total is shared across the group in proportion to line value.
with lines as (
    select
        line_id,
        line_value_usd,
        freight_usd_reported,
        freight_raw,
        coalesce(freight_reference_line_id, line_id) as anchor_line_id
    from {{ ref('stg_shipment_lines') }}
),

grouped as (
    select
        *,
        sum(freight_usd_reported) over (partition by anchor_line_id) as group_freight_usd,
        sum(line_value_usd)       over (partition by anchor_line_id) as group_value_usd,
        count(*)                  over (partition by anchor_line_id) as group_lines,
        max(case when line_id = anchor_line_id then freight_raw end) over (partition by anchor_line_id)
            as anchor_freight_raw
    from lines
)

select
    line_id,
    anchor_line_id,
    group_lines,
    case
        when group_freight_usd is null then null
        when group_value_usd > 0 then group_freight_usd * line_value_usd / group_value_usd
        else group_freight_usd / group_lines
    end as freight_usd,
    case
        when anchor_freight_raw = 'Freight Included in Commodity Cost' then 'Included in price'
        when anchor_freight_raw = 'Invoiced Separately' then 'Invoiced separately'
        when group_lines > 1 then 'Shared across shipment'
        else 'Reported on line'
    end as freight_basis
from grouped
