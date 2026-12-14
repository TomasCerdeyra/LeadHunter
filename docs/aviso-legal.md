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

El software se entrega **"tal cual"**, sin garantías de ningún tipo, como dice la [licencia MIT](../LICENSE). Quienes lo publicamos no respondemos por daños, pérdidas de datos, costos, sanciones ni reclamos de terceros que surjan de su uso.

Los datos que trae (teléfonos, horarios, estado de los negocios) pueden estar desactualizados o ser incorrectos. Verificalos antes de confiar en ellos.

## Google Maps Platform

Los datos de negocios vienen de la Places API de Google y están sujetos a sus [términos de servicio](https://cloud.google.com/maps-platform/terms). Entre otras cosas, esos términos:

- **limitan qué datos se pueden guardar y por cuánto tiempo.** La regla general es que no se puede guardar el contenido de Google salvo lo que se permite de forma expresa (sección 3.2.3(b) de los [términos](https://cloud.google.com/maps-platform/terms)). Para la Places API, los [términos específicos](https://cloud.google.com/maps-platform/terms/maps-service-terms) (sección 15.3) permiten guardar la latitud y la longitud hasta 30 días corridos, y el identificador del lugar (`place_id`) no tiene límite.
- **prohíben armar un directorio o un listado** con su contenido para redistribuirlo o venderlo. Por eso el comando `exportar` no exporta datos de Google.

### Qué hace LeadHunter con los datos de Google

Borra por su cuenta, a los 30 días, todo lo que trajo de Google: nombre, dirección, teléfono, web, la ficha completa, las reseñas y la ubicación. Lo hace al arrancar el servicio y una vez por día; también se puede correr a mano con `uv run leadhunter purgar-google`. Se conserva lo propio: el `place_id`, la ciudad y el rubro que buscaste, el diagnóstico y lo que la auditoría encontró en la web del negocio. Si volvés a barrer la ciudad, los datos se actualizan y el plazo empieza de nuevo.

**Esto es lo mínimo, no el cumplimiento completo.** Una lectura estricta de los términos no permite guardar el nombre, la dirección ni las reseñas ni siquiera por 30 días. Usar el programa, y decidir cuánto tiempo conservás los datos en tu base, sigue siendo **tu responsabilidad**.

Leé los términos vigentes: cambian, y lo que vale es lo que dicen ellos, no este resumen.

## Otras fuentes de datos

- **Overture Maps:** licencias CDLA-Permissive 2.0, Apache 2.0 y CC0 según la fuente. Lo que se exporta de Overture lleva su atribución.
- **OpenStreetMap:** licencia ODbL. Una base que mezcle datos de OpenStreetMap queda obligada a publicarse bajo la misma licencia; por eso `exportar` tampoco los incluye.

## Contactar negocios

LeadHunter no envía mensajes, emails ni llamadas: solo arma una base. Lo que hagas con ella corre por tu cuenta. Respetá a quien no quiere ser contactado, no envíes mensajes masivos y cumplí las reglas de cada canal (por ejemplo, las políticas de WhatsApp).

## Sin relación con las marcas

LeadHunter no está afiliado, respaldado ni patrocinado por Google, Supabase, Overture Maps Foundation ni OpenStreetMap. Sus nombres se usan solo para describir con qué se conecta el programa.
