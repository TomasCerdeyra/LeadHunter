**English** • [Español](es/comandos.md)

← [Back to README](../README.md)

# Commands

Almost everything is done from the panel. The terminal does the same and a few things more.

All of them run with `uv run leadhunter <command>`. To see each one's options: `uv run leadhunter <command> --help`.

The commands, their options and what they print are in Spanish: the terminal hasn't been translated yet.

## Everyday

| Command | What for |
|---|---|
| `servicio` | Starts the panel and the process that checks new businesses. It keeps running |
| `panel` | Just the panel (if the service is already running, it opens the browser) |
| `leads` | Lists the saved leads, best first |
| `ver <id>` | A business's full card |
| `estado` | How many businesses are at each stage |

## Finding and checking

| Command | What for |
|---|---|
| `prospectar` | Searches one category in a city (`--dry-run` to try it without saving) |
| `auditar` | Checks the websites of the businesses still pending |
| `ciclo` | A single round of checks |
| `rubros` | The categories you can search |
| `objetivos` | The swept cities and how much is left in each one |

## Analyzing

| Command | What for |
|---|---|
| `informe` | What share of each category has no website in a city |
| `censo` | A city's businesses sorted by address, to walk through it |
| `rendimiento` | Which category gives the most leads per business found |
| `exportar` | Exports to CSV or JSON. It only exports Overture Maps data: Google's can't be redistributed (see the [legal notice](aviso-legal.md)) |

## Maintenance

| Command | What for |
|---|---|
| `config` | Shows the active settings, without showing the keys |
| `salud` | How much space the database takes up and how much is left |
| `rediagnosticar` | Recalculates the `SOLO_REDES` ones if the criteria change (`--aplicar` to save) |
| `rediagnosticar-web-vieja` | Looks for outdated websites among the ones marked OK (`--aplicar` to save) |
| `reauditar-webs` | Checks the saved businesses' websites again with the current criteria (`--aplicar` to save; stop the agent first) |
| `comparar` | Compares which data source brings more businesses with contact details |
| `purgar-google` | Deletes Google data older than 30 days (`--simular` to only count). LeadHunter doesn't run it on its own |

`rediagnosticar-web-vieja` also has its own button in the panel, at the bottom of **Analysis**, with a trial mode that doesn't touch anything.

## For development

```bash
uv run pytest          # runs the tests (none of them use the internet)
```

---

← [Back to README](../README.md)
