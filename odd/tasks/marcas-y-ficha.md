# Feature: marcas-y-ficha

Objective: three low-friction panel improvements for the next release (1.2.0): Google data in the lead card, one-click lead marks with a "hide contacted" filter, and a "new" chip since the last visit.
Branch: `develop` (private repo, ported to public later with the release). Delivery: ask-on-risk; forecast ~350 authored lines. Test runner: `uv run pytest -q`.

## Specs

- **S1 — Google data in the card.** "Mostrar los datos de Google en la ficha: ★ 4.3 (87 reseñas), horarios con "abierto ahora" y el resumen de reseñas". Rows appear only when the lead has the data (Overture leads show nothing new). The "Google Maps" link uses the stored `google_maps_uri` when present.
- **S2 — Mark leads with one click.** "Marcar leads con un clic: Contactado / Descartado, con una nota corta opcional, y un filtro "ocultar contactados" (activo por defecto)". User: "que el filtro por defecto de "ocultar contactados" se pueda quietar por si se quiere ver." Assumption: the filter also hides discarded leads; its label says so. A mark can be undone by clicking it again.
- **S3 — "New" chip.** "Chip "nuevo" en los leads que entraron desde tu última visita". Assumption: the first visit ever shows no chips; reloading in the same tab keeps them.
- **S4 — Simple and frictionless.** "Fiajte que sea lo mas sensillo posible, que se vea bien y que tenga la menor friccion posible." Not in scope: filters in the URL ("La 4 de momento no").

## Tasks

- [ ] T1 (S2) — Migration + `Lead.marca`, `Lead.nota`, `Lead.marcado_en`; `PATCH /api/leads/{id}`; `ocultar_marcados` filter in `_filtros`; tests. Route: inline. Risk: item 1 (migration).
- [ ] T2 (S1, S3) — `_fila_lead` returns Google fields and `creado_en`; tests. Route: inline.
- [ ] T3 (S1-S4) — Panel: card rows, mark buttons + note, filter checkbox, "nuevo" chip. Route: inline.

## Log

- L1 (2026-12-13, user): "Bien vamos con la 1 y la 2y la 3. La 4 de momento no. Y que el filtro por defecto de "ocultar contactados" se pueda quietar por si se quiere ver. Fiajte que sea  lo mas sensillo posible, que se vea bien y que tenga la menor friccion posible. Lo hacemos todo en desarrollo para porbar ahi."
