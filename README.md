<a id="top"></a>
<div align="center">

<img src="docs/img/logo.svg" width="110" alt="LeadHunter logo: a row of grey dots with one green dot standing out" />

<h1>LeadHunter</h1>

<p><strong>Find the businesses in your city that still don't have a website.</strong></p>

<p><strong>English</strong> &bull; <a href="README.es.md">Español</a></p>

<p>
<a href="https://github.com/TomasCerdeyra/LeadHunter/releases/latest"><img src="https://img.shields.io/github/v/release/TomasCerdeyra/LeadHunter?style=for-the-badge&labelColor=0d1014&color=34d399&label=version" alt="Version"></a>
<a href="https://github.com/TomasCerdeyra/LeadHunter/stargazers"><img src="https://img.shields.io/github/stars/TomasCerdeyra/LeadHunter?style=for-the-badge&labelColor=0d1014&color=34d399&label=stars" alt="Stars"></a>
<img src="https://img.shields.io/badge/Mac%20%C2%B7%20Linux%20%C2%B7%20Windows-10b981?style=for-the-badge&labelColor=0d1014" alt="Mac, Linux and Windows">
<a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-10b981?style=for-the-badge&labelColor=0d1014" alt="MIT license"></a>
</p>

<p>
<a href="#installation"><strong>Installation</strong></a> &bull;
<a href="#how-to-use-it"><strong>How to use it</strong></a> &bull;
<a href="#documentation"><strong>Documentation</strong></a> &bull;
<a href="CONTRIBUTING.md"><strong>Contributing</strong></a>
</p>

</div>

> [!NOTE]
> **New in v1.4.0:** the panel now speaks **English and Spanish**. Switch with the **ES / EN** button at the top; it remembers your choice. [See what's new](https://github.com/TomasCerdeyra/LeadHunter/releases/tag/v1.4.0).

Give it a city: LeadHunter sweeps it with Google Maps, checks each business's website and hands you a **ranked list of the best leads** to offer a website to, with phone, WhatsApp, email and social links.

<div align="center">

![Filtering leads, opening a lead card and browsing them on the Google map](docs/img/demo.gif)

<sub>Screenshots show the Spanish panel and made-up businesses.</sub>

</div>

```mermaid
flowchart LR
    A["🗺️ You pick a city"] --> B["🔎 It finds the businesses<br/>on Google Maps"]
    B --> C["🌐 It checks<br/>each website"]
    C --> D["📋 A lead list<br/>with phone, email and score"]
```

<sub>⭐ **If it helps you, leave a star:** it helps more people find it.</sub>

---

## Installation

### What you need

| | What for | Cost |
|---|---|---|
| **[uv](https://docs.astral.sh/uv/)** | Installs and runs the app (downloads Python 3.13 for you) | Free |
| A **Google API key** | Finding businesses and showing them on the map | 1,000 searches and 10,000 map loads free per month |

### In 5 steps

The commands are the same on Mac, Linux and Windows, except two noted below.

```bash
git clone https://github.com/TomasCerdeyra/LeadHunter.git   # 1. get the project
cd LeadHunter
uv sync                                                      # 2. install the dependencies
cp .env.example .env                                         # 3. create your settings file
```

4. Open `.env` and set `GOOGLE_MAPS_API_KEY` to your Google key. → **[How to get one](docs/google.md)** (in Spanish)

   > [!IMPORTANT]
   > The key must allow **two** APIs: **Places API (New)** to search and **Maps JavaScript API** for the map.

5. Start it:

   ```bash
   uv run leadhunter servicio
   ```

   Open **http://127.0.0.1:8777** in your browser. The first time, it creates its tables by itself.

> **On Windows** use PowerShell. Install uv with
> `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`,
> and for step 3 type `copy .env.example .env`. You also need [Git](https://git-scm.com/download/win).

The database is a local file created automatically. If you'd rather have it in the cloud, you can use [Supabase](docs/supabase.md) (optional).

**Something not working?** The full guide, with the usual errors, is in **[Installation →](docs/instalacion.md)** (in Spanish)

<div align="right"><a href="#top">↑ Back to top</a></div>

---

## How to use it

### 1. Set how much to spend, with no surprise bills

The first time you open the panel this dialog shows up. Later you open it any time with the gear ⚙.

> The panel is in English and Spanish: the **ES / EN** button at the top switches the language. The first time, it follows your browser's language.

Google gives **1,000 searches** and **10,000 map loads** free per month. LeadHunter stops **before** that:

| | Per day | Per month |
|---|---|---|
| Requests to find businesses | 200 | 900 |
| Map loads | 300 | 9,000 |

You can raise them right there; to go past the free tier, the panel asks you to confirm you know Google will charge for it. For reference, 900 requests find about **2,500 businesses**.

In the same dialog you can pick the **country you search in** (optional): cities show up faster and only from that country.

![Dialog to set the Google requests and map loads](docs/img/configuracion.png)

**[What it costs and how it's counted →](docs/google.md#cuánto-cuesta)** (in Spanish)

### 2. Sweep a city: any town, in any country

In **Sweep**, type the city (for example `San Pedro`) and pick the right one from the list, with its province and country. Set how many requests you want to spend and press **Sweep**.

While it sweeps, a map shows the city split into areas: **green** what's done, **grey** what's left and **yellow** the one it's searching. When it finishes, LeadHunter checks the website of every new business on its own.

If the requests run out first, the city stays **in progress**: **Continue** picks up where it stopped, without paying again for what was already searched.

![Page to sweep a city](docs/img/barrido.png)

**[How the sweep works inside →](docs/como-funciona.md)** (in Spanish)

### 3. See the leads: best first

**Leads** lists the businesses sorted by score: at the top, the ones that most need a website and are easiest to reach. Each one has buttons to message it on WhatsApp or open its Instagram.

- **Mobile numbers only** keeps the ones with a WhatsApp number.
- **Hide contacted** removes the ones you already marked.
- The **new** tag flags the ones added since your last visit.

Click one to open its card: what Google says (stars, reviews, whether it's open) and the **Contacted** or **Dismiss** buttons, with a note to remember (for example, "call on Monday").

![Lead list in the panel](docs/img/prospectos.png)

> Google's terms limit how long its data can be kept, and following them is the responsibility of whoever runs the app. To delete data older than 30 days: `uv run leadhunter purgar-google`. → [Legal notice](docs/aviso-legal.md) (in Spanish)

### 4. Browse the map: Google's map, with your leads on top

In **Map** you pick a city and see its leads on the Google map, with the city boundary and, in grey, the areas still to sweep.

- Each dot's color is its score: **green** 80 or more, **yellow** 60 to 79, **grey** under 60.
- The list on the left shows only what's on screen: zoom into a neighborhood and the list follows.
- Click a business in the list and the map flies to it; click a dot and its card opens with phone, WhatsApp and social links.
- From a lead's card in Leads, **see on the map** takes you straight to that business.
- Above the map, a small bar shows the **map loads used this month** against your cap.

Each time you open the page it uses one map load. When the cap is reached, a notice shows instead of the map: past 10,000 in a month, **Google charges you, not LeadHunter**.

![Google map with a city's leads and the areas still to sweep](docs/img/mapa.png)

**[How map loads are counted →](docs/google.md#el-mapa)** (in Spanish)

### 5. See which categories pay off: where the opportunity is

**Analysis** shows, per city, which business categories have the most businesses without a website. At the bottom is the app's status: the database, the agent and the website review.

![Analysis of categories without a website](docs/img/analisis.png)

<div align="right"><a href="#top">↑ Back to top</a></div>

---

## Documentation

The guides are in Spanish for now.

| Guide | What you'll find |
|---|---|
| **[Google API key](docs/google.md)** | How to get it, what it costs and how not to overspend |
| **[Installation](docs/instalacion.md)** | Step by step and troubleshooting |
| **[Cloud database](docs/supabase.md)** | Optional: use Supabase instead of the local file |
| **[How it works](docs/como-funciona.md)** | What it does inside, with diagrams |
| **[Commands](docs/comandos.md)** | What you can do from the terminal |
| **[Legal notice](docs/aviso-legal.md)** | **Read it before using the app** |

## Development

Pull requests go to the **`develop`** branch, not `main`. How to set up the project, run the tests and write commits: **[Contributing →](CONTRIBUTING.md)** (in Spanish)

## Legal notice

LeadHunter is a tool. **Each person who uses it is responsible** for following the Google Maps Platform terms, data protection laws and the rules on commercial messages in their country. The software is provided "as is", without warranty. → [Full legal notice](docs/aviso-legal.md) (in Spanish)

## License

[MIT](LICENSE).

<div align="right"><a href="#top">↑ Back to top</a></div>
