"""Compare the supported handoffs with an independently specified reading order."""
import json
from pathlib import Path
import unittest

from yanji import dossier, exchange


class DossierRouteTests(unittest.TestCase):
    def test_public_handoffs_have_a_specific_home(self):
        plan = Path(__file__).resolve().parents[1] / "casebook/cases/component-review/plan.json"
        target = json.loads(plan.read_bytes())["route_sections"]
        expected = {name: section for section, names in target.items() for name in names}
        self.assertEqual(set(expected), set(exchange.ROUTES))
        self.assertEqual(sum(map(len, dossier._CHANNEL_SECTIONS.values())), len(expected))
        self.assertEqual(expected, {name: f"{number:02}" for number, names in dossier._CHANNEL_SECTIONS.items()
                                    for name in names})

    def test_checker_projection_is_separate_from_raw_attachments(self):
        category = lambda name: dossier._category("attempt", "checks/sale/" + name)[0]
        self.assertEqual(category("observation.json"), 4)
        self.assertEqual(category("details/observation.json"), 3)
        self.assertEqual(category("tickets.sqlite3"), 3)
        self.assertEqual(category("response.json"), 4)
