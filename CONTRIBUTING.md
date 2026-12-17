**English** • [Español](CONTRIBUTING.es.md)

# Contributing to LeadHunter

Thanks for wanting to help. This guide explains how to set up the project on your computer, how to test your changes and how to send a pull request.

## Contents

- [Before you start: open an issue](#before-you-start-open-an-issue)
- [Setting up the project](#setting-up-the-project)
- [Testing your changes](#testing-your-changes)
- [Where things live](#where-things-live)
- [Branches](#branches)
- [Commits](#commits)
- [Pull requests](#pull-requests)
- [If you use AI](#if-you-use-ai)
- [How a new version ships](#how-a-new-version-ships)
- [Code of conduct](#code-of-conduct)

## Before you start: open an issue

For something new or a big change, **open an [issue](https://github.com/TomasCerdeyra/LeadHunter/issues) first** saying what you want to do and why. That way we talk it over before you write code that might not get in.

A small fix, like a typo, a confusing text or a bug with its test, can go straight to a pull request.

When you open an issue you choose between **report a bug** and **suggest an improvement**: each one is a short form. For usage questions, use [Discussions](https://github.com/TomasCerdeyra/LeadHunter/discussions). For a bug, the form asks for:

- what you did,
- what you expected to happen,
- what happened instead, with the error message if there was one,
- your system (Windows, Mac or Linux).

You can write in English or Spanish. **Don't paste your Google key or real business data** in issues or pull requests.

## Setting up the project

You need **Python 3.13** and **[uv](https://docs.astral.sh/uv/)**. If you don't have them, the [installation guide](docs/instalacion.md) explains how to install them on each system.

```bash
git clone https://github.com/TomasCerdeyra/LeadHunter.git
cd LeadHunter
uv sync                    # installs everything, including the development tools
cp .env.example .env       # your settings; on Windows: copy .env.example .env
uv run leadhunter servicio # starts the panel
```

To work on the panel or the tests **you don't need a Google key**: the tests never go online. The key is only used to sweep real cities, and every sweep spends requests from your account.

Two files **are never committed**: `.env` (it holds your key) and `leadhunter.db` (your businesses). Both are already in `.gitignore`.

## Testing your changes

Before sending a pull request, these three commands must pass:

```bash
uv run pytest -q           # the tests
uvx ruff check .           # common mistakes
uvx ruff format --check .  # code formatting
```

If `ruff format --check` complains, `uvx ruff format .` fixes it for you.

The tests use pytest and **none of them go online**: calls to Google and to the businesses' websites are mocked. If your change needs the internet, mock that call in the test.

**Every change in behavior comes with its test.** If you fix a bug, first write a test that fails because of that bug, then fix it. If you touch the panel, also try it by hand in the browser, on a computer and on a phone.

On every pull request the tests run automatically on **Linux, Windows and Mac**. All three must pass.

## Where things live

| Folder | What it holds |
|---|---|
| `leadhunter/prospeccion/` | The Google Maps search: the grid sweep and the business categories |
| `leadhunter/auditoria/` | Checking each website and reading phone numbers |
| `leadhunter/web/` | The panel: FastAPI and a single HTML page (`panel.html`), with its translations in `static/locales/` |
| `leadhunter/cli.py` | The terminal commands |
| `migrations/` | Database changes, with Alembic |
| `tests/` | The tests |
| `docs/` | The docs for people who use the app: English in `docs/`, Spanish in `docs/es/` |

How it works inside, with diagrams: [docs/como-funciona.md](docs/como-funciona.md).

**If you change the database** (add a table or a column), add an Alembic migration in `migrations/`: people who already have data must keep it when they update.

**If you change something people see or use**, like a command, a button or a message, also update the README or the `docs/` guide that explains it. Docs go in both languages: when you change a file, change its twin too (`docs/` and `docs/es/`, `README.md` and `README.es.md`, `CONTRIBUTING.md` and `CONTRIBUTING.es.md`, `SECURITY.md` and `SECURITY.es.md`).

**If you add or change a panel text**, it goes in both languages:

- Page texts go in `leadhunter/web/static/locales/en.json` and `es.json`, with the same key in both. In `panel.html` they're used with `t('key')` or the `data-i18n` attribute.
- Texts built by the server (errors, notices, sweep results) go in `leadhunter/i18n.py`, with an `es` and an `en` version. Without the `Accept-Language` header the server answers in Spanish, so the terminal doesn't change.
- Write the whole sentence with variables (`"{{n}} businesses in {{city}}"`), never pieces glued together, and write the English the way you'd say it in English, not word for word.

The tests `tests/test_i18n_panel.py` and `tests/test_i18n_servidor.py` fail if a key is missing in either language.

## Branches

There are two fixed branches:

- **`main`**: the stable version, the one people download to install the app.
- **`develop`**: where changes come together and get tested before moving to `main`.

Create your branch from `develop`, with a lowercase name that says what it does:

```
feat/filter-by-neighbourhood
fix/phone-without-area-code
docs/windows-guide
```

The prefix is the same type you use in commits (see below).

## Commits

We use [Conventional Commits](https://www.conventionalcommits.org/): a type, optionally the part of the app in parentheses, and a short description.

```
<type>(<part>): <description>
```

| Type | What for |
|---|---|
| `feat` | Something new |
| `fix` | A fix |
| `docs` | Docs only |
| `refactor` | A code change that doesn't change what it does |
| `test` | Tests only |
| `chore` | Maintenance: dependencies, version, tooling |
| `ci` | GitHub's automated tests |

Real examples from the project:

```
feat(panel): follow a zone sweep live on a map
fix(panel): keep the running sweep's live map when a second launch is rejected
docs: show the map in the README and announce v1.1.0
chore: release 1.1.0
```

Commit messages are **in English**. Docs and panel texts go in both languages, English and Spanish.

Each commit must make sense on its own: the code, its test and its docs together. Better one `feat(panel): filter leads by neighbourhood` with everything inside than three separate commits for code, tests and docs.

## Pull requests

1. Push your branch and open the pull request **against `develop`**, not `main`.
2. Use a title in the same format as commits.
3. In the description, say **what changes and why**, and **how you tested it**.
4. If it solves an issue, write `Closes #N` so it closes automatically when merged.

**Keep it small.** Aim for fewer than **400 changed lines** (added plus removed): that way it can be reviewed calmly in one sitting. If your change is bigger, split it into several pull requests that can be reviewed one at a time.

When you open it, the description already has a template with these points. Before asking for a review, check:

- [ ] There's an issue for this, or it's a small fix.
- [ ] `uv run pytest -q` passes.
- [ ] `uvx ruff check .` and `uvx ruff format --check .` pass.
- [ ] The change has its test.
- [ ] If it changes something people see or use, the README or `docs/` are up to date, in both languages.
- [ ] Commits follow the format above.
- [ ] No keys, `.env`, `leadhunter.db` or real business data.
- [ ] I read the whole change, line by line.

To be merged, the automated tests must pass on all three systems.

## If you use AI

You can use AI tools to write code, but **the change is yours**: you need to understand every line and be able to explain why it's there.

- Remove anything the change doesn't need.
- Actually run the tests and report what they gave, without assuming results.
- If an AI wrote an important part, say so in the pull request.

## How a new version ships

The maintainer does this part:

1. With `develop` tested, the version number goes up in `pyproject.toml` and `leadhunter/__init__.py` (for example, `chore: release 1.2.0`).
2. A pull request from `develop` to `main` is opened and merged with the tests green.
3. A [Release](https://github.com/TomasCerdeyra/LeadHunter/releases) is published with the tag `vX.Y.Z`, a title that says the main thing, and the notes: what's new, what was fixed and how to update. The notes go in English first, with the Spanish version in a collapsible block.

Version numbers follow [semantic versioning](https://semver.org/): the last one goes up with fixes (1.1.**1**), the middle one with new features (1.**2**.0) and the first one when something stops working as before (**2**.0.0).

## Code of conduct

Be kind to people. We're building something together. Security issues are reported privately, as [SECURITY.md](SECURITY.md) explains.

- Criticize the code, not the people.
- In reviews, say what you'd change and why.
- If someone is just starting out, give them a hand.
