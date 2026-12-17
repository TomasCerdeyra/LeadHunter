[English](../aviso-legal.md) • **Español**

← [Volver al README](../../README.es.md)

# Aviso legal

**Leelo antes de usar LeadHunter.**

## La responsabilidad es de quien lo usa

LeadHunter es una herramienta de software. Quienes la publicamos no controlamos cómo, dónde ni para qué la usa cada persona.

**Cada usuario es el único responsable** de:

- cumplir los términos de servicio de los proveedores que conecta (Google Maps Platform, Supabase y cualquier otro);
- cumplir las leyes de protección de datos personales de su país (en Argentina, la Ley 25.326) y de los países de los negocios que consulta;
- cumplir las normas sobre comunicaciones comerciales y publicidad no solicitada cuando contacta a un negocio;
- los costos que generen sus cuentas, incluidas las facturas de Google;
- la seguridad de sus claves y de su base de datos.

Usar LeadHunter significa aceptar esa responsabilidad.

## Sin garantías

El software se entrega **"tal cual"**, sin garantías de ningún tipo, como dice la [licencia MIT](../../LICENSE). Quienes lo publicamos no respondemos por daños, pérdidas de datos, costos, sanciones ni reclamos de terceros que surjan de su uso.

Los datos que trae (teléfonos, horarios, estado de los negocios) pueden estar desactualizados o ser incorrectos. Verificalos antes de confiar en ellos.

## Google Maps Platform

Los datos de negocios vienen de la Places API de Google y están sujetos a sus [términos de servicio](https://cloud.google.com/maps-platform/terms). Entre otras cosas, esos términos:

- **limitan qué datos se pueden guardar y por cuánto tiempo.** La regla general es que no se puede guardar el contenido de Google salvo lo que se permite de forma expresa (sección 3.2.3(b) de los [términos](https://cloud.google.com/maps-platform/terms)). Para la Places API, los [términos específicos](https://cloud.google.com/maps-platform/terms/maps-service-terms) (sección 15.3) permiten guardar la latitud y la longitud hasta 30 días corridos, y el identificador del lugar (`place_id`) no tiene límite.
- **prohíben armar un directorio o un listado** con su contenido para redistribuirlo o venderlo. Por eso el comando `exportar` no exporta datos de Google.
- **piden que, si sus datos se muestran en un mapa, sea un mapa de Google** ([políticas de la Places API](https://developers.google.com/maps/documentation/places/web-service/policies)). Por eso la página **Mapa** usa la Maps JavaScript API de Google, que se cobra por carga del mapa: cada carga gasta de tu cuenta, con los topes que se explican en [la guía de la clave](google.md#el-mapa).

### Qué hace LeadHunter con los datos de Google

LeadHunter **no borra nada por su cuenta**. Decidir cuánto tiempo conservás los datos en tu base es **tu responsabilidad**.

Para ayudarte a cumplir los términos, el comando `uv run leadhunter purgar-google` borra todo lo que trajo de Google hace más de 30 días: nombre, dirección, teléfono, web, la ficha completa, las reseñas y la ubicación. Con `--simular` te dice cuántos negocios tocaría, sin borrar nada.

- **Se conserva lo propio:** el `place_id`, la ciudad y el rubro que buscaste, el diagnóstico y lo que la auditoría encontró en la web del negocio.
- **El negocio deja de verse** en el panel hasta que vuelvas a barrer la ciudad. Al barrerla, los datos se actualizan.
- **Es lo mínimo, no el cumplimiento completo.** Una lectura estricta de los términos no permite guardar el nombre, la dirección ni las reseñas ni siquiera por 30 días.

Leé los términos vigentes: cambian, y lo que vale es lo que dicen ellos, no este resumen.

## Otras fuentes de datos

- **Overture Maps:** licencias CDLA-Permissive 2.0, Apache 2.0 y CC0 según la fuente. Lo que se exporta de Overture lleva su atribución.
- **OpenStreetMap:** licencia ODbL. Una base que mezcle datos de OpenStreetMap queda obligada a publicarse bajo la misma licencia; por eso `exportar` tampoco los incluye.

## Contactar negocios

LeadHunter no envía mensajes, emails ni llamadas: solo arma una base. Lo que hagas con ella corre por tu cuenta. Respetá a quien no quiere ser contactado, no envíes mensajes masivos y cumplí las reglas de cada canal (por ejemplo, las políticas de WhatsApp).

## Sin relación con las marcas

LeadHunter no está afiliado, respaldado ni patrocinado por Google, Supabase, Overture Maps Foundation ni OpenStreetMap. Sus nombres se usan solo para describir con qué se conecta el programa.

---

← [Volver al README](../../README.es.md)
