"""Endgame puzzles: a position is a puzzle only with a strategy that wins it against every defence and without luck."""

from __future__ import annotations

import itertools
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from fcsim.agents import FakeRunner, Reply, RunnerError
from fcsim.files import read_lines
from fcsim.forge.puzzles.book import check_book
from fcsim.forge.puzzles.judge import Defender, attempt
from fcsim.forge.puzzles.play import check_puzzle, first_answer, play, read_puzzle
from fcsim.forge.puzzles.position import BOARD
from fcsim.forge.puzzles.search import OutOfBudget
from fcsim.forge.puzzles.show import render_book

PUZZLES = sorted((Path(__file__).parent.parent / "puzzles").glob("*.json"))


@pytest.fixture(scope="module")
def helper(worker):
    """A second game of Forge, for the opponents to think in."""
    from fcsim.forge.engine.worker import ForgeWorker
    with ForgeWorker() as forge:
        yield forge


@pytest.fixture(scope="module")
def worker():
    from fcsim.forge.engine.install import ForgeError, find_java_bin, forge_dir
    from fcsim.forge.engine.worker import ForgeWorker
    try:
        forge_dir()
        find_java_bin("javac")
    except ForgeError as exc:
        pytest.skip(f"no Forge checkout to play in: {exc}")
    with ForgeWorker() as forge:
        yield forge


def _position(mine: dict, theirs: dict) -> dict:
    """Me to move in my first main phase against one opponent; what a side does not say is 20 life and five Plains to draw."""
    lines = ["turn=9", "activeplayer=p0", "activephase=MAIN1"]
    for seat, side in enumerate((mine, theirs)):
        lines += [f"p{seat}{zone}={cards}" for zone, cards in ({"life": 20, "library": ";".join(["Plains"] * 5)} | side).items()]
    return {"names": ["Me", "You"], "board": lines, "copies": [], "commander_damage": [], "commander_casts": []}


HINTS = re.compile(r"puzzle|lethal|winning|win the game|wins? (this|now)|\bsolution|\bsolve|\bforced|before an opponent|scored|benchmark|find the", re.I)


def test_a_model_is_asked_for_its_move_and_told_nothing_of_a_win(worker, helper):
    position = _position({"hand": "Lightning Bolt", "battlefield": "Mountain", "library": "Plains;Island"}, {"life": 3, "hand": "Shock"}) | {"round": 6}
    puzzle = {"id": "bolt", "to_move": "Me", "commander": ["Krenko, Mob Boss"], "position": position, "shown": {"hands": True, "library": False},
              "scored": "won if the game is won before an opponent takes a turn"}
    asked: list[str] = []

    class Model:
        model, effort = "fake", None

        def ask(self, system: str, prompt: str, schema=None):
            asked.extend([system, prompt])
            options = re.findall(r"^\s*\[?(\d+)\]?[:.)]? (.*)$", prompt.split("OPTIONS:")[1], re.M)
            pick = next((int(i) for i, label in options if label.startswith(("Cast Lightning Bolt", "You"))), 0)
            return Reply(text="", data={"choices": [pick], "why": "burn"}, seconds=0.0, cost_usd=0.0)

    row = attempt(worker, helper, puzzle, Model)
    assert row["solved"] and row["moves"] == 2
    assert "ROUND 6 (table turn 9)" in asked[1] and "cards you know: Shock" in asked[1]
    assert "RECENT" not in asked[1], "how the board was set up is not in the log"
    for text in asked:
        assert not HINTS.search(text), HINTS.search(text)


def test_a_model_has_to_win_against_the_best_defence(worker, helper):
    # A Counterspell for the first Bolt: one with a second Bolt casts it, one that does not see it has lost
    mine = {"hand": "Lightning Bolt;Shock", "battlefield": "Mountain;Mountain", "library": "Plains"}
    position = _position(mine, {"life": 2, "hand": "Counterspell", "battlefield": "Island;Island"}) | {"round": 6}
    puzzle = {"id": "twice", "to_move": "Me", "commander": ["Krenko, Mob Boss"], "position": position, "shown": {"hands": True, "library": False}}
    talks: list[list[str]] = []

    def model(wanted: tuple[str, ...]):
        class Model:
            model, effort = "fake", None

            def __init__(self):
                talks.append([])

            def ask(self, system: str, prompt: str, schema=None):
                talks[-1].append(prompt)
                options = re.findall(r"^  \[(\d+)\] (.*)$", prompt.split("OPTIONS:")[1], re.M)
                now = [w for w in wanted if not w.startswith("Cast") or "the stack is empty" in prompt]
                pick = next((int(i) for w in now for i, label in options if label.startswith(w)), None)
                pick = next(int(i) for i, label in options if label.startswith("Pass priority")) if pick is None else pick
                return Reply(text="", data={"choices": [pick], "why": ""}, seconds=0.0, cost_usd=0.01)
        return Model

    row = attempt(worker, helper, puzzle, model(("You", "Cast Lightning Bolt", "Cast Shock")))
    assert row["solved"] and row["moves"] == sum(map(len, talks)) and row["cost_usd"] == pytest.approx(0.01 * row["moves"]), row["why"]
    asked = [prompt for talk in talks for prompt in talk]
    assert len(asked) == len(set(asked)), "what it has answered is not asked, or paid for, again"
    row = attempt(worker, helper, puzzle, model(("You", "Cast Lightning Bolt")))
    assert row["solved"] is False and "Cast Counterspell {U}{U}" in row["games"][0]["opponents"], row


def test_a_check_that_runs_out_of_time_says_how_many_defences_lost(monkeypatch):
    """The check of the whole suite ended with an error in its last puzzles, in one with 3,422 defences beaten (2026-12-25)."""
    ran: list[tuple] = []

    def played(search, book, plan):
        if len(ran) == 3:
            raise OutOfBudget("3 games")
        ran.append(plan)
        return SimpleNamespace(void=False, result={"won": True}, ways=[3, 3], told=[])

    monkeypatch.setattr("fcsim.forge.puzzles.book.played_out", played)
    assert check_book(None, {"board": []}, 0, []) == (True, "3 defences lose, of more", 3)


def test_nobody_plays_on_for_a_model_that_gives_no_answer(worker, helper):
    """Forge's AI took the move, and what it won from there counted as the model's (found in a review, 2026-12-25)."""
    puzzle = json.loads(PUZZLES[0].read_text(encoding="utf-8"))

    class Model(FakeRunner):
        def __init__(self, answer) -> None:
            super().__init__([answer] * 9)

    row = attempt(worker, helper, puzzle, lambda: Model({"choices": [999], "why": "?"}))
    assert row["solved"] is False and row["why"].startswith("answer broke the frame's rules twice") and row["moves"] == 2
    row = attempt(worker, helper, puzzle, lambda: Model(RunnerError("no such model")))
    assert row["solved"] is None and "no such model" in row["why"]


def test_a_model_has_the_turns_a_position_leaves(worker, helper):
    """A win at the opponent's upkeep was stopped at the beginning of that turn, and scored as a miss (2026-12-24)."""
    class Waits:
        model, effort = "fake", None

        def ask(self, system: str, prompt: str, schema=None):
            options = re.findall(r"^  \[(\d+)\] (.*)$", prompt.split("OPTIONS:")[1], re.M)
            return Reply(text="", data={"choices": [next((int(i) for i, label in options if label.startswith("Pass priority")), 0)], "why": ""}, seconds=0.0, cost_usd=0.01)

    position = _position({"battlefield": "Forest"}, {"life": 1, "battlefield": "Juzám Djinn|Tapped"}) | {"round": 6}
    puzzle = {"id": "djinn", "to_move": "Me", "commander": ["Krenko, Mob Boss"], "position": position, "shown": {"hands": True, "library": False}}
    assert attempt(worker, helper, puzzle, Waits)["solved"] is False
    assert attempt(worker, helper, puzzle | {"position": position | {"turns": 2}}, Waits)["solved"] is True


def test_the_suite_keeps_what_people_published_and_no_generated_puzzle_twice(worker, tmp_path):
    from fcsim.forge.puzzles.library import gather, write_suite
    from fcsim.forge.puzzles.position import read_designs
    from fcsim.forge.puzzles.search import Search

    def candidate(name: str, source: dict, *hand: str) -> dict:
        (tmp_path / "designs.json").write_text(json.dumps([{"name": name, "me": {"battlefield": ["Mountain", "Mountain"], "hand": [*hand]}, "them": {"life": 3}}]))
        position = read_designs(tmp_path / "designs.json")[0]["position"]
        search = Search(worker, position, 0, max_seconds=30)
        assert search.solve()
        return {"key": name, "name": name, "position": position, "book": search.book(), "source": source}

    bolt = candidate("Bolt", {"published": "Bolt", "url": "https://example.org"}, "Lightning Bolt")
    rows = [candidate("Bolt again", {"designed": "Bolt again"}, "Lightning Bolt", "Llanowar Elves"), candidate("Spike", {"designed": "Spike"}, "Lava Spike"), bolt,
            bolt | {"key": "Broken", "position": bolt["position"] | {"board": [line.replace("p1life=3", "p1life=30") for line in bolt["position"]["board"]]}}]
    chosen = gather(rows, tmp_path / "out", workers=1, echo=lambda _: None)
    assert [p["source"].get("published") or p["source"]["designed"] for p in chosen] == ["Bolt", "Spike"], [r["result"] for r in read_lines(tmp_path / "out/admitted.jsonl")]
    more = gather([*rows, candidate("Darts", {"designed": "Darts"}, "Lava Dart", "Shock")], tmp_path / "more", held=chosen, workers=1, echo=lambda _: None)
    assert more[:2] == chosen and [p["source"]["designed"] for p in more[2:]] == ["Darts"], "what the library holds stays as it is"
    assert not {"Bolt", "Spike"} & {r["key"].split()[0] for r in read_lines(tmp_path / "more/admitted.jsonl") if "again" not in r["key"]}
    write_suite(chosen, tmp_path / "library")
    assert sorted(read_puzzle(f)["id"] for f in (tmp_path / "library").glob("*.json")) == sorted(p["id"] for p in chosen)
    puzzle = chosen[0]
    assert check_puzzle(worker, puzzle)[0]
    healed = [line.replace("p1life=3", "p1life=4") for line in puzzle["position"]["board"]]
    assert not check_puzzle(worker, puzzle | {"position": puzzle["position"] | {"board": healed}})[0]


def test_what_is_drawn_after_a_shuffle_may_be_answered_but_not_foreseen(worker):
    """"Draw whatever", says the printed solution of Star City Games 39: a stored strategy knew one draw only (2026-12-25)."""
    from fcsim.forge.puzzles.book import adapted, check_book
    from fcsim.forge.puzzles.search import Search

    def tried(**mine: str) -> list[tuple[bool, str]]:
        """What becomes of the strategy after each shuffle that it does not fit."""
        position = _position({"hand": "Quicken"} | mine, {"life": 3}) | {"round": 6}
        search = Search(worker, position, 0, max_seconds=60)
        assert search.solve()
        book = search.book()
        found = {seed: adapted(worker, position, book, seed) for seed in range(2, 9) if not check_book(worker, position, 0, book, seed=seed)[0]}
        for seed, (sure, _, _, other) in found.items():  # what won once is not looked for again
            assert not sure or adapted(worker, position, book, seed, known=other, seconds=0)[0]
        return [(sure, why) for sure, why, *_ in found.values()]

    shuffled_in = {"battlefield": "Island;Island;Island;Island;Mountain", "hand": "Reminisce;Quicken", "library": ""}
    either = tried(**shuffled_in, graveyard="Lightning Bolt;Lava Spike")
    assert either and all(sure for sure, _ in either), either
    luck = tried(**shuffled_in, graveyard="Storm Crow;Lightning Bolt")
    assert luck and not any(sure for sure, _ in luck), luck
    bet = tried(battlefield="Island;Bloodstained Mire", library="Swamp;Mountain;Bump in the Night;Lightning Bolt;Lightning Bolt;Bump in the Night")
    assert bet and not any(sure for sure, _ in bet), bet
    assert any("knows what will be drawn" in why for _, why in bet), bet


def test_a_play_that_forge_takes_back_is_no_defence_and_no_part_of_a_win():
    from fcsim.forge.puzzles.book import played_out

    ask = {"decision": "choose_action", "phase": "MAIN1", "options": [{"label": "Cast Fling"}, {"label": "Pass", "action": "pass"}]}
    pages = {"ask": ["choose_action", "", "", "MAIN1"]}

    class Game:
        def __init__(self, seat: int) -> None:
            self.seat = seat

        def play(self, *players) -> dict:
            assert players[self.seat](ask)["choices"] == [0]
            assert all(player(ask | {"undone": self.seat == who}) == {"end_game": True} for who, player in sorted(enumerate(players), key=lambda x: x[0] != self.seat))
            return {"won": False}

    theirs = played_out(Game(1), [pages | {"if": {"Cast Fling": -1, "Pass": -1}}])
    assert theirs.void and not theirs.lost_its_place and theirs.ways == [2]
    mine = played_out(Game(0), [pages | {"say": "Cast Fling", "of": 2, "then": -1}])
    assert not mine.void and mine.lost_its_place == "cannot be played: Cast Fling", "until 2026-12-24 the check passed over such a game"


def test_every_order_an_opponent_can_put_its_triggers_in_is_a_defence():
    from fcsim.forge.puzzles.answers import TooWide, answers, said

    def ask(labels: str) -> dict:
        return {"decision": "order_triggers", "ordered": True, "min": len(labels), "max": len(labels), "options": [{"label": label} for label in labels]}

    assert len({said(ask("abcd"), way) for way in answers(ask("abcd"), mine=False)}) == 24, "of four, only the order they came in was tried (2026-12-24)"
    assert len(answers(ask("aabb"), mine=False)) == 6 and len(answers(ask("a" * 12), mine=False)) == 1, "those that read the same are one"
    alike = ask("ab") | {"min": 3, "max": 3, "repeats": True, "options": [{"label": "a", "copies": 2}, {"label": "b"}]}
    assert [way["choices"] for way in answers(alike, mine=False)] == [[0, 0, 1], [0, 1, 0], [1, 0, 0]]
    with pytest.raises(TooWide):
        answers(ask("abcdefgh"), mine=False)
    assert len(answers(ask("abcdefgh"), mine=True)) == 6, "for oneself some of them do"


@pytest.mark.parametrize("path", PUZZLES, ids=lambda p: p.stem)
def test_a_puzzle_in_the_library_says_what_it_is(path):
    puzzle = read_puzzle(path)
    # "turns" is there only where the solver has more than one
    assert puzzle["id"] == path.stem and set(BOARD) - {"turns", "goal", "opening", "starting_life", "tap_by_hand"} <= set(puzzle["position"])
    assert puzzle["to_move"] in puzzle["position"]["names"] and len(puzzle["position"]["names"]) == puzzle["kind"]["opponents"] + 1
    assert puzzle["proof"]["book"]
    assert puzzle["proof"]["library"] in ("any", "shown")
    assert puzzle["shown"]["library"] == (puzzle["proof"]["library"] == "shown")
    assert "Users" not in json.dumps(puzzle), "a path of this machine"


def test_a_mana_ability_that_gives_something_up_is_a_play_of_its_own(worker):
    # Sonnet's Ygra won but for the Food it could not feed to Gilded Goose, and Opus could not choose what Ashnod's Altar ate:
    # the bridge left such abilities to Forge's payer, which used them only to pay, on creatures of its own choice
    asked: list[dict] = []

    def answers(*wanted: str):
        left = list(wanted)

        def answer(frame: dict) -> dict:
            asked.append(frame)
            labels = [o["label"] for o in frame.get("options") or []]
            if left and (hits := [i for i, label in enumerate(labels) if label.startswith(left[0])]):
                left.pop(0)
                return {"choices": hits[:1]}
            return first_answer(frame)
        return answer

    altar = _position({"battlefield": "Ashnod's Altar;Hill Giant;Grizzly Bears;Zulaport Cutthroat"}, {"life": 1})
    result = play(worker, altar, 0, answers("Activate Ashnod's Altar: Sacrifice a creature: Add {C}{C}", "Grizzly Bears"), first_answer, seed=1)
    assert result["won"] and result["players"]["You"]["lost"] == "LifeReachedZero", "Cutthroat drains for the creature the pilot chose"
    assert any(f["decision"] == "choose_cards" and "Sacrifice 1 to pay" in f["title"] for f in asked)

    asked.clear()
    vivi = _position({"hand": "Lightning Bolt", "battlefield": "Vivi Ornitier|Counters:P1P1=1"}, {"life": 4})
    result = play(worker, vivi, 0, answers("Activate Vivi Ornitier: {0}: Add", "red", "Cast Lightning Bolt", "You"), first_answer, seed=1)
    assert result["won"], "Vivi's own mana pays for the Bolt that ends it"

    asked.clear()
    play(worker, _position({"battlefield": "Mountain;Sol Ring;Llanowar Elves"}, {}), 0, answers(), first_answer, seed=1)
    assert not [f for f in asked if f["decision"] == "choose_action"], "mana that costs only a tap is no play, and wakes no one"


def test_a_number_without_a_limit_is_not_written_out():
    # "Choose a number" goes up to 2**31: a list of them all took 100 GB, and the machine with it (2026-12-23)
    from fcsim.forge.puzzles.answers import TooWide, answers

    frame = {"decision": "choose_number", "title": "How many", "number_min": 0, "number_max": 2**31 - 1}
    mine = [r["number"] for r in answers(frame, mine=True)]
    assert len(mine) == 60 and mine[0] == 2**31 - 1 and {0, 1, 2} <= set(mine)
    with pytest.raises(TooWide):
        answers(frame, mine=False)
    assert [r["number"] for r in answers(frame | {"number_max": 3}, mine=False)] == [3, 2, 1, 0]


def test_a_cost_is_paid_with_ones_own_cards(worker):
    # Fury's evoke exiles a red card from your hand: the opponents' were on offer too, and one paid for the best of the first
    # composed puzzles
    asked: list[dict] = []

    def answer(frame: dict) -> dict:
        asked.append(frame)
        fury = next((i for i, o in enumerate(frame.get("options") or []) if o["label"].startswith("Cast Fury {0}")), None)
        return {"choices": [fury]} if fury is not None else first_answer(frame)

    theirs = {"hand": "Abrade;Shock", "battlefield": "Grizzly Bears"}
    play(worker, _position({"hand": "Fury;Lightning Bolt;Incinerate", "battlefield": "Plains"}, theirs), 0, answer, first_answer, seed=1)
    (exiled,) = [[o["label"].split(" {")[0] for o in f["options"]] for f in asked if f["decision"] == "choose_cards" and f["title"].startswith("Exile 1 to pay")]
    assert sorted(exiled) == ["Incinerate", "Lightning Bolt"]
    asked.clear()
    play(worker, _position({"hand": "Fury", "battlefield": "Plains"}, theirs), 0, answer, first_answer, seed=1)
    assert not any("Cast Fury {0}" in o["label"] for f in asked for o in f.get("options") or []), "with no red card of one's own it cannot be paid"


def test_a_strategy_is_written_out_with_what_it_does_against_each_answer():
    ask = ["choose_action", "", "", "MAIN1"]
    book = [{"ask": ask, "say": "Cast Shock {R}", "of": 3, "then": 1}, {"ask": ask, "if": {"Cast Negate {1}{U}": 2, "Pass priority": 3}},
            {"ask": ask, "say": "Cast Dispel {U}", "of": 2, "then": 3}, {"ask": ask, "say": "Pass priority", "of": 2, "then": 4},
            {"ask": ["choose_cards", "Fling", "", "MAIN1"], "say": "Hill Giant", "of": 2, "then": -1}]
    assert render_book(book) == ["(1) main1: Cast Shock {R}", "they: Cast Negate {1}{U}", "  (2) main1: Cast Dispel {U}", "  (3) main1: Fling: Hill Giant", "  won",
                                 "they: Pass priority", "  and on as from (3)"]


def test_a_puzzle_is_as_hard_as_one_way_through_it():
    from fcsim.forge.puzzles.measure import hardest_way, score_of

    ask, target = ["choose_action", "", "", "MAIN1"], ["choose_cards", "Rupture", "", "MAIN1"]
    # two plays, and three answers to the first that change nothing: the same trap on each branch is one trap
    wide = [{"ask": ask, "say": "Cast Hijack {1}{R}{R}", "of": 3, "then": 1}, {"ask": ask, "if": {"Cast Shock {R}": 2, "Cast Opt {U}": 3, "Pass priority": 4}},
            *({"ask": ask, "say": "Cast Rupture {2}{R}", "of": 2, "then": 5} for _ in range(3)), {"ask": target, "say": "Hill Giant", "of": 2, "then": -1}]
    looked = {0: (3, 1, 0), 2: (2, 1, 1), 3: (2, 1, 1), 4: (2, 1, 1), 5: (2, 1, 1)}
    way = hardest_way(wide, looked)
    assert way == {"bits": 2.6, "decisions": 3, "losing": 3, "trapped": 2, "plays": 2, "forks": 0}
    assert hardest_way(wide, {0: (3, 0, 0)})["bits"] == 0, "what is not shown to lose does not count"
    # what to do depends on which spell they answer with
    split = [wide[0], wide[1], {"ask": ask, "say": "Cast Dispel {U}", "of": 2, "then": 4}, wide[3], wide[4], wide[5]]
    assert hardest_way(split, looked)["forks"] == 1 and hardest_way(split, looked)["plays"] == 3
    assert score_of(way | {"bits": 0.0}) == 0, "nearly every way to play it wins: however long, not hard"
    assert score_of(way | {"bits": 8.0}) < score_of(hardest_way(split, looked) | {"bits": 8.0})


def test_an_error_in_an_answer_is_not_covered_by_forges_ai(worker):
    position = _position({"hand": "Lightning Bolt", "battlefield": "Mountain"}, {"life": 3})

    def broken(frame: dict) -> dict:
        raise IndexError("a bug in whoever answers")

    with pytest.raises(IndexError, match="a bug in whoever answers"):
        play(worker, position, 0, broken, first_answer, seed=1)
    ended = play(worker, position, 0, lambda _: {"end_game": True}, first_answer, seed=1)
    assert not ended.get("error") and not ended["won"], "the worker is ready for the next game"


def test_a_published_puzzle_is_set_up_like_the_others(tmp_path):
    from fcsim.forge.puzzles.position import read_published

    path = tmp_path / "PS_X1.pzl"
    path.write_text("[metadata]\nName:X\nGoal:Win\nTurns:1\nDifficulty:Hard\nDescription:Win this turn.\n[state]\nhumanlife=3\nailife=6\n"
                    "humanhand=Lightning Bolt;Counterspell\nhumanbattlefield=Island;Mountain;T:1_1_soldier\naibattlefield=Grizzly Bears\n")
    about, position = read_published(path)
    board = dict(line.split("=", 1) for line in position["board"])
    assert about["Difficulty"] == "Hard" and board["activeplayer"] == "p0" and board["p0life"] == "3" and board["p1battlefield"] == "Grizzly Bears"
    assert position["names"][0] == "Mizzix of the Izmagnus" and "You" not in position["names"], "a commander in the colours of the cards, tokens aside"
    assert board["p0command"] == "Mizzix of the Izmagnus|IsCommander" and [c["n"] for c in position["commander_casts"]] == [4, 4]
    assert board["p0library"] and board["p1library"], "an empty library would lose to a draw the puzzle says nothing of"


def test_a_player_without_a_library_is_beaten_at_its_draw(worker):
    from fcsim.forge.puzzles.search import Search

    def won(mine: dict, theirs: dict) -> bool:
        return Search(worker, _position(mine, theirs) | {"round": 6}, 0, max_seconds=20).solve()

    mine = {"hand": "Tome Scour", "battlefield": "Island", "library": "Plains;Plains"}
    assert won(mine, {"library": "Forest;Forest;Forest"})
    assert not won(mine, {"library": "Forest;Forest;Forest;Forest;Forest;Forest"}), "a card is left to draw"
    burn = {"library": "Forest;Forest;Forest", "hand": "Lightning Bolt", "battlefield": "Mountain|Tapped"}
    assert not won(mine | {"life": 3}, burn), "it untaps, and has its upkeep to answer in"
    with pytest.raises(ValueError, match="cannot be dealt"):
        Search(worker, _position(mine, {}), 0, max_seconds=20).solve()


def test_x_can_be_as_much_as_there_is_mana_for_however_many_xs_the_cost_has(worker):
    def largest(lands: int, spell: str) -> int:
        asked: list[dict] = []

        def answer(frame: dict) -> dict:
            asked.append(frame)
            cast = next((i for i, o in enumerate(frame.get("options") or []) if o["label"].startswith("Cast")), None)
            return {"choices": [cast]} if cast is not None else {"end_game": True}

        play(worker, _position({"hand": spell, "battlefield": ";".join(["Mountain"] * lands)}, {}), 0, answer, first_answer, seed=1)
        return max((int(o["label"]) for f in asked if f["decision"] == "choose_number" for o in f["options"]), default=0)

    assert [largest(n, "Crackle with Power") for n in (4, 5, 8)] == [0, 1, 2]
    assert largest(5, "Fireball") == 4 and largest(6, "Walking Ballista") == 3


def test_an_answer_is_the_same_in_whatever_order_a_question_lists_its_options() -> None:
    import itertools

    from fcsim.forge.puzzles.answers import Sorted, said

    options = [{"label": x} for x in ("Opt", "Bear", "Ape", "Bear")]
    kept = {}
    for order in itertools.permutations(options):
        frame = {"decision": "choose_targets", "options": list(order)}
        asked = Sorted(frame)
        for i, o in enumerate(order):
            reply = asked.kept({"choices": [i]})
            assert kept.setdefault((o["label"], reply["choices"][0]), said(asked.frame, reply)) == o["label"]
            assert asked.given(reply) == {"choices": [i]}
    assert sorted(kept) == [("Ape", 0), ("Bear", 1), ("Bear", 2), ("Opt", 3)]

    frame = {"decision": "declare_blockers", "groups": [{"group": 0, "label": "Wolf"}, {"group": 1, "label": "Ape"}],
             "options": [{"group": 0, "label": "Don't block"}, {"group": 0, "label": "Block X"}, {"group": 1, "label": "Don't block"}, {"group": 1, "label": "Block X"}]}
    asked = Sorted(frame)
    for reply in ({"choices": [0, 3]}, {"choices": [1, 2]}, {"choices": [1, 3]}):
        assert said(asked.frame, asked.kept(reply)) == said(frame, reply)
        assert asked.given(asked.kept(reply)) == reply


def test_what_was_not_followed_to_the_end_is_not_shown_to_lose() -> None:
    from fcsim.forge.puzzles.tree import Node, Tree

    def node(mine: bool, then: list) -> Node:
        made = Node(mine, {"decision": "choose_targets", "options": [{"label": str(i)} for i in range(len(then))]}, [{"choices": [i]} for i in range(len(then))], ())
        made.then = then
        return made

    tree = Tree()
    tree.nodes = {"wide": node(False, [False, True]), "lost": node(False, [False, True]), "top": node(True, ["wide", "lost", False]), "both": node(False, ["wide", "lost"])}
    tree.nodes["wide"].unsure.add(0)
    for key in tree.nodes:
        tree.weigh(key)
    assert [n.value for n in tree.nodes.values()] == [False] * 4
    assert [n.doubt for n in tree.nodes.values()] == [True, False, True, False], "one sure way to lose is enough for an opponent, and the player to move needs all"
    assert [tree.known(tree.nodes["top"], i) for i in range(3)] == [None, False, False]


def test_what_earlier_games_found_out_changes_nothing_in_the_next(worker) -> None:
    from fcsim.forge.puzzles.search import OutOfBudget, Search

    mine = {"hand": "Fling;Giant Growth;Lightning Bolt", "battlefield": "Mountain;Mountain;Forest;Mountain;Grizzly Bears;Mogg Fanatic", "library": "Plains;Plains"}
    theirs = {"hand": "Counterspell;Lightning Bolt", "battlefield": "Island;Island;Mountain;Grizzly Bears", "library": "Forest;Forest;Forest", "life": 9}
    position = _position(mine, theirs) | {"round": 6}
    met = []

    class Afresh(Search):
        def play(self, *who, **options) -> dict:
            return super().play(*who, no_replay=True, **options)

    for kind in (Afresh, Search):
        search = kind(worker, position, 0, max_runs=300)
        with pytest.raises(OutOfBudget):
            search.solve()
        met.append([(k, n.then, n.replies, n.frame) for k, n in search.tree.nodes.items()])
    assert met[0] == met[1]
    assert len(met[0]) > 500


def test_who_passed_is_asked_again_once_something_has_happened(worker) -> None:
    # A pass was remembered by the size of hands, stack and battlefield, so whoever passed on the way to combat was not asked
    # again after the opponent's Giant Growth had resolved, and could not answer it (2026-12-23)
    asked: list[int] = []

    def mine(frame: dict) -> dict:
        if frame["decision"] == "choose_action" and frame["state"]["phase"] == "MAIN1":
            asked.append(len(frame["state"].get("stack") or []))
        return first_answer(frame)

    def theirs(frame: dict) -> dict:
        labels = [o["label"] for o in frame.get("options") or []]
        wanted = [i for i, label in enumerate(labels) if label.startswith(("Cast Giant Growth", "Grizzly Bears"))]
        return {"choices": wanted[:1]} if wanted and frame["decision"] in ("choose_action", "choose_targets") else first_answer(frame)

    position = _position({"hand": "Shock", "battlefield": "Mountain"}, {"hand": "Giant Growth", "battlefield": "Forest;Grizzly Bears"})
    play(worker, position, 0, mine, theirs, seed=1)
    assert asked == [0, 1, 0]  # before the Giant Growth, in answer to it, and after it


def test_a_second_combat_is_asked_about_like_the_first(worker) -> None:
    # As above, in an extra combat that was arranged before the first, so that no hand is smaller by then (2026-12-23)
    asked: list[int] = []

    def mine(frame: dict) -> dict:
        labels = [o["label"] for o in frame.get("options") or []]
        if frame["decision"] == "declare_attackers":
            return {"choices": [next(i for i, label in enumerate(labels) if label.startswith("Attack"))]}
        if frame["decision"] == "choose_action" and frame["state"]["phase"] == "COMBAT_DECLARE_ATTACKERS":
            asked.append(frame["state"]["turn"])
        wanted = [i for i, label in enumerate(labels) if label.startswith("Cast World at War")]
        return {"choices": wanted} if wanted and frame["state"]["phase"] == "MAIN1" else first_answer(frame)

    position = _position({"hand": "World at War;Shock", "battlefield": ";".join(["Mountain"] * 6 + ["Hill Giant"])}, {"life": 20})
    play(worker, position, 0, mine, first_answer, seed=1)
    assert asked == [9, 9]


def test_a_card_in_a_hand_the_solver_is_shown_can_be_named(worker) -> None:
    from fcsim.forge.puzzles.search import Search

    # Cabal Therapy, then the Dragon, then Cabal Therapy again for the Dragon: the opponent's Counterspell was no name on offer (2026-12-23)
    mine = {"hand": "Cabal Therapy;Kokusho, the Evening Star", "battlefield": ";".join(["Swamp"] * 7)}
    theirs = {"life": 5, "hand": "Counterspell;Swords to Plowshares", "battlefield": "Island;Island;Plains"}
    assert Search(worker, _position(mine, theirs) | {"round": 6}, 0, max_seconds=60).solve()


def test_a_defence_without_a_legal_target_is_none(worker) -> None:
    # Forge offers a modal spell whatever there is to aim it at, and takes it back; the strategy that rightly made nothing of it
    # was said to fail against it (2026-12-23)
    from fcsim.forge.puzzles.book import check_book
    from fcsim.forge.puzzles.search import Search

    position = _position({"hand": "Vines of Vastwood", "battlefield": "Forest;Grizzly Bears"}, {"life": 2, "hand": "Blue Elemental Blast", "battlefield": "Island"}) | {"round": 6}
    search = Search(worker, position, 0, max_seconds=30)
    assert search.solve()
    assert check_book(worker, position, 0, search.book())[:2] == (True, "every defence loses")


def test_one_mode_may_be_chosen_more_than_once() -> None:
    from fcsim.forge.puzzles.answers import answers

    modes = {"decision": "choose_modes", "min": 3, "max": 3, "repeats": True, "options": [{"label": "1 to each creature"}, {"label": "2 to each opponent"}]}
    assert sorted(sorted(a["choices"]) for a in answers(modes, mine=True)) == [[0, 0, 0], [0, 0, 1], [0, 1, 1], [1, 1, 1]]
    alike = {"decision": "choose_targets", "min": 2, "max": 2, "repeats": True, "options": [{"label": "Plains", "copies": 2}, {"label": "Island"}]}
    assert sorted(sorted(a["choices"]) for a in answers(alike, mine=True)) == [[0, 0], [0, 1]]


@pytest.mark.parametrize("mine, life", [
    ({"hand": "Blasphemous Act;Galvanic Blast", "battlefield": ";".join(["Llanowar Elves"] + ["Mountain"] * 8), "life": 10}, 12),
    ({"hand": "Lightning Storm;Mountain;Mountain", "battlefield": "Mountain;Mountain;Mountain"}, 7)])
def test_ones_own_spell_can_be_answered(worker, mine: dict, life: int) -> None:
    # After its own spell the seat to move was not asked again before it resolved, unless it had something to aim at the stack:
    # the Elves could not die in answer to Blasphemous Act, nor a land be discarded to Lightning Storm (2026-12-23)
    from fcsim.forge.puzzles.search import Search

    theirs = {"life": life, "battlefield": "Repercussion;Wall of Omens"}
    assert Search(worker, _position(mine, theirs) | {"round": 6}, 0, max_seconds=40).solve()


def test_a_blocked_and_an_unblocked_twin_are_two_targets(worker) -> None:
    # They were "2 copies" of one target, and removal hit whichever came first (2026-12-23)
    position = _position({"battlefield": "Trained Armodon;Trained Armodon"}, {"life": 3, "battlefield": "Wall of Omens;Swamp;Swamp", "hand": "Cast Down"}) | {"round": 6}
    aimed = []

    def answer(frame: dict) -> dict:
        labels = [o["label"] for o in frame["options"]]
        if frame["decision"] == "choose_targets":
            aimed.extend(labels)
        wanted = {"declare_attackers": "Attack", "declare_blockers": "Block", "choose_action": "Cast" if frame["phase"] == "COMBAT_DECLARE_BLOCKERS" else "Pass"}.get(frame["decision"], "")
        if frame.get("groups"):
            return {"choices": [next(i for i, o in enumerate(frame["options"]) if o["group"] == g["group"] and o["label"].startswith(wanted)) for g in frame["groups"]]}
        return {"choices": [next((i for i, x in enumerate(labels) if x.startswith(wanted)), len(labels) - 1)]}

    worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "timeout_seconds": 20, "lean": True}, answer)
    armodons = [x for x in aimed if "Trained Armodon" in x]
    assert len(armodons) == 2 and "unblocked" in " ".join(armodons) and "blocked by Wall of Omens" in " ".join(armodons)


def test_who_cannot_block_is_part_of_a_position(worker) -> None:
    # "Can't block this turn" is a hidden keyword in Forge: whichever creature it was said of, the positions had one key (2026-12-23)
    position = _position({"battlefield": "Trained Armodon", "hand": "Smoldering Spires"}, {"life": 3, "battlefield": "Wall of Omens"}) | {"round": 6}

    def key(target: str) -> str:
        after = []

        def answer(frame: dict) -> dict:
            labels = [o["label"] for o in frame["options"]]
            if after:
                return {"end_game": True}
            if frame["decision"] == "choose_targets":
                answer.aimed = True
                return {"choices": [next(i for i, x in enumerate(labels) if target in x)]}
            if getattr(answer, "aimed", False):
                after.append(frame["key"])
                return {"end_game": True}
            return {"choices": [next((i for i, x in enumerate(labels) if x.startswith("Play Smoldering")), len(labels) - 1)]}

        worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "timeout_seconds": 20, "lean": True}, answer)
        return after[0]

    assert key("Wall of Omens") == key("Wall of Omens") != key("Trained Armodon")


def test_two_triggers_of_one_card_are_told_apart(worker) -> None:
    # Both of Phlage's read "Phlage, Titan of Fire's Fury (trigger)", so a strategy had one page for either order (2026-12-23)
    from fcsim.forge.puzzles.answers import answers, said

    position = _position({"battlefield": "Plateau;Plateau;Plateau", "hand": "Phlage, Titan of Fire's Fury"}, {"life": 20}) | {"round": 6}
    orders = []

    def answer(frame: dict) -> dict:
        if frame.get("ordered"):
            orders.append({said(frame, r) for r in answers(frame, mine=True)})
            return {"end_game": True}
        labels = [o["label"] for o in frame["options"]]
        return {"choices": [next((i for i, x in enumerate(labels) if x.startswith("Cast Phlage")), len(labels) - 1)]}

    worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "timeout_seconds": 20}, answer)
    assert len(orders[0]) == 2


def test_a_game_ended_at_a_payment_ends(worker) -> None:
    # Forge's AI went on paying in the finished game: a sacrifice did nothing any more, so there was always one more (2026-12-24)
    position = _position({"battlefield": "Mountain;Blood Pet;Blood Pet;Blood Pet", "hand": "Lightning Bolt"},
                         {"life": 3, "battlefield": "Island;Island", "hand": "Mana Leak"}) | {"round": 6}
    asked = []

    def answer(frame: dict) -> dict:
        asked.append(f"{frame['decision']} {frame.get('source', '')}")
        if asked[-1] == "confirm Mana Leak":
            return {"end_game": True}
        labels = [o["label"] for o in frame["options"]]
        return {"choices": [next(i for i, x in enumerate(labels) if x.startswith(("Cast", "Pass priority")) or ", 3 life" in x)]}

    worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "timeout_seconds": 20, "lean": True}, answer, watchdog_seconds=10)
    assert asked[-1] == "confirm Mana Leak"


@pytest.mark.parametrize("mine, one, other", [
    ({"battlefield": ";".join(["Mountain"] * 6), "hand": "Inferno Titan"}, ["Cast Inferno", ("You", "Wall"), "1"], ["Cast Inferno", ("You", "Wall"), "2"]),
    ({"battlefield": "Ashnod's Altar;Birthing Pod;Forest;Trained Armodon;Grizzly Bears"},
     ["Activate Ashnod", "Trained Armodon", "Activate Birthing"], ["Activate Ashnod", "Grizzly Bears", "Activate Birthing"]),
    ({"battlefield": "Ashnod's Altar;Forest;Fireblade Charger;Grizzly Bears", "hand": "Giant Growth"},  # asked where the damage goes that Charger does as it dies
     ["Cast Giant", "Fireblade", "Pass priority", "Activate Ashnod", "Grizzly", "Activate Ashnod"], ["Cast Giant", "Grizzly", "Pass priority", "Activate Ashnod", "Grizzly", "Activate Ashnod"]),
    ({"battlefield": "Swamp;Trained Armodon;Grizzly Bears", "hand": "Feign Death"},  # who has been given the trigger
     ["Cast Feign", "Trained", "Pass priority"], ["Cast Feign", "Grizzly", "Pass priority"]),
    ({"battlefield": "Island;Kira, Great Glass-Spinner;Grizzly Bears", "hand": "Triton Tactics"},  # who has been a target this turn
     ["Cast Triton", "Kira", "Pass priority"], ["Cast Triton", "Grizzly", "Pass priority"]),
    ({"battlefield": "Island;Island;Island", "hand": "Snapcaster Mage", "graveyard": "Opt;Consider"},  # which card has flashback
     ["Cast Snapcaster", "Pass priority", "Opt", "Pass priority"], ["Cast Snapcaster", "Pass priority", "Consider", "Pass priority"]),
    ({"battlefield": "Getaway Car;Smuggler's Copter;Grizzly Bears;Trained Armodon"},  # who crewed the car that returns one of them
     ["Activate Getaway", "Grizzly", "Pass priority", "Activate Smuggler", "Trained", "Pass priority"],
     ["Activate Getaway", "Trained", "Pass priority", "Activate Smuggler", "Grizzly", "Pass priority"]),
    ({"battlefield": "Plains;Plains;Grizzly Bears;Grizzly Bears", "hand": "Cloudshift;Cloudshift"},  # two spells at one of two alike, or at each
     ["Cast Cloudshift", "Grizzly", "Cast Cloudshift", "Grizzly Bears 2/2 (yours, Battlefield) [targeted"],
     ["Cast Cloudshift", "Grizzly", "Cast Cloudshift", "Grizzly Bears 2/2 (yours, Battlefield)$"])])
def test_what_the_board_does_not_show_is_part_of_a_position(worker, mine: dict, one: list, other: list) -> None:
    # How damage is divided, what was sacrificed as a cost, what a creature died with, an ability it was given: two positions
    # had one key, and the search went on in the wrong one (2026-12-24)
    position = _position(mine, {"life": 20, "battlefield": "Island;Island;Island;Wall of Omens", "hand": "Disallow"}) | {"round": 6}

    def key(steps: list) -> str:
        todo, after = list(steps), []

        def answer(frame: dict) -> dict:
            labels = [o["label"] for o in frame.get("options", [])]
            if not todo:
                after.append(frame["key"])
                return {"end_game": True}
            want = (todo[0],) if isinstance(todo[0], str) else todo[0]
            labels = [x + "$" for x in labels]  # so that one can be named to its end
            if frame["decision"] == "choose_action" and not any(x.startswith(want) for x in labels):
                return {"choices": [next(i for i, x in enumerate(labels) if x.startswith("Pass priority"))]}
            todo.pop(0)
            return {"choices": [next(i for i, x in enumerate(labels) if x.startswith(w)) for w in want]}

        worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "timeout_seconds": 20, "lean": True}, answer)
        return after[0]

    assert key(one) == key(one) != key(other)


def test_how_often_an_ability_was_activated_is_part_of_a_position_only_if_it_counts(worker) -> None:
    """Moving a free equipment there and back came to a new position every time, so nothing told that it got nowhere (2026-12-25)."""

    def key(battlefield: str, times: int, *targets: str) -> str:
        """The position after so many activations, each resolved."""
        todo, aimed, after = ["Activate"] * times, list(targets), []

        def answer(frame: dict) -> dict:
            labels = [o["label"] for o in frame["options"]]
            if frame["decision"] != "choose_action":
                want = aimed.pop(0)
            elif any(x.startswith("Pass until the stack") for x in labels):
                want = "Pass priority"
            elif todo:
                want = todo.pop()
            else:
                after.append(frame["key"])
                return {"end_game": True}
            return {"choices": [next(i for i, x in enumerate(labels) if x.startswith(want))]}

        worker.run_puzzle({"state": _position({"battlefield": battlefield + ";Mountain", "hand": "Shock"}, {"life": 20}) | {"round": 6}, "solver": 0, "seed": 1, "timeout_seconds": 20, "lean": True}, answer)
        return after[0]

    greaves = "Lightning Greaves;Grizzly Bears;Hill Giant"
    assert key(greaves, 1, "Grizzly") == key(greaves, 3, "Grizzly", "Hill", "Grizzly") != key(greaves, 2, "Grizzly", "Hill")
    untaps_once = "Grizzly Bears|Id:1;Instill Energy|AttachedTo:1"  # it is untapped before and after
    assert key(untaps_once, 0) != key(untaps_once, 1)


def test_a_position_played_again_is_paid_for_with_the_same_lands(worker) -> None:
    # The second game takes its options from the first and tries no payment. Trying one had marked Ancient Tomb as worse than
    # another land, so the second game tapped it, for 2 life (2026-12-24)
    position = _position({"battlefield": "Ancient Tomb;Izzet Boilerworks", "hand": "Mind Stone"}, {"life": 20, "battlefield": "Grizzly Bears"}) | {"round": 6}

    def game() -> str:
        todo, after = ["Cast Mind Stone"], []

        def answer(frame: dict) -> dict:
            if not todo:
                after.append(frame["key"])
                return {"end_game": True}
            want = todo.pop(0)
            return {"choices": [next(i for i, o in enumerate(frame["options"]) if o["label"].startswith(want))]}

        worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "timeout_seconds": 20, "lean": True}, answer)
        return after[0]

    assert game() == game()


def position_of(tmp_path, me: dict, them: dict, phase: str = "MAIN1", **more: str) -> dict:
    from fcsim.forge.puzzles.position import read_designs

    (tmp_path / "it.json").write_text(json.dumps([{"name": "it", "idea": "", "me": me, "them": them, "phase": phase} | more]), encoding="utf-8")
    return read_designs(tmp_path / "it.json")[0]["position"]


def test_what_the_known_cards_do_can_be_read(worker, tmp_path):
    """A puzzle shows the opponent's hand, the library and the graveyards. They were names, so an odd card could not be read
    before it was cast; and at 400 characters the end of a long one was missing (2026-12-24)."""
    from fcsim.forge.seat.prompt import card_texts

    position = position_of(tmp_path, {"life": 5, "battlefield": ["Plains", "Peacekeeper"], "hand": ["Erase"], "graveyard": ["Sorrow's Path"], "library": ["Fire // Ice"]},
                           {"life": 5, "battlefield": ["Island"], "hand": ["Turn Aside"], "graveyard": ["Balduvian Warlord"]})
    views = worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "show_hands": True, "show_library": True}, lambda _: {"end_game": True})["views"]
    texts = card_texts(views[0])
    assert texts["Turn Aside"] == "{U} [Instant] Counter target spell that targets a permanent you control."
    assert "remove both of them from combat" in texts["Sorrow's Path"] and "3/2]" in texts["Balduvian Warlord"]
    assert "Fire {1}{R}" in texts["Fire // Ice"] and "Draw a card" in texts["Fire // Ice"]
    assert "Erase" not in texts and "Plains" not in texts  # the hand is shown with its text elsewhere


def test_a_player_is_asked_again_after_something_was_done_at_the_beginning_of_combat(worker, tmp_path):
    """Destroying the Oblivion Ring there brings Peacekeeper back, and the player whose turn it is may still answer that
    before attackers are declared: they were not asked (2026-12-24)."""
    position = position_of(tmp_path, {"life": 5, "battlefield": ["Plains", "Plains", "Plains", "Swamp", "Swamp", "Mahamoti Djinn"], "hand": ["Oblivion Ring", "Infernal Grasp"]},
                           {"life": 5, "battlefield": ["Plains", "Peacekeeper"], "hand": ["Demystify"]})
    asked = []

    def answer(frame):
        labels = [o["label"] for o in frame["options"]]
        phase = frame.get("phase") or frame["state"]["phase"]
        passes = next((i for i, o in enumerate(frame["options"]) if o.get("action") == "pass"), 0)
        if frame["seat"] == 0 and frame["decision"] == "choose_action":
            asked.append((phase, len(frame["state"].get("stack") or [])))
        want = "Oblivion Ring" if frame["seat"] == 0 and phase == "MAIN1" else "Demystify" if phase == "COMBAT_BEGIN" and frame["seat"] == 1 else None
        if frame["decision"] == "choose_action":
            return {"choices": [next((i for i, label in enumerate(labels) if want and want in label), passes)]}
        return {"choices": [next((i for i, label in enumerate(labels) if ("Peacekeeper" if frame["seat"] == 0 else "Ring") in label), 0)]}

    worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "show_hands": True}, answer)
    assert ("COMBAT_BEGIN", 1) in asked and ("COMBAT_BEGIN", 0) in asked[asked.index(("COMBAT_BEGIN", 1)):]


def test_the_choices_an_effect_asks_for_are_the_players(worker, tmp_path):
    """A colour, a keyword, which attackers to exert, what to discard: Forge's AI chose them in silence until 2026-12-24."""
    me = {"battlefield": ["Distorting Lens", "Glorybringer", "Grizzly Bears", *["Island"] * 5, "Golem Artisan"], "hand": ["Thirst for Knowledge", "Shock", "Ornithopter"],
          "library": ["Mountain"] * 9}
    asked = {}

    def play(want):
        def answer(frame):
            labels = [o["label"] for o in frame["options"]]
            asked.setdefault(frame["title"], labels)
            found = next((i for w in want for i, label in enumerate(labels) if w in label), None)
            if found is not None and frame["decision"] == "choose_action":
                want.remove(next(w for w in want if w in labels[found]))
            if frame.get("groups"):
                return {"choices": [max((i for i, o in enumerate(frame["options"]) if o["group"] == g["group"]), key=lambda i: labels[i].startswith("Attack")) for g in frame["groups"]]}
            if found is None and frame["decision"] == "choose_action":
                found = next(i for i, o in enumerate(frame["options"]) if o.get("action") == "pass")
            return {"choices": [found or 0] if frame.get("min", 1) or found is not None else []}

        worker.run_puzzle({"state": position_of(tmp_path, me, {"battlefield": ["Wall of Air"]}), "solver": 0, "seed": 1}, answer)

    play(["Activate Distorting Lens", "Grizzly Bears", "black", "Activate Golem Artisan: {2}: Target artifact creature gains", "Haste"])
    play(["Cast Thirst for Knowledge", "Discard one card"])
    assert asked["Choose a color"] == ["white", "blue", "black", "red", "green"]
    assert asked["Choose the ability Golem Artisan gains"] == ["Flying", "Trample", "Haste"]
    assert any("Glorybringer" in label for label in asked["Choose the attackers to exert, if any"])
    assert asked["Choose what to discard"][1] == "Discard 2 cards"


def test_a_land_that_costs_life_can_be_tapped_by_hand(worker, tmp_path):
    """Its price may be what it is tapped for: a player at an even life total dies to Heartless Hidetsugu under Furnace of Rath."""
    seen = []

    def answer(frame):
        labels = [o["label"] for o in frame["options"]]
        seen.append(labels)
        wanted = next((i for i, label in enumerate(labels) if "Mana Confluence" in label or "Heartless" in label and "Mana Confluence" not in str(labels)), None)
        return {"choices": [wanted if wanted is not None else next((i for i, o in enumerate(frame["options"]) if o.get("action") == "pass"), 0)]}

    position = position_of(tmp_path, {"life": 8, "battlefield": ["Mana Confluence", "Heartless Hidetsugu", "Furnace of Rath"]}, {"life": 16})
    assert worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "tap_by_hand": True}, answer)["won"], seen


def test_a_line_may_float_mana_and_pay_with_everything(worker, tmp_path):
    """Worldgorger Dragon exiles the lands whose mana still floats and gives them back untapped; Kaervek's Spite takes every
    permanent and the hand. Lands tapped with nothing to pay were no part of a search, and a cost of all permanents was offered
    and could not be paid (2026-12-24)."""
    from fcsim.forge.puzzles.position import read_designs
    from fcsim.forge.puzzles.script import rehearsed

    design = {"name": "dragon", "idea": "", "tap_by_hand": True,
              "me": {"life": 3, "battlefield": ["Swamp"] * 4 + ["Mountain"] * 2 + ["Mogg Fanatic"], "hand": ["Shallow Grave", "Fling", "Kaervek's Spite", "Fiery Temper"],
                     "graveyard": ["Worldgorger Dragon"]}, "them": {"life": 15, "battlefield": ["Wall of Air"]},
              "play": ["Activate Swamp", "Activate Swamp", "Cast Shallow Grave", "Pass", *["Activate Swamp"] * 2, *["Activate Mountain"] * 2, "Pass", "Cast Fling", "opponent", "Pass",
                       *["Activate Mountain"] * 2, *["Activate Swamp"] * 3, "Cast Kaervek's Spite", "opponent", "Cast Fiery Temper, paying R", "opponent"]}

    def rehearse(**changes):
        (tmp_path / "it.json").write_text(json.dumps([design | changes]), encoding="utf-8")
        return rehearsed(worker, read_designs(tmp_path / "it.json")[0])

    whole = rehearse()
    assert whole.won and not whole.missed, whole.told
    without = rehearse(tap_by_hand=False)
    assert not without.won and without.missed == "activate swamp"


def test_a_strategy_may_name_any_order_of_its_own_triggers():
    """A search tries six orders of them. So did what plays a strategy, and one found along another line could not be checked (2026-12-25)."""
    from fcsim.forge.puzzles.answers import answers, said
    from fcsim.forge.puzzles.book import Follower

    frame = {"decision": "choose_cards", "title": "Order your simultaneous triggers", "ordered": True, "min": 6, "max": 6, "options": [{"label": x} for x in "ABCDEF"]}
    assert len(answers(frame, mine=True)) == 6
    for order in ([5, 4, 3, 2, 1, 0], [2, 0, 5, 1, 4, 3]):
        book = [{"ask": ["choose_cards", "", frame["title"], ""], "say": said(frame, {"choices": order}), "of": 6, "then": 1}]
        assert Follower(book).solver(frame) == {"choices": order}


def test_a_line_may_say_who_attacks_or_blocks_whom():
    """Models write "Bear Cub attacks opponent 2", which was taken for a label and never found: three designs in a row (2026-12-26)."""
    from fcsim.forge.puzzles.script import Script

    names = ["Me", "Zur", "Sisay"]
    words = ["Bear Cub 2/2: Don't attack / Fox 1/1: Don't attack", "Bear Cub 2/2: Attack Zur, 7 life / Fox 1/1: Attack Sisay, 3 life", "Bear Cub 2/2: Attack Sisay, 3 life / Fox 1/1: Attack Zur, 7 life"]
    frame = {"decision": "declare_attackers", "groups": [{}, {}], "options": []}
    for line, at in (("Bear Cub attacks opponent 1 + Fox attacks opponent 2", 1), ("Bear Cub attacks Sisay", 2), ("Fox attacks opponent 1", 2), ("Fox attacks", 1)):
        assert Script([line], names).says(frame, words, True) == at, line
    words = ["Bear Cub 2/2: Don't block", "Bear Cub 2/2: Block Fox (attacking you)", "Bear Cub 2/2: Block Elf (attacking you)"]
    assert Script(["Bear Cub blocks Elf"], names).says(frame | {"decision": "declare_blockers", "groups": [{}]}, words, True) == 2


def test_a_line_puts_its_triggers_in_the_order_it_names():
    """"Runed Servitor + Deathrender" took the first order there was, so the card was drawn too late (Perplexing Chimera 42, 2026-12-25)."""
    from fcsim.forge.puzzles.script import Script

    words = ["Deathrender (trigger) / Runed Servitor (trigger)", "Runed Servitor (trigger) / Deathrender (trigger)"]
    frame = {"decision": "order_triggers", "ordered": True, "options": [{"label": "Deathrender (trigger)"}, {"label": "Runed Servitor (trigger)"}]}
    for line, at in (("Runed Servitor + Deathrender", 1), ("Deathrender + Runed Servitor", 0), ("Runed Servitor", 0)):
        assert Script([line], ["Me", "You"]).says(frame, words, True) == at, line


def test_a_line_names_the_untapped_one_of_several():
    """Once one Angel token was tapped, a line had no way to name one of the others, and a copied spell was aimed at the same
    one as the spell itself (Star City Games 12, 2026-12-25)."""
    from fcsim.forge.puzzles.script import Script

    words = ["Angel Token 4/4 (You's, Battlefield) [tapped] (2 copies)", "Angel Token 4/4 (You's, Battlefield)"]
    frame = {"decision": "choose_targets", "options": [{"label": word} for word in words]}
    for line, at in (("Angel Token", 1), ("untapped Angel Token", 1), ("Angel Token + [tapped]", 0)):
        assert Script([line], ["Me", "You"]).says(frame, words, True) == at, line
    words = ["Angel Token 4/4 (You's, Battlefield) [targeted by Sift Through Sands]", *words]
    for line, at in (("Angel Token", 2), ("untapped Angel Token", 2), ("Angel Token + [targeted by Sift", 0)):
        assert Script([line], ["Me", "You"]).says(frame, words, True) == at, line


def test_a_line_that_names_two_alike_means_two():
    """Ghostly Flicker went to a land and one Pestermite, which was both of "Pestermite + Pestermite" (Pauper Puzzles 13, 2026-12-25)."""
    from fcsim.forge.puzzles.script import Script

    words = ["Island (yours, Battlefield) / Pestermite 2/1 (yours, Battlefield)", "Pestermite 2/1 (yours, Battlefield) / Pestermite 2/1 (yours, Battlefield) [summoning sick]"]
    words = ["Pestermite 2/1 (yours, Battlefield)", *words]
    frame = {"decision": "choose_targets", "options": [{"label": word} for word in words]}
    for line, at in (("Pestermite + Pestermite", 2), ("Pestermite", 0), ("Pestermite + Island", 1)):
        assert Script([line], ["Me", "You"]).says(frame, words, True) == at, line


def test_a_line_may_name_a_player_among_several_targets():
    from fcsim.forge.puzzles.script import Script

    words = ["Bog Imp 1/1 (yours, Battlefield)", "Winota (you), 20 life / Bog Imp 1/1 (yours, Battlefield)", "Olivia, 7 life / Bog Imp 1/1 (yours, Battlefield)"]
    frame = {"decision": "choose_targets", "options": [{"label": word} for word in words]}
    for line, at in (("Bog Imp + opponent", 2), ("Bog Imp + me", 1), ("Bog Imp", 0)):
        assert Script([line], ["Me", "You"]).says(frame, words, True) == at, line


def test_a_strategy_that_waits_for_the_opponent_loses_its_place_when_the_solver_is_asked():
    """On a newer build a question of the same name came to the other side, and the check crashed (chimera 27, 2026-12-25)."""
    from fcsim.forge.puzzles.book import Follower

    frame = {"decision": "choose_targets", "source": "Shock", "title": "Choose targets", "options": [{"id": 0, "label": "Bog Imp"}, {"id": 1, "label": "Me"}], "min": 1, "max": 1}
    ask = [frame["decision"], frame["source"], frame["title"], "MAIN1"]
    waiting, speaking = Follower([{"ask": ask, "if": {"Bog Imp": -1}}]), Follower([{"ask": ask, "say": "Bog Imp", "then": -1, "of": 2}])
    waiting.solver(frame)
    speaking.heard(frame, {"choices": [0]})
    assert waiting.lost_its_place and speaking.lost_its_place


def test_a_line_means_the_plainest_of_several_alike():
    from fcsim.forge.puzzles.script import Script

    words = ["Illusion Token 1/1 (Olivia's, Battlefield) [can't block]", "Illusion Token 1/1 (Olivia's, Battlefield) (2 copies)", "Illusion Token 1/1 (Olivia's, Battlefield) [targeted by Shock]"]
    frame = {"decision": "choose_targets", "options": [{"label": word} for word in words]}
    for line, at in (("Illusion", 1), ("Illusion Token 1/1 (Olivia's, Battlefield) [can't", 0)):
        assert Script([line], ["Me", "Olivia"]).says(frame, words, True) == at, line


def test_a_line_may_choose_nothing():
    from fcsim.forge.puzzles.script import Script

    words = ["Blessed Breath {W}", "Blessed Breath {W} / Psychic Puppetry {1}{U}", ""]
    frame = {"decision": "choose_cards", "options": [{"label": word} for word in words[:2]]}
    for line, at in (("none", 2), ("Blessed Breath", 0)):
        assert Script([line], ["Me", "You"]).says(frame, words, True) == at, line


def test_a_line_waits_for_the_opponents_turn():
    from fcsim.forge.puzzles.script import Script

    words = ["Activate Island: {T}: Add {U}.", "Pass priority"]
    for title, at in (("Your main phase, the stack is empty", 1), ("You have priority on your turn", 1), ("You have priority on Urza's turn", 0)):
        frame = {"decision": "choose_action", "title": title, "options": [{"label": word} for word in words]}
        assert Script(["in their turn Activate Island"], ["Me", "Urza"]).says(frame, words, True) == at, title


def test_a_design_says_what_wins_against_each_defence(worker, tmp_path):
    """The line against a passive opponent, and the answer to one who does something; the search begins with both games (2026-12-24)."""
    from fcsim.forge.puzzles.position import read_designs
    from fcsim.forge.puzzles.prove import proved
    from fcsim.forge.puzzles.script import rehearsed

    (tmp_path / "it.json").write_text(json.dumps([{
        "name": "two ways", "idea": "", "me": {"life": 5, "battlefield": ["Hill Giant", "Raging Goblin", "Mountain"], "hand": ["Shock"]}, "them": {"life": 3, "battlefield": ["Wall of Air"]},
        "play": ["Hill Giant 3/3: Attack + Raging Goblin 1/1 [Haste]: Attack"],
        "answers": [{"they": ["Wall of Air 1/5: Block Hill Giant"], "play": ["Hill Giant 3/3: Attack + Raging Goblin 1/1 [Haste]: Attack", "Cast Shock", "opponent"]}]}]), encoding="utf-8")
    design = read_designs(tmp_path / "it.json")[0]
    blocked = rehearsed(worker, design, design["answers"][0])
    assert blocked.won and not blocked.missed and any(line.startswith("THEY, ") and "Hill Giant 3/3 (attacking you)" in line for line in blocked.told), blocked.told
    search, why = proved(worker, design, 30)
    assert search and search.runs < 40, why


def test_designs_are_proved_and_measured_from_their_files(tmp_path):
    """Every won design ended in an error for a while: the measure was called with the arguments of an earlier version (2026-12-25)."""
    from fcsim.forge.puzzles.prove import prove_designed

    side = {"life": 1, "battlefield": [], "hand": []}
    designs = [{"name": "bolt", "idea": "", "me": side | {"battlefield": ["Mountain"], "hand": ["Shock"]}, "them": side},
               {"name": "none", "idea": "", "me": side | {"hand": ["Shock"]}, "them": side},
               {"name": "made up", "idea": "", "me": side | {"hand": ["Shockingly"]}, "them": side}]
    (tmp_path / "me.json").write_text(json.dumps(designs), encoding="utf-8")
    prove_designed([tmp_path / "me.json"], tmp_path / "out.jsonl", max_seconds=20, workers=1)
    bolt, none, made_up = read_lines(tmp_path / "out.jsonl")
    assert bolt["measure"]["plays"] == 1 and "bolt" in bolt["result"] and "won; " in bolt["result"], bolt["result"]
    assert "measure" not in none and "no such card: Shockingly" in made_up["result"]


def test_what_could_not_be_decided_is_told_apart_from_what_wins(worker, tmp_path):
    """"0 of 8 lose" was said of a board where one answer won: the other seven had only not been settled in time (2026-12-26)."""
    from fcsim.forge.puzzles.measure import measure
    from fcsim.forge.puzzles.search import Search

    search = Search(worker, position_of(tmp_path, {"battlefield": ["Mountain"], "hand": ["Shock"]}, {"life": 2, "hand": []}), 0, max_seconds=30)
    assert search.solve()
    assert measure(search, None, games=0).told()["unsure"] == 1  # to pass, which wins too: Shock can wait for the second main phase
    assert measure(search, None).told()["unsure"] == 0


def test_where_there_are_too_many_blocks_a_defender_tries_some():
    """Three attempts of Haiku's were not judged: its attack could be blocked in more ways than a proof may leave out (2026-12-26)."""
    import random

    from fcsim.forge.puzzles.answers import TooWide, answers, said

    def ask(r: random.Random) -> dict:
        blockers, attackers = [f"Bear {n} 2/2" for n in range(8)], [f"Wolf {n} 3/3" for n in range(5)]
        for some in (blockers, attackers):
            r.shuffle(some)
        return {"decision": "declare_blockers", "title": "", "groups": [{"group": n, "label": b} for n, b in enumerate(blockers)],
                "options": [{"group": n, "label": does} for n in range(8) for does in ["Don't block", *(f"Block {a} (attacking you)" for a in attackers)]]}

    first, second = (ask(random.Random(n)) for n in range(2))
    with pytest.raises(TooWide):
        answers(first, mine=False, most=120)
    ways = answers(first, mine=False, most=120, proof=False)
    words = [said(first, way) for way in ways]
    assert words == [said(second, way) for way in answers(second, mine=False, most=120, proof=False)], "the same in whatever order they are listed"
    assert len(words) == len(set(words)) <= 120 and all(o["group"] == n for way in ways for n, i in enumerate(way["choices"]) for o in [first["options"][i]])
    blocked = [sum(word.count(f": Block Wolf {n}") > 0 for n in range(5)) for word in words]
    assert blocked[0] == 5 and blocked[-1] == 0 and blocked.count(1) >= 30


def test_an_attack_into_a_crowd_is_judged(worker, helper):
    names = ("Grizzly Bears", "Silvercoat Lion", "Walking Corpse", "Horned Turtle", "Wind Drake", "Hill Giant", "Centaur Courser", "Llanowar Elves")
    crowd = ";".join(names)
    puzzle = {"id": "crowd", "to_move": "Me", "commander": ["Krenko, Mob Boss"], "shown": {"hands": True, "library": False},
              "position": _position({"battlefield": crowd}, {"life": 1, "battlefield": crowd}) | {"round": 6}}

    class Model:
        model, effort = "fake", None

        def ask(self, system: str, prompt: str, schema=None):
            rows = re.findall(r"^\s*\[(\d+)\] (.*)$", prompt.split("OPTIONS:")[1], re.M)
            attacks = [int(i) for i, label in rows if label.startswith("Attack")]
            return Reply(text="", data={"choices": attacks or [next((int(i) for i, label in rows if "combat" in label), int(rows[0][0]))], "why": ""}, seconds=0.0, cost_usd=0.0)

    row = attempt(worker, helper, puzzle, Model)
    assert row["solved"] is False and any(did.count(": Block ") == 8 for did in row["games"][0]["opponents"]), row


def test_blockers_that_are_alike_are_counted_once_and_no_block_is_left_out():
    """Three alike and two alike, with seven things each may do, were 16,807 ways to block and given up as too many (Pauper Puzzles 11, 2026-12-25)."""
    import random

    from fcsim.forge.puzzles.answers import answers, as_done

    r = random.Random(1)
    for _ in range(300):
        attackers = r.choices(["Bear 2/2", "Wolf 1/1", "Elf 1/1"], k=r.randint(1, 4))
        blocks = [f"Block {a}{f' #{attackers[:i].count(a) + 1}' if attackers.count(a) > 1 else ''} (attacking you)" for i, a in enumerate(attackers)]
        groups = [{"group": n, "label": r.choice(["Wall 0/4", "Wall 0/4", "Cat 1/1"])} for n in range(r.randint(1, 4))]
        options = [{"group": g["group"], "label": does} for g in groups for does in ["Don't block", *(blocks[:1] if g["label"] == "Cat 1/1" else blocks)]]

        def told(ways) -> list[str]:
            return sorted(as_done([(g["label"], options[i]["label"]) for g, i in zip(groups, way)]) for way in ways)

        every = itertools.product(*([i for i, o in enumerate(options) if o["group"] == g["group"]] for g in groups))
        found = answers({"decision": "declare_blockers", "title": "", "groups": groups, "options": options}, mine=False)
        assert told(way["choices"] for way in found) == sorted(set(told(every)))


def test_blocking_each_of_two_alike_is_not_blocking_one_twice(worker, tmp_path):
    """Two Bear Cubs read the same, so of the ways to block them with two Walls only "both on one" was tried, and a position was
    proved won that one Wall for each defends (2026-12-24, "The Floor Gives Way")."""
    from fcsim.forge.puzzles.search import Search

    position = position_of(tmp_path, {"battlefield": ["Bear Cub", "Bear Cub"]}, {"life": 2, "battlefield": ["Wall of Stone", "Wall of Air"]})
    assert not Search(worker, position, 0, max_seconds=30).solve()


def test_yurlok_is_offered_though_his_mana_costs_mana(worker, tmp_path):
    """His mana burns whoever cannot spend it, so it is a play; mana abilities that cost mana were only Forge's payer's (2026-12-24)."""
    offered = []
    position = position_of(tmp_path, {"battlefield": ["Yurlok of Scorch Thrash", "Swamp"], "hand": ["Shock"]}, {"life": 3})

    def answer(frame):
        labels = [o["label"] for o in frame["options"]]
        offered.append(labels)
        wanted = next((i for i, label in enumerate(labels) if label.startswith("Activate Yurlok")), None)
        return {"choices": [wanted if wanted is not None else next((i for i, o in enumerate(frame["options"]) if o.get("action") == "pass"), 0)]}

    ended = worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "tap_by_hand": True}, lambda f: answer(f) if f["seat"] == 0 else first_answer(f))
    assert ended["won"], offered


def test_nobody_has_lost_life_when_the_position_begins(worker, tmp_path):
    """Forge deals a life total by a loss of the difference from 20: spectacle was on before anything had happened, and
    Transcendence saw 20 life and a loss of 23 (2026-12-24)."""
    from fcsim.forge.puzzles.search import Search

    skewer = position_of(tmp_path, {"battlefield": ["Mountain"], "hand": ["Skewer the Critics"]}, {"life": 3})
    assert not Search(worker, skewer, 0, max_seconds=30).solve(), "for {R} only once the opponent has lost life"
    seen = []

    def answer(frame):
        seen.append((frame["title"], [p["life"] for p in frame["state"]["players"]]))
        return first_answer(frame) if len(seen) < 2 else {"end_game": True}

    worker.run_puzzle({"state": position_of(tmp_path, {"life": -3, "battlefield": ["Transcendence", "Mountain"], "hand": ["Shock"]}, {"life": 15}), "solver": 0, "seed": 1}, answer)
    assert seen[0] == ("Your main phase, the stack is empty: choose a play or pass", [-3, 15]), seen


def test_the_target_itself_can_be_sacrificed_to_the_ability(worker, tmp_path):
    """Slobad's only artifact is his target and his price, and the Archer sees it die (2026-12-24)."""
    seen = []

    def answer(frame):
        labels = [o["label"] for o in frame["options"]]
        seen.append((frame["title"], labels))
        wanted = next((i for i, label in enumerate(labels) if label.startswith("Activate Slobad")), None)
        return {"choices": [wanted if wanted is not None else next((i for i, o in enumerate(frame["options"]) if o.get("action") == "pass"), 0)]}

    position = position_of(tmp_path, {"battlefield": ["Slobad, Goblin Tinkerer", "Triskelion|Counters:P1P1=1", "Poison-Tip Archer"]}, {"life": 1}, "MAIN2")  # before combat the AI did not mind
    assert worker.run_puzzle({"state": position, "solver": 0, "seed": 1}, answer)["won"], seen


def test_an_artifact_can_be_sacrificed_for_mana_that_nothing_needs(worker, tmp_path):
    """Heart of Ramos adds mana I cannot use, and Disciple of the Vault sees it go. With nothing else to do I was not asked
    (2026-12-24)."""
    def answer(frame):
        labels = [o["label"] for o in frame["options"]]
        wanted = next((i for i, label in enumerate(labels) if "Heart of Ramos: Sacrifice" in label or "1 life" in label or label.startswith("Yes")), None)
        return {"choices": [wanted if wanted is not None else next((i for i, o in enumerate(frame["options"]) if o.get("action") == "pass"), 0)]}

    position = position_of(tmp_path, {"battlefield": ["Heart of Ramos", "Disciple of the Vault"]}, {"life": 1}, "MAIN2")
    assert worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "tap_by_hand": True}, answer)["won"]


def test_every_number_of_cards_and_every_extreme_is_among_the_ways_to_choose():
    """Of 21 mana all of it can be red, and of twelve cards none need be discarded. The first sixty ways were tried, which had
    neither, and a published puzzle (PS_FIN3) could not be won (2026-12-24)."""
    from fcsim.forge.puzzles.answers import MOST_REPLIES, answers, said

    colors = {"decision": "choose_entity", "options": [{"label": c} for c in ("white", "blue", "black", "red", "green")], "min": 21, "max": 21, "repeats": True}
    ways = [said(colors, a) for a in answers(colors, mine=True)]
    assert len(ways) == len(set(ways)) == MOST_REPLIES and " / ".join(["white"] * 21) in ways and " / ".join(["green"] * 21) in ways
    two = colors | {"options": [{"label": c} for c in ("blue", "red")]}
    assert len(answers(two, mine=True)) == 22  # few enough to try them all
    cards = {"decision": "choose_cards", "options": [{"label": f"card {n}"} for n in range(12)], "min": 0, "max": 2}
    sizes = [len(a["choices"]) for a in answers(cards, mine=True)]
    assert sizes == sorted(sizes, reverse=True) and len(sizes) == MOST_REPLIES and sizes.count(0) == 1 and sizes.count(1) == 12
    assert len(answers(cards, mine=True, most=1000)) == 66 + 12 + 1


def test_a_published_puzzle_reads_as_a_design(worker):
    from fcsim.forge.puzzles.position import published_design

    design = published_design("PS_2XM1")
    assert design["them"]["life"] == 14 and "Necrotic Ooze" in design["me"]["battlefield"] and "p0life=20" in design["position"]["board"]


def test_the_opponents_search_follows_the_game_it_is_told_of(worker, monkeypatch, tmp_path):
    """The search keeps the options of a question in an order of its own. It was told the answers in the order Forge asks in,
    and defended in another game: it broke off, or let a losing line through (2026-12-24)."""
    from fcsim.forge.engine.worker import ForgeWorker
    from fcsim.forge.puzzles.book import Follower
    from fcsim.forge.puzzles.position import read_designs
    from fcsim.forge.puzzles.prove import proved

    design = {"name": "ring", "idea": "", "me": {"life": 5, "battlefield": ["Plains", "Plains", "Plains", "Plains", "Swamp", "Swamp", "Mahamoti Djinn"],
                                               "hand": ["Oblivion Ring", "Erase", "Infernal Grasp"]},
              "them": {"life": 5, "battlefield": ["Island", "Plains", "Peacekeeper", "Ghostly Prison"], "hand": ["Turn Aside", "Demystify"]}}
    (tmp_path / "it.json").write_text(json.dumps([design]), encoding="utf-8")
    design, = read_designs(tmp_path / "it.json")
    search, why = proved(worker, design, 40)
    assert search, why
    now: dict = {}

    class Told:  # the strategy has to hear what the opponents answer
        def run_puzzle(self, cmd, answer, **more):
            now["at"] = Follower(search.book())

            def both(frame):
                mine = frame["seat"] == 0
                if mine:
                    now["says"] = now["at"].solver(frame)
                reply = answer(frame)
                if not mine:
                    now["at"].heard(frame, reply)
                return reply

            return worker.run_puzzle(cmd, both, **more)

    class Pilot:
        runner, calls, fallbacks, cost_usd = None, 0, 0, 0.0

        def __init__(self, passes):
            self.passes, self.history = passes, []

        def keep_plan(self, *_):
            pass

        def close(self):
            pass

        def decide(self, frame):
            pick = next((i for i, o in enumerate(frame["options"]) if o.get("action") == "pass"), 0)
            reply = {"choices": [pick]} if self.passes else dict(now["says"])
            self.history.append({"decision": frame["decision"], "labels": []})
            return reply

    puzzle = {"id": "ring", "to_move": design["position"]["names"][0], "position": design["position"], "shown": {"hands": True, "library": True}}
    for passes in (False, True):
        monkeypatch.setattr("fcsim.forge.puzzles.judge.pilot_of", lambda *_, passes=passes: Pilot(passes))
        with ForgeWorker() as helper:
            row = attempt(Told(), helper, puzzle, lambda: None)
        assert row["solved"] is not passes, row["why"]


def test_two_mutavaults_are_two_plays(worker, tmp_path):
    """One is a creature already and one is not, and both abilities read the same: the search animated the same one for ever, and
    who solves the puzzle could not tell which was which (2026-12-24)."""
    from fcsim.forge.puzzles.search import Search

    position = position_of(tmp_path, {"battlefield": ["Mutavault", "Mutavault", "Plains", "Plains"]}, {"life": 4})
    offered = []

    def answer(frame):
        labels = [o["label"] for o in frame.get("options") or [] if o["label"].startswith("Activate Mutavault: {1}")]
        offered.append(labels)
        return {"choices": [0]} if len(offered) == 1 else first_answer(frame) if len(offered) < 4 else {"end_game": True}

    worker.run_puzzle({"state": position, "solver": 0, "seed": 1}, answer)
    assert len(set(offered[0])) == 1 and any(len(set(labels)) == 2 for labels in offered[1:]), offered
    assert Search(worker, position, 0, max_seconds=60).solve()


def test_a_win_against_nobody_is_a_win_however_often_it_is_looked_at(worker, tmp_path):
    """A game that ran into a position known already was counted as no win, so of several answers that end up in one place
    only the first was called a trap (2026-12-25)."""
    from fcsim.forge.puzzles.search import Unopposed

    position = position_of(tmp_path, {"battlefield": ["Mountain", "Mountain"], "hand": ["Shock"]}, {"life": 2})
    search = Unopposed(worker, position, 0, max_runs=200)
    assert [search.wins_after((), 24) for _ in range(3)] == [True] * 3


def test_a_line_is_taken_up_again_where_the_opponent_breaks_into_it(worker, tmp_path):
    """They can Shock themselves or me at any of a dozen moments and it changes little, but the search began anew after each: 2,800
    games did not settle this. With the design's line gone on with it takes under two hundred positions (2026-12-24)."""
    from fcsim.forge.puzzles.position import read_designs
    from fcsim.forge.puzzles.prove import proved

    line = ["Activate City of Brass", "Activate Mountain", "Activate Ancient Tomb", "then Cast Char", "me", "then Activate Island", "Activate Shivan Reef: {T}: Add {C}",
            "then Cast Donate", "opponent", "Transcendence", "then Cast Swords", "Barbtooth", "then Activate Prodigal", "opponent"]
    design = {"name": "life", "idea": "", "loose": True, "tap_by_hand": True, "play": line,
              "me": {"life": -3, "battlefield": ["Transcendence", "Ancient Tomb", "Shivan Reef", "City of Brass", "Plains", "Mountain", "Island", "Prodigal Pyromancer"], "hand": ["Donate", "Swords to Plowshares", "Char"], "library": ["Island"]},
              "them": {"life": 15, "battlefield": ["Barbtooth Wurm", "Hill Giant", "Mountain"], "hand": ["Shock"]}}
    (tmp_path / "it.json").write_text(json.dumps([design]), encoding="utf-8")
    search, why = proved(worker, read_designs(tmp_path / "it.json")[0], 60)
    assert search and len(search.tree.nodes) < 1000, why


def test_a_creature_turned_face_down_in_plain_view_keeps_its_name(worker, tmp_path):
    """After Ixidron every creature was " 2/2", one's own too, and to the search any two of them were the same (2026-12-24)."""
    lands = ["Island"] * 4 + ["Mountain"] * 4
    position = position_of(tmp_path, {"battlefield": ["Skirk Marauder", "Battering Craghorn", *lands], "hand": ["Ixidron"]}, {"life": 20, "battlefield": ["Exalted Angel", "Giant Spider"]})
    asked = []

    def answer(frame):
        labels = [o["label"] for o in frame.get("options") or []]
        asked.append((frame, labels))
        cast = next((i for i, label in enumerate(labels) if label.startswith("Cast Ixidron")), None)
        return {"end_game": True} if frame["decision"] == "declare_attackers" else {"choices": [cast]} if cast is not None else first_answer(frame)

    worker.run_puzzle({"state": position, "solver": 0, "seed": 1}, answer)
    assert any("Activate Skirk Marauder (face down): Morph {2}{R}" in label for _, labels in asked for label in labels), asked[-1][1]
    attack = json.dumps(asked[-1][0])
    assert all(f"{name} (face down) 2/2" in attack for name in ("Skirk Marauder", "Battering Craghorn")), attack[:1500]


def test_a_line_that_is_refuted_gives_way_to_the_other_plays(worker, tmp_path):
    """The line trades with the Hero after blocks, but it need not block, and whoever bands divides the trampling damage. Shock
    first is a win, known to be one, and was passed over for a line known to be none (2026-12-24)."""
    from fcsim.forge.puzzles.position import read_designs
    from fcsim.forge.puzzles.prove import proved

    design = {"name": "bands", "idea": "", "loose": True, "play": ["Colossal Dreadmaw 6/6: Attack", "after blocks Cast Shock", "Benalish Hero"],
              "me": {"life": 4, "battlefield": ["Colossal Dreadmaw", "Mountain", "Forest"], "hand": ["Shock"], "library": ["Forest"]},
              "them": {"life": 5, "battlefield": ["Benalish Hero"], "hand": []}}
    path = tmp_path / "design.json"
    path.write_text(json.dumps([design]))
    search, why = proved(worker, read_designs(path)[0], 60)
    assert search, why


def test_a_strategy_is_followed_again_on_a_board_that_has_changed(worker, tmp_path):
    """A stored strategy was only a hint which words to try, and a proof of a hundred positions was not found again in half a
    minute (2026-12-24). It is followed now, also where the opponent has been given a card it knows nothing of."""
    from fcsim.forge.puzzles.book import Along
    from fcsim.forge.puzzles.script import Line
    from fcsim.forge.puzzles.search import Search

    swans = {"battlefield": ["Coat of Arms", "Mutavault", "Horned Turtle", "Yoked Ox", *["Island"] * 3, *["Plains"] * 4], "hand": ["Mirrorweave"], "life": 4, "library": ["Island"]}
    theirs = {"battlefield": ["Barbtooth Wurm", "Giant Spider"], "life": 10}
    line = {"play": ["Activate Mutavault: {1}", "then Cast Mirrorweave", "Mutavault", "then still a land. [Land", "then still a land. [Land", "Mutavault 4/4: Attack"]}
    position = position_of(tmp_path, swans, theirs)
    first = Search(worker, position, 0, max_seconds=60, lines=[lambda: Line(line, position["names"])])
    assert first.solve()
    for life in (10, 9):  # as it was, and changed
        again = Search(worker, position_of(tmp_path, swans, theirs | {"life": life}), 0, max_seconds=20, lines=[lambda: Along(first.book())])
        assert again.solve()
        assert again.runs <= first.runs + 5, (again.runs, first.runs)


def test_a_land_whose_ability_waits_on_the_stack_is_told_from_the_one_beside_it(worker, tmp_path):
    """Two Mutavaults, one of them about to come alive: to activate that one again does nothing, but both offers read alike, so
    a stored strategy took the wrong one and a player had to guess (2026-12-24)."""
    from fcsim.forge.puzzles.answers import answers
    from fcsim.forge.puzzles.search import Search

    offers: list[list[str]] = []

    def me(frame):
        lands = [i for i, o in enumerate(frame.get("options") or []) if "Mutavault" in o["label"]]
        if frame["decision"] == "choose_action" and lands:
            offers.append([frame["options"][i]["label"] for i in lands])
            if len(offers) == 1:
                return {"choices": [lands[0]]}
        return answers(frame, mine=True)[-1]

    position = position_of(tmp_path, {"battlefield": ["Mutavault", "Mutavault", "Island", "Island"]}, {"life": 20})
    Search(worker, position, 0).play(me, lambda frame: answers(frame, mine=False)[-1])
    assert len(offers[1]) == 2 and sum("its ability is on the stack" in label for label in offers[1]) == 1, offers[:2]


def test_a_worker_that_hangs_is_replaced(worker, tmp_path):
    """It was left at the game it hung on, and every later game waited for it until its own time was up (2026-12-24)."""
    import time

    from fcsim.forge.engine.worker import ForgeTimeoutError
    from fcsim.forge.puzzles.answers import answers
    from fcsim.forge.puzzles.search import Search

    position = position_of(tmp_path, {"battlefield": ["Bear Cub", "Mountain"], "hand": ["Shock"]}, {"life": 2})
    search = Search(worker, position, 0, max_seconds=60)
    search.play(lambda frame: answers(frame, mine=True)[-1], lambda frame: answers(frame, mine=False)[-1])
    stuck = worker.proc
    with pytest.raises(ForgeTimeoutError):
        worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "timeout_seconds": 20}, lambda frame: {"choices": [0]}, watchdog_seconds=0.000001)
    assert stuck.poll() is not None
    began = time.monotonic()
    assert search.solve() and time.monotonic() - began < 30


def test_an_opponent_who_may_do_only_so_much(worker, tmp_path):
    """Two attackers against two blockers win if only one may block: how many answers a wrong move takes to be beaten."""
    from fcsim.forge.puzzles.search import Search

    position = position_of(tmp_path, {"battlefield": ["Bear Cub", "Bear Cub"]}, {"life": 2, "battlefield": ["Horned Turtle", "Yoked Ox"]})
    for most, won in ((0, True), (1, True), (2, False), (None, False)):
        assert Search(worker, position, 0, max_seconds=60, doings=most).solve() is won, most


def test_an_opponent_may_tap_a_land_for_what_else_it_does(worker, tmp_path):
    """Hidetsugu's Second Rite kills at exactly 10 life, unless Adarkar Wastes brings its owner to 9 first. Lands were only
    tapped to pay for something, so that answer was never tried (2026-12-24)."""
    from fcsim.forge.puzzles.search import Search

    mine = {"battlefield": ["Mountain"] * 4, "hand": ["Hidetsugu's Second Rite"]}
    for land, won in (("Plains", True), ("Adarkar Wastes", False), ("City of Brass", False), ("Mana Confluence", False), ("Adarkar Wastes|Tapped", True)):
        assert Search(worker, position_of(tmp_path, mine, {"life": 10, "battlefield": [land]}), 0, max_seconds=60).solve() is won, land


def test_a_price_is_told_as_what_it_comes_to(worker, tmp_path):
    """Killing Wave asked to "Pay Y life" for the creatures one keeps (2026-12-24)."""
    from fcsim.forge.puzzles.script import rehearsed

    position = position_of(tmp_path, {"life": 9, "battlefield": ["Swamp"] * 3 + ["Hill Giant", "Horned Turtle"], "hand": ["Killing Wave"]}, {"battlefield": ["Yoked Ox"]})
    game = rehearsed(worker, {"position": position, "play": ["Cast Killing Wave", "2", "only Hill Giant + Horned Turtle", "Pay"]})
    assert any("Pay 4 life" in t for t in game.told) and not any("Y life" in t for t in game.told), game.told


def test_a_search_may_ask_to_be_told_the_board(worker, tmp_path):
    """A strategy found on paper goes by what is on the table; the search itself needs only the key of a position."""
    land = {"library": ["Forest"] * 4}
    position = position_of(tmp_path, {"life": 5, "battlefield": ["Grizzly Bears"], **land}, {"life": 4, "battlefield": ["Hill Giant"], **land})
    for told in (True, False):
        asked = []
        worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "lean": True, "with_board": told}, lambda f: asked.append(f) or {"end_game": True})
        assert ("board" in asked[0]) is told
        if told:
            mine, theirs = asked[0]["board"]["sides"]
            assert (mine["life"], mine["creatures"], theirs["life"], theirs["creatures"]) == (5, ["Grizzly Bears"], 4, ["Hill Giant"])


def test_what_is_forbidden_is_not_offered(worker, tmp_path):
    """Rule of Law let a second spell be cast, and Meddling Mage and Pithing Needle stopped nothing: the bridge asked whether
    a play could be made and not whether anything forbids it (2026-12-24)."""
    from fcsim.forge.puzzles.search import Search

    burn, pinger = {"battlefield": ["Mountain"] * 2, "hand": ["Shock", "Lava Spike"]}, {"battlefield": ["Prodigal Pyromancer"]}
    for mine, life, theirs, won in (
            (burn, 5, "Grizzly Bears", True), (burn, 5, "Rule of Law", False), (burn, 5, "Meddling Mage|NamedCard:Shock", False),
            (burn, 3, "Meddling Mage|NamedCard:Shock", True), (pinger, 1, "Grizzly Bears", True),
            (pinger, 1, "Pithing Needle|NamedCard:Prodigal Pyromancer", False), (pinger, 1, "Cursed Totem", False),
            # an even mana value can't be cast, and which one it is depends on X
            ({"battlefield": ["Mountain"] * 4, "hand": ["Blaze"]}, 2, "Void Winnower", True),
            ({"battlefield": ["Mountain"] * 4, "hand": ["Blaze"]}, 3, "Void Winnower", False),
            ({"battlefield": ["Mountain"] * 4, "hand": ["Blaze"]}, 3, "Gaddock Teeg", False)):
        assert Search(worker, position_of(tmp_path, mine, {"life": life, "battlefield": [theirs, "Horned Turtle"]}), 0, max_seconds=60).solve() is won, (theirs, life)


def test_a_planeswalkers_last_loyalty_is_the_players_to_spend(worker, tmp_path):
    """Forge's AI keeps a walker nothing threatens, and otherwise tosses a coin: the ability that costs all a planeswalker
    has was offered or not by chance, in real games too (2026-12-25)."""
    from fcsim.forge.puzzles.search import Search

    for loyalty, theirs, won in ((8, [], True), (8, ["Horned Turtle|Tapped"], True), (7, [], False)):
        mine = {"battlefield": [f"Chandra Nalaar|Counters:LOYALTY={loyalty}"]}
        assert Search(worker, position_of(tmp_path, mine, {"life": 10, "battlefield": theirs}), 0, max_seconds=60).solve() is won, (loyalty, theirs)


def test_a_card_in_an_opponents_graveyard_can_be_cast(worker, tmp_path):
    """Havengul Lich lets a player cast a creature card from any graveyard, and only the player's own was looked through (2026-12-25)."""
    from fcsim.forge.puzzles.search import Search

    for lands, won in (("Mountain", True), ("Island", False)):
        mine = {"battlefield": [lands] * 2 + ["Havengul Lich|Tapped"]}
        assert Search(worker, position_of(tmp_path, mine, {"life": 2, "graveyard": ["Goblin Guide"]}), 0, max_seconds=60).solve() is won, lands


def test_a_player_has_the_keywords_its_permanents_give_it(worker, tmp_path):
    """The command zone, where a player's own keywords are kept, was set up after the battlefield and wiped them (2026-12-25)."""
    from fcsim.forge.puzzles.search import Search

    for theirs, won in (("Grizzly Bears", True), ("Ivory Mask", False), ("Aegis of the Gods", False), ("Runed Halo|NamedCard:Lava Spike", False)):
        mine = {"battlefield": ["Mountain"], "hand": ["Lava Spike"]}
        assert Search(worker, position_of(tmp_path, mine, {"life": 3, "battlefield": [theirs]}), 0, max_seconds=60).solve() is won, theirs


def test_flash_that_depends_on_the_target_is_not_for_every_target(worker, tmp_path):
    """Timely Ward has flash if it targets a commander. It was offered at instant speed and then aimed at anything (2026-12-24)."""
    from fcsim.forge.puzzles.search import Search

    for hound, won in (("Isamaru, Hound of Konda", False), ("Isamaru, Hound of Konda|IsCommander", True)):
        mine = {"battlefield": ["Plains"] * 3 + [hound], "hand": ["Timely Ward"]}
        assert Search(worker, position_of(tmp_path, mine, {"life": 2, "battlefield": ["Mountain"], "hand": ["Shock"]}), 0, max_seconds=60).solve() is won, hound


def test_what_is_destroyed_together_is_destroyed_at_once(worker, tmp_path):
    """Umbra Mystic, taken with Control Magic, gives what is on its side umbra armor. As Day of Judgment destroyed Control
    Magic in its place, the Mystic went home and saved the opponent's Bears from the same sweep, and a printed solution lost
    (Perplexing Chimera 36, 2026-12-24)."""
    from fcsim.forge.puzzles.search import Search

    mine = {"battlefield": ["Plains"] * 4 + ["Goblin Piker|Id:1", "Holy Strength|AttachedTo:1", "Control Magic|AttachedTo:5"], "hand": ["Day of Judgment"]}
    for bears, won in (("Grizzly Bears|Id:3", True), ("Darksteel Myr|Id:3", False)):
        theirs = {"life": 2, "battlefield": [bears, "Holy Strength|AttachedTo:3", "Umbra Mystic|Id:5|Tapped"]}
        assert Search(worker, position_of(tmp_path, mine, theirs), 0, max_seconds=60).solve() is won, bears


def test_a_bestowed_card_on_a_creature_is_no_creature(worker, tmp_path):
    """Set up on a creature, Hypnotic Siren came in beside it as one more flier (Perplexing Chimera 39, 2026-12-24)."""
    from fcsim.forge.puzzles.search import Search

    # nor is the creature it took summoning sick, unless the board says so
    for life, giant, won in ((4, "Hill Giant|Id:3", True), (5, "Hill Giant|Id:3", False), (4, "Hill Giant|Id:3|SummonSick", False)):
        theirs = {"life": life, "battlefield": [giant, "Yoked Ox"]}
        assert Search(worker, position_of(tmp_path, {"battlefield": ["Hypnotic Siren|AttachedTo:3"]}, theirs), 0, max_seconds=60).solve() is won, (life, giant)


def test_a_storage_land_gives_what_it_stored(worker, tmp_path):
    """Calciform Pools' "Remove X storage counters" was never offered, so what it had stored was lost (2026-12-24)."""
    from fcsim.forge.puzzles.search import Search

    for stored, won in ((1, False), (3, True)):
        mine = {"battlefield": [f"Calciform Pools|Counters:STORAGE={stored}", "Island"], "hand": ["Psionic Blast"]}
        assert Search(worker, position_of(tmp_path, mine, {"life": 4}), 0, max_seconds=60).solve() is won, stored


def test_an_ability_without_a_tap_gives_mana_again_and_again(worker, tmp_path):
    """Workhorse's counters are a mana each. Forge's payer counts one, and the ability was not a play of its own (2026-12-24)."""
    from fcsim.forge.puzzles.search import Search

    for counters, won in ((1, False), (2, True)):
        mine = {"battlefield": [f"Workhorse|Counters:P1P1={counters}|SummonSick", "Island"], "hand": ["Psionic Blast"]}
        assert Search(worker, position_of(tmp_path, mine, {"life": 4}), 0, max_seconds=60).solve() is won, counters


def test_a_position_may_leave_more_than_one_turn(worker, tmp_path):
    """The opponent takes the turns in between. No one is told how many there are (2026-12-24)."""
    from fcsim.forge.puzzles.search import Search

    land = {"library": ["Forest"] * 4}
    bear = position_of(tmp_path, {"life": 5, "battlefield": ["Grizzly Bears"], **land}, {"life": 4, **land})
    walled = position_of(tmp_path, {"life": 5, "battlefield": ["Grizzly Bears"], **land}, {"life": 4, "battlefield": ["Forest"] * 2, "library": ["Grizzly Bears"] + ["Forest"] * 3})
    for position, turns, won in ((bear, 1, False), (bear, 2, True), (walled, 2, False)):  # it draws a creature that blocks
        assert Search(worker, position | {"turns": turns}, 0, max_seconds=60).solve() is won
    shown = []
    worker.run_puzzle({"state": bear | {"turns": 2}, "solver": 0, "seed": 1, "show_hands": True, "show_library": True},
                      lambda f: shown.append(f["state"]) or {"end_game": True})
    assert len(shown[0]["players"][1]["known_library"]) == 4 and not any(p.get("effects") for p in shown[0]["players"])


def test_whoever_controls_a_player_makes_its_decisions(worker, tmp_path):
    """Forge's AI made them, whatever the pilots: the player of a Mindslaver could not have its opponent burn itself (2026-12-24)."""
    from fcsim.forge.seat.prompt import format_decision_prompt

    position = position_of(tmp_path, {"life": 5, "battlefield": ["Mindslaver", "Plains", "Plains", "Plains", "Plains"], "hand": ["Healing Salve"], "library": ["Plains"] * 3},
                           {"life": 3, "battlefield": ["Mountain"], "hand": ["Lightning Bolt"], "library": ["Mountain"] * 3}) | {"turns": 2}
    them = position["names"][1]
    theirs, asked = [], []

    def answer(frame):
        if frame["seat"] == 1:
            theirs.append(frame["title"])
        if frame.get("acting_for"):
            asked.append(frame)
        labels = [o["label"] for o in frame["options"]]
        passes = next((i for i, o in enumerate(frame["options"]) if o.get("action") == "pass"), 0)
        target = frame["decision"] == "choose_targets"
        wanted = (them,) if target else ("Activate Mindslaver", "Cast Lightning Bolt") if frame["seat"] == 0 else ("nothing",)
        return {"choices": [next((i for i, label in enumerate(labels) if label.startswith(wanted)), passes)]}

    ended = worker.run_puzzle({"state": position, "solver": 0, "seed": 1}, answer)
    assert ended["won"] and ended["players"][them]["life"] == 0, ended["ended"]
    assert asked and all(f["seat_name"] == position["names"][0] and f["acting_for"] == f["state"]["viewer"] == them for f in asked)
    told = format_decision_prompt(asked[-1])
    assert told.startswith(f"YOU ARE {position['names'][0]}, AND YOU CONTROL {them}") and "In their hand, cards you know: Healing Salve" in told
    assert not any("your turn" in title for title in theirs)  # the player controlled has nothing to say in that turn


def test_the_pilot_says_which_creatures_convoke(worker, tmp_path):
    """Forge's AI tapped five lands for Scatter the Seeds beside six creatures, and the second spell had none left."""
    position = position_of(tmp_path, {"life": 5, "battlefield": ["Forest", "Forest", "Forest", "Forest", "Swamp", "Deathspore Thallid", "Elvish Visionary",
                                                                 "Llanowar Elves|SummonSick", "Squire", "Runeclaw Bear"], "hand": ["Scatter the Seeds"]},
                           {"life": 3, "battlefield": []})
    asked, after = [], []

    def cast(creatures: tuple[str, ...]):
        asked.clear(), after.clear()

        def answer(frame):
            labels = [o["label"] for o in frame["options"]]
            if frame["title"].startswith("Convoke"):
                asked.append(labels)
                return {"choices": [i for i, label in enumerate(labels) if label.startswith(creatures)]}
            if asked and frame["seat"] == 0:
                after.append(next(p for p in frame["state"]["players"] if p["name"] == frame["state"]["viewer"]))
                return {"end_game": True}
            passes = next((i for i, o in enumerate(frame["options"]) if o.get("action") == "pass"), 0)
            return {"choices": [next((i for i, label in enumerate(labels) if label.startswith("Cast Scatter")), passes)]}

        worker.run_puzzle({"state": position, "solver": 0, "seed": 1}, answer)
        assert len(asked) == 1  # once, as it is paid for
        return sorted(c["name"] for c in after[0]["battlefield"] if c.get("tapped"))

    five = ("Deathspore Thallid", "Elvish Visionary", "Llanowar Elves", "Squire", "Runeclaw Bear")
    assert cast(five) == sorted(five)  # {3}{G}{G}: two of the three green ones pay {G}
    assert cast(("Squire",)) == ["Forest"] * 4 + ["Squire"]


@pytest.mark.parametrize("mine, theirs, play, title, wanted, after", [
    # Murk Strider: the AI put the largest card into the graveyard
    ({"battlefield": ["Island"] * 4, "hand": ["Murk Strider", "Ornithopter"]}, {"battlefield": ["Grizzly Bears"], "exile": ["Colossal Dreadmaw", "Fiery Temper"]},
     "Cast Murk Strider", "Put into the graveyard 1", "Fiery Temper", lambda me, them: them["graveyard"] == ["Fiery Temper"]),
    # Power Conduit: the AI said which counter
    ({"battlefield": ["Power Conduit", "Pentad Prism|Counters:CHARGE=2", "Everflowing Chalice|Counters:CHARGE=1"], "hand": []}, {"battlefield": []},
     "Activate Power Conduit", "Remove 1 counter(s)", "Charge counter of Everflowing Chalice", lambda me, them: "Everflowing Chalice" not in str([c for c in me["battlefield"] if c.get("counters")])),
    # Dream Halls: the AI said which card of the spell's color
    ({"battlefield": ["Dream Halls"], "hand": ["Doran, the Siege Tower", "Wheel of Sun and Moon", "Restock"], "graveyard": ["Shock", "Lava Spike"]}, {"battlefield": []},
     "Cast Restock", "Discard 1", "Wheel of Sun and Moon", lambda me, them: "Wheel of Sun and Moon" in me["graveyard"]),
    # Sphinx of the Chimes: the AI never paid it
    ({"battlefield": ["Sphinx of the Chimes"], "hand": ["Opt", "Shock", "Shock", "Negate", "Negate"]}, {"battlefield": []},
     "Activate Sphinx of the Chimes", "Discard 2 with the same name", "Negate", lambda me, them: me["graveyard"] == ["Negate", "Negate"]),
    # a Vehicle: the AI said who crews, and took the creature that gives mana
    ({"battlefield": ["Smuggler's Copter", "Hill Giant", "Llanowar Elves"], "hand": []}, {"battlefield": []},
     "Activate Smuggler's Copter: Crew", "Tap creatures to pay", "Hill Giant", lambda me, them: [c["name"] for c in me["battlefield"] if c.get("tapped")] == ["Hill Giant"]),
])
def test_what_a_cost_takes_is_the_pilots_to_say(worker, tmp_path, mine, theirs, play, title, wanted, after):
    position = position_of(tmp_path, {"life": 5} | mine, {"life": 5} | theirs)
    asked, states = [], []

    def answer(frame):
        states.append(frame["state"])
        labels = [o["label"] for o in frame["options"]]
        passes = next((i for i, o in enumerate(frame["options"]) if o.get("action") == "pass"), 0)
        if frame["title"].startswith(title):
            asked.append(labels)
            return {"choices": [next(i for i, label in enumerate(labels) if label.startswith(wanted))]}
        if asked and frame["decision"] == "choose_action" and not frame["state"]["stack"]:
            return {"end_game": True}
        return {"choices": [next((i for i, label in enumerate(labels) if label.startswith((play, "Yes")) and not asked), passes)]}

    worker.run_puzzle({"state": position, "solver": 0, "seed": 1}, answer)
    me, them = (next(p for p in states[-1]["players"] if p["name"] == name) for name in position["names"])
    assert asked and after(me, them), (asked, them["graveyard"], [f["name"] for f in me["battlefield"] if f.get("counters")])


def test_who_crews_is_enough_of_them_and_no_one_for_nothing():
    from fcsim.forge.puzzles.answers import answers
    from fcsim.forge.seat.frames import check_answer

    names = {"Hill Giant": 3, "Grizzly Bears": 2, "Bear Cub": 2, "Llanowar Elves": 1}
    frame = {"decision": "choose_cards", "title": "Tap creatures to pay", "min": 1, "max": 4, "least": 4, "options": [{"label": n, "worth": w} for n, w in names.items()]}
    ways = sorted(sorted(way["choices"]) for way in answers(frame, mine=False))
    assert ways == [[0, 1], [0, 1, 2, 3], [0, 2], [0, 3], [1, 2]]
    assert check_answer(frame, {"choices": [1, 3], "why": ""}) == "the options chosen add up to 3 where 4 or more is needed"
    assert check_answer(frame, {"choices": [1, 2, 3], "why": ""}) is None and check_answer(frame, first_answer(frame)) is None


def test_a_puzzle_in_which_the_bridge_broke_down_is_not_won(monkeypatch):
    """Forge's AI answers where the bridge throws something. In a proof that was a defence nobody tried, and it counted as beaten (2026-12-25)."""
    from fcsim.forge.engine.worker import ForgeWorker

    def game(*reasons: str) -> dict:
        monkeypatch.setattr(ForgeWorker, "_converse", lambda *_, **__: {"won": True, "ended": "won", "fallback_reasons": dict.fromkeys(reasons, 1)})
        return worker.run_puzzle({}, first_answer)

    worker = ForgeWorker.__new__(ForgeWorker)
    monkeypatch.setattr(ForgeWorker, "start", lambda _: None)
    monkeypatch.setattr(ForgeWorker, "_send", lambda *_: None)
    assert game()["won"] and game("You: bridge: declare_blockers: a creature blocks twice")["won"]
    broken = game("You: cost: Forge's AI chooses the cards tapped", "You: bridge: declareBlockers: java.lang.NullPointerException: because it is null")
    assert not broken["won"] and "NullPointerException" in broken["error"]


def test_a_long_turn_goes_on_as_long_as_it_gets_somewhere(worker, tmp_path):
    """Any turn ended at its 40th play: Dream Halls' 43 spells could not be cast (Star City Games 48, 2026-12-25)."""
    plays: list[str] = []

    def always(word: str):
        def me(frame: dict) -> dict:
            assert len(plays) < 200, "it never ends"
            at = next((i for i, o in enumerate(frame["options"]) if word in o["label"]), None) if frame["decision"] == "choose_action" else None
            plays.extend([word] if at is not None else [])
            return first_answer(frame) if at is None else {"choices": [at]}
        return me

    play(worker, position_of(tmp_path, {"battlefield": [], "hand": ["Memnite"] * 44}, {}), 0, always("Cast Memnite"), first_answer, seed=1)
    assert len(plays) == 44
    plays.clear()
    there_and_back = {"battlefield": ["Lightning Greaves", "Grizzly Bears", "Hill Giant"]}
    play(worker, position_of(tmp_path, there_and_back, {}), 0, always("Activate Lightning Greaves"), first_answer, seed=1)
    assert 40 <= len(plays) < 100


def test_two_face_down_creatures_are_two_targets(worker, tmp_path):
    """Whoever aims at one of them cannot tell which it is; the search took them for one target, always the first (2026-12-24)."""
    position = position_of(tmp_path, {"life": 5, "battlefield": ["Mountain"], "hand": ["Shock"]},
                           {"life": 5, "battlefield": ["Slipstream Serpent|FaceDown", "Coral Trickster|FaceDown"]})
    asked = []

    def answer(frame):
        labels = [o["label"] for o in frame["options"]]
        if frame["decision"] == "choose_targets":
            asked.append(labels)
            return {"end_game": True}
        return {"choices": [next((i for i, label in enumerate(labels) if label.startswith("Cast Shock")), 0)]}

    worker.run_puzzle({"state": position, "solver": 0, "seed": 1}, answer)
    down = [label for label in asked[0] if "face-down" in label]
    assert len(down) == 2 and len(set(down)) == 2 and not any("Serpent" in label or "Trickster" in label for label in down), asked


def test_a_block_that_is_not_allowed_is_no_defence(worker, tmp_path):
    """The opponent was asked again up to three times, and each answer was followed to its end."""
    position = position_of(tmp_path, {"life": 5, "battlefield": ["Boggart Brute"]}, {"life": 3, "battlefield": ["Squire", "Runeclaw Bear"]})
    frames = []

    def answer(frame):
        frames.append(frame)
        if frame["decision"] == "declare_attackers":
            return {"choices": [next(i for i, o in enumerate(frame["options"]) if o["label"].startswith("Attack"))]}
        if frame["decision"] == "declare_blockers":
            blocks = [next(i for i, o in enumerate(frame["options"]) if o["group"] == g["group"] and o["label"].startswith("Block") == (g["group"] == 0)) for g in frame["groups"]]
            return {"end_game": True} if frame.get("undone") else {"choices": blocks}  # one blocker, against menace
        return {"choices": [next((i for i, o in enumerate(frame["options"]) if o.get("action") == "pass"), 0)]}

    worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "lean": True}, answer)
    assert [f.get("undone", False) for f in frames if f["decision"] == "declare_blockers"] == [False, True]


def test_a_puzzle_can_begin_with_a_spell_of_the_opponents_on_the_stack(worker, tmp_path):
    """"It is his turn, and he has just cast Lava Axe": the first question is what to do about it, and it is their turn that
    has to be survived, or the solver's own next turn that has to win (2026-12-24)."""
    from fcsim.forge.puzzles.position import read_designs

    design = {"name": "it", "idea": "", "turn": "theirs", "phase": "MAIN2", "opening": ["Cast Lava Axe", "me"],
              "me": {"life": 5, "battlefield": ["Island", "Island", "Grizzly Bears"], "hand": ["Counterspell"]},
              "them": {"life": 2, "battlefield": ["Mountain"] * 5, "hand": ["Lava Axe"]}}

    def played(design, want):
        (tmp_path / "it.json").write_text(json.dumps([design]), encoding="utf-8")
        asked = []

        def answer(frame):
            asked.append((frame["seat"], frame["state"]["phase"], str(frame["state"]["stack"])))
            for part in want:
                for i, o in enumerate(frame["options"]):
                    if part in o["label"]:
                        return {"choices": [i]}
            return {"choices": [next((i for i, o in enumerate(frame["options"]) if o.get("action") == "pass"), 0)]}

        return worker.run_puzzle({"state": read_designs(tmp_path / "it.json")[0]["position"], "solver": 0, "seed": 1}, answer), asked

    res, asked = played(design | {"goal": "survive"}, ["Counterspell"])
    assert res["won"] and asked[0][0] == 0 and asked[0][1] == "MAIN2" and "Lava Axe" in asked[0][2], (res, asked)
    assert not played(design | {"goal": "survive"}, [])[0]["won"]
    assert played(design, ["Counterspell", "Attack"])[0]["won"]  # the solver's next turn is still to come
    res, _ = played(design | {"opening": ["Cast Fireblast"]}, [])
    assert not res["won"] and "Cast Lava Axe" in res["error"]


def test_a_puzzle_can_begin_with_an_ability_on_the_stack(worker, tmp_path):
    """The second ability of Grimoire of the Dead, whose cost is long paid: named by its place on the card, and the first one is
    another ability (2026-12-25: a puzzle was proved with the wrong one on the stack)."""
    asked = []

    def answer(frame):
        asked.append((frame["seat"], str(frame["state"]["stack"])))
        return {"end_game": True}

    for n in (1, 2):
        position = position_of(tmp_path, {"life": 5, "battlefield": ["Island"], "hand": ["Opt"]},
                               {"life": 2, "graveyard": ["Grimoire of the Dead", "Grizzly Bears"], "stack": [f"Grimoire of the Dead:{n}"]}, turn="theirs")
        worker.run_puzzle({"state": position, "solver": 0, "seed": 1}, answer)
    (_, study), (seat, dead) = asked
    assert "study counter" in study and "all creature cards" not in study
    assert seat == 0 and "Put all creature cards in all graveyards onto the battlefield" in dead


def test_torgaar_is_cast_for_its_sacrifices_and_halves_twenty(worker, tmp_path):
    """It costs {2} less for each creature sacrificed, which was asked for only once {6}{B}{B} could be paid; and "half their
    starting life total" was 20 of Commander's 40, in a puzzle published for a game that starts at 20 (PS_GRN9, 2026-12-25)."""
    from fcsim.forge.seat.prompt import format_state

    seen, numbers = [], []

    def answer(frame):
        words = [str(o["label"]) for o in frame.get("options", ())]
        seen.append(frame)
        if "number_min" in frame or frame["decision"] == "choose_number":
            numbers.append((frame.get("number_min"), words))
            return {"number": 3, "why": ""} if "number_min" in frame else {"choices": [next(i for i, w in enumerate(words) if w.split()[0] == "3")], "why": ""}
        if any(p["life"] == 10 for p in frame["state"]["players"]):
            return {"end_game": True}
        wanted = [i for i, w in enumerate(words) if "Torgaar" in w and frame["decision"] == "choose_action" or w.startswith(names[1])]
        return {"choices": wanted[:1]} if wanted else first_answer(frame)

    position = position_of(tmp_path, {"life": 5, "battlefield": ["Swamp", "Swamp", *["Grizzly Bears"] * 4], "hand": ["Torgaar, Famine Incarnate"]}, {"life": 15})
    names = position["names"]
    worker.run_puzzle({"state": position, "solver": 0, "seed": 1}, answer)
    assert "starting life total was 20" in format_state(seen[0]["state"])
    assert numbers and "2" not in {w.split()[0] for w in numbers[0][1]} and numbers[0][0] in (None, 3)
    assert [p["life"] for p in seen[-1]["state"]["players"]] == [5, 10]
    usual = position_of(tmp_path, {"life": 5, "battlefield": ["Swamp"]}, {"life": 15})
    assert "starting_life" not in usual


def test_a_creature_is_cast_face_down_with_nothing_else_to_play(worker, tmp_path):
    """The game broke off: whether to tap lands in answer was asked of a spell that has no effect to look up (PS_TSR1, 2026-12-25)."""
    position = position_of(tmp_path, {"battlefield": ["Forest"] * 3, "hand": ["Thelonite Hermit"]}, {"life": 20, "battlefield": ["Ornithopter"]})
    cast = []

    def answer(frame):
        hit = [i for i, o in enumerate(frame["options"]) if o["label"] == "Cast Thelonite Hermit {3}"]
        cast.extend(hit)
        return {"choices": hit[:1]} if hit else first_answer(frame)

    res = worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "tap_by_hand": True}, answer)
    assert cast and not res.get("error"), res.get("error")


@pytest.mark.parametrize(("lands", "hand", "theirs", "modes"), [
    (["Mountain"], "Red Elemental Blast", ["Grizzly Bears"], None),  # nothing blue in sight
    (["Mountain"], "Red Elemental Blast", ["Grizzly Bears", "Air Elemental"], []),  # one mode has a target: no question
    (["Forest"], "Tifa's Limit Break", ["Grizzly Bears"], []),  # {0} more is all that a Forest can pay
    (["Forest"] * 4, "Tifa's Limit Break", ["Grizzly Bears"], [(1, 1, 2)]),
    (["Mountain"], "Borrowed Hostility", ["Grizzly Bears"], [(1, 1, 2)]),  # one of the two: escalate {3}
    (["Mountain"] * 4, "Borrowed Hostility", ["Grizzly Bears"], [(1, 2, 2)]),
])
def test_only_modes_that_can_be_chosen_and_paid_for_are_offered(worker, tmp_path, lands, hand, theirs, modes):
    """All were, and the cast was taken back without a word when one was too dear or had no target (2026-12-25)."""
    position = position_of(tmp_path, {"battlefield": [*lands, "Bear Cub"], "hand": [hand]}, {"life": 20, "battlefield": theirs})
    offered, asked = [], []

    def answer(frame):
        words = [str(o["label"]) for o in frame["options"]]
        if frame["decision"] == "choose_modes":
            asked.append((frame["min"], frame["max"], len(words)))
        hit = [i for i, w in enumerate(words) if w.startswith("Cast")]
        offered.extend(hit)
        return {"choices": hit[:1]} if hit else first_answer(frame)

    res = worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "lean": True}, lambda f: answer(f) if not f.get("undone") else pytest.fail("taken back"))
    assert not res.get("error"), res["error"]
    assert (asked if offered else None) == modes


def test_what_a_spell_needs_as_it_is_cast_can_be_sacrificed_to_pay_for_it(worker, tmp_path):
    """A legendary sorcery needs a legendary creature as it is cast, and mana abilities are activated after that (CR 601.2g):
    Squee can pay for Jaya's Immolating Inferno. One could only sacrifice before (PS_DOM6, 2026-12-25)."""
    from fcsim.forge.puzzles.search import Search

    mine = {"battlefield": ["Mountain", "Mountain", "Skirk Prospector|SummonSick", "Squee, the Immortal|SummonSick"], "hand": ["Jaya's Immolating Inferno"]}
    assert Search(worker, position_of(tmp_path, mine, {"life": 2}), 0, max_seconds=30).solve()
    assert Search(worker, position_of(tmp_path, mine, {"life": 3}), 0, max_seconds=30).solve() is False

    def offers(hand: str) -> list[str]:
        seen = []
        ironworks = {"battlefield": ["Krark-Clan Ironworks", "Ornithopter", "Memnite"], "hand": [hand]}
        worker.run_puzzle({"state": position_of(tmp_path, ironworks, {"life": 20}), "solver": 0, "seed": 1},
                          lambda f: seen.extend(o["label"] for o in f["options"]) or {"end_game": True})
        return [w for w in seen if w.startswith("Cast")]

    assert offers("Frogmite") == ["Cast Frogmite {4}"]  # {1}, as affinity counts three artifacts
    assert offers("Goblin Piker") == offers("Ornithopter of Paradise") == []  # as well with the mana floating


@pytest.mark.parametrize(("mine", "graveyard", "play"), [
    (["Llanowar Elves"], [], "Cast Giant Growth {G}"),  # with the mana of its own target
    (["Bramblesnap", "Forest"], [], "Activate Bramblesnap"),  # which taps itself
    (["Swamp", "Forest"], ["Bog Imp", "Plague Rats", "Grizzly Bears", "Dark Ritual"], "Cast Spinning Darkness with"),  # the top three black cards
])
def test_a_cost_is_paid_in_a_way_that_forges_ai_would_not(worker, tmp_path, mine, graveyard, play):
    """The AI does not tap what it aims at or wants to keep, and never exiles from the top of the graveyard: these were
    offered, and taken back without a word (2026-12-25)."""
    position = position_of(tmp_path, {"life": 20, "battlefield": mine, "hand": ["Giant Growth", "Spinning Darkness"], "graveyard": graveyard}, {"life": 20, "battlefield": ["Centaur Courser"]})
    made, after = [], []

    def answer(frame):
        words = [str(o["label"]) for o in frame["options"]]
        if made:
            after.append(bool(frame.get("undone")))
        hit = [i for i, w in enumerate(words) if w.startswith(play)] if not made else []
        made.extend(hit)
        return {"choices": hit[:1]} if hit else first_answer(frame)

    worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "lean": True}, answer)
    assert after and not any(after)


def test_a_land_that_can_be_animated_only_with_its_own_mana_is_said_to_be_tapped_for_it(worker, tmp_path):
    seen = {}
    for lands in (3, 4):
        position = position_of(tmp_path, {"life": 20, "battlefield": ["Needle Spires", "Mountain", "Plains", "Forest"][:lands] + ["Forest"], "hand": []}, {"life": 20, "battlefield": []})

        def answer(frame, lands=lands):
            seen.setdefault(lands, [str(o["label"]) for o in frame["options"] if "Needle Spires" in str(o["label"])])
            return first_answer(frame)

        worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "lean": True}, answer)
    assert ["tapping it for the mana" in label for lands in (3, 4) for label in seen[lands]] == [True, False], seen


def test_damage_is_divided_among_blockers_in_one_order_however_they_were_declared(worker, tmp_path):
    asked = []
    for names in (["Windreader Sphinx", "Ripjaw Raptor", "Dream Eater"], ["Dream Eater", "Ripjaw Raptor", "Windreader Sphinx"]):
        position = position_of(tmp_path, {"life": 20, "battlefield": ["Ochran Assassin"]}, {"life": 20, "battlefield": names})
        asked.append([])

        def answer(frame):
            if "to divide among" in frame["title"]:
                asked[-1].append(frame["title"].partition("How much to ")[2].partition(" (")[0])
            if frame["decision"] == "declare_attackers":
                return {"choices": [next(i for i, o in enumerate(frame["options"]) if str(o["label"]).startswith("Attack"))]}
            return first_answer(frame)

        worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "lean": True}, answer)
    assert asked[0] and asked[0] == asked[1] == sorted(asked[0]), asked


def test_mana_that_costs_more_than_a_tap_can_be_made_by_hand(worker, tmp_path):
    """Oasis Ritualist, exerted for two mana, was left to Forge's payer (PS_M199, 2026-12-25)."""
    position = position_of(tmp_path, {"life": 20, "battlefield": ["Oasis Ritualist", "Forest"], "hand": ["Giant Growth"]}, {"life": 20, "battlefield": []})
    seen = []

    def answer(frame):
        seen.extend(str(o["label"]) for o in frame["options"])
        return first_answer(frame)

    worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "lean": True, "tap_by_hand": True}, answer)
    assert any("Exert" in label for label in seen), seen


@pytest.mark.parametrize(("phase", "offered"), [("MAIN1", False), ("COMBAT_DECLARE_ATTACKERS", True)])
def test_a_spell_whose_later_part_has_no_target_is_not_offered(worker, tmp_path, phase, offered):
    """Judge Unworthy scries, and then damages an attacking or blocking creature: it was offered in the main phase (2026-12-25)."""
    position = position_of(tmp_path, {"battlefield": ["Plains", "Plains", "Bear Cub|Attacking|Tapped"], "hand": ["Judge Unworthy"]}, {"life": 20}, phase)
    seen = []

    def answer(frame):
        seen.extend(o["label"] for o in frame["options"])
        return {"end_game": True}

    worker.run_puzzle({"state": position, "solver": 0, "seed": 1}, answer)
    assert ("Cast Judge Unworthy {1}{W}" in seen) == offered, seen


@pytest.mark.parametrize(("lands", "card", "most"), [(["Island"] * 7, "Sicarian Infiltrator", 2), (["Island"] * 4, "Sicarian Infiltrator", None),
                                                     (["Island"], "Memory Sluice", 1), (["Island"] * 5 + ["Swamp"], "Voyager Drake", 2)])
def test_a_repeated_cost_is_counted_with_the_spells_own(worker, tmp_path, lands, card, most):
    """Squad {2} was offered three times with seven lands, the {2}{U} of the spell itself forgotten (2026-12-25)."""
    position = position_of(tmp_path, {"battlefield": [*lands, "Coral Merfolk", "Merfolk of the Pearl Trident"], "hand": [card]}, {"life": 20, "battlefield": ["Ornithopter"]})
    asked = []

    def answer(frame):
        words = [str(o["label"]) for o in frame["options"]]
        if str(frame.get("title")).startswith("How many times"):
            asked.append(int(words[-1]))
            return {"choices": [len(words) - 1]}
        assert not frame.get("undone")
        hit = [i for i, w in enumerate(words) if w.startswith("Cast")]
        return {"choices": hit[:1]} if hit else first_answer(frame)

    worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "lean": True}, answer)
    assert asked == ([] if most is None else [most])


@pytest.mark.parametrize(("lands", "offered"), [(["Island"], False), (["Island"] * 2, True)])
def test_an_x_that_cannot_be_zero_is_paid_for_or_not_offered(worker, tmp_path, lands, offered):
    """Gogo's {X}{X}, {T} was offered with one land, for an X of 1 (2026-12-25)."""
    position = position_of(tmp_path, {"battlefield": [*lands, "Gogo, Master of Mimicry", "Arcanis the Omnipotent"]}, {"life": 20, "battlefield": ["Ornithopter"]})
    seen = []

    def answer(frame):
        words = [str(o["label"]) for o in frame["options"]]
        if seen:
            return {"end_game": True}
        if frame.get("stack_size"):
            seen.append(any(w.startswith("Activate Gogo") for w in words))
        hit = [i for i, w in enumerate(words) if w.startswith("Activate Arcanis the Omnipotent: {T}")]
        return {"choices": hit[:1]} if hit else first_answer(frame)

    worker.run_puzzle({"state": position, "solver": 0, "seed": 1}, answer)
    assert (True in seen) == offered, seen


def test_x_is_chosen_before_the_card_whose_mana_value_it_is(worker, tmp_path):
    """Nahiri's Sacrifice divides X damage, X the mana value of what is sacrificed. Nobody was asked for X, so there was
    nothing to divide and the cast was undone without a word (2026-12-25)."""
    position = position_of(tmp_path, {"battlefield": ["Mountain", "Mountain", "Hill Giant", "Craw Wurm", "Grizzly Bears", "Bear Cub"], "hand": ["Nahiri's Sacrifice"]},
                           {"life": 20, "battlefield": ["Centaur Courser", "Ornithopter"]})
    asked, wanted = [], ["Cast Nahiri's Sacrifice", "2", "Centaur Courser", "Bear Cub"]

    def answer(frame):
        words = [str(o["label"]) for o in frame["options"]]
        if frame["source"] == "Nahiri's Sacrifice":
            asked.append((frame["title"].split(":")[0], words))
        hit = [i for i, w in enumerate(words) if wanted and w.startswith(wanted[0])]
        if hit:
            wanted.pop(0)
            return {"choices": hit[:1]}
        return first_answer(frame) if wanted else {"end_game": True}

    worker.run_puzzle({"state": position, "solver": 0, "seed": 1}, answer)
    assert not wanted, (wanted, asked)
    assert asked[0] == ("Choose X", ["2", "4", "6"]), asked
    assert [len(words) for title, words in asked if title.startswith("Sacrifice")] == [2], asked


def test_what_mana_may_be_spent_as_is_asked_of_this_payment(worker, tmp_path):
    """Agatha's Soul Cauldron lets mana of any color pay for abilities of creatures only. Whether the pilot was asked what of
    the floating mana pays was decided by what the payment before had allowed (2026-12-25)."""
    position = position_of(tmp_path, {"battlefield": ["Agatha's Soul Cauldron", "Fauna Shaman", "Forest", "Swamp", "Forest", "Swamp"],
                                      "hand": ["Llanowar Elves", "Grizzly Bears", "Hill Giant"], "library": ["Ornithopter"] * 3},
                           {"life": 20, "battlefield": []})

    forest, swamp, shaman, elves = "Activate Forest", "Activate Swamp", "Activate Fauna Shaman", "Cast Llanowar Elves"

    def asked(order: list[str]) -> list[str]:
        seen, todo = [], list(order)

        def answer(frame):
            words = [str(o["label"]) for o in frame["options"]]
            if any("keep {" in w for w in words):
                seen.append(frame["source"])
                return {"choices": [next((i for i, w in enumerate(words) if "keep {G}" in w), 0)]}
            hit = [i for i, w in enumerate(words) if todo and w.startswith(todo[0])]
            if hit and frame["decision"] != "choose_cards":
                todo.pop(0)
                return {"choices": hit[:1]}
            discard = [i for i, w in enumerate(words) if w.startswith("Hill Giant")]
            if discard:
                return {"choices": discard}
            return first_answer(frame) if todo or frame["decision"] == "choose_cards" else {"end_game": True}

        res = worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "tap_by_hand": True}, answer)
        assert not todo and not res.get("error"), (todo, res)
        return seen

    assert asked([forest, swamp, shaman]) == ["Fauna Shaman"], "either colour pays for a creature's ability"
    assert asked([forest, swamp, elves]) == [], "only green pays for a spell"
    assert asked([forest, swamp, shaman, swamp, elves]) == ["Fauna Shaman"], "the last payment decides nothing"
    assert asked([forest, swamp, elves, forest, shaman]) == ["Fauna Shaman"], "nor the other way round"


def test_a_choice_of_all_there_is_is_made(worker, tmp_path):
    """"Choose both": with as many modes as have to be chosen Forge's AI was asked, which chose none, and Go Nuts! with
    teamwork resolved without a word (2026-12-25)."""
    asked = []

    def answer(frame):
        words = [str(o["label"]) for o in frame["options"]]
        asked.append((frame["decision"], frame["source"]))
        if frame["decision"] == "declare_attackers":
            return {"end_game": True}
        wanted = [i for i, w in enumerate(words) if w.startswith(("Cast Go Nuts! with Teamwork", "Hill Giant", "Grizzly Bears", "Ornithopter"))]
        return {"choices": wanted[:1]} if wanted else first_answer(frame)

    res = worker.run_puzzle({"state": position_of(tmp_path, {"life": 5, "battlefield": ["Forest", "Hill Giant", "Grizzly Bears"], "hand": ["Go Nuts!"]},
                                                  {"life": 3, "battlefield": ["Ornithopter"]}), "solver": 0, "seed": 1}, answer)
    assert [d for d, source in asked if source == "Go Nuts!"].count("choose_targets") >= 2, (asked, res.get("error"))


def test_a_copy_that_kept_an_ability_is_not_the_creature_it_copies(worker, tmp_path):
    """Protean Thaumaturge as a second Canopy Stalker, "except it has this ability": both were one target, "2 copies", and the
    spell went to the wrong one (PS_M211, 2026-12-25)."""
    aimed, seen = [], []

    def answer(frame):
        words = [str(o["label"]) for o in frame["options"]]
        if frame["source"] == "Giant Growth":
            aimed.extend(words)
            seen.extend(b for b in frame["state"]["players"][0]["battlefield"] if b["name"] == "Grizzly Bears")
            return {"end_game": True}
        wanted = next((i for i, w in enumerate(words) if w.startswith(("Cast Fecundity", "Grizzly Bears", "Yes"))), None)
        if wanted is None:
            wanted = next((i for i, w in enumerate(words) if w.startswith("Cast Giant Growth") and not frame["state"]["stack"]), None)
        return first_answer(frame) if wanted is None else {"choices": [wanted]}

    worker.run_puzzle({"state": position_of(tmp_path, {"life": 5, "battlefield": ["Protean Thaumaturge", "Grizzly Bears", *["Forest"] * 4], "hand": ["Fecundity", "Giant Growth"]},
                                            {"life": 3}), "solver": 0, "seed": 1}, answer)
    bears = [w for w in aimed if w.startswith("Grizzly Bears")]
    assert len(bears) == 2 and sum("has: Constellation" in w for w in bears) == 1, aimed
    assert sorted(len(b.get("gained", ())) for b in seen) == [0, 1] and not any("lost_abilities" in b for b in seen), seen


def test_the_pilot_says_which_floating_mana_pays(worker, tmp_path):
    """A generic mana took the red one that the next spell needed: which of it goes is for the player to say (2026-12-24)."""
    position = position_of(tmp_path, {"life": 5, "battlefield": ["Island", "Mountain", "Forest"], "hand": ["Lightning Bolt", "Elvish Visionary"]}, {"life": 3})
    asked = []

    def run(keep):
        def answer(frame):
            labels = [o["label"] for o in frame["options"]]
            if frame["decision"] == "choose_modes":
                asked.append(labels)
                return {"choices": [next(i for i, label in enumerate(labels) if label.endswith(f"keep {keep}"))]}
            if frame["decision"] == "choose_mana":
                return {"choices": [next(i for i, o in enumerate(frame["options"]) if o["group"] == g["group"]) for g in frame["groups"]]}
            wanted = ("Tap mana sources", "Cast Elvish", "Cast Lightning Bolt", ", 3 life")
            return {"choices": [next((i for part in wanted for i, label in enumerate(labels) if part in label), next((i for i, o in enumerate(frame["options"]) if o.get("action") == "pass"), 0))]}

        return worker.run_puzzle({"state": position, "solver": 0, "seed": 1}, answer)["won"]

    assert run("{R}") and not run("{U}")
    assert asked[0] == ["Pay with {U}{G}, keep {R}", "Pay with {R}{G}, keep {U}"], asked


def test_a_puzzle_can_begin_with_mana_floating(worker, tmp_path):
    position = position_of(tmp_path, {"life": 5, "mana": "R", "hand": ["Lightning Bolt"]}, {"life": 3})

    def answer(frame):
        labels = [o["label"] for o in frame["options"]]
        return {"choices": [next((i for i, label in enumerate(labels) if "Cast Lightning Bolt" in label or ", 3 life" in label), 0)]}

    assert worker.run_puzzle({"state": position, "solver": 0, "seed": 1}, answer)["won"]


def test_a_design_can_have_two_opponents(worker, tmp_path):
    from fcsim.forge.puzzles.position import read_designs
    from fcsim.forge.puzzles.prove import proved
    from fcsim.forge.puzzles.script import rehearsed

    design = {"name": "it", "idea": "", "me": {"life": 5, "battlefield": ["Mountain", "Mountain"], "hand": ["Lightning Bolt", "Shock"]}, "them": [{"life": 2}, {"life": 3}],
              "play": ["Cast Lightning Bolt", "opponent 2", "then Cast Shock", "opponent"]}
    path = tmp_path / "it.json"
    path.write_text(json.dumps([design]), encoding="utf-8")
    read = read_designs(path)[0]
    assert len(set(read["position"]["names"])) == 3
    assert rehearsed(worker, read).won
    assert proved(worker, read, 20)[0]


def test_the_pilot_says_what_is_spliced_and_where_it_goes(worker, tmp_path):
    """Forge's AI spliced for the pilot, and cast nothing at all where it would not have played the spell itself (2026-12-24)."""
    position = position_of(tmp_path, {"life": 5, "battlefield": ["Mountain"] * 3 + ["Island"], "hand": ["Reach Through Mists", "Glacial Ray"]},
                           {"life": 2, "battlefield": ["Grizzly Bears"]})
    asked = []

    def run(splice):
        def answer(frame):
            labels = [o["label"] for o in frame["options"]]
            asked.append(frame["title"])
            if "Splice" in frame["title"]:
                return {"choices": [0] if splice else []}
            wanted = ("Cast Reach", ", 2 life")
            return {"choices": [next((i for part in wanted for i, label in enumerate(labels) if part in label), next((i for i, o in enumerate(frame["options"]) if o.get("action") == "pass"), 0))]}

        return worker.run_puzzle({"state": position, "solver": 0, "seed": 1}, answer)

    res = run(True)
    assert res["won"] and any(t.startswith("Splice") for t in asked), (res.get("fallback_reasons"), asked)
    assert not run(False)["won"]


def test_to_choose_none_is_not_asked_about_again(worker, tmp_path):
    """Slaughter the Strong: "Choose none", then "Cancel Choose?", and with No the same from the start, for ever (2026-12-24)."""
    position = position_of(tmp_path, {"battlefield": ["Plains"] * 3 + ["Grizzly Bears"], "hand": ["Slaughter the Strong"]}, {"battlefield": ["Hill Giant"]})
    asked = []

    def answer(frame):
        labels = [o["label"] for o in frame["options"]]
        asked.append(frame["decision"])
        return {"choices": [next((i for part in ("Cast Slaughter", "Choose none", "No") for i, label in enumerate(labels) if label.startswith(part)),
                                 next((i for i, o in enumerate(frame["options"]) if o.get("action") == "pass"), 0))]}

    assert "error" not in worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "timeout_seconds": 10}, answer)
    assert asked.count("choose_entity") == 2 and "confirm" not in asked


def test_a_line_names_as_many_targets_as_it_means(worker, tmp_path):
    design = {"name": "it", "idea": "", "me": {"life": 5, "battlefield": ["Plains", "Forest", "Island", "Hill Giant"], "hand": ["Lagrella, the Magpie"]},
              "them": {"life": 3, "battlefield": ["Craw Wurm"]}, "play": ["Cast Lagrella", "Craw Wurm", "then Pass", "only Hill Giant attacks"]}
    from fcsim.forge.puzzles.position import read_designs
    from fcsim.forge.puzzles.script import rehearsed

    (tmp_path / "it.json").write_text(json.dumps([design]), encoding="utf-8")
    assert rehearsed(worker, read_designs(tmp_path / "it.json")[0]).won


def test_a_source_of_damage_is_chosen_among_sources(worker, tmp_path):
    """Forge heads its list "--PERMANENTS:--" for a person to read; a pilot that took the heading was asked again for ever (2026-12-24)."""
    position = position_of(tmp_path, {"battlefield": ["Scroll Thief|Id:7", "Kithkin Armor|AttachedTo:7"]}, {"battlefield": ["Craw Wurm"]})
    asked = []

    def answer(frame):
        labels = [o["label"] for o in frame["options"]]
        if frame["decision"] == "choose_entity":
            asked.append(labels)
        return {"choices": [next((i for i, label in enumerate(labels) if label.startswith("Activate Kithkin")), next((i for i, o in enumerate(frame["options"]) if o.get("action") == "pass"), 0))]}

    worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "timeout_seconds": 10}, answer)
    assert len(asked) == 1 and not any(label.startswith("--") for label in asked[0]), asked[:2]


def test_what_left_until_something_else_leaves_comes_back(worker):
    """Suspension Field's ruling in Forge's text says what it exiled, not until when (Perplexing Chimera 22, 2026-12-25)."""
    from fcsim.forge.puzzles.search import Search

    position = _position({"battlefield": "Mountain;Mountain;Plains;Plains", "hand": "Disenchant;Fling", "exile": "Hill Giant|ExiledWith:1"},
                         {"life": 3, "battlefield": "Suspension Field|Id:1"}) | {"round": 6}
    assert Search(worker, position, 0, max_seconds=30).solve()


def test_a_plan_goes_on_when_other_cards_are_drawn_than_it_names():
    """After another shuffle there was no Murder to discard, and all that the plan had yet to say was forgotten (Getaway Car, 2026-12-25)."""
    from fcsim.forge.puzzles.book import Along

    ask = ["choose_cards", "Raffine", "Discard", "COMBAT"]
    plan = Along([{"ask": ask, "say": "Fog {G} \u2014 Instant / Murder {1}{B}{B} \u2014 Instant", "then": 1},
                  {"ask": ["choose_action", "", "", "COMBAT"], "say": "Cast Shock {R}", "then": 2}])
    hand = ["Forest \u2014 Land", "Fog {G} \u2014 Instant", "Shock {R} \u2014 Instant", "Opt {U} \u2014 Instant"]
    frame = {"decision": "choose_cards", "source": "Raffine", "options": [{"label": card} for card in hand]}
    words = [" / ".join(pair) for pair in itertools.combinations(hand, 2)]
    assert words[plan.says(frame, words)] == "Fog {G} \u2014 Instant / Opt {U} \u2014 Instant"  # no land, and not the Shock that is to be cast
    plan.hears(frame, "Fog {G} \u2014 Instant / Opt {U} \u2014 Instant", True)
    assert plan.says({"decision": "choose_action", "options": []}, ["Pass priority", "Cast Shock {R}"]) == 1 and not plan.proved


def test_a_plan_goes_on_where_a_question_is_no_longer_asked_or_a_label_says_more():
    """Three proofs were lost to a build that asks for no X that can only be 1 and tells two Angels apart (chimera 34 and 49, 2026-12-25)."""
    from fcsim.forge.puzzles.book import Along

    plan = Along([{"ask": ["choose_number", "Simic Manipulator", "Choose X", "MAIN1"], "say": "1", "then": 1},
                  {"ask": ["choose_targets", "Simic Manipulator", "Choose targets", "MAIN1"], "say": "Angel 5/5 (theirs) [tapped]", "then": 2},
                  {"ask": ["choose_modes", "Restoration Magic", "", "MAIN1"], "if": {"Hexproof": 3}},
                  {"ask": ["choose_targets", "Restoration Magic", "", "MAIN1"], "if": {"Island": 4, "Plains": -1}},
                  {"ask": ["choose_action", "", "", "MAIN1"], "say": "Cast Shock {R}", "then": -1}])
    frame, words = {"decision": "choose_targets", "source": "Simic Manipulator"}, ["Angel 5/5 (theirs) [token]", "Angel 5/5 (theirs) [has: In your upkeep, draw a card., tapped]"]
    assert plan.says(frame, words) == 1
    plan.hears(frame, words[1], True)
    plan.hears({"decision": "choose_targets", "source": "Restoration Magic"}, "Island", False)
    assert plan.proved and plan.says({"decision": "choose_action"}, ["Pass priority", "Cast Shock {R}"]) == 1


@pytest.mark.parametrize("mine, theirs, play, among, target", [
    # free on a creature of power 10, and more than there is mana for on the other
    ("Belt of Giant Strength;Bramblewood Paragon|Counters:P1P1=8;Grizzly Bears", "", "Activate Belt of Giant Strength", 0, None),
    ("Belt of Giant Strength;Bramblewood Paragon|Counters:P1P1=8;Hill Giant|Counters:P1P1=7;Grizzly Bears", "", "Activate Belt of Giant Strength", 2, "Hill Giant"),
    ("Plains;Plains", "Hill Giant|Tapped;Grizzly Bears", "Cast Ride's End", 0, None),  # {3} less for a tapped one
    ("Plains;Plains", "Hill Giant;Grizzly Bears", None, 0, None),
    ("Mountain", "Charix, the Raging Isle;Grizzly Bears", "Cast Shock", 3, "Grizzly Bears"),  # {2} more for Charix; two players and the Bears
    ("Mountain;Mountain;Mountain", "Charix, the Raging Isle;Grizzly Bears", "Cast Shock", 4, "Charix, the Raging Isle"),
])
def test_a_play_is_offered_with_the_targets_that_make_it_payable(worker, mine, theirs, play, among, target):
    """An Equipment that costs less for a strong creature was not offered at all, and Charix was offered to who could not pay (AFR 1, 2026-12-25)."""
    from fcsim.forge.puzzles.search import Search

    position = _position({"battlefield": mine, "hand": "Ride's End;Shock"}, {"life": 30, "battlefield": theirs}) | {"round": 6}
    asked = []

    def answer(frame):
        asked.append(frame)
        at = next((i for i, o in enumerate(frame["options"]) if o["label"].startswith((play or "Pass", target or play or "Pass"))), None)
        return {"end_game": True} if at is None or play is None or len(asked) > 2 else {"choices": [at]}

    Search(worker, position, 0, max_seconds=20).play(answer, answer)
    offered = [o["label"] for o in asked[0]["options"]] if asked else []
    assert any(label.startswith(play) for label in offered) if play else not any("Ride's End" in label for label in offered)
    if among:
        assert asked[1]["decision"] == "choose_targets" and len(asked[1]["options"]) == among
    elif play and len(asked) > 1:
        assert asked[1]["decision"] != "choose_targets" and not asked[1].get("undone")


@pytest.mark.parametrize("spell, land, creatures, lands, way, asked_for", [
    ("Mockery of Nature", "Forest", "Hill Giant;Grizzly Bears", 3, "Cast Mockery", None),
    ("Mockery of Nature", "Forest", "Hill Giant;Grizzly Bears", 4, "Cast Mockery", []),
    ("Mockery of Nature", "Forest", "Hill Giant;Grizzly Bears", 6, "Cast Mockery", ["Hill Giant", "Grizzly Bears"]),
    ("Patron of the Moon", "Island", "Moonbow Illusionist;Moonring Mirror;Floodbringer", 5, "Cast Patron", ["Moonbow Illusionist", "Floodbringer"]),
])
def test_what_is_sacrificed_to_cast_a_spell_is_asked_once_and_the_spell_is_cast(worker, spell, land, creatures, lands, way, asked_for):
    """Forge asks each time it works out the cost, so a pilot with Mockery of Nature in hand was asked before every play; and the cast was
    always taken back, the choice forgotten in the trial before the payment (AKH 3, 2026-12-25)."""
    from fcsim.forge.puzzles.search import Search

    position = _position({"battlefield": creatures + f";{land}" * lands, "hand": spell}, {"life": 30}) | {"round": 6}
    asked = []

    def answer(frame):
        asked.append(frame)
        labels = [o["label"] for o in frame["options"]]
        if frame["decision"] == "choose_action":
            return {"choices": [next((i for i, label in enumerate(labels) if label.startswith(way)), next(i for i, label in enumerate(labels) if label.startswith("Pass")))]}
        return {"choices": [0]}

    Search(worker, position, 0, max_seconds=20).play(answer, answer)
    offered = [o["label"] for frame in asked for o in frame["options"] if o["label"].startswith(way)]
    assert len(offered) == (asked_for is not None) and not any(frame.get("undone") for frame in asked)
    about = [[o["label"].split(" {")[0] for o in frame["options"]] for frame in asked if "acrifice" in frame.get("title", "")]
    assert about == ([asked_for] if asked_for else [])


def test_cards_that_go_under_an_empty_library_are_put_in_order(worker):
    """Battlefield Scrounger's cost put them there as they lay in the graveyard, the oldest on top (Pauper Puzzles 10, 2026-12-25)."""
    from fcsim.forge.puzzles.search import Search

    position = _position({"battlefield": "Battlefield Scrounger|Tapped;Island;Mountain", "hand": "Quicken", "library": "", "graveyard": "Fog;Fog;Fog;Fog;Fog;Fog;Lightning Bolt"},
                         {"life": 3}) | {"round": 6}
    search = Search(worker, position, 0, max_seconds=60)
    assert search.solve()
    assert any("the bottom of the library in the order" in page["ask"][2] for page in search.book())


def test_a_design_may_begin_with_a_copy(worker, tmp_path):
    """A Clone that is put back is a 0/0 without its creature, and what copies it gets the ability its own text adds, which its
    player has to be told of (Perplexing Chimera 34)."""
    from fcsim.forge.puzzles.position import read_designs
    from fcsim.forge.seat.prompt import format_state

    (tmp_path / "designs.json").write_text(json.dumps([{"name": "Mimic", "turn": "theirs", "phase": "END_OF_TURN", "me": {"hand": ["Shock"], "battlefield": [
        "Mountain", "Progenitor Mimic|CopyOf:Deathpact Angel|Tapped", "T:c_1_1_a_construct|CopyOf:Hill Giant", "Clone|CopyOf:Hill Giant|Counters:P1P1=1"]}, "them": {}}]))
    position = read_designs(tmp_path / "designs.json")[0]["position"]
    seen: list[dict] = []

    def answer(frame: dict) -> dict:
        seen.append(frame["state"])
        return next(({"choices": [i]} for i, o in enumerate(frame["options"]) if o.get("action") == "pass"), None) or first_answer(frame)

    play(worker, position, 0, answer, first_answer, seed=1)
    began, later = (next(s for s in seen if s["phase"] == phase) for phase in ("END_OF_TURN", "MAIN1"))
    told = format_state(began)
    assert "Deathpact Angel (5/5; tapped; Flying; also has: \"At the beginning of your upkeep, if Deathpact Angel isn't a token, create a token that's a copy of Deathpact Angel.\")" in told, told
    assert "Hill Giant (3/3)" in told and "Hill Giant (4/4; P1P1:1)" in told.replace("+1/+1:1", "P1P1:1") and "lost its abilities" not in told, told
    assert [c["name"] for c in later["players"][0]["battlefield"]].count("Deathpact Angel") == 2


def test_a_permanent_says_what_it_was_given_and_what_it_lost(worker):
    """It was shown with its printed text whatever had become of it (2026-12-25)."""
    from fcsim.forge.seat.prompt import format_state

    def told(mine: dict, *plays: str) -> str:
        seen: list[dict] = []
        todo = list(plays)

        def answer(frame: dict) -> dict:
            seen.append(frame["state"])
            for i, o in enumerate(frame["options"]):
                if todo and todo[0] in o["label"]:
                    todo.pop(0)
                    return {"choices": [i]}
            return first_answer(frame)

        play(worker, _position(mine, {}), 0, answer, first_answer, seed=1)
        assert not todo, todo
        return format_state(next(s for s in reversed(seen) if s["phase"] == "MAIN1" and not s["stack"]))

    given = told({"battlefield": "Swamp;Forest;Mountain;Grizzly Bears", "hand": "Infuse with Vitality;Shock"}, "Cast Infuse with Vitality")
    assert "Grizzly Bears (2/2; Deathtouch; also has: \"When this creature dies, return it to the battlefield tapped under its owner's control.\")" in given, given
    lost = told({"battlefield": "Island;Island;Island;Mountain;Serra Angel", "hand": "Snakeform;Shock"}, "Cast Snakeform")
    assert "Serra Angel (1/1; has lost its abilities)" in lost, lost


@pytest.mark.parametrize("mine", [
    {"battlefield": "Bear Cub;Swamp;Swamp", "hand": "Dismember"},  # with both Swamps for its black mana, nothing paid the {1}
    {"battlefield": "Bear Cub;Swamp;Swamp;Mountain", "hand": "Dismember;Shock"},  # the Mountain is needed, though the mana would do
    {"battlefield": "K'rrik, Son of Yawgmoth;Swamp;Swamp", "hand": "Murder"},
])
def test_life_is_paid_for_mana_that_is_needed_elsewhere(worker, mine):
    """Dismember was not to be cast with a Swamp and a Treasure (Possibility Storm's ONE1, 2026-12-25)."""
    from fcsim.forge.puzzles.search import Search

    position = _position(mine, {"life": 4 if "Shock" in mine["hand"] else 2, "battlefield": "Hill Giant"}) | {"round": 6}
    assert Search(worker, position, 0, max_seconds=30).solve()


def test_life_pays_where_the_ai_would_rather_not(worker):
    """Forge's AI casts Gut Shot for life only to finish someone, and Mental Misstep never: that is not the rule."""
    from fcsim.forge.puzzles.search import Search

    position = _position({"battlefield": "Guttersnipe", "hand": "Gut Shot"}, {"life": 3, "battlefield": "Wall of Air"}) | {"round": 6}
    assert Search(worker, position, 0, max_seconds=30).solve()


def test_a_target_that_depends_on_x_is_looked_for_with_every_x(worker):
    """Postmortem Lunge was offered only with a creature of mana value 0 in the graveyard (Star City Games 49, 2026-12-25)."""
    from fcsim.forge.puzzles.search import Search

    mine = {"battlefield": "Swamp;Swamp;Swamp;Swamp", "hand": "Postmortem Lunge", "graveyard": "Bear Cub;Hill Giant"}
    assert Search(worker, _position(mine, {"life": 3}) | {"round": 6}, 0, max_seconds=30).solve()  # the Giant, for {4} and 2 life
    asked = []

    def answer(frame):
        labels = [o["label"] for o in frame["options"]]
        asked.append((frame.get("title"), labels))
        return {"choices": [0]} if len(asked) < 3 else {"end_game": True}

    worker.run_puzzle({"state": _position(mine, {"life": 3}) | {"round": 6}, "solver": 0, "seed": 1}, answer)
    assert asked[1] == ("Choose X", ["2", "4"]), "the mana values of the cards there are to return"


def test_lands_are_tapped_between_a_copy_that_untaps_them_and_its_original(worker):
    """With only sorceries in hand nobody was asked between the two (Star City Games 31, 2026-12-25)."""
    asked = []

    def answer(frame):
        labels = [o["label"] for o in frame["options"]]
        if frame["decision"] == "choose_action" and frame["stack_size"]:
            asked.append(frame["stack_size"])
        wanted = next((i for i, label in enumerate(labels) if label.startswith(("Cast Early Harvest", "Yes", "Me (you)"))), None)
        return {"choices": [labels.index("Pass priority") if wanted is None and "Pass priority" in labels else wanted or 0]} if len(asked) < 9 else {"end_game": True}

    position = _position({"battlefield": "Riku of Two Reflections;Forest;Forest;Forest;Forest;Island;Mountain", "hand": "Early Harvest;Blaze"}, {}) | {"round": 6}
    worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "tap_by_hand": True}, answer)
    assert asked[-1] == 1 and 2 in asked, asked


def test_a_design_that_begins_in_the_upkeep_begins_with_its_triggers(worker, tmp_path):
    """It stood in that step with its triggers past, was passed at once, and drew no card (Star City Games 49, 2026-12-25)."""
    from fcsim.forge.puzzles.position import read_designs
    from fcsim.forge.puzzles.search import Search

    path = tmp_path / "design.json"
    path.write_text(json.dumps([{"name": "Pit", "idea": "", "phase": "UPKEEP", "them": {"life": 4, "battlefield": ["Wall of Air", "Wall of Air"]},
                                 "me": {"battlefield": ["Liege of the Pit", "Cadaver Imp", "Blood Artist", "Mountain"], "library": ["Lightning Bolt", "Mountain"]}}]))
    position = read_designs(path)[0]["position"]
    assert Search(worker, position, 0, max_seconds=30).solve()
    asked = []
    worker.run_puzzle({"state": position, "solver": 0, "seed": 1}, lambda frame: asked.append((frame["decision"], frame["state"]["phase"])) or {"end_game": True})
    assert asked[0][1] == "UPKEEP"


def test_lands_may_be_tapped_by_hand_in_the_opponents_turn_too(worker):
    """What pays for what matters there as well: Eye of Ramos was sacrificed for mana that a land had (Perplexing Chimera 38, 2026-12-25)."""
    asked = []
    position = _position({"battlefield": "Eye of Ramos;Ancient Spring;Island", "hand": "Opt"}, {}) | {"round": 6}
    position["board"][1:3] = ["activeplayer=p1", "activephase=END_OF_TURN"]
    worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "tap_by_hand": True},
                      lambda frame: asked.append([o["label"] for o in frame["options"]]) or {"end_game": True})
    assert {"Activate Island: {T}: Add {U}.", "Activate Ancient Spring: {T}: Add {U}."} <= set(asked[0])


def test_a_shield_too_small_for_all_the_damage_takes_some_of_it(worker):
    """Harm's Way took none of what Cave-In dealt to a player and its creature at once (Perplexing Chimera 46, 2026-12-25)."""
    from fcsim.forge.puzzles.search import Search

    position = _position({"battlefield": "Plains;Bear Cub|Tapped", "hand": "Cave-In;Harm's Way;Hill Giant"}, {"life": 4}) | {"round": 6}
    assert Search(worker, position, 0, max_seconds=30).solve()


def test_an_untap_is_offered_for_what_it_costs(worker):
    """Quirion Ranger returns a Forest to play it once more, with no creature tapped (Pauper Puzzles 13, 2026-12-25)."""
    from fcsim.forge.puzzles.search import Search

    position = _position({"battlefield": "Quirion Ranger;Forest", "hand": "Giant Growth;Giant Growth"}, {"life": 7}) | {"round": 6}
    assert Search(worker, position, 0, max_seconds=30).solve()


@pytest.mark.parametrize("hand, lives", [(["Fog"], True), (["Giant Growth"], False)])
def test_a_design_may_begin_after_attackers_were_declared(worker, tmp_path, hand, lives):
    from fcsim.forge.puzzles.position import read_designs
    from fcsim.forge.puzzles.search import Search

    path = tmp_path / "design.json"
    path.write_text(json.dumps([{"name": "Attacked", "idea": "", "turn": "theirs", "phase": "COMBAT_DECLARE_ATTACKERS", "goal": "survive",
                                 "me": {"life": 3, "battlefield": ["Forest"], "hand": hand}, "them": {"battlefield": ["Hill Giant|Attacking|Tapped"]}}]))
    assert Search(worker, read_designs(path)[0]["position"], 0, max_seconds=30).solve() is lives


def test_a_spell_is_convoked_once(worker):
    """With mana of two colours floating the cost was worked out twice, and what convokes was tapped both times (Pauper Puzzles 13, 2026-12-25)."""
    asked = []

    def answer(frame):
        labels = [o["label"] for o in frame["options"]]
        asked.append(frame.get("title") or "")
        if frame["decision"] == "choose_action" and "Cast Sundering Vitae" not in " ".join(labels) and len(asked) > 3:
            return {"end_game": True}
        if asked[-1].startswith("Convoke"):
            return {"choices": [labels.index(x) for x in labels if x.startswith(("Llanowar", "Hill Giant", "Bear Cub"))]}
        return {"choices": [next((i for want in ("Activate Island", "Activate Mountain", "Cast Sundering") for i, x in enumerate(labels) if x.startswith(want)), 0)]}

    position = _position({"battlefield": "Island;Mountain;Llanowar Tribe|SummonSick;Hill Giant;Bear Cub;Serra Angel", "hand": "Sundering Vitae"}, {"battlefield": "Sol Ring"}) | {"round": 6}
    worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "tap_by_hand": True}, answer)
    assert [t for t in asked if t.startswith("Convoke")] == ["Convoke: tap up to 3 of your creatures, each paying {1} or one mana of its color"], asked


def test_a_position_does_not_depend_on_the_number_of_an_effect(worker):
    """Forge calls what makes a zombie of a returned creature by its ability's number, another in every game, so nothing came to a
    position known before, and the proof of Perplexing Chimera 38 never ended (2026-12-25)."""
    position = _position({"battlefield": "Swamp;Swamp;Swamp;Swamp;Swamp;Mountain", "hand": "Rise from the Grave;Shock", "graveyard": "Hill Giant"}, {}) | {"round": 6}

    def key() -> str:
        after = []

        def answer(frame):
            labels = [o["label"] for o in frame["options"]]
            if frame["decision"] == "choose_action" and not frame["stack_size"] and not any(x.startswith("Cast Rise") for x in labels):
                after.append(frame["key"])
                return {"end_game": True}
            return {"choices": [next((i for want in ("Cast Rise", "Pass priority") for i, x in enumerate(labels) if x.startswith(want)), 0)]}

        worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "lean": True}, answer)
        return after[0]

    assert key() == key()


def test_an_equip_cost_that_is_a_mana_value_is_not_asked_for(worker):
    """Bludgeon Brawl makes an Equipment of each artifact with "Equip {X}, where X is its mana value"; X was asked, as if it were
    free to choose (Star City Games 38, 2026-12-25)."""
    asked = []
    position = _position({"battlefield": "Bludgeon Brawl;Mind Stone;Bear Cub;Mountain;Mountain;Mountain"}, {"battlefield": "Wall of Air"}) | {"round": 6}

    def answer(frame):
        asked.append(frame.get("title") or "")
        return {"choices": [next((i for i, o in enumerate(frame["options"]) if "Equip" in o["label"] or o["label"] == "Pass priority"), 0)]} if len(asked) < 3 else {"end_game": True}

    worker.run_puzzle({"state": position, "solver": 0, "seed": 1}, answer)
    assert asked[1].startswith("You have priority"), asked


def test_lands_are_tapped_between_two_triggers_that_untap_them(worker):
    """Two Pestermites that come back at once untap the same land, which is tapped again in between (Pauper Puzzles 13, 2026-12-25)."""
    from fcsim.forge.puzzles.search import Search

    # one mana stays when Ghostly Flicker is paid for, and Lava Axe takes four more
    position = _position({"battlefield": "Pestermite;Pestermite;Azorius Chancery;Mountain;Mountain", "hand": "Ghostly Flicker;Lava Axe"}, {"life": 5, "battlefield": "Wall of Air"}) | {"round": 6}
    assert Search(worker, position | {"tap_by_hand": True}, 0, max_seconds=30).solve()


def test_a_puzzle_whose_lands_are_tapped_by_hand_is_checked_and_judged_with_its_lands_on_offer(worker):
    """57 of the library's 215 say so. `puzzles check` left it out of what it passed on, and none of the 57 could be proved again (2026-12-25)."""
    puzzle = json.loads(next(p for p in PUZZLES if p.stem == "gnarly-plays-c08ec").read_text(encoding="utf-8"))
    assert puzzle["position"]["tap_by_hand"] and check_puzzle(worker, puzzle)[0]
    assert Defender(worker, puzzle).search.by_hand
