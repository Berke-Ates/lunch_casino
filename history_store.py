"""Durable daily ballots; every mutation reads and writes under one SQLite lock."""
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import date, datetime, timedelta
import hashlib
import json
from pathlib import Path
import re
import secrets
import sqlite3
from uuid import uuid4


BROWSER_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
BROWSER_ID_PREFIX = "browser-v1:"


class HistoryStore:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def connection(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(str(self.path), timeout=30)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("CREATE TABLE IF NOT EXISTS days (date TEXT PRIMARY KEY, snapshot TEXT NOT NULL)")
            connection.execute("""CREATE TABLE IF NOT EXISTS browser_profiles (
                token_hash TEXT PRIMARY KEY, voter_id TEXT UNIQUE NOT NULL, display_name TEXT NOT NULL
            )""")
            connection.commit()
            yield connection
        finally:
            connection.close()

    @contextmanager
    def write_connection(self):
        with self.connection() as connection, connection:
            # Serialize profile changes, ballots, and winner selection.
            connection.execute("BEGIN IMMEDIATE")
            yield connection

    @staticmethod
    def empty(day, users, options):
        return {"date": day, "users": list(users), "options": list(options),
                "votes": {user: [] for user in users}, "custom_options": [], "winner": None}

    @staticmethod
    def decode(payload):
        snapshot = json.loads(payload)
        snapshot["date"] = date.fromisoformat(snapshot["date"])
        return snapshot

    @staticmethod
    def encode(snapshot):
        return json.dumps({**snapshot, "date": snapshot["date"].isoformat()}, ensure_ascii=False)

    @staticmethod
    def reconcile(snapshot, users, options):
        # Keep the original roster and choices for saved ballots and statistics.
        snapshot["users"] = list(dict.fromkeys(snapshot["users"] + list(users)))
        snapshot["options"] = list(dict.fromkeys(snapshot["options"] + list(options)))
        snapshot["custom_options"] = [option for option in snapshot["custom_options"] if option not in snapshot["options"]]
        for user in snapshot["users"]:
            snapshot["votes"].setdefault(user, [])
        return snapshot

    def load_day(self, connection, day):
        row = connection.execute("SELECT snapshot FROM days WHERE date = ?", (day.isoformat(),)).fetchone()
        return self.decode(row[0]) if row else None

    def save_day(self, connection, snapshot):
        connection.execute("INSERT INTO days (date, snapshot) VALUES (?, ?) "
                           "ON CONFLICT(date) DO UPDATE SET snapshot = excluded.snapshot",
                           (snapshot["date"].isoformat(), self.encode(snapshot)))

    def current(self, day, users, options):
        with self.connection() as connection:
            snapshot = self.load_day(connection, day)
        if snapshot is None:
            return self.empty(day, users, options)
        return snapshot if snapshot["winner"] else self.reconcile(snapshot, users, options)

    def update(self, day, users, options, mutate):
        with self.write_connection() as connection:
            saved = self.load_day(connection, day)
            if saved and saved["winner"]:
                return saved
            snapshot = self.reconcile(saved, users, options) if saved else self.empty(day, users, options)
            if mutate(snapshot) is not False and (saved or snapshot["winner"] or any(snapshot["votes"].values())):
                self.save_day(connection, snapshot)
            return snapshot

    @staticmethod
    def find_browser(connection, token):
        if not BROWSER_TOKEN.fullmatch(token):
            return None
        token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
        return connection.execute("SELECT voter_id, display_name FROM browser_profiles WHERE token_hash = ?",
                                  (token_hash,)).fetchone()

    def browser_profile(self, token):
        if not token:
            return None
        with self.connection() as connection:
            return self.find_browser(connection, token)

    def join_browser(self, day, options, token, name):
        with self.write_connection() as connection:
            snapshot = self.load_day(connection, day)
            if snapshot and snapshot["winner"]:
                return None
            profile = self.find_browser(connection, token)
            if profile:
                voter_id, name = profile
            else:
                if name is None:
                    raise ValueError("Invalid display name")
                token = secrets.token_urlsafe(32)
                token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
                voter_id = f"{BROWSER_ID_PREFIX}{uuid4().hex}"
                connection.execute("INSERT INTO browser_profiles VALUES (?, ?, ?)", (token_hash, voter_id, name))

            snapshot = self.reconcile(snapshot, (), options) if snapshot else self.empty(day, (), options)
            names = snapshot.setdefault("names", {})
            if voter_id not in names:
                snapshot["users"].append(voter_id)
                snapshot["votes"][voter_id] = []
                names[voter_id] = name
                self.save_day(connection, snapshot)
            return token

    def rename_browser(self, day, token, name):
        with self.write_connection() as connection:
            profile = self.find_browser(connection, token)
            if profile is None:
                return False
            if name is None:
                raise ValueError("Invalid display name")
            voter_id = profile["voter_id"]
            connection.execute("UPDATE browser_profiles SET display_name = ? WHERE voter_id = ?", (name, voter_id))
            snapshot = self.load_day(connection, day)
            if snapshot and not snapshot["winner"] and voter_id in snapshot.get("names", {}):
                snapshot["names"][voter_id] = name
                self.save_day(connection, snapshot)
            return True

    def records(self):
        with self.connection() as connection:
            return [self.decode(row[0]) for row in connection.execute("SELECT snapshot FROM days ORDER BY date DESC")]

    def import_snapshot(self, source, users, options, pass_value):
        """Insert a legacy /state.json response, never replacing an existing day."""
        try:
            day = date.fromisoformat(source["date"])
        except ValueError:
            day = datetime.strptime(source["date"], "%B %d, %Y").date()
        snapshot = self.empty(day, source.get("users", users), options)
        snapshot["custom_options"] = list(dict.fromkeys(o for o in source["options"] if o not in options))
        for user in snapshot["users"]:
            snapshot["votes"][user] = ([pass_value] if source.get("passed", {}).get(user)
                                       else list(dict.fromkeys(source["votes"].get(user, []))))
        names = {user: source["names"][user] for user in snapshot["users"] if user in source.get("names", {})}
        if names:
            snapshot["names"] = names
        snapshot["winner"] = source.get("winner")
        if not names and not snapshot["winner"] and not any(snapshot["votes"].values()):
            return False
        with self.connection() as connection:
            with connection:
                cursor = connection.execute("INSERT OR IGNORE INTO days (date, snapshot) VALUES (?, ?)",
                                            (day.isoformat(), self.encode(snapshot)))
                return cursor.rowcount == 1


def summarize(records, today, period, pass_value, special_outcome):
    cutoff = today - timedelta(days=int(period) - 1) if period != "all" else None
    selected = sorted((record for record in records
                       if record["date"] <= today and (cutoff is None or record["date"] >= cutoff)),
                      key=lambda record: record["date"], reverse=True)
    restaurant_votes, restaurant_wins = Counter(), Counter()
    participant_stats = {}
    participant_dates = defaultdict(set)
    days = []
    responses = passes = eligible = spins = special = 0
    for record in selected:
        users = record["users"]
        names = record.get("names", {})
        counts = Counter()
        ballots = []
        day_responses = day_passes = 0
        allowed = set(record["options"] + record["custom_options"])
        for user in users:
            raw = record["votes"].get(user, [])
            passed = pass_value in raw
            picks = list(dict.fromkeys(p for p in raw if p in allowed and p != pass_value)) if not passed else []
            responded = passed or bool(picks)
            name = names.get(user, user)
            stats = participant_stats.setdefault(user, {"name": name, "responses": 0, "passes": 0, "eligible": 0})
            participant_dates[user].add(record["date"])
            stats["eligible"] += 1
            stats["responses"] += int(responded)
            stats["passes"] += int(passed)
            day_responses += int(responded)
            day_passes += int(passed)
            counts.update(picks)
            ballots.append({"user": name, "picks": picks, "passed": passed})
        responses += day_responses
        passes += day_passes
        eligible += len(users)
        restaurant_votes.update(counts)
        winner = record["winner"]
        if winner:
            spins += 1
            if winner == special_outcome:
                special += 1
            else:
                restaurant_wins[winner] += 1
        days.append({"date": record["date"], "today": record["date"] == today,
                     "winner": winner, "responses": day_responses, "eligible": len(users),
                     "passes": day_passes, "ballots": ballots,
                     "counts": sorted(counts.items(), key=lambda pair: (-pair[1], pair[0].casefold())),
                     "selections": sum(counts.values())})
    restaurants = [{"name": name, "votes": restaurant_votes[name], "wins": restaurant_wins[name]}
                   for name in restaurant_votes.keys() | restaurant_wins.keys()]
    restaurants.sort(key=lambda item: (-item["votes"], -item["wins"], item["name"].casefold()))

    # Coalesce the display rows only when the legacy and browser records cannot overlap.
    ids_by_name = defaultdict(list)
    for user, stats in participant_stats.items():
        ids_by_name[stats["name"]].append(user)
    people_by_id = participant_stats.copy()
    for ids in ids_by_name.values():
        if len(ids) != 2:
            continue
        first, second = ids
        if first.startswith(BROWSER_ID_PREFIX) == second.startswith(BROWSER_ID_PREFIX):
            continue
        if not participant_dates[first].isdisjoint(participant_dates[second]):
            continue
        combined = participant_stats[first].copy()
        for field in ("responses", "passes", "eligible"):
            combined[field] += participant_stats[second][field]
        people_by_id[first] = combined
        del people_by_id[second]
    people = sorted(people_by_id.values(), key=lambda item: (-item["responses"], item["name"].casefold()))
    return {"days": days, "recorded_days": len(days), "spins": spins, "special": special,
            "responses": responses, "passes": passes, "eligible": eligible,
            "participation": round(100 * responses / eligible) if eligible else 0,
            "selections": sum(restaurant_votes.values()), "restaurants": restaurants,
            "people": people, "first_recorded": min((r["date"] for r in records), default=None),
            "max_votes": max(restaurant_votes.values(), default=1),
            "wins_ranking": sorted(restaurants, key=lambda item: (-item["wins"], -item["votes"], item["name"].casefold()))}
