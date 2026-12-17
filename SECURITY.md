**English** • [Español](SECURITY.es.md)

# Security

## How to report a vulnerability

**Don't open a public issue.** Everyone can see an issue, and a security flaw published before it's fixed puts everyone who uses LeadHunter at risk.

Report it privately through GitHub:

1. Go to the repository's **[Security](https://github.com/TomasCerdeyra/LeadHunter/security)** tab.
2. Click **Report a vulnerability**.
3. Tell us what you found, how to reproduce it and what someone could do with it.

Only the maintainers see the report. The conversation continues there, privately, until the fix ships. Once it's published, the report can be made public with your name, if you want. You can write in English or Spanish.

## What counts as a vulnerability

For example:

- Getting into the panel without the password when it's open to the network (`PANEL_HOST=0.0.0.0` with `PANEL_PASSWORD`).
- The Google key or the database password showing up in the logs, in the panel or in an exported file.
- A website checked by LeadHunter managing to run code or read files on your computer.

An ordinary bug, like a button that doesn't work or a value read wrong, goes in an [issue](https://github.com/TomasCerdeyra/LeadHunter/issues/new/choose).

## Versions that get fixes

Security fixes ship in the **latest version**. If you're on an older one, update:

```bash
git pull
uv sync
```

## Keeping your data safe

- Never upload your `.env` file or `leadhunter.db` anywhere: they hold your key and your businesses.
- If your Google key leaked, delete it and create a new one in Google Cloud ([how](docs/google.md)).
- Don't open the panel to the internet. To use it from your phone on your home network, follow [this guide](docs/instalacion.md#see-the-panel-from-your-phone).
