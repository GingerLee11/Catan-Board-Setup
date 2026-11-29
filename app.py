"""Flask entry point for Catan Board Builder."""

import secrets

from flask import Flask, jsonify, render_template, request, url_for

from boardgen.balance import DRAFT_SAMPLES
from boardgen.generator import MAX_SEED, GenerationError, generate_board
from boardgen.scenario import (
    DEFAULT_GOLD, GENERATOR_VERSION, GOLD_COUNTS, HOUSE_RULES, LAND_INVENTORY, LEGACY_VERSION,
    MAIN_TOKENS, OUTER_TOKENS, SEA_COUNT, SUPPORTED_VERSIONS, TERRAIN,
)


def create_app() -> Flask:
    app = Flask(__name__)

    @app.get("/")
    def index():
        return render_template("index.html", version=GENERATOR_VERSION, rules=HOUSE_RULES,
                               inventory={**LAND_INVENTORY, "sea": SEA_COUNT}, terrain_names=TERRAIN,
                               token_counts=sorted((MAIN_TOKENS + OUTER_TOKENS).items()),
                               board_api=url_for("boards"), draft_samples=DRAFT_SAMPLES,
                               default_gold=DEFAULT_GOLD, gold_counts=GOLD_COUNTS)

    @app.get("/healthz")
    def health():
        return jsonify(status="ok", generator=GENERATOR_VERSION)

    @app.get("/api/boards")
    def boards():
        try:
            players = _number("players", 6, 6)
            if players not in (5, 6):
                raise ValueError("Choose either five or six players.")
            version = _number("v", GENERATOR_VERSION, 9999)
            if version not in SUPPORTED_VERSIONS:
                raise ValueError("This board link is from a generator version that is not available.")
            gold = _number("gold", DEFAULT_GOLD, max(GOLD_COUNTS))
            if gold not in GOLD_COUNTS:
                raise ValueError("Choose two, three, or four gold tiles.")
            if version == LEGACY_VERSION and gold != DEFAULT_GOLD:
                raise ValueError("Original board links always use three gold tiles.")
            seed = _number("seed", None, MAX_SEED)
            avoid = _number("avoid", None, MAX_SEED)
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        if seed is None:
            seed = secrets.randbits(32)
            if seed == avoid:
                seed = (seed + 1) & MAX_SEED
        try:
            board = generate_board(players, seed, gold, version)
        except GenerationError as exc:
            return jsonify(error=str(exc)), 503
        except ValueError:
            app.logger.exception("Generated board failed validation")
            return jsonify(error="The board failed validation. Try another draw."), 500
        return jsonify(board.to_dict())

    @app.after_request
    def response_headers(response):
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    return app


def _number(name: str, default: int | None, upper: int) -> int | None:
    item = request.args.get(name)
    if item is None:
        return default
    if len(item) > 10 or not item.isascii() or not item.isdecimal() or int(item) > upper:
        label = {"v": "generator version", "seed": "board ID", "avoid": "previous board ID",
                 "players": "player count", "gold": "gold tile count"}[name]
        raise ValueError(f"Invalid {label}. Open the home page for a fresh draw.")
    return int(item)


app = create_app()
