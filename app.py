"""Flask entry point for Catan Board Builder."""

import secrets
from functools import lru_cache

from flask import Flask, jsonify, render_template, request, url_for

from boardgen.balance import ACCESS_PIPS, DRAFT_SAMPLES
from boardgen.editing import EditError, edited_payload
from boardgen.generator import MAX_SEED, GenerationError, generate_board
from boardgen.rebalance import FocusComparison, decode_focus, generate_focused_board
from boardgen.scenario import (
    DEFAULT_GOLD, FULL_REDRAW_VERSION, GENERATOR_VERSION, GOLD_COUNTS, HOUSE_RULES, LAND_INVENTORY, LEGACY_VERSION,
    MAIN_TOKENS, OUTER_TOKENS, PIPS, SEA_COUNT, SUPPORTED_VERSIONS, TERRAIN, harbor_inventory,
)


def create_app() -> Flask:
    app = Flask(__name__)

    @lru_cache(maxsize=64)
    def base_board(players, seed, gold, version, priorities=None):
        # Swaps refer to the same generated board. Keep a small, disposable
        # cache so the site doesn't regenerate it for every move.
        if priorities is not None:
            return generate_focused_board(players, seed, gold, priorities)
        return generate_board(players, seed, gold, version)

    @app.get("/")
    def index():
        return render_template("index.html", version=GENERATOR_VERSION, rules=HOUSE_RULES,
                               inventory={**LAND_INVENTORY, "sea": SEA_COUNT}, terrain_names=TERRAIN,
                               token_counts=sorted((MAIN_TOKENS + OUTER_TOKENS).items()),
                               harbor_counts=harbor_inventory(GENERATOR_VERSION),
                               board_api=url_for("boards"), draft_samples=DRAFT_SAMPLES,
                               access_pips=ACCESS_PIPS,
                               resource_pip_limit=max(LAND_INVENTORY.values()) * max(PIPS.values()),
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
            layout = request.args.get("layout", "")
            edits = request.args.get("edits", "")
            layout_off = request.args.get("layout_off") == "1"
            move = request.args.get("swap")
            relocation = request.args.get("relocate")
            harbor = request.args.get("harbor")
            toggle = request.args.get("toggle")
            reset = request.args.get("reset") == "1"
            focus = request.args.get("focus")
            priorities_code = request.args.get("priorities")
            comparison_code = request.args.get("comparison")
            if priorities_code is not None and version != FULL_REDRAW_VERSION:
                raise ValueError("Opening priorities aren't supported by this board version.")
            if comparison_code is not None and priorities_code is None:
                raise ValueError("An opening comparison needs its original priorities.")
            priorities = decode_focus(priorities_code) if priorities_code is not None else None
            comparison = FocusComparison.decode(comparison_code) if comparison_code is not None else None
            if (layout or edits or reset or any(action is not None for action in
                    (move, relocation, harbor, toggle, focus, priorities))) and seed is None:
                raise ValueError("An edited board needs its original board ID.")
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        if seed is None:
            seed = secrets.randbits(32)
            if seed == avoid:
                seed = (seed + 1) & MAX_SEED
        try:
            board = base_board(players, seed, gold, version, priorities)
            return jsonify(edited_payload(board, layout, edits, layout_off=layout_off,
                                          move=move, harbor=harbor, relocation=relocation, focus=focus,
                                          toggle=toggle, reset=reset,
                                          priorities=priorities, comparison=comparison))
        except GenerationError as exc:
            return jsonify(error=str(exc)), 503
        except EditError as exc:
            return jsonify(error=str(exc)), 422
        except ValueError:
            app.logger.exception("Generated board failed validation")
            return jsonify(error="The board failed validation. Try another draw."), 500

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
