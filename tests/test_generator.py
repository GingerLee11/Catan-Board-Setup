from collections import Counter
from dataclasses import replace
from itertools import combinations
from statistics import mean
from unittest import TestCase
from unittest.mock import patch

from boardgen.balance import NUMBER_BITS, ROLL_WEIGHT, score_board
from boardgen.generator import CANDIDATES, GenerationError, generate_board, islands, validate
from boardgen.harbors import central_sector, coastal_sites, harbor_access_cost
from boardgen.scenario import BASICS, GOLD_COUNTS, MAIN_SET, PIPS, NEIGHBORS, Tile


class GeneratorTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.board = generate_board(6, 1729)

    def test_geometry_and_inventory(self):
        tiles = self.board.tiles
        self.assertEqual(len(tiles), 70)
        self.assertEqual(Counter(t.cell[1] for t in tiles), dict(enumerate((6, 7, 8, 9, 10, 9, 8, 7, 6))))
        self.assertEqual(Counter(t.terrain for t in tiles),
                         {"sea": 32, "gold": 3, "ore": 7, "wood": 7, "brick": 7, "grain": 7, "sheep": 7})
        self.assertEqual({t.cell for t in tiles if t.island == 0}, MAIN_SET)
        self.assertEqual(Counter(t.number for t in tiles if t.number is not None),
                         {2: 2, 3: 4, 4: 4, 5: 5, 6: 4, 8: 4, 9: 5, 10: 4, 11: 4, 12: 2})
        land = [t.cell for t in tiles if t.number is not None]
        components = islands(land)
        self.assertEqual(len(components), 6)
        self.assertEqual(sum(set(part) == MAIN_SET for part in components), 1)
        validate(tiles, self.board.harbors)

    def test_eleven_harbors_face_distinct_water_hexes(self):
        tiles = {t.cell: t for t in self.board.tiles}
        ports = self.board.harbors
        self.assertEqual(Counter(h.kind for h in ports),
                         {"generic": 6, "brick": 1, "wood": 1, "ore": 1, "grain": 1, "sheep": 1})
        self.assertEqual(Counter(tiles[h.cell].island for h in ports), {0: 6, 1: 1, 2: 1, 3: 1, 4: 1, 5: 1})
        water = {NEIGHBORS[h.cell][h.edge] for h in ports}
        self.assertEqual(len(water), 11)
        self.assertTrue(all(tiles[cell].terrain == "sea" for cell in water))
        self.assertTrue(all(h.kind != tiles[h.cell].terrain for h in ports))

    def test_revised_generation_spreads_out_the_reported_seed(self):
        before = generate_board(6, 2187474135, 4, version=3)
        after = generate_board(6, 2187474135, 4)
        original_central = [h for h in before.harbors if h.cell in MAIN_SET]
        self.assertTrue(any(b.cell in NEIGHBORS[a.cell] for a, b in combinations(original_central, 2)))
        central = [h for h in after.harbors if h.cell in MAIN_SET]
        self.assertEqual({central_sector(h.cell, h.edge) for h in central}, set(range(6)))
        for a, b in combinations(central, 2):
            self.assertNotEqual(a.cell, b.cell)
            self.assertNotIn(b.cell, NEIGHBORS[a.cell])
            a_water = NEIGHBORS[a.cell][a.edge]
            b_water = NEIGHBORS[b.cell][b.edge]
            self.assertNotIn(b_water, NEIGHBORS[a_water])

    def test_replay_and_variation(self):
        self.assertEqual(self.board.to_dict(), generate_board(6, 1729).to_dict())
        other = generate_board(6, 1730)
        self.assertNotEqual(self.board.tiles, other.tiles)
        self.assertNotEqual({t.cell for t in self.board.tiles if t.terrain == "sea"},
                            {t.cell for t in other.tiles if t.terrain == "sea"})
        self.assertEqual(generate_board(5, 1729).players, 5)

    def test_coastal_strength_includes_neighboring_tiles_at_both_corners(self):
        sites = coastal_sites((
            Tile((8, 4), "wood", 4, 0), Tile((7, 3), "ore", 6, 0), Tile((9, 3), "sea", None, None),
        ))
        edge = next(site for site in sites[0] if site.cell == (8, 4) and site.edge == 0)
        self.assertEqual(edge.pips, (8, 3))
        self.assertEqual(edge.rank, (8, 11))
        self.assertEqual(edge.land_counts, (2, 1))
        self.assertEqual(edge.access_penalty, (False, False))
        # The nearby 6 contributes to the joint's pips without making this
        # host red. An edge on the 6 itself has a different penalty.
        red_edge = next(site for site in sites[0] if site.cell == (7, 3) and site.edge == 1)
        self.assertEqual(red_edge.access_penalty, (False, True))

    def test_harbors_favor_lower_pips_among_similarly_accessible_edges(self):
        strengths, typical = [], []
        for players in (5, 6):
            for gold in GOLD_COUNTS:
                for seed in (1729, 2187474135):
                    board = generate_board(players, seed, gold)
                    sites = coastal_sites(board.tiles)
                    lookup = {(site.cell, site.edge): (island, site)
                              for island, edges in sites.items() for site in edges}
                    for port in board.harbors:
                        island, chosen = lookup[port.cell, port.edge]
                        strengths.append(chosen.rank[0])
                        typical.append(mean(site.rank[0] for site in sites[island]
                                            if site.access_penalty == chosen.access_penalty))
        self.assertLess(mean(strengths), mean(typical))

    def test_revised_harbors_trade_isolated_tips_for_two_tile_access(self):
        old = generate_board(6, 2187474135, 4, version=4)
        new = generate_board(6, 2187474135, 4)
        self.assertGreater(harbor_access_cost(old.tiles, old.harbors)[0], 5)
        self.assertEqual(harbor_access_cost(new.tiles, new.harbors), (0, 0))

    def test_quality_and_validity_across_seeds(self):
        for players in (5, 6):
            for gold in GOLD_COUNTS:
                for seed in (*range(12), 2**32 - 1):
                    with self.subTest(players=players, gold=gold, seed=seed):
                        board = generate_board(players, seed, gold)
                        validate(board.tiles, board.harbors, gold)
                        self.assertGreaterEqual(board.balance.opening.low_roll_hits, 17)
                        self.assertGreaterEqual(board.balance.opening.low_resources, 4)
                        self.assertLessEqual(board.balance.production.spread, 8)
                        terrain = {t.cell: t.terrain for t in board.tiles}
                        self.assertEqual(Counter(terrain.values()),
                                         {**dict.fromkeys(BASICS, 7), "gold": gold, "sea": 35 - gold})
                        self.assertEqual(sum(t.number == 11 for t in board.tiles), gold + 1)
                        self.assertTrue(all(t.number not in (2, 12) for t in board.tiles if t.terrain == "gold"))
                        self.assertTrue(all(h.kind != terrain[h.cell] for h in board.harbors))
                        tile_islands = {tile.cell: tile.island for tile in board.tiles}
                        self.assertEqual({tile_islands[h.cell] for h in board.harbors}, set(range(6)))
                        self.assertEqual({central_sector(h.cell, h.edge) for h in board.harbors if h.cell in MAIN_SET},
                                         set(range(6)))
                        self.assertEqual(harbor_access_cost(board.tiles, board.harbors), (0, 0))

    def test_bounded_failure(self):
        with patch("boardgen.generator._walk_outer", return_value=None) as draw:
            with self.assertRaises(GenerationError):
                generate_board(6, 1)
        self.assertEqual(draw.call_count, 2 * CANDIDATES)

    def test_invalid_inventory_and_harbor_rejected(self):
        index = next(i for i, t in enumerate(self.board.tiles) if t.terrain == "gold")
        tiles = list(self.board.tiles)
        tiles[index] = replace(tiles[index], terrain="wood")
        with self.assertRaisesRegex(ValueError, "terrain inventory"):
            validate(tuple(tiles), self.board.harbors)
        harbor = self.board.harbors[0]
        with self.assertRaisesRegex(ValueError, "not attached"):
            validate(self.board.tiles, (replace(harbor, edge=6), *self.board.harbors[1:]))

    def test_gold_with_rare_token_rejected_even_with_right_inventory(self):
        tiles = list(self.board.tiles)
        i = next(i for i, tile in enumerate(tiles) if tile.terrain == "gold")
        j = next(i for i, tile in enumerate(tiles) if (tile.island or 0) > 0 and tile.number in (2, 12))
        tiles[i], tiles[j] = (replace(tiles[i], number=tiles[j].number),
                              replace(tiles[j], number=tiles[i].number))
        with self.assertRaisesRegex(ValueError, "Gold at"):
            validate(tuple(tiles), self.board.harbors)

    def test_matching_harbor_rejected_even_with_right_inventory(self):
        harbors = list(self.board.harbors)
        terrain = {tile.cell: tile.terrain for tile in self.board.tiles}
        i = next(i for i, harbor in enumerate(harbors) if terrain[harbor.cell] in BASICS)
        j = next(i2 for i2, harbor in enumerate(harbors) if harbor.kind == terrain[harbors[i].cell])
        harbors[i], harbors[j] = (replace(harbors[i], kind=harbors[j].kind),
                                  replace(harbors[j], kind=harbors[i].kind))
        with self.assertRaisesRegex(ValueError, "cannot match its coastal terrain"):
            validate(self.board.tiles, tuple(harbors))

    def test_main_island_and_opening_ignore_outer_production(self):
        tiles = self.board.tiles
        expected = {resource: sum(PIPS[tile.number] for tile in tiles if tile.island == 0 and tile.terrain == resource)
                    for resource in BASICS}
        self.assertEqual(self.board.balance.main_production.pips, expected)
        self.assertEqual(self.board.balance.main_production.spread, max(expected.values()) - min(expected.values()))
        outer_ore = next(i for i, t in enumerate(tiles) if t.terrain == "ore" and t.island > 0)
        altered = list(tiles)
        altered[outer_ore] = replace(altered[outer_ore],
                                     number=2 if altered[outer_ore].number != 2 else 6)
        new_score = score_board(tuple(altered), self.board.players)
        self.assertEqual(new_score.opening, self.board.balance.opening)
        self.assertEqual(new_score.main_production, self.board.balance.main_production)
        self.assertNotEqual(new_score.production.pips["ore"], self.board.balance.production.pips["ore"])
        bit = NUMBER_BITS[8]
        self.assertEqual(ROLL_WEIGHT[bit | bit], PIPS[8])
        self.assertEqual(ROLL_WEIGHT[bit | NUMBER_BITS[6]], PIPS[8] + PIPS[6])
