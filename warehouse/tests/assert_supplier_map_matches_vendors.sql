{{ config(severity='warn') }}
-- Names in the parent map that no shipment uses. Either a typo, or a supplier whose first order has not arrived
-- yet, so this warns instead of stopping the run. The test suite is strict about it on the published data.
select m.vendor_name
from {{ ref('supplier_parent_map') }} m
left join {{ ref('dim_supplier') }} d using (vendor_name)
where d.vendor_name is null
