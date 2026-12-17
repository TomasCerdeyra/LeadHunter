<a id="arriba"></a>
<div align="center">

<img src="docs/img/logo.svg" width="110" alt="Logo de LeadHunter: una fila de puntos grises y uno verde que se destaca" />

<h1>LeadHunter</h1>

<p><strong>Encontrá los negocios de tu ciudad que todavía no tienen página web.</strong></p>

<p><a href="README.md">English</a> &bull; <strong>Español</strong></p>

<p>
<a href="https://github.com/TomasCerdeyra/LeadHunter/releases/latest"><img src="https://img.shields.io/github/v/release/TomasCerdeyra/LeadHunter?style=for-the-badge&labelColor=0d1014&color=34d399&label=versi%C3%B3n" alt="Versión"></a>
<a href="https://github.com/TomasCerdeyra/LeadHunter/stargazers"><img src="https://img.shields.io/github/stars/TomasCerdeyra/LeadHunter?style=for-the-badge&labelColor=0d1014&color=34d399&label=estrellas" alt="Estrellas"></a>
<img src="https://img.shields.io/badge/Mac%20%C2%B7%20Linux%20%C2%B7%20Windows-10b981?style=for-the-badge&labelColor=0d1014" alt="Mac, Linux y Windows">
<a href="LICENSE"><img src="https://img.shields.io/badge/licencia-MIT-10b981?style=for-the-badge&labelColor=0d1014" alt="Licencia MIT"></a>
</p>

<p>
<a href="#instalación"><strong>Instalación</strong></a> &bull;
<a href="#cómo-se-usa"><strong>Cómo se usa</strong></a> &bull;
<a href="#documentación"><strong>Documentación</strong></a> &bull;
<a href="CONTRIBUTING.es.md"><strong>Contribuir</strong></a>
</p>

</div>

> [!NOTE]
> **Nueva versión v1.4.0:** el panel ahora está en **español y en inglés**. Lo cambiás con el botón **ES / EN** de arriba y se acuerda de tu elección. [Mirá las novedades](https://github.com/TomasCerdeyra/LeadHunter/releases/tag/v1.4.0).

Le das una ciudad, LeadHunter la recorre con Google Maps, revisa la web de cada negocio y te deja una **lista ordenada de los mejores prospectos** para ofrecerles una página: con teléfono, WhatsApp, email y redes.

<div align="center">

![Filtrar los prospectos, abrir una ficha y recorrerlos en el mapa de Google](docs/img/demo.gif)

<sub>Las capturas usan negocios inventados.</sub>

</div>

```mermaid
flowchart LR
    A["🗺️ Elegís una ciudad"] --> B["🔎 Busca los negocios<br/>en Google Maps"]
    B --> C["🌐 Revisa la web<br/>de cada uno"]
    C --> D["📋 Base de prospectos<br/>con teléfono, email y puntaje"]
```

<sub>⭐ **Si te sirve, dejale una estrella:** ayuda a que lo encuentre más gente.</sub>

---

## Instalación

### Qué necesitás

| | Para qué | Costo |
|---|---|---|
| **[uv](https://docs.astral.sh/uv/)** | Instalar y correr el programa (baja Python 3.13 solo) | Gratis |
| Una **clave de Google** | Buscar los negocios y verlos en el mapa | 1.000 búsquedas y 10.000 cargas del mapa por mes gratis |

### En 5 pasos

Los comandos son los mismos en Mac, Linux y Windows, salvo dos que se indican abajo.

```bash
git clone https://github.com/TomasCerdeyra/LeadHunter.git   # 1. bajar el proyecto
cd LeadHunter
uv sync                                                      # 2. instalar las dependencias
cp .env.example .env                                         # 3. crear tu configuración
```

4. Abrí `.env` y completá `GOOGLE_MAPS_API_KEY` con tu clave de Google. → **[Cómo sacarla](docs/es/google.md)**

   > [!IMPORTANT]
   > La clave tiene que tener permitidas **dos** APIs: **Places API (New)** para buscar y **Maps JavaScript API** para el mapa.

5. Arrancá:

   ```bash
   uv run leadhunter servicio
   ```

   Abrí **http://127.0.0.1:8777** en el navegador. La primera vez crea las tablas solo.

> **En Windows** usá PowerShell. Instalá uv con
> `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`,
> y para el paso 3 escribí `copy .env.example .env`. También necesitás [Git](https://git-scm.com/download/win).

La base de datos es un archivo local que se crea solo. Si la preferís en la nube, podés usar [Supabase](docs/es/supabase.md) (opcional).

**¿Algo no anda?** La guía completa, con los errores típicos, está en **[Instalación →](docs/es/instalacion.md)**

<div align="right"><a href="#arriba">↑ Volver arriba</a></div>

---

## Cómo se usa

### 1. Configurar cuánto gastar — sin facturas sorpresa

La primera vez que abrís el panel aparece este cartel. Después lo abrís cuando quieras con el engranaje ⚙.

> El panel está en español y en inglés: el botón **ES / EN** de arriba cambia el idioma. La primera vez usa el de tu navegador.

Google da **1.000 búsquedas** y **10.000 cargas del mapa** gratis por mes. LeadHunter frena **antes**:

| | Por día | Por mes |
|---|---|---|
| Pedidos para buscar negocios | 200 | 900 |
| Cargas del mapa | 300 | 9.000 |

Los podés subir ahí mismo; para pasar de lo gratis, el panel te pide confirmar que sabés que Google lo va a cobrar. Como referencia, con 900 pedidos se encuentran unos **2.500 negocios**.

En el mismo cartel podés elegir el **país donde buscás** (opcional): las ciudades aparecen más rápido y solo de ese país.

![Cartel para configurar los pedidos a Google y las cargas del mapa](docs/img/configuracion.png)

**[Cuánto cuesta y cómo se cuenta →](docs/es/google.md#cuánto-cuesta)**

### 2. Barrer una ciudad — cualquier pueblo, de cualquier país

En **Barrer**, escribí la ciudad (por ejemplo `San Pedro`) y elegí la correcta de la lista, con su provincia y su país. Poné cuántos pedidos querés gastar y tocá **Barrer**.

Mientras barre, un mapa muestra la ciudad partida en zonas: **verde** lo ya barrido, **gris** lo que falta y **amarillo** la que está buscando. Cuando termina, LeadHunter revisa solo la web de cada negocio nuevo.

Si los pedidos se terminan antes, la ciudad queda **en curso**: **Seguir** continúa desde donde quedó, sin volver a pagar lo ya buscado.

![Página para barrer una ciudad](docs/img/barrido.png)

**[Cómo barre por dentro →](docs/es/como-funciona.md)**

### 3. Ver los prospectos — los mejores primero

En **Prospectos** están los negocios ordenados por puntaje: arriba, los que más necesitan una web y son más fáciles de contactar. Cada uno tiene botones para escribirle por WhatsApp o abrir su Instagram.

- **Solo con celular** deja los que tienen un número de WhatsApp.
- **Ocultar contactados** saca de la lista los que ya marcaste.
- La etiqueta **nuevo** señala los que entraron desde tu última visita.

Si lo tocás, se abre su ficha: lo que dice Google (estrellas, reseñas, si está abierto) y los botones **Contactado** o **Descartar**, con una nota para acordarte (por ejemplo, "llamar el lunes").

![Lista de prospectos en el panel](docs/img/prospectos.png)

> Los términos de Google limitan cuánto tiempo se pueden guardar sus datos, y cumplirlos es responsabilidad de quien usa el programa. Para borrar los de más de 30 días: `uv run leadhunter purgar-google`. → [Aviso legal](docs/es/aviso-legal.md)

### 4. Recorrer el mapa — de Google, con tus prospectos encima

En **Mapa** elegís una ciudad y ves sus prospectos sobre el mapa de Google, con el límite de la ciudad y, en gris, las zonas que faltan barrer.

- El color de cada punto es su puntaje: **verde** 80 o más, **amarillo** de 60 a 79, **gris** menos de 60.
- La lista de la izquierda muestra solo lo que se ve en el mapa: acercate a un barrio y la lista queda en ese barrio.
- Tocá un negocio de la lista y el mapa va hasta él; tocá un punto y se abre su tarjeta con el teléfono, el WhatsApp y sus redes.
- Desde la ficha de Prospectos, **ver en el mapa** te lleva directo a ese negocio.
- Arriba del mapa, una barrita muestra las **cargas usadas este mes** sobre tu tope.

Cada vez que abrís la página se gasta una carga del mapa. Si se llega al tope, en lugar del mapa aparece un aviso: pasadas las 10.000 del mes **cobra Google, no LeadHunter**.

![Mapa de Google con los prospectos de una ciudad y las zonas que faltan barrer](docs/img/mapa.png)

**[Cómo se cuentan las cargas del mapa →](docs/es/google.md#el-mapa)**

### 5. Ver qué rubros conviene — dónde está la oportunidad

**Análisis** muestra, por ciudad, qué rubros tienen más negocios sin página web. Al final está el estado del programa: la base, el agente y la revisión de webs.

![Análisis de rubros sin página web](docs/img/analisis.png)

<div align="right"><a href="#arriba">↑ Volver arriba</a></div>

---

## Documentación

| Guía | Qué vas a encontrar |
|---|---|
| **[Clave de Google](docs/es/google.md)** | Cómo sacarla, cuánto cuesta y cómo no gastar de más |
| **[Instalación](docs/es/instalacion.md)** | Paso a paso y solución de problemas |
| **[Base en la nube](docs/es/supabase.md)** | Opcional: usar Supabase en vez del archivo local |
| **[Cómo funciona](docs/es/como-funciona.md)** | Qué hace por dentro, con diagramas |
| **[Comandos](docs/es/comandos.md)** | Lo que se puede hacer desde la terminal |
| **[Aviso legal](docs/es/aviso-legal.md)** | **Leelo antes de usarlo** |

## Para desarrollar

Los pull requests van a la rama **`develop`**, no a `main`. Cómo preparar el proyecto, correr las pruebas y escribir los commits: **[Cómo contribuir →](CONTRIBUTING.es.md)**

## Aviso legal

LeadHunter es una herramienta. **Cada persona que la usa es responsable** de cumplir los términos de Google Maps Platform, las leyes de protección de datos y las normas sobre comunicaciones comerciales de su país. El software se entrega "tal cual", sin garantías. → [Aviso legal completo](docs/es/aviso-legal.md)

## Licencia

[MIT](LICENSE).

<div align="right"><a href="#arriba">↑ Volver arriba</a></div>
