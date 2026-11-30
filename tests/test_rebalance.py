from collections import Counter
from unittest import TestCase
from unittest.mock import patch

from app import create_app
from boardgen.balance import analyze_opening
from boardgen.editing import RebalanceChange
from boardgen.generator import generate_board
from boardgen.rebalance import FocusComparison, comparison_notes
from boardgen.scenario import BASICS, FULL_REDRAW_VERSION


class RebalanceTests(TestCase):
    query = {"players": 6, "seed": 2187474135, "gold": 4, "v": 5}

    def setUp(self):
        self.client = create_app().test_client()
        self.original = self.get().json

    def get(self, **params):
        return self.client.get("/api/boards", query_string={**self.query, **params})

    def redraw(self, focus="24224", next_seed=31, **params):
        with patch("app.secrets.randbits", return_value=next_seed):
            return self.get(focus=focus, **params)

    def test_rebalance_regenerates_map_and_harbors_but_keeps_piece_counts(self):
        response = self.redraw()
        self.assertEqual(response.status_code, 200)
        board = response.json
        self.assertEqual(board["version"], FULL_REDRAW_VERSION)
        self.assertNotEqual(board["seed"], self.original["seed"])
        self.assertEqual((board["players"], board["gold"]), (6, 4))
        self.assertEqual(board["opening_focus"], dict(zip(BASICS, (0, 2, 0, 0, 2))))
        self.assertNotEqual(board["harbors"], self.original["harbors"])
        self.assertNotEqual([tile["island"] for tile in board["tiles"]],
                            [tile["island"] for tile in self.original["tiles"]])
        for key in ("terrain", "number"):
            self.assertNotEqual([tile[key] for tile in board["tiles"]], [tile[key] for tile in self.original["tiles"]])
            self.assertEqual(Counter(tile[key] for tile in board["tiles"]), Counter(tile[key] for tile in self.original["tiles"]))
        self.assertEqual(Counter(h["kind"] for h in board["harbors"]),
                         Counter(h["kind"] for h in self.original["harbors"]))
        self.assertFalse(board.get("edit_history"))
        self.assertEqual(self.get().json, self.original)

    def test_priorities_change_which_world_is_selected_for_a_seed(self):
        even = self.redraw("22222").json
        all_high = self.redraw("44444").json
        preferred = self.redraw("24224").json
        self.assertEqual(even["tiles"], all_high["tiles"])
        self.assertNotEqual(even["tiles"], preferred["tiles"])
        self.assertGreater(
            sum(preferred["opening_access"][r]["percent"] for r in ("wood", "sheep")),
            sum(even["opening_access"][r]["percent"] for r in ("wood", "sheep")),
        )

    def test_can_change_starting_piece_mix(self):
        board = self.redraw("40000", next_seed=2187474136).json
        start = lambda data: Counter(tile["terrain"] for tile in data["tiles"] if tile["island"] == 0)
        self.assertNotEqual(start(board), start(self.original))
        self.assertEqual(set(start(board)), set(BASICS))

    def test_replays_priorities_and_warnings_after_cold_cache(self):
        result = self.redraw().json
        reference = {"seed": result["seed"], "v": result["version"], "priorities": result["priorities"],
                     "comparison": result["comparison"]}
        self.client = create_app().test_client()
        self.assertEqual(self.get(**reference).json, result)
        self.assertEqual(FocusComparison.decode(result["comparison"]), FocusComparison.from_payload(self.original))
        redrawn_again = self.redraw(next_seed=result["seed"], **reference).json
        self.assertNotEqual(redrawn_again["seed"], result["seed"])
        self.assertEqual(FocusComparison.decode(redrawn_again["comparison"]), FocusComparison.from_payload(result))

    def test_older_fixed_map_rebalances_reopen_then_can_redraw(self):
        old = generate_board(6, 1729, 3, 2)
        # Emulate an old saved edit that couldn't rearrange its fixed map.
        kept = RebalanceChange((0, 2, 0, 0, 2), old.tiles).encode()
        reference = {"seed": 1729, "v": 2, "gold": 3, "edits": kept}
        prior = self.get(**reference).json
        self.assertTrue(prior["rebalance_retained_layout"])
        self.assertEqual(len(prior["edit_history"]), 1)
        redraw = self.redraw(**reference).json
        self.assertNotEqual(redraw["tiles"], prior["tiles"])
        self.assertFalse(redraw.get("rebalance_retained_layout", False))
        self.assertEqual(self.get(**reference).json, prior)

    def test_focused_search_fallback_is_still_a_new_world(self):
        with patch("boardgen.rebalance.draw_tiles", return_value=None):
            response = self.redraw()
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.json["tiles"], self.original["tiles"])
        self.assertEqual(response.json["priorities"], "24224")

    def test_invalid_priorities_comparisons_and_commands_are_rejected(self):
        for code in ("22", "24025", "high", "２２２２２"):
            self.assertEqual(self.get(focus=code).status_code, 422)
        self.assertEqual(self.get(seed=None, focus="22222").status_code, 400)
        self.assertEqual(self.get(focus="22222", reset=1).status_code, 422)
        self.assertEqual(self.get(edits="r24224garbage").status_code, 422)
        self.assertEqual(self.get(priorities="24224").status_code, 400)
        self.assertEqual(self.get(v=FULL_REDRAW_VERSION, priorities="24224", comparison="123").status_code, 400)

    def test_warnings_describe_tradeoffs_even_on_a_new_map(self):
        board = generate_board(6, 2187474135, 4)
        balance, access = analyze_opening(board.tiles, board.players)
        comparison = FocusComparison(64, 2, (80, 80, 80, 80, 80))
        notes = comparison_notes(comparison, balance, access, (0, 2, 0, 0, 0))
        self.assertTrue(any("opening roll coverage fell" in note.lower() for note in notes))
        self.assertTrue(any("Lumber access fell from" in note for note in notes))
        self.assertTrue(any("Lumber still has gaps" in note for note in notes))
