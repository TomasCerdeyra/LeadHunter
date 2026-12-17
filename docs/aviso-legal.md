**English** • [Español](es/aviso-legal.md)

← [Back to README](../README.md)

# Legal notice

**Read it before using LeadHunter.**

## Whoever uses it is responsible

LeadHunter is a software tool. Those of us who publish it have no control over how, where or what for each person uses it.

**Each user is solely responsible** for:

- following the terms of service of the providers they connect (Google Maps Platform, Supabase and any other);
- following the personal data protection laws of their country (in Argentina, Law 25,326) and of the countries of the businesses they look up;
- following the rules on commercial messages and unsolicited advertising when they contact a business;
- the costs their accounts run up, Google bills included;
- the security of their keys and their database.

Using LeadHunter means accepting that responsibility.

## No warranty

The software is provided **"as is"**, without warranty of any kind, as the [MIT license](../LICENSE) says. Those of us who publish it are not liable for damages, data loss, costs, penalties or third-party claims arising from its use.

The data it brings in (phone numbers, opening hours, business status) may be outdated or wrong. Check it before relying on it.

## Google Maps Platform

Business data comes from Google's Places API and is subject to its [terms of service](https://cloud.google.com/maps-platform/terms). Among other things, those terms:

- **limit what data can be stored and for how long.** The general rule is that Google content can't be stored except where expressly allowed (section 3.2.3(b) of the [terms](https://cloud.google.com/maps-platform/terms)). For the Places API, the [service-specific terms](https://cloud.google.com/maps-platform/terms/maps-service-terms) (section 15.3) allow storing latitude and longitude for up to 30 consecutive days, and the place ID (`place_id`) has no limit.
- **forbid building a directory or listing** from its content to redistribute or sell it. That's why the `exportar` command doesn't export Google data.
- **require that, if their data is shown on a map, it's a Google map** ([Places API policies](https://developers.google.com/maps/documentation/places/web-service/policies)). That's why the **Map** page uses Google's Maps JavaScript API, which is billed per map load: each load is charged to your account, with the caps explained in [the Google key guide](google.md#the-map).

### What LeadHunter does with Google data

LeadHunter **doesn't delete anything on its own**. Deciding how long you keep the data in your database is **your responsibility**.

To help you follow the terms, the `uv run leadhunter purgar-google` command deletes everything it got from Google more than 30 days ago: name, address, phone, website, the full place details, reviews and location. With `--simular` it tells you how many businesses it would touch, without deleting anything.

- **What's yours is kept:** the `place_id`, the city and category you searched, the diagnosis and what the audit found on the business's website.
- **The business disappears** from the panel until you sweep the city again. Sweeping it refreshes the data.
- **It's the minimum, not full compliance.** A strict reading of the terms doesn't allow storing the name, address or reviews even for 30 days.

Read the current terms: they change, and what counts is what they say, not this summary.

## Other data sources

- **Overture Maps:** CDLA-Permissive 2.0, Apache 2.0 and CC0 licenses, depending on the source. What's exported from Overture carries its attribution.
- **OpenStreetMap:** ODbL license. A database that mixes in OpenStreetMap data must be published under the same license; that's why `exportar` doesn't include it either.

## Contacting businesses

LeadHunter doesn't send messages, emails or calls: it only builds a database. What you do with it is on you. Respect people who don't want to be contacted, don't send bulk messages and follow each channel's rules (for example, WhatsApp's policies).

## No affiliation with the brands

LeadHunter is not affiliated with, endorsed or sponsored by Google, Supabase, the Overture Maps Foundation or OpenStreetMap. Their names are used only to describe what the program connects to.

---

← [Back to README](../README.md)
