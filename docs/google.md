**English** • [Español](es/google.md)

← [Back to README](../README.md)

# The Google key

LeadHunter uses two Google services with **a single key**:

| Service | What for | Free per month |
|---|---|---|
| **Places API (New)** | Finding a city's businesses | 1,000 requests |
| **Maps JavaScript API** | Showing them on the **Map** page | 10,000 map loads |

Getting it takes about 10 minutes. At the end you'll have a key that starts with `AIza` and works for both.

> [!IMPORTANT]
> When you restrict the key (step 4), check **both** APIs. If you leave only Places API, LeadHunter finds businesses, but on **Map** you'll see a notice instead of the map.

## Step by step

Google Cloud menu names below are in English; if your console is in another language, the order is the same.

### 1. Create a project

1. Go to [console.cloud.google.com](https://console.cloud.google.com) with your Google account.
2. At the top, next to the logo, open the project picker and click **New project**.
3. Give it a name (for example `leadhunter`) and click **Create**.

### 2. Turn on billing

Google asks for a card even if you spend nothing. Without billing, the APIs don't answer.

1. Menu ☰ → **Billing**.
2. Link a billing account to the project (or create one).

### 3. Enable both APIs

1. Menu ☰ → **APIs & Services** → **Library**.
2. Search for **Places API (New)** and click **Enable**. It has to say **(New)**: the old one won't work.
3. Go back to the library, search for **Maps JavaScript API** and click **Enable**.

### 4. Create the key and allow both APIs

1. Menu ☰ → **APIs & Services** → **Credentials**.
2. **Create credentials** → **API key**. Copy the key (it starts with `AIza`).
3. Click **Edit API key**. Under **API restrictions** choose **Restrict key**.
4. In the list, check **Places API (New)** and **Maps JavaScript API**.
5. Click **Save**. Google can take a few minutes to apply the change.

Restricting it is optional, but worth it: if the key leaks, it only works for those two APIs.

### 5. Put it in LeadHunter

In your `.env` file:

```ini
GOOGLE_MAPS_API_KEY=AIza...
```

Restart the service. **Sweep** now lets you sweep, and **Map** shows the Google map.

## How much it costs

Google bills each service separately, and both have a free tier that renews every month. LeadHunter stops **before** going past it, so with the default settings you pay nothing.

### Finding businesses

It's billed **per request**, not per business found. Each request brings up to 20 businesses.

- The first **1,000 requests each month are free**.
- After that, every 1,000 requests cost around **US$40**. Prices change: check [Google's price list](https://developers.google.com/maps/billing-and-pricing/pricing).

> **For reference:** sweeping almost all of San Pedro (Buenos Aires, about 50,000 people) took 420 requests and found around 1,500 businesses.

### The map

Google's terms require its businesses to be shown on a Google map, so the **Map** page uses the Maps JavaScript API. It's billed **per map load**, not per business or per zoom:

- The first **10,000 loads each month are free**.
- Opening the **Map** page uses one load. Switching tabs and coming back doesn't; reloading the page does.
- Above the map, a small bar shows the loads used this month against your cap.

### LeadHunter's caps

| Cap | Per day | Per month | In `.env` |
|---|---|---|---|
| Requests to find businesses | 200 | 900 | `GOOGLE_CUOTA_DIARIA`, `GOOGLE_CUOTA_MENSUAL` |
| Map loads | 300 | 9,000 | `GOOGLE_MAPA_CUOTA_DIARIA`, `GOOGLE_MAPA_CUOTA_MENSUAL` |

You change them in the panel, in **Settings** (the gear ⚙): **Google requests** and **Google map loads**. That's also where you see how many you've used. What you save in the panel takes priority over `.env`.

- **Spend the 1,000 free requests in one day:** set 1,000 per day and 1,000 per month.
- **Go past the free tier:** the panel asks you to confirm you know Google will charge for it. That spending is your responsibility.
- **Back to recommended** restores the defaults.

### When the map cap is reached

The **Map** page shows no map: it shows a notice. If the month's loads are used up, it tells you that to keep seeing the map you can raise the cap, and that past 10,000 **Google charges you, not LeadHunter**. Meanwhile, the businesses are still in that page's list and in **Leads**.

## If the map doesn't show up

| What you see on Map | What's going on | What to do |
|---|---|---|
| "The Google map can't be shown" | Google rejected the key: it isn't allowed to use the Maps JavaScript API | Steps 3 and 4: enable it and check it in the restrictions |
| "The free map loads are used up" or "Today's map loads are used up" | The day's or month's loads have been used | Wait until tomorrow or raise the cap in **Settings** |
| The Sweep page says it can't sweep | `GOOGLE_MAPS_API_KEY` is missing from `.env` | Step 5 |

## Optional: a separate key for the map

LeadHunter runs on your computer, so one key is enough. The map key does travel to your browser, though: if you open the panel from other devices ([see it from your phone](instalacion.md#see-the-panel-from-your-phone)) and want to isolate it, you can create a second key that only works for the map:

1. **Credentials** → **Create credentials** → **API key**.
2. **Edit API key** → **Application restrictions** → **Websites**, and add the panel's address, for example `http://127.0.0.1:8777/*` and `http://localhost:8777/*`.
3. **API restrictions** → **Restrict key** → only **Maps JavaScript API**.
4. In `.env`:

   ```ini
   GOOGLE_MAPS_JS_KEY=AIza...
   ```

If `GOOGLE_MAPS_JS_KEY` is empty, the map uses `GOOGLE_MAPS_API_KEY`.

## Optional: an extra cap on Google's side

LeadHunter's caps are enough, but if you want a second safety net:

1. **APIs & Services** → **Places API (New)** → **Quotas & System Limits**.
2. Lower the requests-per-day limit (for example, to 300).

You can also create a **budget alert** in **Billing** → **Budgets & alerts**, so it emails you if spending goes above zero.

---

← [Back to README](../README.md) · Next: [Installation](instalacion.md)
