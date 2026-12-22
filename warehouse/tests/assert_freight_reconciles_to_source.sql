-- Control total: sharing freight across lines must not create or lose money.
with src as (select sum(freight_usd_reported) v from {{ ref('stg_shipment_lines') }}),
fct as (select sum(freight_usd) v from {{ ref('fct_shipment_lines') }})
select * from src, fct where abs(src.v - fct.v) > 0.01
