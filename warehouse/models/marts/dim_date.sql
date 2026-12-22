select
    cast(d as date)                              as date_day,
    cast(date_trunc('month', d) as date)         as month_start,
    year(d)                                      as year,
    quarter(d)                                   as quarter,
    month(d)                                     as month_number,
    strftime(d, '%b %Y')                         as month_label
from generate_series(
    date '2006-01-01',
    -- Whole years, extended automatically when newer shipments arrive.
    (select date_trunc('year', max(scheduled_date)) + interval 1 year - interval 1 day
     from {{ ref('stg_shipment_lines') }}),
    interval 1 day
) as t(d)
