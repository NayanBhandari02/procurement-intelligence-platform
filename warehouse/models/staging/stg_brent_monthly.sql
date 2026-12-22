select
    cast(date_trunc('month', cast(date as date)) as date) as month_start,
    cast(price as double)                                 as brent_usd_per_bbl
from {{ source('raw', 'brent_monthly') }}
