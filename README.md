# 🎰 Lunch Casino

Your team's hardest daily decision, now with a wheel.
Vote for lunch spots and spin to settle ties.

## Get the table running

Python 3.11+:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

Open <http://127.0.0.1:5000>. Example voters and food choices included. Actual lunch sold separately.

## Bring your crew

```sh
mkdir -p local
[ -e local/config.json ] || cp config.example.json local/config.json
```

Edit `users` and `options` in `local/config.json`, then restart. Existing config stays intact; `local/` is ignored by Git.

Add languages, menu sources, themes, and your own wording through the [configuration guide](CONFIGURATION.md). [History details](HISTORY.md) explain what gets saved.

Built for trusted teams: no authentication. Anyone with access can view votes and vote or spin as another member. Add access control before sharing beyond your team.

## License

[Lunch Casino Noncommercial License 1.0](LICENSE). Fork it, spin it, feed your team.

