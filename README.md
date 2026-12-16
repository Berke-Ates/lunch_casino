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

Open <http://127.0.0.1:5000>. Enter your name to join the vote. Cavevote remembers it in this browser, and you can change it from the voting page. Example food choices included. Actual lunch sold separately.

## Bring your crew

```sh
mkdir -p local
[ -e local/config.json ] || cp config.example.json local/config.json
```

Edit `options` in `local/config.json`, then restart. Existing config stays intact. Git ignores `local/`.

Add languages, menu sources, themes, and your own wording through the [configuration guide](CONFIGURATION.md). [History details](HISTORY.md) explain what gets saved.

Built for trusted teams. Anyone with access can view votes and history and choose a display name. A different browser or cleared cookies creates a separate voter. Add access control before sharing beyond your team.

## License

[Lunch Casino Noncommercial License 1.1](LICENSE). Fork it, spin it, feed your team.

