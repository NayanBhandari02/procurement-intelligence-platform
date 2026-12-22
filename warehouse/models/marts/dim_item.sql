select
    md5(item_description)      as item_key,
    item_description,
    min(product_group)         as product_group,
    min(sub_classification)    as sub_classification,
    min(molecule_or_test)      as molecule_or_test,
    min(dosage_form)           as dosage_form,
    min(units_per_pack)        as units_per_pack
from {{ ref('stg_shipment_lines') }}
group by item_description
