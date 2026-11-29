from collections import Counter
from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch

from boardgen.balance import NUMBER_BITS, ROLL_WEIGHT, score_board
from boardgen.generator import CANDIDATES, GenerationError, generate_board, islands, validate
from boardgen.scenario import BASICS, GOLD_COUNTS, MAIN_SET, PIPS, NEIGHBORS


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

    def test_nine_harbors_face_distinct_water_hexes(self):
        tiles = {t.cell: t for t in self.board.tiles}
        ports = self.board.harbors
        self.assertEqual(Counter(h.kind for h in ports),
                         {"generic": 4, "brick": 1, "wood": 1, "ore": 1, "grain": 1, "sheep": 1})
        self.assertEqual(sum(tiles[h.cell].island == 0 for h in ports), 6)
        water = {NEIGHBORS[h.cell][h.edge] for h in ports}
        self.assertEqual(len(water), 9)
        self.assertTrue(all(tiles[cell].terrain == "sea" for cell in water))
        self.assertTrue(all(h.kind != tiles[h.cell].terrain for h in ports))

    def test_replay_and_variation(self):
        self.assertEqual(self.board.to_dict(), generate_board(6, 1729).to_dict())
        other = generate_board(6, 1730)
        self.assertNotEqual(self.board.tiles, other.tiles)
        self.assertNotEqual({t.cell for t in self.board.tiles if t.terrain == "sea"},
                            {t.cell for t in other.tiles if t.terrain == "sea"})
        self.assertEqual(generate_board(5, 1729).players, 5)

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
        with self.assertRaisesRegex(ValueError, "Gold cannot have"):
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

    def test_opening_and_whole_board_measure_different_things(self):
        tiles = self.board.tiles
        outer_ore = next(i for i, t in enumerate(tiles) if t.terrain == "ore" and t.island > 0)
        altered = list(tiles)
        altered[outer_ore] = replace(altered[outer_ore],
                                     number=2 if altered[outer_ore].number != 2 else 6)
        new_score = score_board(tuple(altered), self.board.players)
        self.assertEqual(new_score.opening, self.board.balance.opening)
        self.assertNotEqual(new_score.production.pips["ore"], self.board.balance.production.pips["ore"])
        bit = NUMBER_BITS[8]
        self.assertEqual(ROLL_WEIGHT[bit | bit], PIPS[8])
        self.assertEqual(ROLL_WEIGHT[bit | NUMBER_BITS[6]], PIPS[8] + PIPS[6])
