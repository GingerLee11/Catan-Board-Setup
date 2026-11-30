import hashlib
import json
from unittest import TestCase
from unittest.mock import patch

from app import create_app
from boardgen.generator import GenerationError
from boardgen.scenario import GENERATOR_VERSION, harbor_inventory


class WebTests(TestCase):
    def setUp(self):
        self.client = create_app().test_client()

    def test_page_assets_and_health(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"New board", response.data)
        self.assertIn(b"No cities are destroyed on the first barbarian attack", response.data)
        self.assertIn(b"per player, even if someone else got there first", response.data)
        self.assertIn(b"/static/app.js", response.data)
        self.assertIn(b'My boards', response.data)
        self.assertIn(b'type="range"', response.data)
        with self.client.get("/static/app.js") as asset:
            self.assertEqual(asset.status_code, 200)
        self.assertEqual(self.client.get("/healthz").json["status"], "ok")

    def test_versioned_replay(self):
        path = f"/api/boards?players=6&seed=0&v={GENERATOR_VERSION}&gold=4"
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.json, self.client.get(path).json)
        self.assertEqual(response.json["seed"], 0)
        self.assertEqual(response.json["gold"], 4)
        self.assertEqual(len(response.json["tiles"]), 70)
        self.assertEqual(sum(tile["terrain"] == "gold" for tile in response.json["tiles"]), 4)
        self.assertEqual(len(response.json["harbors"]), harbor_inventory(GENERATOR_VERSION).total())

    def test_original_share_link_preserves_even_legacy_gold_placement(self):
        board = self.client.get("/api/boards?players=6&seed=1729&v=1").json
        legacy = {key: board[key] for key in ("players", "seed", "version", "tiles", "harbors", "balance")}
        digest = hashlib.sha256(json.dumps(legacy, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(digest, "f8b5246f8e99d6fea690d50286c18e60d34cd4cb1d37d29d1a93b987b89b48a5")

    def test_version_two_preserves_harbor_order_and_replays_saved_edits(self):
        for suffix, expected in (
            ("players=6&seed=1729&gold=3", "ec38a9588e005b4548d88575fec038040ed5ee84964013fbc08dfd9601bca717"),
            ("players=5&seed=29&gold=4", "f78679505f87426ec13e4193d233fe0d87fa16296de382a085e7399188131331"),
            ("players=6&seed=1729&gold=3&edits=h0032", "08522cec32b2a5e0605a78b2789fc4e2cb89786d742df815b88f23b0f369e008"),
        ):
            with self.subTest(suffix=suffix):
                board = self.client.get("/api/boards?v=2&" + suffix).json
                legacy = {key: board[key] for key in ("tiles", "harbors", "balance")}
                digest = hashlib.sha256(json.dumps(legacy, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
                self.assertEqual(digest, expected)

    def test_reported_version_three_link_keeps_the_original_harbors(self):
        board = self.client.get("/api/boards?players=6&seed=2187474135&v=3&gold=4").json
        legacy = {key: board[key] for key in ("tiles", "harbors", "balance")}
        digest = hashlib.sha256(json.dumps(legacy, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(digest, "85fb6f5c9005c7d1f185c336cdb52f177ed03f50341126290fd476ca24a86f1c")

    def test_version_four_retains_the_prior_harbor_layout(self):
        board = self.client.get("/api/boards?players=6&seed=2187474135&v=4&gold=4").json
        legacy = {key: board[key] for key in ("tiles", "harbors", "balance")}
        digest = hashlib.sha256(json.dumps(legacy, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(digest, "6e0512d3ff07c1a7df8f9d18864dc0421fa575db90cadadb39b11d226689cb82")

    def test_new_board_avoids_previous_seed(self):
        with patch("app.secrets.randbits", return_value=7):
            response = self.client.get("/api/boards?players=5&avoid=7")
        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.json["players"], response.json["seed"]), (5, 8))
        self.assertEqual((response.json["version"], response.json["gold"]), (GENERATOR_VERSION, 3))

    def test_bad_input_returns_readable_error(self):
        for query in ("players=4", "players=horse", "seed=-1", "seed=4294967296", "v=99", "seed=",
                      "gold=1", "gold=5", "gold=half", "v=1&gold=4"):
            with self.subTest(query=query):
                response = self.client.get(f"/api/boards?{query}")
                self.assertEqual(response.status_code, 400)
                self.assertTrue(response.json["error"])

    def test_exhausted_draw_can_be_retried(self):
        with patch("app.generate_board", side_effect=GenerationError("Try a fresh draw.")):
            response = self.client.get("/api/boards")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json["error"], "Try a fresh draw.")
