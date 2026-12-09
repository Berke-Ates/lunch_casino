"""Durable daily ballots; every mutation reads and writes under one SQLite lock."""
from collections import Counter
from contextlib import contextmanager
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import sqlite3


class HistoryStore:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def connection(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(str(self.path), timeout=30)
        try:
            connection.execute("CREATE TABLE IF NOT EXISTS days (date TEXT PRIMARY KEY, snapshot TEXT NOT NULL)")
            connection.commit()
            yield connection
        finally:
            connection.close()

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
        # Keep this day's original roster/choices for saved ballots and statistics.
        # New configuration entries join today; removals take full effect tomorrow.
        snapshot["users"] = list(dict.fromkeys(snapshot["users"] + list(users)))
        snapshot["options"] = list(dict.fromkeys(snapshot["options"] + list(options)))
        snapshot["custom_options"] = [option for option in snapshot["custom_options"] if option not in snapshot["options"]]
        for user in snapshot["users"]:
            snapshot["votes"].setdefault(user, [])
        return snapshot

    def current(self, day, users, options):
        with self.connection() as connection:
            row = connection.execute("SELECT snapshot FROM days WHERE date = ?", (day.isoformat(),)).fetchone()
        return self.reconcile(self.decode(row[0]), users, options) if row else self.empty(day, users, options)

    def update(self, day, users, options, mutate):
        with self.connection() as connection:
            # Hold the write lock across read, winner selection, and save: workers
            # cannot lose each other's votes or choose different winners.
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute("SELECT snapshot FROM days WHERE date = ?", (day.isoformat(),)).fetchone()
                snapshot = self.reconcile(self.decode(row[0]), users, options) if row else self.empty(day, users, options)
                mutate(snapshot)
                if row or snapshot["winner"] or any(snapshot["votes"].values()):
                    connection.execute("INSERT INTO days (date, snapshot) VALUES (?, ?) "
                                       "ON CONFLICT(date) DO UPDATE SET snapshot = excluded.snapshot",
                                       (day.isoformat(), self.encode(snapshot)))
                connection.commit()
                return snapshot
            except Exception:
                connection.rollback()
                raise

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
        snapshot["winner"] = source.get("winner")
        if not snapshot["winner"] and not any(snapshot["votes"].values()):
            return False
        with self.connection() as connection:
            with connection:
                cursor = connection.execute("INSERT OR IGNORE INTO days (date, snapshot) VALUES (?, ?)",
                                            (day.isoformat(), self.encode(snapshot)))
                return cursor.rowcount == 1


def summarize(records, today, period, pass_value, special_outcome):
    cutoff = today - timedelta(days=int(period) - 1) if period != "all" else None
    selected = [record for record in records if record["date"] <= today and (cutoff is None or record["date"] >= cutoff)]
    restaurant_votes, restaurant_wins = Counter(), Counter()
    participant_stats = {}
    days = []
    responses = passes = eligible = spins = special = 0
    for record in selected:
        users = record["users"]
        counts = Counter()
        ballots = []
        day_responses = day_passes = 0
        allowed = set(record["options"] + record["custom_options"])
        for user in users:
            raw = record["votes"].get(user, [])
            passed = pass_value in raw
            picks = list(dict.fromkeys(p for p in raw if p in allowed and p != pass_value)) if not passed else []
            responded = passed or bool(picks)
            stats = participant_stats.setdefault(user, {"name": user, "responses": 0, "passes": 0, "eligible": 0})
            stats["eligible"] += 1
            stats["responses"] += int(responded)
            stats["passes"] += int(passed)
            day_responses += int(responded)
            day_passes += int(passed)
            counts.update(picks)
            ballots.append({"user": user, "picks": picks, "passed": passed})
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
    people = sorted(participant_stats.values(), key=lambda item: (-item["responses"], item["name"].casefold()))
    return {"days": days, "recorded_days": len(days), "spins": spins, "special": special,
            "responses": responses, "passes": passes, "eligible": eligible,
            "participation": round(100 * responses / eligible) if eligible else 0,
            "selections": sum(restaurant_votes.values()), "restaurants": restaurants,
            "people": people, "first_recorded": min((r["date"] for r in records), default=None),
            "max_votes": max(restaurant_votes.values(), default=1),
            "wins_ranking": sorted(restaurants, key=lambda item: (-item["wins"], -item["votes"], item["name"].casefold()))}
