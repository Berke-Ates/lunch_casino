import html
import json
import unittest
from datetime import date
from unittest.mock import patch

import menus


def foodtruck_page(days):
    entries = [{"header": [0, day], "bodytext": [0, body]} for day, body in days]
    props = html.escape(json.dumps(entries, separators=(",", ":")), quote=True)
    return f'<astro-island props="{props}"></astro-island>'


class FoodtruckTests(unittest.TestCase):
    def scrape(self, days, today=date(2026, 11, 17)):
        with patch.object(menus, "_get", return_value=foodtruck_page(days)):
            return menus.heading_list({"url": "https://example.com/menu"}, today)

    def test_tuesday_includes_styled_heading(self):
        body = (
            '<h4><a href="https://example.com/pita"><strong>Pita Truck</strong></a></h4>\r\n'
            '<h4><a href="https://example.com/wrap"><strong>Wrap Truck</strong></a></h4>\r\n'
            '<h4 style="margin-left:0px;"><a href="https://example.com/grill" '
            'target="_blank" rel="noreferrer"><strong>Grill Truck</strong></a></h4>\r\n'
            '<h4><a href="https://example.com/dumpling"><strong>Dumpling Truck</strong></a></h4>'
        )
        self.assertEqual(self.scrape([("Dienstag", body)]), [{
            "title": "Dienstag",
            "items": [{"name": name} for name in
                      ["Pita Truck", "Wrap Truck", "Grill Truck", "Dumpling Truck"]],
        }])

    def test_selects_requested_weekday_and_preserves_plain_headings(self):
        days = [("Montag", "<h4>Monday truck</h4>"), ("Dienstag", "<h4>Tuesday truck</h4>")]
        self.assertEqual(self.scrape(days, date(2026, 11, 16)), [{
            "title": "Montag", "items": [{"name": "Monday truck"}],
        }])

    def test_missing_day_and_no_headings_return_no_menu(self):
        for days in [[], [("Montag", "<h4>Monday truck</h4>")],
                     [("Dienstag", "<p>No trucks</p>")]]:
            with self.subTest(days=days):
                self.assertEqual(self.scrape(days), [])

    def test_does_not_match_tags_with_h4_prefix(self):
        body = '<h40>Wrong truck</h40><h4-widget>Wrong widget</h4-widget><h4>Real truck</h4>'
        self.assertEqual(self.scrape([("Dienstag", body)]), [{
            "title": "Dienstag", "items": [{"name": "Real truck"}],
        }])


if __name__ == "__main__":
    unittest.main()
