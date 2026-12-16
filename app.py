from collections import Counter
from datetime import date
import os
import random
import unicodedata

from flask import abort, send_from_directory, Flask, request, render_template, render_template_string, redirect, url_for, jsonify, make_response
import menus
import themes
import i18n
from settings import SETTINGS
from history_store import HistoryStore, summarize

app = Flask(__name__)

@app.route("/theme/<name>/<path:filename>")
def theme_file(name, filename):
    if not themes.exists(name):
        abort(404)
    return send_from_directory(os.path.join(themes.THEMES_DIR, name), filename, max_age=0)


# ==========================================
# CONFIGURATION
# ==========================================
OPTIONS = SETTINGS["options"]

FIGURE_IT_OUT = SETTINGS["special_outcome"]
FIGURE_IT_OUT_WEIGHT = SETTINGS["special_weight"]

PASS = "__pass__"  # vote sentinel: counts as voted, adds no votes
BROWSER_COOKIE = "cavevote_browser"
BROWSER_COOKIE_AGE = 365 * 24 * 60 * 60


def current_language():
    chosen = request.args.get("lang") or request.cookies.get("language")
    return chosen if chosen in SETTINGS["languages"] else SETTINGS["default_language"]


def current_catalog():
    return i18n.catalog(current_language(), SETTINGS["translations_dir"])


@app.context_processor
def localization():
    catalog = current_catalog()
    return {"language": current_language(), "languages": SETTINGS["languages"],
            "language_name": lambda code: i18n.catalog(code, SETTINGS["translations_dir"]).get("_name", code),
            "site_title": SETTINGS["title"], "messages": catalog,
            "t": lambda key, **values: i18n.translate(catalog, key, **values),
            "format_date": lambda value: i18n.format_date(value, catalog),
            "option_names": lambda values: ", ".join(i18n.translate(catalog, value) for value in values)}


@app.after_request
def remember_language(response):
    language = request.args.get("lang")
    if language in SETTINGS["languages"]:
        response.set_cookie("language", language, max_age=31536000, samesite="Lax", httponly=True)
    return response

# ==========================================
# APP STATE
# ==========================================
def get_store():
    path = app.config.get("CAVEVOTE_DATABASE") or os.environ.get("CAVEVOTE_DATABASE")
    return HistoryStore(path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "cavevote.sqlite3"))


def current_state():
    return get_store().current(date.today(), (), OPTIONS)


def active_voters(state):
    names = state.get("names", {})
    return [voter for voter in state["users"] if voter in names or state["votes"].get(voter)]


def lobby_names(state, voters):
    saved_names = state.get("names", {})
    names = {voter: saved_names.get(voter, voter) for voter in voters}
    counts = Counter(name.casefold() for name in names.values())
    used = set(counts)
    suffixes = Counter()
    for voter, name in names.items():
        key = name.casefold()
        if counts[key] > 1:
            while True:
                suffixes[key] += 1
                label = f"{name} ({suffixes[key]})"
                if label.casefold() not in used:
                    break
            used.add(label.casefold())
            names[voter] = label
    return names


def get_vote_counts(state):
    """Number of users who picked each base and custom option (votes are not split)."""
    all_options = state["options"] + state["custom_options"]
    counts = {option: 0 for option in all_options}
    for voter in active_voters(state):
        for vote in set(state["votes"].get(voter, [])):
            if vote in counts:
                counts[vote] += 1
    return counts

def get_wheel(state):
    """Returns (options, weights) for the wheel.

    A single top-voted option wins outright and is the only slice. Several tied for top
    share the wheel equally, alongside "Figure it out", as a tiebreaker.
    """
    counts = get_vote_counts(state)
    top = max(counts.values(), default=0)
    leaders = [o for o, c in counts.items() if top > 0 and c == top]
    if len(leaders) == 1:
        return leaders, [1]
    wheel = [(o, 1) for o in leaders]
    wheel.append((FIGURE_IT_OUT, FIGURE_IT_OUT_WEIGHT))
    return [o for o, _ in wheel], [w for _, w in wheel]

def lobby_state(state):
    users = active_voters(state)
    ballots = {user: state["votes"].get(user, []) for user in users}
    status = {user: bool(ballot) for user, ballot in ballots.items()}
    wheel_options, wheel_weights = get_wheel(state)
    return dict(
        date=state["date"].isoformat(), users=users, names=lobby_names(state, users),
        options=state["options"] + state["custom_options"], status=status,
        passed={user: PASS in ballot for user, ballot in ballots.items()},
        votes={user: [vote for vote in ballot if vote != PASS] for user, ballot in ballots.items()},
        wheel_options=wheel_options, wheel_weights=wheel_weights, total_votes=sum(wheel_weights),
        all_voted=all(status.values()), winner=state["winner"],
    )


def browser_token():
    return request.cookies.get(BROWSER_COOKIE, "")


def display_name():
    name = request.form.get("name", "")
    if any(unicodedata.category(character) == "Cc" for character in name):
        return None
    name = name.strip()
    return name if 1 <= len(name) <= 50 else None


def voting_redirect(token=None):
    response = redirect(url_for("index", theme=request.args.get("theme"), lang=request.args.get("lang")))
    if token:
        response.set_cookie(BROWSER_COOKIE, token, max_age=BROWSER_COOKIE_AGE, httponly=True,
                            samesite="Lax", secure=request.is_secure)
    return response

# ==========================================
# HTML TEMPLATES
# ==========================================
INDEX_TEMPLATE = """
<!DOCTYPE html>
<html lang="{{ language }}">
<head>
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <link rel="icon" href="data:image/svg+xml,<svg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 100 100%22><text y=%22.9em%22 font-size=%2290%22>🍕</text></svg>">
    <title>{{ site_title }}</title>
    <link href="https://fonts.googleapis.com/css2?family=Playfair+Display:wght@700&family=Roboto:wght@400;500&display=swap" rel="stylesheet">
    <script src="https://cdn.jsdelivr.net/npm/canvas-confetti@1.6.0/dist/confetti.browser.min.js"></script>
    <style>
        body { font-family: 'Roboto', sans-serif; background-color: #0b0c10; color: #c5c6c7; max-width: 1400px; margin: 40px auto; padding: 20px; }
        h1, h3 { font-family: 'Playfair Display', serif; color: #d4af37; text-align: center; text-transform: uppercase; letter-spacing: 2px; text-shadow: 0 0 10px rgba(212,175,55,0.3); }
        .card { background: #1f2833; border: 2px solid #d4af37; box-shadow: 0 0 20px rgba(212,175,55,0.15); padding: 30px; border-radius: 12px; margin-bottom: 30px; }
        .voted { color: #45a29e; font-weight: bold; text-shadow: 0 0 5px rgba(69,162,158,0.5); }
        .pending { color: #f2a900; }

        button { display: block; width: 100%; padding: 15px; font-size: 18px; font-weight: bold; cursor: pointer; background: linear-gradient(145deg, #d4af37, #aa8623); color: #000; border: none; border-radius: 25px; text-transform: uppercase; letter-spacing: 1px; transition: transform 0.2s, box-shadow 0.2s; margin-top: 25px;}
        button:hover { transform: scale(1.02); box-shadow: 0 0 15px #d4af37; }
        .identity { margin-bottom: 24px; overflow-wrap: anywhere; }
        .identity summary { color: #d4af37; cursor: pointer; }
        .name-label { color: #d4af37; display: block; margin: 12px 0 8px; }
        .name-input { box-sizing: border-box; width: 100%; }

        /* --- DICE CHECKBOX STYLING --- */
        input[type="checkbox"] { display: none; } /* Hide the default boring checkbox */

        .dice-label {
            display: flex;
            align-items: center;
            margin: 15px 0;
            font-size: 18px;
            cursor: pointer;
            transition: color 0.2s;
        }
        .dice-label:hover { color: #fff; }


        .dice-icon {
            display: inline-block;
            font-size: 28px;
            margin-right: 15px;
            filter: grayscale(100%) opacity(0.3); /* Faded when unchecked */
            transition: transform 0.4s cubic-bezier(0.175, 0.885, 0.32, 1.275), filter 0.3s;
        }

        /* When the hidden checkbox is checked, animate the dice next to it */

        input[type="checkbox"]:checked + .dice-icon {

            filter: grayscale(0%) opacity(1) drop-shadow(0 0 8px rgba(212,175,55,0.8));
            transform: rotate(360deg) scale(1.2);
        }

        /* Highlight text when checked */
        input[type="checkbox"]:checked ~ .option-text {
            color: #d4af37;
            font-weight: bold;
        }

        /* --- CUSTOM OPTION INPUT --- */
        .custom-input {
            flex: 1;
            min-width: 0;
            background: #111;
            color: #fff;
            border: 1px solid #d4af37;
            border-radius: 6px;
            padding: 10px;
            font-size: 16px;
            outline: none;
            transition: box-shadow 0.2s;

        }
        .custom-input:focus { box-shadow: 0 0 10px rgba(212,175,55,0.3); }
        .custom-input::placeholder { color: #666; font-style: italic; }

        .status-list { list-style: none; padding: 0; font-size: 18px; }
        .status-list li { margin: 10px 0; padding: 10px; background: #0b0c10; border-radius: 6px; border-left: 4px solid #d4af37; }
        details.menu { margin: 8px 0; background: #0b0c10; border-radius: 6px; border-left: 4px solid #45a29e; padding: 10px; }
        details.menu summary { cursor: pointer; font-size: 18px; }
        .menu-link { display: block; margin: 10px 0; color: #45a29e; }
        .pass-btn { background: #2b3a4a; color: #c5c6c7; margin-top: 12px; }
        .options-grid { display: grid; grid-template-columns: 1fr 1fr; column-gap: 20px; }
        .options-grid .dice-label { margin: 10px 0; }
        .layout { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 30px; align-items: start; }
        .layout > .card { min-width: 0; }
        @media (max-width: 900px) { .layout { grid-template-columns: 1fr; } }
        #menus { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(320px, 100%), 1fr)); gap: 12px; align-items: start; }
        .menu-sec { color: #d4af37; font-size: 14px; text-transform: uppercase; margin: 12px 0 4px; }
        .menu-item { margin: 6px 0; font-size: 16px; }
        .menu-price { color: #45a29e; }
        .menu-desc { color: #999; font-size: 14px; }
        .picks { display: block; margin-top: 4px; font-size: 15px; color: #c5c6c7; }
        .voters { color: #45a29e; font-size: 15px; }
        .all-voted { text-align: center; margin-top: 25px; }
        .wheel-card { text-align: center; }
        .wheel-container { position: relative; width: 500px; max-width: 100%; aspect-ratio: 1; margin: 30px auto; border-radius: 50%; box-shadow: 0 0 40px rgba(212, 175, 55, 0.4); border: 10px solid #1f2833; background: #111; box-sizing: content-box; }
        #wheel { width: 100%; height: 100%; border-radius: 50%; }
        .pointer { position: absolute; top: 50%; right: -25px; transform: translateY(-50%); width: 0; height: 0; border-top: 25px solid transparent; border-bottom: 25px solid transparent; border-right: 40px solid #f2a900; z-index: 10; filter: drop-shadow(-3px 0px 5px rgba(0,0,0,0.8)); }
        #spin-btn { display: inline-block; width: auto; padding: 15px 40px; font-size: 24px; letter-spacing: 2px; margin-top: 0; }
        button:disabled { background: #555; color: #888; cursor: not-allowed; box-shadow: none; transform: none; }
        #winner-display { font-family: 'Playfair Display', serif; font-size: 40px; color: #45a29e; margin-top: 30px; text-shadow: 0 0 15px rgba(69, 162, 158, 0.6); opacity: 0; transition: opacity 1s ease-in-out; }
        .alert-spun { color: #f2a900; font-size: 20px; margin-bottom: 20px; font-style: italic; }
        @media (max-width: 600px) {
            body { margin: 16px auto; padding: 14px; }
            h1 { font-size: 28px; }
            .card { padding: 18px; }
            .options-grid { grid-template-columns: minmax(0, 1fr); }
            .option-text, .picks, .menu-item, .menu-desc, .menu-link { overflow-wrap: anywhere; }
            .wheel-container { max-width: calc(100% - 40px); }
            #spin-btn { max-width: 100%; padding: 15px 18px; font-size: 20px; }
            #winner-display { font-size: 30px; overflow-wrap: anywhere; }
            nav a { display: inline-block; margin-bottom: 10px; }
        }


        /* --- THEME PICKER (not themeable on purpose) --- */
        #theme-picker { position: fixed; left: 14px; bottom: 14px; z-index: 2000; font-family: 'Roboto', sans-serif; }
        #theme-picker .tp-btn { display: block; width: auto; margin: 0; padding: 8px 14px; font-size: 14px; border-radius: 20px; text-transform: none; letter-spacing: 0; background: rgba(20,20,28,0.92); color: #fff; border: 1px solid rgba(255,255,255,0.35); box-shadow: 0 2px 10px rgba(0,0,0,0.5); }
        #theme-picker .tp-btn:hover { transform: none; box-shadow: 0 2px 12px rgba(0,0,0,0.7); }
        #theme-picker .tp-menu { display: none; position: absolute; left: 0; bottom: 44px; max-height: 70vh; overflow-y: auto; min-width: 230px; background: rgba(20,20,28,0.97); border: 1px solid rgba(255,255,255,0.35); border-radius: 12px; padding: 6px; box-shadow: 0 4px 20px rgba(0,0,0,0.7); }
        #theme-picker.open .tp-menu { display: block; }
        #theme-picker .tp-item { display: block; width: 100%; margin: 0; padding: 8px 12px; text-align: left; font-size: 14px; font-weight: normal; text-transform: none; letter-spacing: 0; background: transparent; color: #eee; border: none; border-radius: 8px; }
        #theme-picker .tp-item:hover { background: rgba(255,255,255,0.12); transform: none; box-shadow: none; }
        #theme-picker .tp-item.sel { background: rgba(255,255,255,0.2); font-weight: bold; }
        #theme-picker .tp-sep { height: 1px; background: rgba(255,255,255,0.2); margin: 4px 6px; }
    </style>
    {% if theme %}<link rel="stylesheet" href="/theme/{{ theme }}/theme.css">{% endif %}
</head>
<body>
    <h1>🎰 {{ site_title }} 🎰</h1>
    {% include "language_picker.html" %}
    <nav aria-label="{{ t("Main navigation") }}" style="text-align:center; margin-bottom:24px;">
        <a href="{{ url_for('index', theme=theme_choice) }}" aria-current="page" style="color:#c5c6c7; margin-right:24px;">{{ t("Today's vote") }}</a>
        <a href="{{ url_for('history', theme=theme_choice) }}" style="color:#d4af37;">{{ t("Statistics & history") }}</a>
    </nav>

    <div class="card">
        <h3>{{ t("Today's Menus") }} <button type="button" id="toggle-menus" style="width:auto;display:inline-block;padding:4px 12px;font-size:14px;margin:0 0 0 12px;vertical-align:middle">{{ t("Expand all") }}</button></h3>
        <div id="menus">{{ t("Loading menus...") }}</div>
    </div>

    <div class="layout">
    <div class="card">
        <h3>{{ t("Place Your Bets") }} ({{ display_date }})</h3>

        {% if profile %}
        <div class="identity">
            <p>{{ t("Your display name") }} <strong>{{ profile.display_name }}</strong></p>
            <details>
                <summary>{{ t("Change name") }}</summary>
                <form action="{{ url_for('rename', theme=request.args.get('theme'), lang=request.args.get('lang')) }}" method="post">
                    <label for="rename-name" class="name-label">{{ t("Display name") }}</label>
                    <input type="text" name="name" id="rename-name" class="custom-input name-input" value="{{ profile.display_name }}" autocomplete="nickname" required>
                    <button type="submit">{{ t("Save name") }}</button>
                </form>
            </details>
        </div>
        {% endif %}
        <div id="bet-area">
        {% if winner %}
            <p style="text-align: center; font-size: 20px; color: #45a29e;">{{ t("The wheel has spun. Bets are locked!") }}</p>
        {% elif not joined %}
            <form action="{{ url_for('join', theme=request.args.get('theme'), lang=request.args.get('lang')) }}" method="post">
                {% if not profile %}
                    <label for="join-name" class="name-label">{{ t("Display name") }}</label>
                    <input type="text" name="name" id="join-name" class="custom-input name-input" autocomplete="nickname" required>
                {% endif %}
                <button type="submit">{{ t("Join today's vote") }}</button>
            </form>
        {% else %}
            <form action="{{ url_for('vote', theme=request.args.get('theme'), lang=request.args.get('lang')) }}" method="post">
                <label style="color:#d4af37; display:block; margin-bottom:12px;"><strong>{{ t("Roll for your cravings:") }}</strong></label>
                <div class="options-grid" id="options-grid">
                    {% for option in options %}
                        <label class="dice-label">
                            <input type="checkbox" name="options" value="{{ option }}"{% if option in own_votes %} checked{% endif %}>
                            <span class="dice-icon">🎲</span>
                            <span class="option-text">{{ t(option) }}</span>
                        </label>
                    {% endfor %}
                </div>

                <div style="margin-top: 20px; padding-top: 20px; border-top: 1px dashed #444;">
                    <label style="color:#d4af37; display:block; margin-bottom:10px;"><strong>{{ t("Write-in a custom bet:") }}</strong></label>
                    <div style="display: flex; align-items: center;">
                        <span style="font-size: 28px; margin-right: 15px; filter: drop-shadow(0 0 4px rgba(255,255,255,0.2));">✍️</span>
                        <input type="text" name="custom_option" placeholder="{{ t("e.g. Food Truck 🍔") }}" class="custom-input" maxlength="25">
                    </div>
                </div>

                <button type="submit">{{ t("Lock In Bets") }}</button>
                <button type="submit" name="pass" value="1" formnovalidate class="pass-btn">{{ t("Pass / Don't Care 🤷") }}</button>
            </form>
        {% endif %}
        </div>
    </div>


    <div class="card">
        <h3>{{ t("Lobby Status") }}</h3>
        <p id="empty-lobby"{% if status %} hidden{% endif %}>{{ t("No one has joined today yet.") }}</p>
        <ul class="status-list" id="status-list">
            {% for user, has_voted in status.items() %}
                <li>{{ names[user] }} &mdash;
                    {% if has_voted and passed[user] %} <span class="voted">{{ t("Doesn't care 🤷") }}</span>
                    {% elif has_voted %} <span class="voted">{{ t("Locked In ✓") }}</span>
                        <span class="picks">{{ option_names(votes[user]) }}</span>
                    {% else %} <span class="pending">{{ t("Deciding...") }}</span> {% endif %}
                </li>
            {% endfor %}
        </ul>
    </div>
    </div>

    <div class="card wheel-card">
        <h3>{{ t("The High Roller Wheel") }}</h3>
        <div id="wheel-empty" style="display:none"><h3 style="color: #e53935;">{{ t("Nobody placed any bets!") }}</h3></div>
        <div id="wheel-main">
            <div class="alert-spun" id="spun-alert" style="display:none">{{ t("The wheel has already been spun today!") }}</div>
            <div class="wheel-container">
                <div class="pointer"></div>
                <canvas id="wheel" width="500" height="500"></canvas>
            </div>
            <button id="spin-btn" onclick="triggerSpin()">{{ t("SPIN THE WHEEL!") }}</button>
            <div id="winner-display"></div>
        </div>
    </div>

    {% if theme %}<script src="/theme/{{ theme }}/theme.js"></script>{% endif %}
    <script>
        const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
        const messages = {{ messages | tojson }};
        const tr = key => messages[key] ?? key;
        const menuLang = {{ language | tojson }};
        function loadMenus() {
        const wasOpen = new Set([...document.querySelectorAll('#menus details.menu[open] summary')].map(s => s.textContent));
        fetch('/menus.json?lang=' + encodeURIComponent(menuLang)).then(r => r.json()).then(data => {
            document.getElementById('menus').innerHTML = Object.entries(data).map(([name, m]) => `
                <details class="menu"${wasOpen.has(name) ? ' open' : ''}>
                    <summary>${esc(name)}</summary>
                    ${m.sections.map(sec => `
                        <div class="menu-sec">${esc(sec.title)}</div>
                        ${sec.items.map(i => `<div class="menu-item"><span>${esc(i.name)}</span>${i.price ? ` <span class="menu-price">${esc(i.price)}</span>` : ''}${i.desc ? `<br><span class="menu-desc">${esc(i.desc)}</span>` : ''}</div>`).join('')}
                    `).join('')}
                    ${m.note ? `<div class="menu-desc">${esc(tr(m.note))}</div>` : ''}
                    ${m.url ? `<a class="menu-link" href="${esc(m.url)}" target="_blank" rel="noopener">${esc(tr('Full menu ↗'))}</a>` : ''}
                </details>`).join('') || esc(tr('No menus configured.'));
            syncToggle();
        }).catch(() => { document.getElementById('menus').textContent = tr('Could not load menus.'); });
        }
        loadMenus();
        const toggleBtn = document.getElementById('toggle-menus');
        const menuEls = () => document.querySelectorAll('#menus details.menu');
        function syncToggle() {
            const all = [...menuEls()];
            toggleBtn.textContent = all.length && all.every(d => d.open) ? tr('Collapse all') : tr('Expand all');
        }
        toggleBtn.addEventListener('click', () => {
            const open = ![...menuEls()].every(d => d.open);
            menuEls().forEach(d => { d.open = open; });
            syncToggle();
        });
        document.getElementById('menus').addEventListener('toggle', syncToggle, true);

        let wheelOptions = {{ wheel_options | tojson }};
        let wheelWeights = {{ wheel_weights | tojson }};
        let totalVotes = {{ total_votes }};
        let knownWinner = {{ winner | tojson }};
        let allVoted = {{ all_voted | tojson }};
        let lastDate = {{ current_date | tojson }};

        const canvas = document.getElementById("wheel");
        const ctx = canvas.getContext("2d");
        const colors = ["#b71c1c", "#212121", "#004d40", "#ff8f00", "#4a148c", "#0d47a1"];

        function drawWheel() {
            ctx.clearRect(0, 0, canvas.width, canvas.height);
            let currentAngle = 0;
            const centerX = canvas.width / 2;
            const centerY = canvas.height / 2;
            const radius = 250;

            for (let i = 0; i < wheelOptions.length; i++) {
                let sliceAngle = (wheelWeights[i] / totalVotes) * 2 * Math.PI;
                ctx.beginPath();
                ctx.moveTo(centerX, centerY);
                ctx.arc(centerX, centerY, radius, currentAngle, currentAngle + sliceAngle);
                ctx.fillStyle = colors[i % colors.length];
                ctx.fill();
                ctx.lineWidth = 3;
                ctx.strokeStyle = "#d4af37";
                ctx.stroke();
                ctx.save();
                ctx.translate(centerX, centerY);
                ctx.rotate(currentAngle + sliceAngle / 2);
                ctx.textAlign = "right";
                ctx.shadowColor = "rgba(0,0,0,0.8)";
                ctx.shadowBlur = 4;

                ctx.fillStyle = "#ffffff";
                ctx.font = "bold 22px 'Roboto', sans-serif";
                ctx.fillText(tr(wheelOptions[i]), radius - 20, 8);
                ctx.restore();
                currentAngle += sliceAngle;
            }
        }

        drawWheel();

        function fireConfetti() {
            var themed = window.THEME && window.THEME.confetti;
            var colors = (Array.isArray(themed) && themed.length) ? themed : ['#d4af37', '#b71c1c', '#ffffff', '#45a29e'];
            function burst(x, angle) {
                var base = { origin: { x: x, y: 1 }, angle: angle, colors: colors, zIndex: 1000 };
                confetti(Object.assign({}, base, { particleCount: 120, spread: 55, startVelocity: 75 }));
                confetti(Object.assign({}, base, { particleCount: 90, spread: 80, startVelocity: 55, scalar: 1.2 }));
                confetti(Object.assign({}, base, { particleCount: 60, spread: 100, startVelocity: 40, decay: 0.9, scalar: 1.5 }));
            }
            burst(0, 60);
            burst(1, 120);
            var end = Date.now() + 1500;
            (function frame() {
                confetti({ particleCount: 6, angle: 60, spread: 60, startVelocity: 60, origin: { x: 0, y: 1 }, colors: colors, scalar: 1.2, zIndex: 1000 });
                confetti({ particleCount: 6, angle: 120, spread: 60, startVelocity: 60, origin: { x: 1, y: 1 }, colors: colors, scalar: 1.2, zIndex: 1000 });
                if (Date.now() < end) requestAnimationFrame(frame);
            })();
        }

        // --- Rotation: idle spin until a winner is known, then ease out onto the winner ---
        const IDLE_DEG_PER_SEC = 45;
        const SPIN_MS = 5000;
        let angle = Math.random() * 360;
        let spinning = false;
        let lastTs = null;

        function applyAngle() { canvas.style.transform = `rotate(${angle}deg)`; }

        function idleLoop(ts) {
            if (spinning) return;
            if (lastTs !== null) angle = (angle + IDLE_DEG_PER_SEC * (ts - lastTs) / 1000) % 360;
            lastTs = ts;
            applyAngle();
            requestAnimationFrame(idleLoop);
        }

        function winnerRotation(winningOption) {
            let currentDeg = 0;
            let targetCenterDeg = 0;
            for (let i = 0; i < wheelOptions.length; i++) {
                let sliceDeg = (wheelWeights[i] / totalVotes) * 360;
                if (wheelOptions[i] === winningOption) {
                    targetCenterDeg = currentDeg + (sliceDeg / 2);
                    break;
                }
                currentDeg += sliceDeg;
            }
            return (360 - targetCenterDeg) % 360;
        }

        // Resolves when the wheel has come to rest on the winner.
        function spinToWinner(winningOption) {
            spinning = true;
            const start = angle;
            const delta = ((winnerRotation(winningOption) - (start % 360)) % 360 + 360) % 360 + 360 * 6;
            const t0 = performance.now();
            return new Promise(resolve => {
                function step(now) {
                    const t = Math.min((now - t0) / SPIN_MS, 1);
                    angle = start + delta * (1 - Math.pow(1 - t, 4));
                    applyAngle();
                    if (t < 1) requestAnimationFrame(step); else resolve();
                }
                requestAnimationFrame(step);
            });
        }

        function showWinner(winner, label) {
            const display = document.getElementById('winner-display');
            display.innerHTML = `${esc(label)}: <strong>${esc(tr(winner))}</strong>`;
            display.style.opacity = 1;
            document.getElementById('spin-btn').style.display = 'none';
            fireConfetti();
        }

        async function triggerSpin() {
            const warning = tr("Are you sure? Not everyone has voted yet. This cannot be undone.");
            let confirmed = false;
            if (!allVoted && !knownWinner) {
                confirmed = confirm(warning);
                if (!confirmed) return;
            }

            const btn = document.getElementById('spin-btn');
            btn.disabled = true;
            btn.innerText = tr("SPINNING...");

            const postSpin = accepted => fetch('/spin', {
                method: 'POST', body: new URLSearchParams(accepted ? {confirm: '1'} : {})
            });
            try {
                let response = await postSpin(confirmed);
                if (response.status === 409 && !confirmed) {
                    if (knownWinner || !confirm(warning)) return;
                    response = await postSpin(true);
                }
                if (!response.ok) return;
                const data = await response.json();
                if (data.date !== lastDate) { location.reload(); return; }
                if (revealed) return;
                renderLobby(data);
                renderWheel(data);
                await revealWinner(data.winner, tr("🎉 Winner"));
            } catch (e) { /* transient; the wheel can be spun again */ }
            finally {
                if (!revealed) {
                    btn.disabled = false;
                    btn.innerText = tr("SPIN THE WHEEL!");
                }
            }
        }

        let revealed = false;
        async function revealWinner(winner, label) {
            if (revealed) return;
            revealed = true;
            knownWinner = winner;
            lockBets();
            document.getElementById('spin-btn').style.display = 'none';
            await spinToWinner(winner);
            showWinner(winner, label);
        }

        function lockBets() {
            const area = document.getElementById('bet-area');
            if (area.querySelector('form')) area.innerHTML = `<p style="text-align: center; font-size: 20px; color: #45a29e;">${esc(tr("The wheel has spun. Bets are locked!"))}</p>`;
        }

        // --- Live updates: poll server state, patch DOM in place ---
        function renderLobby(d) {
            document.getElementById('empty-lobby').hidden = d.users.length > 0;
            document.getElementById('status-list').innerHTML = d.users.map(u => {
                let st;
                if (d.status[u] && d.passed[u]) st = `<span class="voted">${esc(tr("Doesn't care 🤷"))}</span>`;
                else if (d.status[u]) st = `<span class="voted">${esc(tr("Locked In ✓"))}</span> <span class="picks">${esc(d.votes[u].map(tr).join(', '))}</span>`;
                else st = `<span class="pending">${esc(tr("Deciding..."))}</span>`;
                return `<li>${esc(d.names[u])} &mdash; ${st}</li>`;
            }).join('');
        }

        function addNewOptions(opts) {
            const grid = document.getElementById('options-grid');
            if (!grid) return;
            const have = new Set([...grid.querySelectorAll('input[name="options"]')].map(b => b.value));
            opts.filter(o => !have.has(o)).forEach(o => {
                const label = document.createElement('label');
                label.className = 'dice-label';
                label.innerHTML = `<input type="checkbox" name="options" value="${esc(o)}"><span class="dice-icon">🎲</span><span class="option-text">${esc(tr(o))}</span>`;
                grid.appendChild(label);
            });
        }

        function renderWheel(d) {
            const changed = JSON.stringify([wheelOptions, wheelWeights]) !== JSON.stringify([d.wheel_options, d.wheel_weights]);
            wheelOptions = d.wheel_options; wheelWeights = d.wheel_weights; totalVotes = d.total_votes; allVoted = d.all_voted;
            const has = totalVotes > 0;
            document.getElementById('wheel-empty').style.display = has ? 'none' : '';
            document.getElementById('wheel-main').style.display = has ? '' : 'none';
            if (changed && !revealed && !spinning) drawWheel();
        }

        async function poll() {
            try {
                const d = await (await fetch('/state.json', {cache: 'no-store'})).json();
                if (d.date !== lastDate) { location.reload(); return; }
                if (!spinning) {
                    renderLobby(d);
                    addNewOptions(d.options);
                    renderWheel(d);
                    if (d.winner && !revealed) {
                        document.getElementById('spun-alert').style.display = '';
                        revealWinner(d.winner, tr("🏆 Locked In"));
                    }
                }
            } catch (e) { /* transient; retry next tick */ }
        }

        if (knownWinner) {
            document.getElementById('spun-alert').style.display = '';
            revealWinner(knownWinner, tr("🏆 Locked In"));
        } else {
            requestAnimationFrame(idleLoop);
        }
        renderWheel({wheel_options: wheelOptions, wheel_weights: wheelWeights, total_votes: totalVotes, all_voted: allVoted});
        setInterval(poll, 2000);
    </script>

    <div id="theme-picker">
        <button type="button" class="tp-btn" id="tp-btn">{% if theme %}{% for t in theme_list %}{% if t.name == theme %}{{ t.emoji }} {{ t.title }}{% endif %}{% endfor %}{% else %}🎰 {{ t("Classic") }}{% endif %}</button>
        <div class="tp-menu" id="tp-menu">
            <button type="button" class="tp-item{% if theme_choice == 'auto' %} sel{% endif %}" data-theme="auto">📅 {{ t("Auto") }}{% if theme_auto %} — {{ t("Today") }}: {{ theme_auto.emoji }} {{ theme_auto.title }}{% else %} — {{ t("No scheduled theme today") }}{% endif %}</button>
            <button type="button" class="tp-item{% if theme_choice == 'none' %} sel{% endif %}" data-theme="none">🎰 {{ t("Classic") }}</button>
            <div class="tp-sep"></div>
            {% for t in theme_list %}<button type="button" class="tp-item{% if theme_choice == t.name %} sel{% endif %}" data-theme="{{ t.name }}">{{ t.emoji }} {{ t.title }}</button>{% endfor %}
        </div>
    </div>
    <script>
        try {
            (function () {
                var p = document.getElementById('theme-picker');
                document.getElementById('tp-btn').addEventListener('click', function (e) { e.stopPropagation(); p.classList.toggle('open'); });
                document.addEventListener('click', function () { p.classList.remove('open'); });
                p.querySelectorAll('.tp-item').forEach(function (b) {
                    b.addEventListener('click', function () {
                        var t = b.getAttribute('data-theme');
                        document.cookie = 'theme=' + (t === 'auto' ? '' : t) + '; path=/; SameSite=Lax; max-age=' + (t === 'auto' ? 0 : 31536000);
                        location.href = location.pathname;
                    });
                });
            })();
        } catch (e) {}
    </script>
</body>
</html>
"""

# ==========================================
# ROUTES
# ==========================================
@app.route("/", methods=["GET"])
def index():
    state = current_state()
    profile = get_store().browser_profile(browser_token())
    voter_id = profile["voter_id"] if profile else None
    lobby = lobby_state(state)

    pick = request.args.get("theme") or request.cookies.get("theme")
    chosen_theme = themes.active(pick)
    response = make_response(render_template_string(
        INDEX_TEMPLATE,
        **lobby,
        theme=chosen_theme,
        theme_choice=pick if pick in ("none",) or themes.exists(pick) else "auto",
        theme_auto=themes.info(themes.scheduled()) if themes.scheduled() else None,
        theme_list=themes.listing(),
        profile=profile,
        joined=voter_id in state.get("names", {}),
        own_votes=lobby["votes"].get(voter_id, []),
        current_date=lobby["date"],
        display_date=i18n.format_date(state["date"], current_catalog()),
    ))
    response.headers["Cache-Control"] = "no-store"
    return response

@app.route("/state.json", methods=["GET"])
def state_json():
    return jsonify(lobby_state(current_state()))

@app.route("/menus.json", methods=["GET"])
def menus_json():
    return jsonify(menus.get_menus(lang=current_language()))


@app.route("/join", methods=["POST"])
def join():
    try:
        token = get_store().join_browser(date.today(), OPTIONS, browser_token(), display_name())
    except ValueError:
        abort(400, i18n.translate(current_catalog(), "Enter a display name of 1–50 characters without control characters."))
    return voting_redirect(token)


@app.route("/rename", methods=["POST"])
def rename():
    token = browser_token()
    try:
        renamed = get_store().rename_browser(date.today(), token, display_name())
    except ValueError:
        abort(400, i18n.translate(current_catalog(), "Enter a display name of 1–50 characters without control characters."))
    return voting_redirect(token if renamed else None)


@app.route("/vote", methods=["POST"])
def vote():
    store = get_store()
    profile = store.browser_profile(browser_token())
    if profile is None:
        return voting_redirect()
    user = profile["voter_id"]
    selected_options = request.form.getlist("options")
    custom_option = request.form.get("custom_option", "").strip()[:25]

    def record_vote(state):
        if user not in state.get("names", {}):
            return False
        if request.form.get("pass"):
            state["votes"][user] = [PASS]
            return
        if custom_option and custom_option not in (PASS, FIGURE_IT_OUT):
            if custom_option not in state["options"] and custom_option not in state["custom_options"]:
                state["custom_options"].append(custom_option)
            selected_options.append(custom_option)
        allowed = set(state["options"] + state["custom_options"])
        state["votes"][user] = list(dict.fromkeys(option for option in selected_options if option in allowed))

    store.update(date.today(), (), OPTIONS, record_vote)
    return voting_redirect()

@app.route("/wheel", methods=["GET"])
def wheel():
    return redirect(url_for("index"))

@app.route("/spin", methods=["POST"])
def spin():
    confirmed = request.form.get("confirm") == "1"

    def choose_winner(state):
        if not confirmed and any(not state["votes"].get(user) for user in active_voters(state)):
            return False
        valid_options, weights = get_wheel(state)
        state["winner"] = random.choices(valid_options, weights=weights, k=1)[0]

    state = get_store().update(date.today(), (), OPTIONS, choose_winner)
    if not state["winner"]:
        return jsonify(pending=True), 409
    return jsonify(lobby_state(state))


@app.route("/history", methods=["GET"])
def history():
    period = request.args.get("period", "30")
    if period not in ("7", "30", "all"):
        abort(400, i18n.translate(current_catalog(), "Choose 7 days, 30 days, or all time."))
    pick = request.args.get("theme") or request.cookies.get("theme")
    return render_template(
        "history.html", stats=summarize(get_store().records(), date.today(), period, PASS, FIGURE_IT_OUT),
        period=period, theme=themes.active(pick), theme_choice=pick or "auto", special_outcome=FIGURE_IT_OUT,
    )


if __name__ == "__main__":
    app.run(host=os.environ.get("CAVEVOTE_HOST", SETTINGS.get("host", "127.0.0.1")),
            port=int(os.environ.get("CAVEVOTE_PORT", SETTINGS.get("port", 5000))), debug=False)
