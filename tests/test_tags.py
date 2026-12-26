"""Unit tests for multi-label deck tags, deck.toml I/O, heuristic inference, and tag/matchup analytics."""

from __future__ import annotations

import json
import math
import random
import subprocess
import tomllib
from collections import Counter
from pathlib import Path

import pytest

from fcsim.cards import read_decklist
from fcsim.forge.analysis.report import aggregate_forge, render_report
from fcsim.workshop.project import DeckProject
from fcsim.workshop.tags import CANONICAL_TAGS, build_tag_registry, infer_deck_tags, lookup_deck_tags, normalize_tags, read_deck_tags, write_deck_tags


def test_canonical_tags_and_normalize():
    assert len(CANONICAL_TAGS) >= 25
    assert list(CANONICAL_TAGS) == sorted(CANONICAL_TAGS)
    for tag in CANONICAL_TAGS:
        assert tag == tag.lower()
        assert " " not in tag and "_" not in tag

    assert normalize_tags([" Extra_Turns ", "COMBO", "extra turns", "spellslinger", "", "  "]) == [
        "combo",
        "extra-turns",
        "spellslinger",
    ]
    assert normalize_tags(["Go__Wide", "go-wide", "  go   wide  "]) == ["go-wide"]


def test_deck_toml_read_write_and_project_methods(tmp_path: Path):
    proj_dir = tmp_path / "gandalf"
    proj_dir.mkdir()
    (proj_dir / "current.txt").write_text("1 Gandalf, Party Guest\n99 Island\n", encoding="utf-8")
    (proj_dir / "deck.toml").write_text(
        '# My favorite deck\nschema = 1\nid = "gandalf"\nname = "Gandalf"\ncommanders = ["Gandalf, Party Guest"]\n',
        encoding="utf-8",
    )

    # Missing tags returns empty list
    assert read_deck_tags(proj_dir) == []
    assert read_deck_tags(proj_dir / "current.txt") == []
    assert read_deck_tags(tmp_path / "nonexistent") == []

    # Writing tags preserves existing fields and comments
    written = write_deck_tags(proj_dir, ["Spellslinger", "extra_turns", "combo", "COMBO"])
    assert written == ["combo", "extra-turns", "spellslinger"]
    raw_text = (proj_dir / "deck.toml").read_text(encoding="utf-8")
    assert "# My favorite deck" in raw_text
    parsed = tomllib.loads(raw_text)
    assert parsed["schema"] == 1
    assert parsed["id"] == "gandalf"
    assert parsed["commanders"] == ["Gandalf, Party Guest"]
    assert parsed["tags"] == ["combo", "extra-turns", "spellslinger"]

    # Reading works from dir, current.txt, or deck.toml directly
    assert read_deck_tags(proj_dir) == ["combo", "extra-turns", "spellslinger"]
    assert read_deck_tags(proj_dir / "current.txt") == ["combo", "extra-turns", "spellslinger"]
    assert read_deck_tags(proj_dir / "deck.toml") == ["combo", "extra-turns", "spellslinger"]

    # Updating replaces existing tags cleanly without duplicating the key
    proj = DeckProject(proj_dir)
    assert proj.tags() == ["combo", "extra-turns", "spellslinger"]
    assert proj.set_tags(["Control", "extra-turns"]) == ["control", "extra-turns"]
    assert proj.tags() == ["control", "extra-turns"]
    assert (proj_dir / "deck.toml").read_text(encoding="utf-8").count("tags =") == 1

    # Also handles multi-line TOML arrays cleanly
    (proj_dir / "deck.toml").write_text(
        'schema = 1\nid = "gandalf"\ntags = [\n  "old-a",\n  "old-b",\n]\nname = "Gandalf"\n',
        encoding="utf-8",
    )
    assert read_deck_tags(proj_dir) == ["old-a", "old-b"]
    assert write_deck_tags(proj_dir, ["combo", "spellslinger"]) == ["combo", "spellslinger"]
    parsed2 = tomllib.loads((proj_dir / "deck.toml").read_text(encoding="utf-8"))
    assert parsed2 == {"schema": 1, "id": "gandalf", "name": "Gandalf", "tags": ["combo", "spellslinger"]}


def test_infer_deck_tags_commanders_and_signatures():
    # Known commander profiles
    assert infer_deck_tags(["Gandalf, Party Guest"], ["Time Warp", "Temporal Manipulation", "Ponder"]) == [
        "combo",
        "extra-turns",
        "spellslinger",
    ]
    assert infer_deck_tags(["Shorikai, Genesis Engine"], ["Unwinding Clock", "Dramatic Reversal", "Counterspell"]) == [
        "artifacts",
        "combo",
        "control",
    ]
    assert infer_deck_tags(["Ureni of the Unwritten"], ["Dragon Tempest", "Old Gnawbone", "Scourge of Valkas"]) == [
        "battlecruiser",
        "big-mana",
        "tribal",
    ]

    # Unknown commander inferred purely from card signatures + primer
    stax_reanimator = infer_deck_tags(
        ["Custom Unknown Commander"],
        [
            "Winter Orb",
            "Static Orb",
            "Drannith Magistrate",
            "Rule of Law",
            "Reanimate",
            "Animate Dead",
            "Entomb",
            "Buried Alive",
            "Victimize",
        ],
        primer="Lock the table with stax pieces and reanimate threats from the graveyard.",
    )
    assert "stax" in stax_reanimator
    assert "reanimator" in stax_reanimator
    assert 2 <= len(stax_reanimator) <= 4
    assert all(t in CANONICAL_TAGS for t in stax_reanimator)

    # Unknown commander with sparse list still gets 2-4 canonical tags
    minimal = infer_deck_tags(["Mystery Legend"], ["Island", "Plains"])
    assert 2 <= len(minimal) <= 4
    assert all(t in CANONICAL_TAGS for t in minimal)


def test_build_tag_registry_and_short_name_lookup(tmp_path: Path):
    decks_dir = tmp_path / "decks"
    for slug, cmd, tags in [
        ("eriette-of-the-charmed-apple", ["Eriette of the Charmed Apple"], ["enchantress", "control", "lifegain"]),
        ("avatar-aang", ["Avatar Aang // Aang, Master of Elements"], ["tribal", "midrange", "spellslinger"]),
        ("gandalf", ["Gandalf, Party Guest"], ["spellslinger", "extra-turns", "combo"]),
    ]:
        d = decks_dir / slug
        d.mkdir(parents=True)
        (d / "deck.toml").write_text(
            f'schema = 1\nid = "{slug}"\nname = "{cmd[0]}"\ncommanders = {json.dumps(cmd)}\ntags = {json.dumps(tags)}\n',
            encoding="utf-8",
        )

    reg = build_tag_registry([decks_dir])
    assert lookup_deck_tags("Eriette of", reg) == ["control", "enchantress", "lifegain"]
    assert lookup_deck_tags("eriette-of-the-charmed-apple", reg) == ["control", "enchantress", "lifegain"]
    assert lookup_deck_tags("Avatar Aang // Aang", reg) == ["midrange", "spellslinger", "tribal"]
    assert lookup_deck_tags("Avatar Aang", reg) == ["midrange", "spellslinger", "tribal"]
    assert lookup_deck_tags("Gandalf", reg) == ["combo", "extra-turns", "spellslinger"]
    assert lookup_deck_tags("Gandalf 1", reg) == ["combo", "extra-turns", "spellslinger"]
    assert lookup_deck_tags("Nonexistent Deck", reg) == []


def test_signature_cards_are_listed_by_what_their_text_does():
    """Staples that every deck of their colour runs signal no archetype. Before, this unknown commander's deck was tagged
    stax for four draw taxes and one hatebear, combo for its tutors, and go-wide for its protection spells."""
    tags = infer_deck_tags(
        ["Custom Unknown Commander"],
        [
            "Rhystic Study", "Smothering Tithe", "Esper Sentinel", "Mystic Remora", "Thalia, Guardian of Thraben",
            "Demonic Tutor", "Vampiric Tutor", "Enlightened Tutor", "Mystical Tutor", "Imperial Seal", "Chord of Calling",
            "Akroma's Will", "Teferi's Protection", "Heroic Intervention", "Flawless Maneuver",
        ],
    )
    assert not {"stax", "combo", "go-wide"} & set(tags), tags


def test_short_names_two_decks_answer_to_are_refused(tmp_path: Path):
    decks_dir = tmp_path / "decks"
    for slug, cmd, tags in [
        ("terra-herald-of-hope", "Terra, Herald of Hope", ["graveyard", "reanimator"]),
        ("terra-magical-adept", "Terra, Magical Adept", ["enchantress", "graveyard"]),
        ("miirym", "Miirym, Sentinel Wyrm", ["battlecruiser", "tribal"]),
        ("miirym-copy", "Miirym, Sentinel Wyrm", ["battlecruiser", "tribal"]),
    ]:
        (decks_dir / slug).mkdir(parents=True)
        (decks_dir / slug / "deck.toml").write_text(f'commanders = ["{cmd}"]\ntags = {json.dumps(tags)}\n', encoding="utf-8")
    reg = build_tag_registry([decks_dir])
    assert "terra" not in reg and lookup_deck_tags("Terra", reg) == []  # was Herald of Hope's, for both decks
    assert lookup_deck_tags("Terra", reg, commanders=["Terra, Magical Adept"]) == ["enchantress", "graveyard"]
    assert lookup_deck_tags("Terra, Herald of Hope", reg) == ["graveyard", "reanimator"]
    assert lookup_deck_tags("Miirym", reg) == ["battlecruiser", "tribal"]  # two decks, one answer: not ambiguous


# Expectations read off the tracked decklists by hand, not taken from the tagger's own output: Gandalf's list is mostly
# instants and sorceries with Baral, Harmonic Prodigy and Mizzix's Mastery to pay off, and no creature type in common;
# Lathril's runs some thirty elves, elf tokens (Elven Ambush, Elvish Promenade, Lys Alana Huntmaster) and Craterhoof;
# Edgar Markov's is vampires throughout, with a handful of instants.
@pytest.mark.parametrize("deck, present, absent", [
    ("gandalf", {"spellslinger"}, {"tribal", "aristocrats", "tokens"}),
    ("lathril", {"tribal", "tokens", "go-wide"}, {"spellslinger", "extra-turns"}),
    ("edgar-markov", {"tribal"}, {"spellslinger", "extra-turns"}),
])
def test_inferred_tags_agree_with_a_reading_of_real_decklists(deck: str, present: set[str], absent: set[str]):
    project = Path(__file__).resolve().parents[1] / "decks" / deck
    if not (project / "current.txt").is_file():
        pytest.skip(f"decks/{deck} is not in this checkout")
    dl = read_decklist(project / "current.txt")
    tags = set(infer_deck_tags([e.name for e in dl.commanders], [e.name for e in dl.main], primer=DeckProject(project).primer()))
    assert present <= tags and not absent & tags, tags


def test_tracked_deck_tags_are_canonical():
    """Only the decks in git: a checkout's untracked deck projects are its owner's own business."""
    root = Path(__file__).resolve().parents[1]
    listed = subprocess.run(["git", "ls-files", "decks/*/deck.toml"], cwd=root, capture_output=True, text=True, check=False)
    if listed.returncode != 0:
        pytest.skip("not a git checkout")
    tomls = listed.stdout.split()
    assert tomls
    for name in tomls:
        tags = read_deck_tags(root / name)
        assert 2 <= len(tags) <= 4 and all(t in CANONICAL_TAGS for t in tags), f"{name} has {tags}"


def _make_game(
    finish_order: list[list[str]],
    seat_tags: dict[str, list[str] | None],
    *,
    rounds: int = 8,
    embed_tags: bool = True,
) -> dict:
    winner = finish_order[0][0]
    seats = []
    # Assign elimination rounds consistent with finish order
    rank_of = {}
    for idx, grp in enumerate(finish_order):
        for name in grp:
            rank_of[name] = idx
    for name, tags in seat_tags.items():
        r = rank_of[name]
        seat: dict = {
            "name": name,
            "mode": "ai",
            "turns": rounds,
            "spells_cast": 10,
            "commander_casts": 1,
            "lands_played": 6,
            "eliminated_round": 0 if r == 0 else max(1, rounds - r),
            "cards_seen": ["Sol Ring"],
            "cards_played": ["Sol Ring"],
            "nonlands_in_hand_at_end": [],
        }
        if embed_tags and tags is not None:
            seat["tags"] = tags
        seats.append(seat)
    return {
        "kind": "game_result",
        "winner": winner,
        "is_draw": False,
        "win_condition": "AllOpponentsLost",
        "elapsed_ms": 1000,
        "stats": {
            "rounds": rounds,
            "finish_order": finish_order,
            "seats": seats,
        },
    }


def test_aggregate_by_tag_and_vs_tag_welch_and_one_sample(tmp_path: Path):
    """Verify by_tag (one-sample t-test, PL-Elo) and vs_tag (Welch two-sample & one-sample fallback)."""
    batch = tmp_path / "batch"
    batch.mkdir()
    jsonl = batch / "results-000.jsonl"

    games = []
    # Block 1 (10 games): Gandalf vs Artifacts/Control/Tokens — Gandalf dominates (wins 8/10, 2nd 2/10)
    for i in range(10):
        fo = (
            [["Gandalf"], ["Shorikai"], ["Lathril"], ["Teysa"]]
            if i < 8
            else [["Shorikai"], ["Gandalf"], ["Lathril"], ["Teysa"]]
        )
        games.append(
            _make_game(
                fo,
                {
                    "Gandalf": ["spellslinger", "extra-turns", "combo"],
                    "Shorikai": ["artifacts", "control", "combo"],
                    "Lathril": ["tribal", "tokens", "aggro"],
                    "Teysa": ["aristocrats", "tokens", "midrange"],
                },
                rounds=7 if i < 8 else 9,
            )
        )

    # Block 2 (10 games): Gandalf vs Stax/Burn/Tokens — Gandalf struggles (4th 8/10, 3rd 2/10)
    for i in range(10):
        fo = (
            [["Oloro"], ["Ghyrson"], ["Lathril"], ["Gandalf"]]
            if i < 8
            else [["Oloro"], ["Ghyrson"], ["Gandalf"], ["Lathril"]]
        )
        games.append(
            _make_game(
                fo,
                {
                    "Gandalf": ["spellslinger", "extra-turns", "combo"],
                    "Oloro": ["stax", "control", "lifegain"],
                    "Ghyrson": ["burn", "spellslinger", "aggro"],
                    "Lathril": ["tribal", "tokens", "aggro"],
                },
                rounds=10,
            )
        )

    jsonl.write_text("\n".join(json.dumps(g) for g in games) + "\n", encoding="utf-8")

    summary = aggregate_forge([batch], tag_registry={})

    # Per-deck tags recorded
    assert summary["decks"]["Gandalf"]["tags"] == ["combo", "extra-turns", "spellslinger"]
    assert summary["decks"]["Oloro"]["tags"] == ["control", "lifegain", "stax"]

    # Gandalf and Lathril sat in every game: they are the decks under test, so the tag rows describe the opponents,
    # and the tags only they carry (tribal, extra-turns) have no row.
    assert summary["under_test"] == ["Gandalf", "Lathril"]
    assert "tribal" not in summary["by_tag"] and "extra-turns" not in summary["by_tag"]

    # by_tag: Oloro (`stax`) won all 10 of its games. Among the counted seats (Oloro, Ghyrson) the expected win is 1/2
    # a game; each game's excess is +1/2 with null variance 1/4, so z = 5 / sqrt(2.5).
    stax = summary["by_tag"]["stax"]
    assert (stax["games"], stax["seats"], stax["wins"]) == (10, 10, 10)
    assert stax["win_rate"] == 1.0 and stax["expected_win_rate"] == 0.5
    assert stax["avg_borda"] == 1.0
    assert stax["avg_win_round"] == 10.0
    assert stax["decks"] == ["Oloro"]
    assert stax["pl_elo"] > 1550.0
    assert stax["wr_z"] == pytest.approx(5 / math.sqrt(2.5), abs=1e-3) and stax["wr_pvalue"] < 0.01
    assert stax["borda_z"] == pytest.approx(5 / math.sqrt(2.5), abs=1e-3)

    # Teysa (`aristocrats`) lost to Shorikai in the 2 games Shorikai won; in the 8 Gandalf won, neither counted seat
    # won, which says nothing about the tag (null variance 0).
    aristo = summary["by_tag"]["aristocrats"]
    assert aristo["wins"] == 0 and aristo["expected_win_rate"] == pytest.approx(0.1, abs=1e-4)
    assert aristo["wr_z"] == pytest.approx(-1 / math.sqrt(0.5), abs=1e-3)
    assert aristo["wr_pvalue_holm"] >= aristo["wr_pvalue"]

    # vs_tag checks for Gandalf:
    # 1) vs `artifacts` (10 games WITH, 10 games WITHOUT): Welch two-sample, huge positive delta & tiny p-val
    vs_art = summary["vs_tag"]["Gandalf"]["artifacts"]
    assert vs_art["games"] == 10 and vs_art["wins"] == 8
    assert vs_art["win_rate"] == 0.8
    assert vs_art["delta_wr"] == pytest.approx(0.4, abs=1e-4)
    assert vs_art["avg_borda"] == pytest.approx((8 * 1.0 + 2 * (2 / 3)) / 10, abs=1e-4)
    assert vs_art["test"] == "welch_two_sample"
    assert vs_art["tstat"] > 10.0 and vs_art["pvalue"] < 0.001

    # 2) vs `stax` (10 games WITH, 10 games WITHOUT): exact mirror negative Welch t-stat
    vs_stax = summary["vs_tag"]["Gandalf"]["stax"]
    assert vs_stax["games"] == 10 and vs_stax["wins"] == 0
    assert vs_stax["delta_wr"] == pytest.approx(-0.4, abs=1e-4)
    assert vs_stax["test"] == "welch_two_sample"
    assert vs_stax["tstat"] < -10.0 and vs_stax["pvalue"] < 0.001
    assert vs_stax["tstat"] == pytest.approx(-vs_art["tstat"], abs=1e-4)

    # 3) vs `tokens` (ALL 20 games had Lathril with `tokens`, 0 games without!): one-sample fallback!
    vs_tok = summary["vs_tag"]["Gandalf"]["tokens"]
    assert vs_tok["games"] == 20 and vs_tok["wins"] == 8
    assert vs_tok["test"] == "one_sample"
    assert vs_tok["delta_wr"] == 0.0
    assert vs_tok["tstat"] == pytest.approx(0.0, abs=1e-4)
    assert vs_tok["pvalue"] == pytest.approx(1.0, abs=1e-4)

    # Render checks
    plain = render_report(summary)
    assert "ARCHETYPE TAGS" not in plain
    assert "MATCHUPS BY OPPONENT TAG" not in plain

    with_tags = render_report(summary, deck="gandalf", by_tag=True)
    assert "ARCHETYPE TAGS (opponent seats only: Gandalf, Lathril left out" in with_tags
    assert "stax" in with_tags
    assert "MATCHUPS BY OPPONENT TAG FOR Gandalf" in with_tags
    assert "artifacts" in with_tags
    assert "<0.001" in with_tags


def test_tag_test_holds_its_level_with_draws_and_shared_games():
    """Under the null (winners at random among the seats, a quarter of games drawn at the round cap, two seats of a
    game sharing a tag) the tag test rejects about 5% of the time at the 5% level. A fixed 1/4 expected win rate took
    the draws for losses, and seat-level tests took two seats of one game as independent."""
    from fcsim.forge.analysis.report import _tag_rows
    from fcsim.forge.analysis.significance import holm

    assert holm([0.01, 0.04, 0.03, None]) == [0.03, 0.06, 0.06, None]
    rng = random.Random(20261219)
    reps = 400
    rejected = Counter()
    for _ in range(reps):
        per_game = []
        for g in range(40):
            names = ["A", "B", "C", "D"]
            tags = {n: (["x"] if n in rng.sample(names, 2) else ["y"]) for n in names}
            decided = rng.random() >= 0.25
            order = rng.sample(names, 4)
            borda = {n: (3 - i) / 3 if decided else 0.5 for i, n in enumerate(order)}
            per_game.append({"seed": g, "rounds": 8, "decided": decided, "seats": [
                {"deck": n, "name": n, "pilot": "ai", "tags": tags[n], "won": 1.0 if decided and n == order[0] else 0.0,
                 "borda": borda[n]} for n in names]})
        rows = _tag_rows(per_game, set(), {}, {})
        for metric in ("wr", "borda"):
            rejected[metric] += rows["x"][f"{metric}_pvalue"] < 0.05
    for metric, hits in rejected.items():
        assert 0.025 <= hits / reps <= 0.075, f"{metric}: rejected {hits}/{reps} under the null"


def test_historical_logs_without_embedded_tags_use_registry(tmp_path: Path):
    batch = tmp_path / "legacy_batch"
    batch.mkdir()
    games = [
        _make_game(
            [["Gandalf"], ["Shorikai"], ["Lathril"], ["Teysa"]],
            {"Gandalf": None, "Shorikai": None, "Lathril": None, "Teysa": None},
            embed_tags=False,
        )
        for _ in range(4)
    ]
    (batch / "results-000.jsonl").write_text("\n".join(json.dumps(g) for g in games) + "\n", encoding="utf-8")

    registry = {
        "gandalf": ["combo", "extra-turns", "spellslinger"],
        "shorikai": ["artifacts", "combo", "control"],
        "lathril": ["aggro", "go-wide", "tokens", "tribal"],
        "teysa": ["aristocrats", "midrange", "tokens"],
    }
    summary = aggregate_forge([batch], tag_registry=registry)
    assert summary["decks"]["Gandalf"]["tags"] == ["combo", "extra-turns", "spellslinger"]
    # every deck sat in every game, so none is taken as under test and every seat counts
    assert summary["under_test"] == []
    assert summary["by_tag"]["extra-turns"]["seats"] == 4
    assert summary["by_tag"]["extra-turns"]["wins"] == 4
    assert "artifacts" in summary["vs_tag"]["Gandalf"]
    assert summary["vs_tag"]["Gandalf"]["artifacts"]["test"] == "one_sample"


def test_pod_attaches_tags_to_batch_json_result_json_and_compact_jsonl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Verify play_forge_batch propagates deck.toml tags into batch.json, result.json, and results-000.jsonl."""
    from fcsim.cards import CardDatabase
    from fcsim.forge.batch.pod import play_forge_batch

    def project(slug: str, commander: str, tags: list[str]) -> Path:
        folder = tmp_path / "decks" / slug
        folder.mkdir(parents=True)
        (folder / "current.txt").write_text(f"99 Island\n\n1 {commander}\n", encoding="utf-8")  # MTGO: commander last
        (folder / "deck.toml").write_text(f'schema = 1\nid = "{slug}"\ncommanders = ["{commander}"]\ntags = {json.dumps(tags)}\n',
                                          encoding="utf-8")
        return folder

    gandalf_dir = project("gandalf", "Gandalf, Party Guest", ["combo", "extra-turns", "spellslinger"])
    shorikai_dir = project("shorikai-genesis-engine", "Shorikai, Genesis Engine", ["artifacts", "combo", "control"])

    class FakeWorker:
        def start(self):
            return None

        def close(self):
            return None

        def run_game(self, *, game_id, seed, seats, **kwargs):
            names = [s["name"] for s in seats]
            return {
                "kind": "game_result",
                "game_id": game_id,
                "seed": seed,
                "winner": names[0],
                "is_draw": False,
                "win_condition": "AllOpponentsLost",
                "elapsed_ms": 50,
                "stats": {
                    "rounds": 6,
                    "finish_order": [[n] for n in names],
                    "seats": [
                        {
                            "name": s["name"],
                            "mode": s["mode"],
                            "turns": 6,
                            "spells_cast": 8,
                            "commander_casts": 1,
                            "lands_played": 5,
                            "eliminated_round": 0 if idx == 0 else 6,
                            "cards_seen": [],
                            "cards_played": [],
                            "nonlands_in_hand_at_end": [],
                        }
                        for idx, s in enumerate(seats)
                    ],
                },
            }

    monkeypatch.setattr("fcsim.forge.batch.pod._boot_worker", lambda forge_root, heap_mb: FakeWorker())

    db = CardDatabase()
    # 1) Legacy result.json mode
    out_legacy = tmp_path / "legacy_out"
    summary_legacy = play_forge_batch(
        [gandalf_dir, shorikai_dir],
        db,
        games=1,
        workers=1,
        seed=42,
        llm_seats="none",
        shuffle_seats=False,
        allow_illegal=True,
        out_root=out_legacy,
        echo=lambda _: None,
    )
    batch_dir = Path(summary_legacy["directory"])
    meta = json.loads((batch_dir / "batch.json").read_text(encoding="utf-8"))
    assert meta["seats"][0]["tags"] == ["combo", "extra-turns", "spellslinger"]
    assert meta["seats"][1]["tags"] == ["artifacts", "combo", "control"]

    res_json = json.loads((batch_dir / "games" / "game-001" / "result.json").read_text(encoding="utf-8"))
    seat_tags_map = {s["name"]: s["tags"] for s in res_json["stats"]["seats"]}
    assert seat_tags_map["Gandalf"] == ["combo", "extra-turns", "spellslinger"]
    assert seat_tags_map["Shorikai"] == ["artifacts", "combo", "control"]

    # 2) Compact JSONL mode
    out_jsonl = tmp_path / "jsonl_out"
    summary_jsonl = play_forge_batch(
        [gandalf_dir, shorikai_dir],
        db,
        games=1,
        workers=1,
        seed=43,
        llm_seats="none",
        shuffle_seats=False,
        compact_jsonl=True,
        allow_illegal=True,
        out_root=out_jsonl,
        echo=lambda _: None,
    )
    jbatch_dir = Path(summary_jsonl["directory"])
    line = json.loads((jbatch_dir / "results-000.jsonl").read_text(encoding="utf-8").splitlines()[0])
    jseat_tags_map = {s["name"]: s["tags"] for s in line["stats"]["seats"]}
    assert jseat_tags_map["Gandalf"] == ["combo", "extra-turns", "spellslinger"]
    assert jseat_tags_map["Shorikai"] == ["artifacts", "combo", "control"]



def test_the_project_module_imports_on_its_own():
    # workshop.project -> forge.tags ran fcsim/forge/__init__, whose pod.py imports workshop.project: importing the project
    # module (or workshop.learn) first failed with a circular import until 2026-12-19
    import sys

    for module in ("fcsim.workshop.project", "fcsim.workshop.learn"):
        subprocess.run([sys.executable, "-c", f"import {module}"], check=True)
