from unittest import TestCase

from app import create_app
from boardgen.generator import generate_board
from boardgen.harbors import coastal_sites, harbors_too_close
from boardgen.scenario import CELL_NAMES, GENERATOR_VERSION, MAIN_SET, NEIGHBORS, Harbor


class EditingTests(TestCase):
    path = "/api/boards"
    settings = {"seed": 1729, "players": 6, "gold": 3, "v": 2}

    def setUp(self):
        self.client = create_app().test_client()
        self.base = self.get().json

    def get(self, **params):
        return self.client.get(self.path, query_string={**self.settings, **params})

    def test_swapping_terrain_does_not_move_tokens_or_harbors(self):
        result = self.get(swap="terrain,A1,A2")
        self.assertEqual(result.status_code, 200)
        edited = result.json
        lookup = {tile["location"]: tile for tile in edited["tiles"]}
        baseline = {tile["location"]: tile for tile in self.base["tiles"]}
        self.assertEqual({key for key in lookup if lookup[key] != baseline[key]}, {"A1", "A2"})
        self.assertEqual(lookup["A1"], {**baseline["A1"], "terrain": baseline["A2"]["terrain"]})
        self.assertEqual(lookup["A2"], {**baseline["A2"], "terrain": baseline["A1"]["terrain"]})
        self.assertEqual(edited["harbors"], self.base["harbors"])
        self.assertEqual(edited["original_balance"], self.base["balance"])
        self.assertEqual(edited["balance"]["main_production"], self.base["balance"]["main_production"])
        self.assertNotEqual(edited["balance"]["production"], self.base["balance"]["production"])
        self.assertEqual(edited, self.get(edits=edited["edits"]).json)
        self.assertEqual(self.get().json, self.base)

    def test_any_edit_can_be_undone_without_discarding_later_events(self):
        first = self.get(swap="numbers,A1,A2").json
        stacked = self.get(edits=first["edits"], swap="terrain,A1,A2").json
        undone = self.get(edits=stacked["edits"], toggle="0").json
        second_only = self.get(swap="terrain,A1,A2").json
        self.assertEqual(undone["tiles"], second_only["tiles"])
        self.assertEqual([c["active"] for c in undone["edit_history"]], [False, True])
        self.assertEqual(self.get(edits=undone["edits"], toggle="0").json, stacked)
        self.assertEqual(self.get(edits=undone["edits"]).json, undone)
        reset = self.get(edits=stacked["edits"], reset=1).json
        self.assertTrue(reset["at_original"])
        self.assertEqual(reset["tiles"], self.base["tiles"])
        self.assertEqual(reset["harbors"], self.base["harbors"])
        self.assertEqual([c["active"] for c in reset["edit_history"]], [False, False])
        self.assertEqual(self.get(edits=reset["edits"], toggle="1").json["tiles"], second_only["tiles"])

    def test_replay_overlapping_swaps_in_order(self):
        first = self.get(swap="terrain,A1,A2").json
        stacked = self.get(edits=first["edits"], swap="terrain,A1,A4").json
        second_only = self.get(swap="terrain,A1,A4").json
        self.assertNotEqual(stacked["tiles"], second_only["tiles"])
        undone = self.get(edits=stacked["edits"], toggle="0").json
        self.assertEqual(undone["tiles"], second_only["tiles"])

    def test_replayed_edit_can_stay_active_without_changing_identical_tiles(self):
        first = self.get(swap="terrain,A1,A2").json
        stacked = self.get(edits=first["edits"], swap="terrain,A1,C3").json
        replayed = self.get(edits=stacked["edits"], toggle="0").json
        self.assertTrue(replayed["at_original"])
        self.assertTrue(replayed["edit_history"][1]["active"])
        self.assertFalse(replayed["edit_history"][1]["effective"])

    def test_placement_and_balance_recommendations_are_warnings(self):
        cases = {
            "terrain,A1,A4": ("balance_notes", "production gap"),
            "terrain,A6,B1": ("placement_notes", "Gold at B1 has a 2 token"),
            "terrain,G1,H1": ("placement_notes", "matches its coastal terrain"),
            "terrain,A1,B7": ("placement_notes", "matching terrain side by side"),
            "numbers,A4,A5": ("placement_notes", "red 6/8 tokens side by side"),
            "terrain,A6,C3": ("placement_notes", "central island no longer has its original mix of terrain"),
        }
        for move, (kind, hint) in cases.items():
            with self.subTest(move=move):
                response = self.get(swap=move)
                self.assertEqual(response.status_code, 200)
                self.assertNotEqual(response.json["tiles"], self.base["tiles"])
                self.assertTrue(any(hint in note for note in response.json[kind]))
                self.assertEqual(self.get(edits=response.json["edits"]).json, response.json)

    def test_harbor_moves_to_a_coast_and_warns_on_matching_resource(self):
        moved = self.get(harbor="0,A4,2").json
        target = next(tile for tile in self.base["tiles"] if tile["location"] == "A4")
        self.assertEqual(moved["harbors"][0], {"kind": "grain", "edge": 2, "x": target["x"], "y": target["y"]})
        self.assertEqual(moved["tiles"], self.base["tiles"])
        self.assertTrue(any("matches its coastal terrain" in note for note in moved["placement_notes"]))
        self.assertEqual(self.get(edits=moved["edits"]).json, moved)
        self.assertEqual(self.get(edits=moved["edits"], toggle="0").json["harbors"], self.base["harbors"])

    def test_moving_to_an_occupied_harbor_swaps_the_locations(self):
        result = self.get(harbor="0,D3,5").json
        first, second = self.base["harbors"][:2]
        self.assertEqual(result["harbors"][0], {**second, "kind": first["kind"]})
        self.assertEqual(result["harbors"][1], {**first, "kind": second["kind"]})
        moved_again = self.get(edits=result["edits"], harbor="1,A4,3").json
        without_first = self.get(edits=moved_again["edits"], toggle="0").json
        self.assertEqual(without_first["harbors"], self.get(harbor="1,A4,3").json["harbors"])

    def test_new_boards_warn_rather_than_block_a_move_leaving_an_island_unserved(self):
        board = generate_board(6, 1729)
        sites = coastal_sites(board.tiles)
        lookup = {(site.cell, site.edge): (island, site)
                  for island, edges in sites.items() for site in edges}
        water = {lookup[port.cell, port.edge][1].water for port in board.harbors}
        i, island = min(((i, lookup[port.cell, port.edge][0])
                         for i, port in enumerate(board.harbors) if lookup[port.cell, port.edge][0] != 0),
                        key=lambda item: lookup[board.harbors[item[0]].cell, board.harbors[item[0]].edge][1].rank)
        # Pick a stronger open central edge so both recommendations apply.
        dst = max((site for site in sites[0] if site.water not in water), key=lambda site: site.rank)
        response = self.get(v=GENERATOR_VERSION, harbor=f"{i},{CELL_NAMES[dst.cell]},{dst.edge}")
        self.assertEqual(response.status_code, 200)
        self.assertIn(f"The outer island {island} has no harbor.", response.json["placement_notes"])
        self.assertTrue(any("pip corner, up from its original" in note for note in response.json["placement_notes"]))

    def test_eleventh_harbor_move_replays_and_spacing_only_warns(self):
        board = generate_board(6, 1729)
        sites = coastal_sites(board.tiles)
        lookup = {(site.cell, site.edge): site for edges in sites.values() for site in edges}
        water = {lookup[port.cell, port.edge].water for port in board.harbors}
        dst = next(site for site in sites[0] if site.water not in water
                   and any(harbors_too_close(Harbor(site.cell, site.edge, "generic"), port)
                           for port in board.harbors if port.cell in MAIN_SET))
        response = self.get(v=GENERATOR_VERSION, harbor=f"10,{CELL_NAMES[dst.cell]},{dst.edge}")
        self.assertEqual(response.status_code, 200)
        edited = response.json
        self.assertTrue(edited["edits"].startswith("ha"))
        self.assertTrue(any("need more space on the same island" in note for note in edited["placement_notes"]))
        self.assertEqual(self.get(v=GENERATOR_VERSION, edits=edited["edits"]).json, edited)
        restored = self.get(v=GENERATOR_VERSION, edits=edited["edits"], toggle="0").json
        self.assertEqual(restored["harbors"], [port.to_dict() for port in board.harbors])

    def test_weak_access_and_red_hosts_warn_without_blocking_harbor_edits(self):
        board = generate_board(6, 1729)
        sites = [site for edges in coastal_sites(board.tiles).values() for site in edges]
        for index, note in ((0, "neither harbor corner touches two land tiles"), (1, "sits on a red")):
            dst = next(site for site in sites if site.access_penalty[index])
            response = self.get(v=GENERATOR_VERSION, harbor=f"0,{CELL_NAMES[dst.cell]},{dst.edge}")
            self.assertEqual(response.status_code, 200)
            self.assertTrue(any(note in message for message in response.json["placement_notes"]))

    def test_old_edited_layouts_import_and_can_be_undone(self):
        edited = self.get(swap="terrain,A1,A2").json
        codes = dict(zip(("brick", "wood", "ore", "grain", "sheep", "gold"), "bwogsx"))
        layout = "1" + "".join(codes[t["terrain"]] + format(t["number"], "x")
                               for t in edited["tiles"] if t["number"] is not None)
        restored = self.get(layout=layout).json
        self.assertEqual(restored["tiles"], edited["tiles"])
        self.assertEqual(restored["edit_history"][0]["id"], "layout")
        undone = self.get(layout=layout, toggle="layout").json
        self.assertTrue(undone["layout_off"])
        self.assertEqual(undone["tiles"], self.base["tiles"])
        self.assertEqual(self.get(layout=layout, layout_off=1).json, undone)
        self.assertTrue(self.get(v=1, swap="terrain,A1,A2").json.get("edit_history"))

    def test_relocation_moves_the_tile_and_token_into_sea(self):
        response = self.get(relocate="A1,B3")
        self.assertEqual(response.status_code, 200)
        moved = response.json
        before = {tile["location"]: tile for tile in self.base["tiles"]}
        after = {tile["location"]: tile for tile in moved["tiles"]}
        self.assertEqual((after["B3"]["terrain"], after["B3"]["number"]),
                         (before["A1"]["terrain"], before["A1"]["number"]))
        self.assertEqual((after["A1"]["terrain"], after["A1"]["number"], after["A1"]["island"]), ("sea", None, None))
        self.assertEqual([t for t in moved["tiles"] if t["island"] == 0],
                         [t for t in self.base["tiles"] if t["island"] == 0])
        self.assertEqual(moved["balance"], self.base["balance"])
        self.assertTrue(any("Outer land touches the main island" in note for note in moved["placement_notes"]))
        self.assertEqual(self.get(edits=moved["edits"]).json, moved)
        self.assertTrue(self.get(edits=moved["edits"], toggle="0").json["at_original"])

    def test_relocation_fits_affected_harbors_to_the_new_coast(self):
        # G1 hosted a harbor facing F1. Moving either piece can change that coast.
        for move in ("G1,F1", "A1,F1"):
            with self.subTest(move=move):
                moved = self.get(relocate=move).json
                cells = {(t["x"], t["y"]): t for t in moved["tiles"]}
                self.assertEqual([port["kind"] for port in moved["harbors"]],
                                 [port["kind"] for port in self.base["harbors"]])
                self.assertEqual(sum(a != b for a, b in zip(moved["harbors"], self.base["harbors"])), 1)
                water = set()
                for port in moved["harbors"]:
                    cell = port["x"], port["y"]
                    self.assertIsNotNone(cells[cell]["island"])
                    facing = NEIGHBORS[cell][port["edge"]]
                    self.assertIsNone(cells[facing]["island"])
                    self.assertNotIn(facing, water)
                    water.add(facing)
                self.assertEqual(self.get(edits=moved["edits"], toggle="0").json["harbors"], self.base["harbors"])

    def test_later_edits_can_use_a_moved_tile_and_replay_after_undo(self):
        moved = self.get(relocate="A1,A3").json
        swapped = self.get(edits=moved["edits"], swap="numbers,A3,A4").json
        later = self.get(edits=swapped["edits"], relocate="A3,B3").json
        self.assertEqual(self.get(edits=later["edits"]).json, later)
        undone = self.get(edits=later["edits"], toggle="0").json
        self.assertTrue(undone["at_original"])
        self.assertEqual([change["active"] for change in undone["edit_history"]], [False, True, True])
        self.assertEqual([change["effective"] for change in undone["edit_history"]], [False, False, False])
        self.assertEqual(self.get(edits=undone["edits"], toggle="0").json, later)

    def test_only_impossible_or_invalid_commands_are_rejected(self):
        for query in ({"swap": "terrain,A1,A3"}, {"swap": "numbers,A1,A1"}, {"harbor": "0,A1,1"},
                      {"harbor": "9,A4,3"}, {"edits": "h9998"}, {"edits": "<bad>"}, {"toggle": "99"},
                      {"layout": "1" + "w5" * 38}, {"layout": "1" + "w7" * 38},
                      {"swap": "terrain,A1,A2", "reset": 1}, {"relocate": "A1,A2"},
                      {"relocate": "C3,A3"}, {"relocate": "A3,F1"}, {"relocate": "A1,A3", "focus": "22222"}):
            with self.subTest(query=query):
                self.assertEqual(self.get(**query).status_code, 422)
        self.assertEqual(self.get(seed=None, swap="terrain,A1,A2").status_code, 400)
        self.assertEqual(self.get(seed=None, relocate="A1,A3").status_code, 400)
