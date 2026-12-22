-- Control total: spend and row count in the fact table must equal the source file to the cent.
with src as (
    select count(*) n, sum(cast(line_item_value as decimal(18, 2))) v from {{ source('raw', 'scms_delivery_history') }}
),
fct as (select count(*) n, sum(line_value_usd) v from {{ ref('fct_shipment_lines') }})
select * from src, fct where src.n <> fct.n or src.v <> fct.v
