[English](../google.md) • **Español**

← [Volver al README](../../README.es.md)

# La clave de Google

LeadHunter usa dos servicios de Google con **una sola clave**:

| Servicio | Para qué | Gratis por mes |
|---|---|---|
| **Places API (New)** | Buscar los negocios de una ciudad | 1.000 pedidos |
| **Maps JavaScript API** | Mostrarlos en la página **Mapa** | 10.000 cargas del mapa |

Sacarla lleva unos 10 minutos. Al final vas a tener una clave que empieza con `AIza` y que sirve para las dos cosas.

> [!IMPORTANT]
> Al restringir la clave (paso 4) tildá **las dos** APIs. Si dejás solo Places API, LeadHunter busca negocios, pero en **Mapa** vas a ver un aviso en lugar del mapa.

## Paso a paso

### 1. Crear un proyecto

1. Entrá a [console.cloud.google.com](https://console.cloud.google.com) con tu cuenta de Google.
2. Arriba, al lado del logo, abrí el selector de proyectos y tocá **Proyecto nuevo**.
3. Ponele un nombre (por ejemplo `leadhunter`) y tocá **Crear**.

### 2. Activar la facturación

Google pide una tarjeta aunque no gastes nada. Sin facturación las APIs no responden.

1. Menú ☰ → **Facturación**.
2. Vinculá una cuenta de facturación al proyecto (o creá una).

### 3. Habilitar las dos APIs

1. Menú ☰ → **APIs y servicios** → **Biblioteca**.
2. Buscá **Places API (New)** y tocá **Habilitar**. Tiene que decir **(New)**: la vieja no sirve.
3. Volvé a la biblioteca, buscá **Maps JavaScript API** y tocá **Habilitar**.

### 4. Crear la clave y permitirle las dos APIs

1. Menú ☰ → **APIs y servicios** → **Credenciales**.
2. **Crear credenciales** → **Clave de API**. Copiá la clave (empieza con `AIza`).
3. Tocá **Editar clave**. En **Restricciones de API** elegí **Restringir clave**.
4. En la lista, tildá **Places API (New)** y **Maps JavaScript API**.
5. Tocá **Guardar**. Google puede tardar unos minutos en aplicar el cambio.

Restringirla es opcional, pero conviene: si la clave se filtra, solo sirve para esas dos APIs.

### 5. Ponerla en LeadHunter

En tu archivo `.env`:

```ini
GOOGLE_MAPS_API_KEY=AIza...
```

Reiniciá el servicio. **Barrer** ya te deja barrer y **Mapa** muestra el mapa de Google.

## Cuánto cuesta

Google cobra cada servicio por separado, y los dos tienen una parte gratis que se renueva cada mes. LeadHunter frena **antes** de pasarla, así que con los valores por defecto no pagás nada.

### Buscar negocios

Se cobra **por pedido**, no por negocio encontrado. Cada pedido trae hasta 20 negocios.

- Los primeros **1.000 pedidos de cada mes son gratis**.
- Después, cada 1.000 pedidos cuestan alrededor de **US$ 40**. Los precios cambian: revisá la [lista de precios de Google](https://developers.google.com/maps/billing-and-pricing/pricing).

> **Como referencia:** barrer casi entera San Pedro (Buenos Aires, unos 50.000 habitantes) llevó 420 pedidos y trajo cerca de 1.500 negocios.

### El mapa

Los términos de Google piden que sus negocios se muestren sobre un mapa de Google, así que la página **Mapa** usa la Maps JavaScript API. Se cobra **por carga del mapa**, no por negocio ni por zoom:

- Las primeras **10.000 cargas de cada mes son gratis**.
- Abrir la página **Mapa** gasta una carga. Cambiar de pestaña y volver no gasta; recargar la página sí.
- Arriba del mapa, una barrita muestra las cargas usadas este mes sobre tu tope.

### Los topes de LeadHunter

| Tope | Por día | Por mes | En el `.env` |
|---|---|---|---|
| Pedidos para buscar negocios | 200 | 900 | `GOOGLE_CUOTA_DIARIA`, `GOOGLE_CUOTA_MENSUAL` |
| Cargas del mapa | 300 | 9.000 | `GOOGLE_MAPA_CUOTA_DIARIA`, `GOOGLE_MAPA_CUOTA_MENSUAL` |

Se cambian desde el panel, en **Configuración** (el engranaje ⚙): **Pedidos a Google** y **Cargas del mapa de Google**. Ahí también ves cuántos llevás usados. Lo que guardes en el panel tiene prioridad sobre el `.env`.

- **Gastar los 1.000 pedidos gratis en un día:** poné 1.000 por día y 1.000 por mes.
- **Pasar de lo gratis:** el panel te pide confirmar que sabés que Google lo va a cobrar. Ese gasto es tu responsabilidad.
- **Volver a lo recomendado** deja los valores por defecto.

### Cuando se llega al tope del mapa

La página **Mapa** no muestra ningún mapa: muestra un aviso. Si se terminaron las cargas del mes, te dice que para seguir viendo el mapa podés subir el tope, y que pasadas las 10.000 **el que cobra es Google, no LeadHunter**. Mientras tanto, los negocios siguen en la lista de esa página y en **Prospectos**.

## Si el mapa no aparece

| Lo que ves en Mapa | Qué pasa | Qué hacer |
|---|---|---|
| «No se puede mostrar el mapa de Google» | Google rechazó la clave: no tiene permitida la Maps JavaScript API | Pasos 3 y 4: habilitala y tildala en las restricciones |
| «Se terminaron las cargas…» | Se gastaron las cargas del día o del mes | Esperá al día siguiente o subí el tope en **Configuración** |
| La página Barrer dice que no puede barrer | Falta `GOOGLE_MAPS_API_KEY` en el `.env` | Paso 5 |

## Opcional: una clave aparte para el mapa

LeadHunter corre en tu computadora, así que con una sola clave alcanza. La clave del mapa sí viaja a tu navegador: si abrís el panel desde otros dispositivos ([ver desde el celular](instalacion.md#ver-el-panel-desde-el-celular)) y querés aislarla, podés crear una segunda clave que solo sirva para el mapa:

1. **Credenciales** → **Crear credenciales** → **Clave de API**.
2. **Editar clave** → **Restricciones de aplicaciones** → **Sitios web**, y agregá la dirección del panel, por ejemplo `http://127.0.0.1:8777/*` y `http://localhost:8777/*`.
3. **Restricciones de API** → **Restringir clave** → solo **Maps JavaScript API**.
4. En el `.env`:

   ```ini
   GOOGLE_MAPS_JS_KEY=AIza...
   ```

Si `GOOGLE_MAPS_JS_KEY` queda vacía, el mapa usa `GOOGLE_MAPS_API_KEY`.

## Opcional: un tope extra del lado de Google

Los topes de LeadHunter alcanzan, pero si querés una segunda red de seguridad:

1. **APIs y servicios** → **Places API (New)** → **Cuotas y límites del sistema**.
2. Bajá el límite de pedidos por día (por ejemplo, a 300).

También podés crear una **alerta de presupuesto** en **Facturación** → **Presupuestos y alertas**, para que te avise por email si el gasto pasa de cero.

---

← [Volver al README](../../README.es.md) · Siguiente: [Instalación](instalacion.md)
