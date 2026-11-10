"""Hidden information: what a seat can see and point at, and what the log tells it."""

from __future__ import annotations

import json
import random

import pytest

from fcsim.table import Table
from test_table import pass_until, spell_in_hand, started


def test_hidden_cards_have_no_handles_and_handles_die_on_zone_changes():
    table, runner = started()
    pass_until(table, runner, "main1")
    view = table.view(1)
    assert view["seats"][0]["hand"] == {"count": 8} and view["seats"][0]["library"] == {"count": 32}
    assert "Ann spell" not in json.dumps(view)
    island = runner.handle(0, "@Island")
    runner.step(1, "act", {"mutations": [{"op": "tap", "objs": [island]}], "because": "guessing"}, error="not_your_pen")
    runner.step(0, "play_land", {"card": island})
    runner.step(0, "play_land", {"card": island}, error="say_why")        # the old handle still means that card: now a land in play
    secret = spell_in_hand(table, 0)
    runner.step(0, "act", {"mutations": [{"op": "reveal", "obj": f"@{secret}"}], "because": "test"})
    assert [c["name"] for c in table.view(1)["seats"][0]["hand"]["known"]] == [secret]
    runner.step(0, "act", {"mutations": [{"op": "move", "obj": f"@{secret}", "to": "library", "position": "top"}],
                           "because": "test"})
    assert table.view(1)["seats"][0]["library"]["known"][0]["name"] == secret   # everyone saw where it went
    runner.step(0, "act", {"mutations": [{"op": "shuffle"}], "because": "test"})
    assert table.view(1)["seats"][0]["library"] == {"count": 33} == table.view(0)["seats"][0]["library"]
    looked = runner.step(0, "act", {"mutations": [{"op": "look", "from": {"seat": 1, "zone": "library", "count": 2}}],
                                    "because": "test"}, error="because_required")
    looked = runner.step(0, "act", {"mutations": [{"op": "look", "from": {"seat": 1, "zone": "library", "count": 2},
                                                   "because": "Telepathy"}], "because": "test"})
    assert len(looked["shown"]) == 2 and "Ann look(s) at 2 card(s) in Bob's library (Telepathy)." in looked["log"]
    assert "known" not in table.view(2)["seats"][1]["library"] and "private" not in table.act(2, "get_log")["events"][-1]
    played = next(o["handle"] for o in table.view(0)["battlefield"] if o["name"] == "Island")
    runner.step(0, "act", {"mutations": [{"op": "move", "obj": played, "to": "hand"}], "because": "bounced"})
    for viewer in (1, 2, None):   # everyone saw it go there, the auditor too; what was drawn unseen stays unseen
        assert [c["name"] for c in table.view(viewer)["seats"][0]["hand"]["known"]] == ["Island"]
    runner.step(0, "act", {"mutations": [{"op": "draw", "count": 1}], "because": "test"})
    assert len(table.view(1)["seats"][0]["hand"]["known"]) == 1
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()


def observations(table: Table, viewer: int, results: list) -> str:
    return json.dumps({"view": table.view(viewer), "log": table.act(viewer, "get_log"), "results": results}, sort_keys=True)


def hidden_play(leak: bool, seed: int) -> list[str]:
    """Two games that differ only in what Ann (seat 0) cannot see: the names of Bob's and Cat's
    spells. Every seat makes the same random calls in both. Returns all Ann can observe in each:
    her view, her log, the results of her own calls, and what happens when she guesses handles.
    Ann has triggers that watch for anything entering or being cast, so what a waiting trigger says is in it too."""
    rng = random.Random(seed)
    games = [started(first=1, seed=seed)[0], started(first=1, seed=seed, prefix="other ")[0]]
    for table in games:
        table.game.ledger += [{"kind": "event_trigger", "on": {"event": event}, "controller": 0, "source": None, "text": f"Ann watches: {event}"}
                              for event in ("enters", "cast")]
    seen: list[list] = [[], []]
    for _ in range(60):
        actor, kind = games[0].expected()[0]
        hands = [[c["handle"] for c in table.view(actor)["seats"][actor]["hand"]["cards"]] for table in games]
        assert hands[0] == hands[1]   # the actor looks at the table before acting, as an agent does
        in_hand = hands[0]
        guess = [f"c{rng.randint(1, 400)}"]
        menu = [
            ("pass_priority", {}),
            ("act", {"because": "hidden", "mutations": [{"op": "draw", "count": rng.randint(1, 2)}]}),
            ("act", {"because": "hidden", "mutations": [{"op": "move", "obj": rng.choice(in_hand or guess), "to": "library",
                                                          "position": rng.choice(["top", "bottom"])}, {"op": "shuffle"}]}),
            ("act", {"because": "hidden", "mutations": [{"op": "look", "from": {"seat": actor, "zone": "library", "count": 3}}]}),
            ("act", {"because": "hidden", "mutations": [{"op": "look", "because": "peek", "viewers": [rng.choice([1, 2])],
                                                          "from": {"seat": rng.choice([1, 2]), "zone": "library", "count": 2}}]}),
            ("act", {"because": "public", "mutations": [{"op": "life", "seat": rng.randrange(3), "delta": -rng.randint(1, 5)},
                                                          {"op": "create_token", "token": {"name": "Spirit"}},
                                                          {"op": "roll", "sides": 6}]}),
            ("act", {"because": "guess", "mutations": [{"op": "tap", "objs": guess}]}),
            ("cast", {"card": rng.choice(in_hand or guess), "face_down": True, "resolves": "auto_permanent"}),
            ("act", {"because": "hidden", "mutations": [{"op": "move", "because": "to the bottom, unseen", "to": "library", "position": "bottom",
                                                          "from": {"seat": rng.randrange(3), "zone": "library", "position": "top"}}]}),
        ]
        if games[0].game.stack and rng.random() < 0.8:
            menu = menu[:1]   # mostly, what is on the stack is let resolve
        if leak and actor != 0:
            menu = [("act", {"because": "leak", "mutations": [{"op": "mill", "count": 1}]})] + menu[:1]
        other = {"declare_attackers": "declare_attackers", "combat_damage": "combat_damage", "discard": "finish_step"}
        waiting = [t["handle"] for t in games[0].view(actor)["waiting_triggers"] if t["seat"] == actor]
        tool, args = rng.choice(menu) if kind == "priority" else ("skip_trigger", {"pending": waiting[0]}) if kind == "triggers" else (other[kind], {})
        probe = {"because": "probe", "mutations": [{"op": "tap", "objs": [f"c{rng.randint(1, 400)}"]}]}
        for index, table in enumerate(games):
            assert table.expected()[0] == (actor, kind)
            result = table.act(actor, tool, args)
            seen[index] += [result if actor == 0 else None, table.act(0, "act", probe)]
    return [observations(table, 0, results) for table, results in zip(games, seen, strict=True)]


@pytest.mark.parametrize("seed", range(8))
def test_a_seat_observes_nothing_about_cards_hidden_from_it(seed):
    first, second = hidden_play(leak=False, seed=seed)
    assert first == second


def test_the_observation_check_notices_a_real_difference():
    first, second = hidden_play(leak=True, seed=0)
    assert first != second  # milling shows Ann card names that differ between the two games


def test_a_face_down_permanents_name_never_reaches_another_seat():
    table, runner = started()
    pass_until(table, runner, "begin_combat")
    secret = spell_in_hand(table, 0)
    runner.step(0, "act", {"because": "morph", "mutations": [{"op": "move", "obj": f"@{secret}", "to": "battlefield", "face_down": True}]})
    mine = table.view(0)["battlefield"][0]
    assert mine["name"] == secret and "name" not in table.view(1)["battlefield"][0]
    runner.step(0, "act", {"because": "x", "mutations": [{"op": "counters", "obj": mine["handle"], "kind": "+1/+1", "delta": 1},
                                                         {"op": "tap", "objs": [mine["handle"]]}, {"op": "untap", "objs": [mine["handle"]]}]})
    table.game.objects[table.game.battlefield[0]].entered_turn = 0          # as if it had been there a turn
    runner.step(0, "pass_priority"), runner.step(1, "pass_priority"), runner.step(2, "pass_priority")
    runner.step(0, "declare_attackers", {"attacks": [{"attacker": mine["handle"], "target": {"seat": 1}, "tap": False}]})
    assert not table.view(0)["battlefield"][0]["tapped"]                    # `tap: false` is vigilance, not a handle
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    face_down = table.view(1)["battlefield"][0]["handle"]
    runner.step(1, "declare_blockers", {"blocks": []})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    runner.step(0, "combat_damage", {"assignments": [{"source": mine["handle"], "target": {"seat": 1}, "amount": 2}]})
    assert face_down.startswith("c") and secret not in json.dumps([table.act(1, "get_log"), table.view(1), table.view(None)])
    assert "a face-down card deals 2 to Bob" in json.dumps(table.act(1, "get_log"))


def test_get_log_tells_a_run_of_passes_as_one_entry():
    table, runner = started()
    pass_until(table, runner, "main1")
    runner.step(0, "play_land", {"card": "@Island"})
    shown = table.act(1, "get_log", {"since": 0})["events"]
    runs = [e for e in shown if e.get("passes")]
    assert runs and runs[-1]["passes"] >= 6 and runs[-1]["text"] == ["Ann, Bob, Cat passed priority."] and runs[-1]["to"] > runs[-1]["n"]
    assert shown[-1]["tool"] == "play_land" and all(e["tool"] != "pass_priority" or e.get("passes") or e.get("private") for e in shown)
    mine = table.act(0, "get_log", {"since": 0})["events"]
    assert any(e["tool"] == "pass_priority" and e.get("private") for e in mine)    # the pass that drew Ann's card stays its own entry, for Ann
