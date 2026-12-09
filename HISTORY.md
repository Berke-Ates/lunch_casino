# Persistent voting history

Votes, passes, custom options, and wheel outcomes are stored in SQLite. The default path is `data/cavevote.sqlite3`; set `CAVEVOTE_DATABASE` to choose another path. The database and its journal/WAL/SHM sidecars are private runtime files excluded by `.gitignore`.

The `/history` page shows 7-day, 30-day, and all-time statistics plus a flat daily list. Restaurant picks count once per voter and day. Passes count as responses, not restaurant votes. The configured special tie-breaker outcome is not counted as a restaurant win. Empty reads do not create recorded days.

The saved daily roster preserves historical participation denominators. New configured members and food options can join the current day without discarding existing votes or the winner. After configuration reload, removed members disappear from the current voter picker and cannot submit new votes; their existing ballots remain saved and still count for that day. Removed food options remain votable for an already recorded day and disappear the next day. Historical records remain unchanged. Restart after editing team configuration. Changing a person's name changes their identity in future records; renaming the special outcome can change how old results are classified.

## Backups

Keep database backups and `local/` configuration outside public source exports. For an active database, use SQLite's backup API rather than copying only the main file while a write may be in progress:

```python
import sqlite3

with sqlite3.connect("data/cavevote.sqlite3") as source:
    with sqlite3.connect("data/private-backup.sqlite3") as backup:
        source.backup(backup)
```

To move a deployment, restore its private configuration and database together, then verify the roster, ballots, and winner before allowing new votes. Never copy a team's database into a public example.

## Legacy in-memory migration

For an older in-memory deployment, capture its `/state.json` response privately before stopping it. `HistoryStore.import_snapshot(snapshot, users, options, pass_value)` imports a legacy snapshot only when that date does not already exist; it does not overwrite recorded days. See `history_store.py` for its interface. No earlier history can be reconstructed if it was never saved.

Run regression tests with:

```sh
.venv/bin/python -B -m unittest discover -s tests -v
```
