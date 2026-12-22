-- Known gaps in the source, measured on every run so a change is visible.
{% set checks = [
  ('PO date missing on direct orders', 'not is_from_rdc', 'po_date is null'),
  ('PO date after scheduled delivery', 'po_date is not null', 'po_date > scheduled_date'),
  ('Shipment mode not recorded', 'true', "shipment_mode = 'Not recorded'"),
  ('Freight shared across shipment', 'true', "freight_basis = 'Shared across shipment'"),
  ('Freight cost unknown', 'true', 'freight_usd is null'),
  ('Weight not on line', 'true', 'weight_kg_reported is null'),
  ('Insurance missing', 'true', 'insurance_usd is null'),
  ('Placeholder price under $0.50', 'true', 'pack_price_usd < 0.5'),
  ('Line value differs from price x quantity', 'true',
   'abs(pack_price_usd * quantity_packs - line_value_usd) > greatest(1, 0.01 * line_value_usd)'),
] %}
{% for name, scope, rule in checks %}
select
    '{{ name }}'                                   as check_name,
    count(*)                                       as lines_in_scope,
    count(*) filter (where {{ rule }})             as lines_affected,
    count(*) filter (where {{ rule }}) / count(*)  as affected_pct
from {{ ref('fct_shipment_lines') }}
where {{ scope }}
{% if not loop.last %}union all{% endif %}
{% endfor %}
