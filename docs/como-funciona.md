**English** • [Español](es/como-funciona.md)

← [Back to README](../README.md)

# How it works

LeadHunter does three things, always in the same order: it **finds** a city's businesses, **checks** each one's website and **saves** the result with a score.

```mermaid
flowchart LR
    subgraph P["1 · Find"]
        A["City"] --> B["Google Maps<br/>(Places API)"]
    end
    subgraph R["2 · Check"]
        C["Visits each<br/>business's website"] --> D["Diagnosis<br/>+ contacts"]
    end
    subgraph G["3 · Save"]
        E["Database<br/>with score"]
    end
    B --> C
    D --> E
```

## 1. Finding the businesses

You pick the city and how many requests to spend, from the **Sweep** section of the panel.

LeadHunter splits the city into a grid and asks Google for the businesses in each square, **starting from the center**. Each request brings at most 20 businesses. If a square comes back full, there are probably more, so it splits it into 4 and asks again.

```mermaid
flowchart TD
    A["2 km square"] --> B{"Did Google return<br/>20 businesses?"}
    B -- "No: that's all of them" --> C["Done ✅"]
    B -- "Yes: there may be more" --> D["Split it into 4<br/>smaller squares"]
    D --> A
```

That way, the center (where there are many businesses) gets a detailed look, and the outskirts (where there are few) are covered with few requests.

What will **never** buy a website from a freelancer (hotels, schools, banks, churches, government offices, factories) is excluded in the same request.

**If the requests run out**, the remaining squares are saved. **Continue** picks up from there, without paying again for what was already searched.

There's a second mode, **By category**, that searches by text ("gym", "hair salon"). It's useful for something specific, but it misses many businesses: Google has lots of small shops listed as just "store" or "service".

## 2. Checking each business

For each new business, LeadHunter visits its website (if it has one) and gives it a **diagnosis**:

```mermaid
flowchart TD
    A["Business"] --> B{"Does it have<br/>a website?"}
    B -- "No" --> C{"Does it have Instagram or Facebook<br/>under its name?"}
    C -- "Yes" --> SR["SOLO_REDES"]
    C -- "No" --> SW["SIN_WEB"]
    B -- "Yes" --> D{"Does it load?"}
    D -- "No" --> WC["WEB_CAIDA"]
    D -- "Yes" --> E{"Does it have problems?<br/>not mobile-friendly,<br/>very slow, no HTTPS"}
    E -- "Yes" --> WD["WEB_DEFICIENTE"]
    E -- "No" --> F{"Is it very old?<br/>Flash, © 2011..."}
    F -- "Yes" --> WV["WEB_VIEJA"]
    F -- "No" --> OK["WEB_OK"]
```

The diagnosis codes are stored in Spanish; the panel shows them in your language.

| Diagnosis | What it means | Is it a lead? |
|---|---|---|
| `SOLO_REDES` | Social media only | Yes, the best |
| `SIN_WEB` | Nothing at all | Yes |
| `WEB_CAIDA` | Has a domain but it doesn't load | Yes |
| `WEB_DEFICIENTE` | Loads, but with problems that can be measured | Yes |
| `WEB_VIEJA` | Works, but it's more than 10 years old | For a redesign |
| `WEB_OK` | Works fine | No |

Some cases that look like a website and aren't, or look broken and aren't:

- **Not their website.** If the "website" is a listing in a directory, a menu on a delivery platform or a booking page, it counts as `SIN_WEB` (or `SOLO_REDES` if it has a profile under its name). The same if the domain just redirects to Instagram or WhatsApp. In that last case, the WhatsApp number is kept as the business's phone.
- **Closed shop.** An online store that was shut down or suspended counts as `SIN_WEB`.
- **Built with JavaScript.** Many modern websites arrive empty and fill in inside the browser. Those aren't flagged for having little text.
- **Protected against bots.** If the website shows an anti-bot check, it's alive but can't be checked. It stays as `WEB_OK`, not as down.

In the same visit it looks for **phone numbers, email, Instagram, Facebook and WhatsApp** published on the website. No phone number is lost: if the website has none, the one Google gave is kept.

A business is only discarded if it has **no** way to be contacted.

## 3. The score

Each business has a score from **0 to 100** that says how good a lead it is. It adds up four parts:

```mermaid
pie showData
    title Where the 100 points come from
    "Needs a website" : 30
    "Can be contacted" : 25
    "Is active" : 25
    "Has customers" : 20
```

| Part | Points | How it's earned |
|---|---|---|
| **Needs a website** | up to 30 | No website or social media only: 30. Website down: 25. Outdated: 20. Poor: 15 |
| **Can be contacted** | up to 25 | Mobile: 25. Other phone: 15. Email only: 10. Instagram adds 5 |
| **Is active** | up to 25 | A Google review from the last year: 25. WhatsApp published: 20. Website that responds: 15 |
| **Has customers** | up to 20 | By number of reviews: 50 or more give 20 |

A business Google marks as **closed** doesn't go above 10.

In the panel: **70+** are good, **80+** very good and **90+** the best ones to call first.

## Phone numbers

Numbers are read with the rules of the city's country, using phonenumbers (Google's library). That's how a mobile is told apart from a landline. In Argentina, it also adds the 9 that Google usually leaves out of mobile numbers.

## What keeps running

`uv run leadhunter servicio` keeps the panel running along with a process that **checks** new businesses. That process **never goes searching on its own**: requests to Google only go out when you start a sweep.

```mermaid
flowchart LR
    U["You, from the panel"] -- "Sweep" --> G["Google<br/>(spends requests)"]
    G --> BD[("Database")]
    S["Background process"] -- "checks websites<br/>(free)" --> BD
    BD --> P["Panel: list, filters,<br/>cards and map"]
```

**The safeguards:**

- A cap on Google requests per day (200) and per month (900). You change them in **Settings** (⚙).
- A cap on Google map loads per day (300) and per month (9,000). Each time the **Map** page opens, one load is counted before requesting the map; once the cap is reached, a notice shows instead of the map.
- With Supabase, at 90% of the free plan's 500 MB it doesn't start new sweeps.
- One sweep at a time.

## What it's built with

| | |
|---|---|
| Language | Python 3.13, with [uv](https://docs.astral.sh/uv/) |
| Database | A local SQLite file, or PostgreSQL (Supabase) if configured. With SQLAlchemy and Alembic |
| Business data | Google Places API (New). Free alternatives: Overture Maps and OpenStreetMap |
| Website checks | httpx and BeautifulSoup |
| Phone numbers | phonenumbers (Google's library) |
| Panel | FastAPI and a single HTML page. Google map (Maps JavaScript API); Leaflet and OpenStreetMap for the live sweep |
| Terminal | Typer and Rich |
| Tests | pytest. None of them use the internet |

If you want the details of how this way of sweeping was chosen, with the measurements, they're in [barrido-google.md](barrido-google.md).

---

← [Back to README](../README.md)
