[English](SECURITY.md) • **Español**

# Seguridad

## Cómo reportar una falla

**No abras un issue público.** Un issue lo ve todo el mundo, y una falla de seguridad publicada antes de arreglarla pone en riesgo a quien usa LeadHunter.

Reportala en privado desde GitHub:

1. Andá a la pestaña **[Security](https://github.com/TomasCerdeyra/LeadHunter/security)** del repositorio.
2. Tocá **Report a vulnerability**.
3. Contá qué encontraste, cómo se reproduce y qué podría hacer alguien con eso.

El reporte lo ven solo quienes mantienen el proyecto. La charla sigue ahí mismo, en privado, hasta que salga el arreglo. Cuando se publique, el reporte se puede hacer público con tu nombre, si querés. Podés escribir en español o en inglés.

## Qué cuenta como falla de seguridad

Por ejemplo:

- Entrar al panel sin la contraseña cuando está abierto a la red (`PANEL_HOST=0.0.0.0` con `PANEL_PASSWORD`).
- Que la clave de Google o la contraseña de la base aparezcan en los registros, en el panel o en un archivo exportado.
- Que una página web revisada por LeadHunter logre ejecutar código o leer archivos en tu compu.

Un error común, como un botón que no anda o un dato mal leído, va como [issue](https://github.com/TomasCerdeyra/LeadHunter/issues/new/choose).

## Versiones con arreglos

Los arreglos de seguridad salen en la **última versión**. Si usás una anterior, actualizá:

```bash
git pull
uv sync
```

## Cuidar tus datos

- Nunca subas tu archivo `.env` ni `leadhunter.db` a ningún lado: tienen tu clave y tus negocios.
- Si se te filtró la clave de Google, borrala y creá otra en Google Cloud ([cómo](docs/es/google.md)).
- No abras el panel a internet. Para usarlo desde el celular en tu red, seguí [esta guía](docs/es/instalacion.md#ver-el-panel-desde-el-celular).
