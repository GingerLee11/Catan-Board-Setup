from collections import Counter
from dataclasses import replace
from hashlib import sha256
import json
from unittest import TestCase
from unittest.mock import patch

from app import create_app
from boardgen.balance import analyze_opening
from boardgen.editing import RebalanceChange
from boardgen.generator import generate_board, validate
from boardgen.rebalance import FocusComparison, comparison_notes, focus_notes
from boardgen.scenario import BASICS, FULL_REDRAW_VERSION, Harbor, Tile


class RebalanceTests(TestCase):
    query = {"players": 6, "seed": 2187474135, "gold": 4, "v": 5}

    def setUp(self):
        self.client = create_app().test_client()
        self.original = self.get().json

    def get(self, **params):
        return self.client.get("/api/boards", query_string={**self.query, **params})

    def rebalance(self, focus="24224", draw_seed=31, **params):
        with patch("boardgen.editing.secrets.randbits", return_value=draw_seed):
            return self.get(focus=focus, **params)

    def test_rebalance_only_rearranges_the_main_island(self):
        response = self.rebalance()
        self.assertEqual(response.status_code, 200)
        board = response.json
        self.assertEqual(board["version"], self.original["version"])
        self.assertEqual(board["seed"], self.original["seed"])
        self.assertEqual((board["players"], board["gold"]), (6, 4))
        self.assertEqual(board["opening_focus"], dict(zip(BASICS, (0, 2, 0, 0, 2))))
        self.assertEqual(board["harbors"], self.original["harbors"])
        self.assertEqual([tile for tile in board["tiles"] if tile["island"] != 0],
                         [tile for tile in self.original["tiles"] if tile["island"] != 0])
        for key in ("terrain", "number"):
            after = [tile[key] for tile in board["tiles"] if tile["island"] == 0]
            before = [tile[key] for tile in self.original["tiles"] if tile["island"] == 0]
            self.assertNotEqual(after, before)
            self.assertEqual(Counter(after), Counter(before))
        self.assertTrue(board["edits"].startswith("c24224"))
        self.assertEqual(len(board["edit_history"]), 1)
        tiles = tuple(Tile((t["x"], t["y"]), t["terrain"], t["number"], t["island"]) for t in board["tiles"])
        harbors = tuple(Harbor((h["x"], h["y"]), h["edge"], h["kind"]) for h in board["harbors"])
        validate(tiles, harbors, board["gold"], board["version"])
        self.assertEqual(self.get().json, self.original)

    def test_priorities_change_which_main_island_layout_is_selected(self):
        even = self.rebalance("22222").json
        all_high = self.rebalance("44444").json
        preferred = self.rebalance("24224").json
        self.assertEqual(even["tiles"], all_high["tiles"])
        self.assertNotEqual(even["tiles"], preferred["tiles"])
        self.assertEqual(even["balance"]["opening"]["low_roll_hits"], preferred["balance"]["opening"]["low_roll_hits"])
        self.assertEqual(even["balance"]["opening"]["low_resources"], preferred["balance"]["opening"]["low_resources"])
        self.assertGreater(
            sum(preferred["opening_access"][r]["percent"] for r in ("wood", "sheep")),
            sum(even["opening_access"][r]["percent"] for r in ("wood", "sheep")),
        )

    def test_outer_island_production_does_not_steer_rebalance(self):
        swapped = self.get(swap="numbers,A3,A6").json
        self.assertNotEqual(swapped["balance"]["production"], self.original["balance"]["production"])
        self.assertEqual(swapped["balance"]["main_production"], self.original["balance"]["main_production"])
        self.assertEqual(swapped["harbors"], self.original["harbors"])

        original_start = self.rebalance().json
        adjusted_start = self.rebalance(edits=swapped["edits"]).json
        self.assertEqual([t for t in adjusted_start["tiles"] if t["island"] == 0],
                         [t for t in original_start["tiles"] if t["island"] == 0])
        self.assertEqual([t for t in adjusted_start["tiles"] if t["island"] != 0],
                         [t for t in swapped["tiles"] if t["island"] != 0])
        self.assertEqual(adjusted_start["balance"]["opening"], original_start["balance"]["opening"])

    def test_undoing_a_prior_swap_keeps_the_current_piece_inventory(self):
        reference = {"seed": 1729, "v": 2, "gold": 3}
        old = self.get(**reference).json
        swapped = self.get(swap="terrain,A6,C3", **reference).json
        moved = self.get(edits=swapped["edits"], relocate="A1,A3", **reference).json
        result = self.rebalance(edits=moved["edits"], **reference).json
        self.assertEqual(result["harbors"], moved["harbors"])
        self.assertEqual([tile for tile in result["tiles"] if tile["island"] != 0],
                         [tile for tile in moved["tiles"] if tile["island"] != 0])
        undone = self.get(edits=result["edits"], toggle="0", **reference).json
        self.assertEqual([change["active"] for change in undone["edit_history"]], [False, True, True])
        for field in ("terrain", "number"):
            self.assertEqual(Counter(tile[field] for tile in undone["tiles"] if tile["island"] == 0),
                             Counter(tile[field] for tile in old["tiles"] if tile["island"] == 0))
        self.assertEqual(self.get(edits=result["edits"], toggle="2", **reference).json["tiles"], moved["tiles"])

    def test_replays_and_undoes_a_main_island_rebalance(self):
        result = self.rebalance().json
        self.client = create_app().test_client()
        self.assertEqual(self.get(edits=result["edits"]).json, result)
        self.assertEqual(result["before_opening_access"], self.original["opening_access"])
        undone = self.get(edits=result["edits"], toggle="0").json
        self.assertTrue(undone["at_original"])
        self.assertEqual(self.get(edits=undone["edits"], toggle="0").json, result)

    def test_existing_version_six_shared_rebalance_still_reproduces_the_same_board(self):
        reference = {"seed": 31, "v": FULL_REDRAW_VERSION, "priorities": "24224",
                     "comparison": FocusComparison.from_payload(self.original).encode()}
        old = self.get(**reference).json
        signature = json.dumps([old["tiles"], old["harbors"]], sort_keys=True).encode()
        self.assertEqual(sha256(signature).hexdigest(), "7193cd0cabde9a135d5b3d898fcf8e34a215f30898e0d45debd63cb859f7996e")
        result = self.rebalance("40000", **reference).json
        self.assertEqual(result["priorities"], "24224")
        self.assertEqual(result["opening_focus"], dict(zip(BASICS, (2, -2, -2, -2, -2))))
        self.assertEqual(self.get(edits=result["edits"], toggle="0", **reference).json["tiles"], old["tiles"])

    def test_older_fixed_map_rebalances_reopen_then_can_rebalance_again(self):
        old = generate_board(6, 1729, 3, 2)
        # Emulate an old saved edit that couldn't rearrange its fixed map.
        kept = RebalanceChange((0, 2, 0, 0, 2), old.tiles).encode()
        reference = {"seed": 1729, "v": 2, "gold": 3, "edits": kept}
        prior = self.get(**reference).json
        self.assertTrue(prior["rebalance_retained_layout"])
        self.assertEqual(len(prior["edit_history"]), 1)
        redraw = self.rebalance(**reference).json
        self.assertNotEqual(redraw["tiles"], prior["tiles"])
        self.assertEqual(redraw["harbors"], prior["harbors"])
        self.assertFalse(redraw.get("rebalance_retained_layout", False))
        self.assertEqual(self.get(**reference).json, prior)

    def test_placement_fallback_still_rebalances_the_main_island(self):
        with patch("boardgen.rebalance._place", return_value=None):
            response = self.rebalance()
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.json["tiles"], self.original["tiles"])
        self.assertEqual([tile for tile in response.json["tiles"] if tile["island"] != 0],
                         [tile for tile in self.original["tiles"] if tile["island"] != 0])

    def test_invalid_priorities_comparisons_and_commands_are_rejected(self):
        for code in ("22", "24025", "high", "２２２２２"):
            self.assertEqual(self.get(focus=code).status_code, 422)
        self.assertEqual(self.get(seed=None, focus="22222").status_code, 400)
        self.assertEqual(self.get(focus="22222", reset=1).status_code, 422)
        self.assertEqual(self.get(edits="r24224garbage").status_code, 422)
        self.assertEqual(self.get(edits="c24224" + "a" * 38).status_code, 422)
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

        after = replace(balance, production=replace(balance.production, spread=balance.production.spread + 5),
                        main_production=replace(balance.main_production, spread=balance.main_production.spread + 3))
        self.assertEqual(focus_notes(balance, access, after, access, (0,) * len(BASICS), main_only=True), [
            f"Main island production spread widened from {balance.main_production.spread} to {after.main_production.spread} pips."
        ])
