[English](CONTRIBUTING.md) • **Español**

# Cómo contribuir a LeadHunter

Gracias por querer sumar. Esta guía explica cómo preparar el proyecto en tu compu, cómo probar los cambios y cómo mandar un pull request.

## Índice

- [Antes de empezar: abrí un issue](#antes-de-empezar-abrí-un-issue)
- [Preparar el proyecto](#preparar-el-proyecto)
- [Probar los cambios](#probar-los-cambios)
- [Dónde está cada cosa](#dónde-está-cada-cosa)
- [Ramas](#ramas)
- [Commits](#commits)
- [Pull requests](#pull-requests)
- [Si usás IA](#si-usás-ia)
- [Cómo sale una versión nueva](#cómo-sale-una-versión-nueva)
- [Convivencia](#convivencia)

## Antes de empezar: abrí un issue

Para algo nuevo o un cambio grande, **abrí primero un [issue](https://github.com/TomasCerdeyra/LeadHunter/issues)** contando qué querés hacer y por qué. Así lo charlamos antes de que escribas código que después no entre.

Un arreglo chico, como un error de tipeo, un texto confuso o un bug con su prueba, puede ir directo a un pull request.

Al abrir un issue vas a elegir entre **reportar un error** y **proponer una mejora**: cada uno es un formulario corto. Para dudas de uso, usá [Discussions](https://github.com/TomasCerdeyra/LeadHunter/discussions). Si encontraste un bug, el formulario te pide:

- qué hiciste,
- qué esperabas que pasara,
- qué pasó en cambio, con el mensaje de error si hubo uno,
- tu sistema (Windows, Mac o Linux).

Podés escribir en español o en inglés. **No pegues tu clave de Google ni datos de negocios reales** en issues ni en pull requests.

## Preparar el proyecto

Necesitás **Python 3.13** y **[uv](https://docs.astral.sh/uv/)**. Si no los tenés, la [guía de instalación](docs/es/instalacion.md) explica cómo instalarlos en cada sistema.

```bash
git clone https://github.com/TomasCerdeyra/LeadHunter.git
cd LeadHunter
uv sync                    # instala todo, también lo que se usa para desarrollar
cp .env.example .env       # tu configuración; en Windows: copy .env.example .env
uv run leadhunter servicio # arranca el panel
```

Para trabajar en el panel o en las pruebas **no hace falta una clave de Google**: las pruebas no salen a internet. La clave solo se usa para barrer ciudades de verdad, y cada barrido gasta pedidos de tu cuenta.

Dos archivos **nunca se suben**: `.env` (tiene tu clave) y `leadhunter.db` (tus negocios). Los dos ya están en `.gitignore`.

## Probar los cambios

Antes de mandar un pull request, estos tres comandos tienen que pasar:

```bash
uv run pytest -q           # las pruebas
uvx ruff check .           # errores comunes
uvx ruff format --check .  # el formato del código
```

Si `ruff format --check` se queja, `uvx ruff format .` lo arregla solo.

Las pruebas usan pytest y **ninguna sale a internet**: las llamadas a Google y a las webs de los negocios están simuladas. Si tu cambio necesita internet, simulá esa llamada en la prueba.

**Cada cambio de comportamiento viene con su prueba.** Si arreglás un bug, primero escribí una prueba que falle por ese bug y después arreglalo. Si tocás el panel, probalo también a mano en el navegador, en la compu y en el celular.

En cada pull request las pruebas corren solas en **Linux, Windows y Mac**. Las tres tienen que pasar.

## Dónde está cada cosa

| Carpeta | Qué tiene |
|---|---|
| `leadhunter/prospeccion/` | La búsqueda en Google Maps: el barrido por cuadrícula y los rubros |
| `leadhunter/auditoria/` | La revisión de cada web y la lectura de teléfonos |
| `leadhunter/web/` | El panel: FastAPI y una sola página HTML (`panel.html`), con sus traducciones en `static/locales/` |
| `leadhunter/cli.py` | Los comandos de la terminal |
| `migrations/` | Los cambios de la base, con Alembic |
| `tests/` | Las pruebas |
| `docs/` | La documentación para quien usa el programa: en inglés en `docs/` y en español en `docs/es/` |

Cómo funciona por dentro, con diagramas: [docs/es/como-funciona.md](docs/es/como-funciona.md).

**Si cambiás la base** (agregás una tabla o una columna), sumá una migración de Alembic en `migrations/`: quienes ya tienen datos los tienen que conservar al actualizar.

**Si cambiás algo que se ve o se usa**, como un comando, un botón o un mensaje, actualizá también el README ([inglés](README.md) y [español](README.es.md)) o la guía de `docs/` que lo explica. La documentación va en los dos idiomas: si cambiás un archivo, cambiá también su par (`docs/` y `docs/es/`, `README.md` y `README.es.md`, `CONTRIBUTING.md` y `CONTRIBUTING.es.md`, `SECURITY.md` y `SECURITY.es.md`).

**Si agregás o cambiás un texto del panel**, va en los dos idiomas:

- Los textos de la página van en `leadhunter/web/static/locales/es.json` y `en.json`, con la misma clave en los dos. En `panel.html` se usan con `t('clave')` o con el atributo `data-i18n`.
- Los textos que arma el servidor (errores, avisos, resultados del barrido) van en `leadhunter/i18n.py`, con su versión `es` y `en`. Sin el encabezado `Accept-Language` el servidor contesta en español, así que la terminal no cambia.
- Escribí la frase entera con variables (`"{{n}} negocios en {{ciudad}}"`), nunca pedazos pegados, y el inglés como se diría en inglés, no palabra por palabra.

Las pruebas `tests/test_i18n_panel.py` y `tests/test_i18n_servidor.py` avisan si falta una clave en alguno de los dos idiomas.

## Ramas

Hay dos ramas fijas:

- **`main`**: la versión estable, la que baja quien instala el programa.
- **`develop`**: donde se juntan y se prueban los cambios antes de pasar a `main`.

Creá tu rama desde `develop`, con un nombre en minúsculas que diga qué hace:

```
feat/filtro-por-barrio
fix/telefono-sin-codigo-de-area
docs/guia-windows
```

El prefijo es el mismo tipo que usás en los commits (ver abajo).

## Commits

Usamos [Conventional Commits](https://www.conventionalcommits.org/): un tipo, opcionalmente la parte del programa entre paréntesis, y una descripción corta.

```
<tipo>(<parte>): <descripción>
```

| Tipo | Para qué |
|---|---|
| `feat` | Algo nuevo |
| `fix` | Un arreglo |
| `docs` | Solo documentación |
| `refactor` | Cambio de código que no cambia lo que hace |
| `test` | Solo pruebas |
| `chore` | Mantenimiento: dependencias, versión, herramientas |
| `ci` | Las pruebas automáticas de GitHub |

Ejemplos reales del proyecto:

```
feat(panel): follow a zone sweep live on a map
fix(panel): keep the running sweep's live map when a second launch is rejected
docs: show the map in the README and announce v1.1.0
chore: release 1.1.0
```

Los mensajes de commit van **en inglés**. La documentación y los textos del panel van en los dos idiomas, inglés y español.

Cada commit tiene que tener sentido solo: el código, su prueba y su documentación juntos. Mejor `feat(panel): filter leads by neighbourhood` con todo adentro que tres commits separados de código, pruebas y docs.

## Pull requests

1. Subí tu rama y abrí el pull request **contra `develop`**, no contra `main`.
2. Usá un título con el mismo formato que los commits.
3. En la descripción contá **qué cambia y por qué**, y **cómo lo probaste**.
4. Si resuelve un issue, escribí `Closes #N` para que se cierre solo al unirlo.

**Que sea chico.** Apuntá a menos de **400 líneas cambiadas** (sumando las que agregás y las que borrás): así se puede revisar con calma en una sentada. Si tu cambio es más grande, partilo en varios pull requests que se puedan revisar de a uno.

Al abrirlo, la descripción ya trae una plantilla con estos puntos. Antes de pedir revisión, revisá:

- [ ] Hay un issue para esto, o es un arreglo chico.
- [ ] `uv run pytest -q` pasa.
- [ ] `uvx ruff check .` y `uvx ruff format --check .` pasan.
- [ ] El cambio tiene su prueba.
- [ ] Si cambia algo que se ve o se usa, el README o `docs/` están al día, en los dos idiomas.
- [ ] Los commits siguen el formato de arriba.
- [ ] No hay claves, `.env`, `leadhunter.db` ni datos de negocios reales.
- [ ] Leí todo el cambio, línea por línea.

Para que se pueda unir, las pruebas automáticas tienen que pasar en los tres sistemas.

## Si usás IA

Podés usar herramientas de IA para escribir código, pero **el cambio es tuyo**: tenés que entender cada línea y poder explicar por qué está.

- Sacá lo que no sea necesario para el cambio.
- Corré las pruebas de verdad y contá qué dieron, sin suponer resultados.
- Si una parte importante la escribió una IA, decilo en el pull request.

## Cómo sale una versión nueva

Esta parte la hace quien mantiene el proyecto:

1. Con lo de `develop` probado, se sube el número de versión en `pyproject.toml` y en `leadhunter/__init__.py` (por ejemplo, `chore: release 1.2.0`).
2. Se abre un pull request de `develop` a `main` y se une con las pruebas en verde.
3. Se publica un [Release](https://github.com/TomasCerdeyra/LeadHunter/releases) con la etiqueta `vX.Y.Z`, un título que diga lo principal y las notas: qué hay de nuevo, qué se arregló y cómo actualizar. Las notas van primero en inglés, con la versión en español en un bloque desplegable.

Los números siguen [versionado semántico](https://semver.org/lang/es/): el último sube con arreglos (1.1.**1**), el del medio con cosas nuevas (1.**2**.0) y el primero cuando algo deja de funcionar como antes (**2**.0.0).

## Convivencia

Tratá bien a la gente. Estamos construyendo algo juntos. Las fallas de seguridad se reportan en privado, como dice [SECURITY.es.md](SECURITY.es.md).

- Criticá el código, no a las personas.
- En las revisiones, decí qué cambiarías y por qué.
- Si alguien recién empieza, dale una mano.
