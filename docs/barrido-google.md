**English** • [Español](es/barrido-google.md)

← [Back to README](../README.md)

# How to sweep a city with Google: what was tried and what worked

Measurements taken in San Pedro (Buenos Aires) on December 2, 2026, with real
requests to the Places API (New). LeadHunter's area sweep comes from here.

## The conclusion, in short

**Sweep the whole area and assign the category afterwards**, instead of
searching category by category:

- **Nearby Search** (not Text Search), sorted **by distance**.
- **No list of what we want**: what is surely not a customer is excluded by
  **primary type** (`excludedPrimaryTypes`) and everything else comes in.
- **If a circle returns 20 (the limit), split it into 4** and search again:
  hitting the limit means businesses were left out.
- **The center first**, which is where there are the most businesses per request.
- Each lead's category is its Google type, translated with the catalog.
  In San Pedro 29% came with a generic type ("Store", "Services"); in
  those cases the category is guessed from the name when possible.

## What was measured

### 1. Searching by category misses most businesses

Beauty sweep: 9 requests, **4 businesses**. The same center cell:

| Search (Text Search) | Businesses |
|---|---|
| "centros de estética y peluquerías" (beauty centers and hair salons) + type `beauty_salon` (the catalog's) | 4 |
| "peluquería" (hair salon), no type | 20 (full page) |
| "centro de estética" (beauty center), no type | 20 (full page) |

Two causes: the phrase with "and" joins two categories and Google takes it
almost literally, and the `beauty_salon` type leaves out hair salons
(`hair_salon`), barber shops (`barber_shop`) and nail salons (`nail_salon`).
Real estate agencies gave 28 businesses with 9 requests: about 3 per request.

### 2. By area, with a list of 50 types: better, but incomplete

Nearby Search over the same 9 cells of 2 km, with `includedTypes` = 50 small
business types: **98 businesses with 9 requests** (about 11 per request), 84
without a website, none already in the database. But 8 of the 9 cells hit the
limit of 20.

### 3. Excluding what's useless beats including what we want

Same circle, three filters (sorted by distance):

| Filter | Junk out of 20 (center / another cell) |
|---|---|
| None | 1 / 4 (church, square, government office) |
| `excludedPrimaryTypes` (junk) | 0 / 1 |
| `includedTypes` (50 types) | 2 / 0 (supermarkets) |

Covering the center cell thoroughly with the exclusion: **905 places with 90
requests**, and there were still 133 sub-cells left unchecked. Of those 905,
about 559 are small shops or services, and **only 258 have a type from the
list of 50**. About 115 of the missing ones are listed by Google as just
`store` or `service`: feed store, locksmith, bike shop, religious goods store,
exhaust repair, fresh pasta maker. They're exactly the owner-run businesses. A
list of "what we want" never finds them.

What takes the most room without being a customer: lodging (150 of 905, nearly
all rental apartments and country houses), factories, offices of large
companies, lenders, schools and places with no type. Those go on the exclusion
list.

### 4. What it costs

- Google charges **per request**, not per business, and Nearby returns **20 at
  most, with no pages**.
- In the center of San Pedro, about 2.8 businesses with a phone and no website
  per request. By category, between 0.4 and 3 businesses per request in total.
- Covering an entire city of ~60,000 people costs **several hundred requests**
  (an estimate, not measured end to end). That's why the sweep stops at the
  budget and picks up where it left off.

## What Google's documentation says

- **There's no way to download all the places in an area.** The API is for
  searching, and every search has a limit.
- **Text Search**: 60 results at most (3 pages of 20), a single phrase and
  **a single** `includedType`. `locationRestriction` only accepts a rectangle.
- **Nearby Search**: no phrase, a circle of up to 50 km, **20 results at most
  and no pages**. It accepts up to **50 types** in each list
  (`includedTypes`, `excludedTypes`, `includedPrimaryTypes`,
  `excludedPrimaryTypes`). `rankPreference`: `POPULARITY` (the default) or
  `DISTANCE`.
- With no types and sorted by popularity, Nearby returns squares, hospitals and
  hotels (tested in Baradero on 11/27: not one customer in 20).
- The valid types are the ones in Google's Table A. Some that seem obvious,
  like `optician` or `psychologist`, don't exist.

Sources: [Nearby Search (New)](https://developers.google.com/maps/documentation/places/web-service/nearby-search),
[Text Search (New)](https://developers.google.com/maps/documentation/places/web-service/text-search),
[Place types](https://developers.google.com/maps/documentation/places/web-service/place-types).

## How others do it

It's a common problem and the recipe is always the same: a grid of cells, a
search with some filter per cell, **split the cell that hits the limit** and
remove duplicates by `place_id`. People do it with H3 hexagons, with a quadtree
or by adding points at half the radius:
[Apify, Places API limits](https://blog.apify.com/google-places-api-limits/),
[Apify Radar Search](https://apify.com/alexey/google-maps-radar-search).

The "download everything" alternative is an open dataset like Overture, but in
Argentina it comes with low confidence (a 2024 analysis gives 0.4% of places
with high confidence).

---

← [Back to README](../README.md)
