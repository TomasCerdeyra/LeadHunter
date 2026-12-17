**English** • [Español](es/instalacion.md)

← [Back to README](../README.md)

# Installation

This guide takes you from zero to the panel open in your browser. It takes about 10 minutes, most of them getting the Google key.

```mermaid
flowchart TD
    A["1. Install Python and uv"] --> B["2. Get the project"]
    B --> C["3. Get the Google key"]
    C --> D["4. Fill in the .env file"]
    D --> E["5. Start it and open the panel"]
```

## 1. Install Python and uv

LeadHunter uses **Python 3.13** and **uv**, a tool that installs everything the project needs.

Install uv following [its official guide](https://docs.astral.sh/uv/getting-started/installation/). On Mac or Linux this is enough:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

On Windows, open **PowerShell** and paste:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Close and reopen PowerShell so it picks up the `uv` command. On Windows you also need [Git](https://git-scm.com/download/win) to get the project.

You don't need to install Python separately: uv downloads the right version by itself.

## 2. Get the project

```bash
git clone https://github.com/TomasCerdeyra/LeadHunter.git
cd LeadHunter
uv sync
```

`uv sync` installs the dependencies. If it finishes without errors, you're set.

## 3. Get the Google key

Follow [docs/google.md](google.md). At the end you'll have a key that starts with `AIza`.

## 4. Fill in the `.env` file

The `.env` file holds your settings and your keys. You create it by copying the example:

```bash
cp .env.example .env
```

On Windows: `copy .env.example .env`.

Open it with any text editor and fill in your Google key:

```ini
GOOGLE_MAPS_API_KEY=AIza...
```

> [!IMPORTANT]
> The same key works for finding businesses and for the map, as long as it's allowed to use **Places API (New)** and **Maps JavaScript API** in Google Cloud. → [Step 4 of the guide](google.md#4-create-the-key-and-allow-both-apis)

That's it. The database is a file, `leadhunter.db`, created by itself in the project folder. Everything else already has a sensible default. Each line of the file explains what it's for.

**You don't need to set the country.** When you type a city in the panel, LeadHunter looks it up worldwide and shows you the options: "Rosario, Santa Fe, Argentina", "Rosario, Colonia, Uruguay"... You pick one and the country comes from there. That country is used to search Google and to read those businesses' phone numbers.

If you always search in the same country, pick it with the gear ⚙ in the panel, under **Country you search in**: the options show up faster and only from that country. You can also set it in `.env` with its two-letter code (what you pick in the panel takes priority):

```ini
PAIS=AR
```

Any city or town works; there's no fixed list. The ones you've already swept show up as suggestions so you can pick them faster.

> **Important:** `.env` holds your keys. Don't share it or upload it to any repository (the project already ignores it in git).

## 5. Start it

```bash
uv run leadhunter servicio
```

The first time, it creates the database tables. Then open **http://127.0.0.1:8777** in your browser.

To stop it, press `Ctrl+C` in the terminal. What was already saved stays in the database.

## Cloud database (optional)

By default everything stays in `leadhunter.db`, on your computer. To back it up, copy that file while the service is stopped.

The cities and what's left to sweep in each one are saved separately, in `objetivos.json`, also in the project folder. Copy it along with the database. LeadHunter also keeps its own copy, `objetivos.json.bak`: if the file gets deleted, it restores it from there on startup.

If you'd rather have the database in the cloud, for example so it doesn't depend on a single computer, you can use **Supabase** (free up to 500 MB):

1. Follow [docs/supabase.md](supabase.md). At the end you'll have an address that starts with `postgresql://`.
2. Add it to `.env`:

   ```ini
   DATABASE_URL=postgresql://postgres.abcd1234:tu-contraseña@aws-0-sa-east-1.pooler.supabase.com:5432/postgres
   ```

3. Restart the service. The first time, it creates the tables in Supabase.

With `DATABASE_URL` filled in, that database is used; empty or missing, the local file. Data doesn't move from one database to the other by itself.

## See the panel from your phone

By default the panel only opens on the same computer. To open it from another device on your network:

1. In `.env`, set `PANEL_HOST=0.0.0.0` and a password in `PANEL_PASSWORD`.
2. Restart the service.
3. From your phone, go to `http://YOUR-COMPUTER-IP:8777` with the user `admin` (or whatever you set in `PANEL_USUARIO`) and that password.

Without a password, the program won't start open to the network: that's on purpose.

## Common problems

| What you see | What's going on | What to do |
|---|---|---|
| `tenant/user ... not found` or the database doesn't answer | If you use Supabase: it paused the project for inactivity (it happens on the free plan after a week without use) | Go to [supabase.com](https://supabase.com), open the project and click **Restore** |
| `password authentication failed` | The database password is wrong | In Supabase: Project Settings → Database → Reset database password, and update `.env` |
| The Sweep page says it can't sweep | `GOOGLE_MAPS_API_KEY` is missing | Go back to step 3 |
| Google answers `REQUEST_DENIED` or 403 | The API isn't enabled, or the key is restricted to another API | Check steps 3 and 4 of [docs/google.md](google.md) |
| **Map** says "The Google map can't be shown" | The key isn't allowed to use the Maps JavaScript API | Check it in the key's restrictions: [step 4](google.md#4-create-the-key-and-allow-both-apis) |
| `address already in use` | Another LeadHunter is already running on that port | Close the other one, or change `PANEL_PUERTO` |

---

← [Back to README](../README.md)
