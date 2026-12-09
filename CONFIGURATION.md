# Lunch Casino configuration

A small Flask lunch voter: pick food options, pass, spin a weighted tie-breaker, and keep daily history. Team members, food choices, menu sources, language dictionaries, and theme schedules are editable data files.

## Run locally

Use Python 3.11 or newer:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

Open <http://127.0.0.1:5000>. A fresh checkout has three example voters, three example food choices, no menu fetches, no online translation, no theme schedule, and no recorded votes. `host` and `port` in configuration change the listening address and port; `CAVEVOTE_HOST` and `CAVEVOTE_PORT` override them. This is a trusted-team app without authentication: anyone who can reach it can view votes/history and vote or spin as another member. Put access control in front of it before exposing it outside your team. Flask's built-in server is for local use.

## Configure your team

```sh
mkdir -p local
[ -e local/config.json ] || cp config.example.json local/config.json
```

If `local/config.json` already exists, edit it instead of overwriting it. This directory is ignored by Git. Restart the app after changing configuration. An explicit `CAVEVOTE_CONFIG=/path/to/config.json` selects another file; relative paths in configuration resolve from the project directory.

Edit the lists directly:

```json
{
  "title": "Our Lunch Vote",
  "users": ["Alex", "Sam", "Jordan", "Taylor"],
  "options": ["Pizza", "Salad", "Sandwiches", "Soup"],
  "languages": ["en", "de"],
  "default_language": "en"
}
```

Omitted fields use `config.example.json` defaults. Names and options must be unique, nonempty strings. Names are voter identifiers; renaming a person starts a distinct history identity. Adding members or options during a day preserves existing ballots. After configuration reload, removed members disappear from the current voter picker and cannot submit new votes, but their saved votes still count for that day. Removed food options remain votable for an already recorded day and disappear the next day. Past daily records are retained.

`special_outcome` sets the tie-breaker's text, and `special_weight` sets its positive relative weight (default `0.1` versus `1` per tied food option). A sole leader wins outright. The special outcome is not a selectable food option. Keep its identifier unchanged once history exists to keep historical special-outcome statistics comparable.

## Add menu sources

Menu sources are optional and independent of voting choices. Add an item to `menu_sources` in your private config. A link needs no scraper and never fetches the URL on the server:

```json
{"name": "Neighborhood Cafe", "url": "https://example.com/menu"}
```

A manually maintained menu also needs no network:

```json
{
  "name": "Lunch counter",
  "kind": "inline",
  "language": "en",
  "sections": [
    {"title": "Today", "items": [{"name": "Soup", "desc": "With bread", "price": "8.00"}]}
  ]
}
```

Put these objects inside the `menu_sources` list; add their names to `options` separately if they should be votable. `url` is optional for inline menus. URLs must use HTTP or HTTPS without embedded credentials.

Reusable scraper adapters are available for matching source formats:

| `kind` | Expected source format |
| --- | --- |
| `weekly_text` | HTML text following a `Weekly Menu` heading, split by German weekday labels; optional `heading` override |
| `dated_text` | Daily rows ending in `DD.MM.YYYY`, plus a `Weekly Specials` section |
| `food2050` | Food2050 weekly menu HTML; app adds week/year/day query parameters |
| `heading_list` | Embedded weekday `header`/`bodytext` JSON with `<h4>` item headings |
| `pdf_columns` | German weekday PDF table with `Mittags-Hit` headings; requires `pdftotext` on `PATH` |

Configure `url` for the visible link, optional `fetch_url` for the actual HTML/PDF endpoint, `language` for the source text, and optional `weekdays_only: true`. Adapters are format-specific; a different website may need a new function registered in `menus.ADAPTERS`. Adding a configured scraper opts into server-side requests to that source. Failures leave the rest of the page usable. Generic defaults make no scraper requests.

## Add or correct translations

**Interface:** `locales/en.json` lists source-text keys and `{placeholders}`. Copy it to `locales/fr.json`, translate the values, set `_name` to the language's display name, and add `"fr"` to `languages` in your config. Public locale files are shareable. For private wording, put the same object in `local/translations/ui.fr.json` instead. Missing entries fall back to English. Preserve placeholders exactly. `default_language` must be in `languages`; visitors can choose another configured language with the picker.

**Menus:** create `local/translations/menu.fr.json` with source text mapped to the desired wording:

```json
{
  "Soup": "Soupe",
  "Lunch": "Déjeuner"
}
```

Menu dictionaries work for any configured language and override automatic translations. They are read on each menu request. Unknown text stays in its source language. The bundled generic German-to-English glossary also works offline. `translations_dir` changes the private dictionary directory.

`menu_translation_online` defaults to `false`. Setting it to `true` opts into sending untranslated menu text to Google translation endpoints. Generated translations go to `translation_cache` (default `data/translations.json`), separate from editable dictionaries; language pairs have separate cache entries. Avoid sending confidential text. Menu language follows the interface language.

## Themes

Theme assets are under `themes/<name>/`. Each theme may provide `theme.css`, `theme.js`, and a `theme.json` title/emoji. The picker lists available themes. The public `themes/schedule.json` is empty so a checkout does not inherit a team's holiday preferences.

To enable automatic themes, create `local/theme-schedule.json`, then set `theme_schedule` to that path:

```json
{"winter": [["12-01", "12-31"]], "summer": [["06-01", "08-31"]]}
```

First matching entry wins; ranges can wrap New Year. Existing calendar expressions such as `easter-10` are supported. `THEME=none` disables automatic themes; `THEME=<folder>` selects a fixed theme. A visitor's picker choice takes precedence.

## Private data and sharing

SQLite history is stored in `data/cavevote.sqlite3`, or the path in `CAVEVOTE_DATABASE`. Keep `local/` and `data/` backed up privately; use SQLite's backup API for a live database. See [HISTORY.md](HISTORY.md) for persistence and migration details.

`.gitignore` excludes private configuration, database files and sidecars, caches, logs, PIDs, environments, credentials, backups, and local archives. It does **not** remove files already tracked by Git, scrub past commits, prevent `git add -f`, or protect data served over HTTP. Keep custom secrets and private files inside `local/` or `data/`; arbitrary filenames elsewhere are not guaranteed to be excluded.

Before publishing, inspect the actual repository's tracked files and history. Check candidate files with `git status --short`, `git ls-files`, and `git check-ignore -v <private-file>`. Do not share a raw directory archive: it includes ignored files. Export only a reviewed, clean set of public source files. If private content was previously committed, a `.gitignore` change alone is insufficient.

## Tests

```sh
.venv/bin/python -B -m unittest discover -s tests -v
```

Tests use temporary databases and synthetic people/menu fixtures. They do not need live menu websites or the deployment's history.
