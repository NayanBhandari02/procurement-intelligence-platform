with vendors as (
    select distinct vendor_name, is_from_rdc from {{ ref('stg_shipment_lines') }}
)

select
    md5(v.vendor_name)                          as supplier_key,
    v.vendor_name,
    coalesce(m.supplier_parent, v.vendor_name)  as supplier_parent,
    v.is_from_rdc                               as is_internal
from vendors v
left join {{ ref('supplier_parent_map') }} m using (vendor_name)
