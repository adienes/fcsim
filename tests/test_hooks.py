"""The hook library: what auditors wrote for each card, kept across games, and what may be read from it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fcsim.agents import Budget, FakeRunner, Reply, Roles
from fcsim.cards import read_decklist, resolve
from fcsim.cards.model import Card, Face
from fcsim.play.gamedir import GameDirectory
from fcsim.play.gamedir import table_lookup
from fcsim.play.hooklib import HookLibrary, _hookless, _incomplete, library_key, names_a_player, needs_nothing_written, _tidy, describe_cards, replacement_effects, trigger_abilities
from fcsim.play.pod import Pod
from fcsim.table import Table

OK = {"verdict": "ok", "findings": [], "hooks": []}
NAMES = ["Talrand", "Pir", "Thrasios"]
DECAYED = {"name": "Zombie", "types": "Creature — Zombie", "power": 2, "toughness": 2, "text": "Decayed"}
PLAIN = {"name": "Zombie", "types": "Creature — Zombie", "power": 2, "toughness": 2}
ATTACKS = {"controller": "its controller", "kind": "event_trigger", "on": {"event": "attacks", "self": True, "who": "you"},
           "text": "Decayed — When this creature attacks, sacrifice it at end of combat."}


def at_the_command_line(monkeypatch, name: str, replacement) -> None:
    """Stand a fake where the command line names something (the card data, a game to be played): in whichever module of
    `fcsim.cli` a command's function finds it, and nowhere else in the library."""
    wherever_bound(monkeypatch, name, replacement, within="fcsim.cli")


def wherever_bound(monkeypatch, name: str, replacement, *, within: str = "fcsim") -> None:
    """Replace a function of the library by its name in every module of the library that has it: where it is defined
    and wherever it was imported by name. A test that patched `fcsim.cli.make_runner` held the command line to one module.
    `within` is the package whose modules are meant: "fcsim.cli" stands a fake where the command line names something
    (the card data, a game) and leaves it as it is for everything else."""
    import sys
    for module in [found for key, found in list(sys.modules.items()) if (key == within or key.startswith(within + ".")) and found is not None and name in vars(found)]:
        monkeypatch.setattr(module, name, replacement)


@pytest.fixture
def anyone_could_act(monkeypatch):
    """Every seat has something it could do at instant speed, as far as the driver can tell: for the tests of what is asked
    and when, whose players hold lands and a commander. A seat the table shows nothing it could do is not asked at all
    (tests/test_questions.py), and these tests are about the asking."""
    import fcsim.play.questions as asking
    from fcsim.play.options import Options
    monkeypatch.setattr(asking, "options", lambda table, database, seat: Options(unsure=["whatever this test supposes"]))


def pod_by_hand(database, tmp_path: Path, library: Path | None = None, *, mains: int = 1) -> Pod:
    """A driver over a fresh three-player table, hands kept, in the first player's first main phase; no model is asked anything."""
    lists = []
    tmp_path.mkdir(parents=True, exist_ok=True)
    for name, (land, commander) in {"talrand": ("Island", "Talrand, Sky Summoner"), "pir": ("Forest", "Pir, Imaginative Rascal"),
                                    "thrasios": ("Island", "Thrasios, Triton Hero")}.items():
        (tmp_path / f"{name}.txt").write_text(f"99 {land}\n\n1 {commander}\n", encoding="utf-8")
        lists.append(resolve(read_decklist(tmp_path / f"{name}.txt"), database))
    directory = GameDirectory(tmp_path / "games", "pod_by-hand", 4)
    table = Table([{"name": n, "commanders": [c.name for c in d.commanders], "library": [c.name for c in d.library()]} for n, d in zip(NAMES, lists, strict=True)],
                  seed=4, gated="turn", on_event=directory.journal, card_lookup=table_lookup(database))
    budget = Budget(max_calls=20)
    pod = Pod(directory, table, NAMES, lists, Roles([FakeRunner([], budget) for _ in NAMES], FakeRunner([OK] * 5, budget)), database, 1, None, lambda *_: None,
               hook_library=library)
    for seat in range(3):
        table.act(seat, "keep")
    assert pod.scheduler.settle() == "wake" and table.game.turn.step == "main1"
    return pod


def card(name: str, text: str, type_line: str = "Creature — Test") -> Card:
    return Card(oracle_id=name, name=name, layout="normal", mana_cost="{2}", mana_value=2.0, type_line=type_line, color_identity=(), keywords=(),
                produced_mana=(), legality="legal", game_changer=False, faces=(Face(name=name, mana_cost="{2}", type_line=type_line, oracle_text=text),))


def test_a_token_reads_only_what_was_written_for_a_token_made_exactly_as_it_was(database, tmp_path):
    """data/hooks.json held "Zombie" (decayed), "Soldier" (firebending) and "Wizard": learned from one token, read by every later one of the name."""
    library = tmp_path / "hooks.json"
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    table.patch([{"op": "create_token", "token": DECAYED, "controller": me}, {"op": "create_token", "token": PLAIN, "controller": me}], "test")
    decayed, plain = [table.game.objects[i] for i in table.game.battlefield][-2:]
    assert library_key(decayed).startswith("token:") and library_key(decayed) != library_key(plain) and "decayed" in library_key(decayed)
    assert library_key(type("C", (), {"token": None, "name": "Zombie"})()) == "Zombie"
    # A library poisoned as the real one was: the bare name gives nothing to either token. The decayed token's own entry gives it its trigger.
    library.write_text(json.dumps({"Zombie": [ATTACKS], library_key(decayed): [ATTACKS]}))
    pod = pod_by_hand(database, tmp_path / "second", library)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    table.patch([{"op": "create_token", "token": DECAYED, "controller": me}, {"op": "create_token", "token": PLAIN, "controller": me}], "test")
    decayed, plain = [table.game.objects[i] for i in table.game.battlefield][-2:]
    pod.audits.rehook()
    assert [e["source"] for e in table.game.ledger] == [decayed.id] and table.game.ledger[0]["controller"] == me


def test_what_an_audit_writes_for_a_token_is_kept_under_the_tokens_definition_never_its_name(database, tmp_path):
    library = tmp_path / "hooks.json"
    pod = pod_by_hand(database, tmp_path, library)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    table.patch([{"op": "create_token", "token": DECAYED, "controller": me}], "test")
    token = table.game.objects[table.game.battlefield[-1]]
    handle = table.handles[None].of("c", token.id)
    verdict = {**OK, "hooks": [{"kind": "event_trigger", "handle": handle, "source": "Zombie", "text": ATTACKS["text"], "on": ATTACKS["on"]}]}
    pod.audits.apply_verdict(verdict, Reply(data=verdict, text="", seconds=0.0), snapshot=("", [], len(table.events)), unit=[], end=len(table.events), turn=1)
    kept = json.loads(library.read_text())
    assert list(kept) == [library_key(token)] and "Zombie" not in kept and kept[library_key(token)][0]["controller"] == "its controller"


def test_a_cards_triggered_abilities_are_counted_from_its_text_and_fewer_hooks_are_incomplete(database):
    aang = card("Aang, the Last Airbender", "Flying\nWhen Aang enters, airbend up to one other target nonland permanent. (Exile it. When it would ...)\n"
                "Whenever you cast a Lesson spell, Aang gains lifelink until end of turn.")
    assert trigger_abilities(aang) == 2
    assert trigger_abilities(card("Monk", "Flying, prowess (Whenever you cast a noncreature spell, this creature gets +1/+1 until end of turn.)")) == 1
    assert trigger_abilities(card("Altisaur", "Enrage — Whenever this creature is dealt damage, it fights up to one target creature.")) == 1
    assert trigger_abilities(card("Bear", "Trample\n{2}: Bear gains exalted until end of turn.\nCreatures you control have \"When this creature dies, draw a card.\"")) == 0
    assert trigger_abilities(card("Wake", "Creatures you control get +1/+1.\nWhenever you tap a land for mana, add one mana of any type that land produced.")) == 0
    assert trigger_abilities(card("Spell", "When you cast this spell, draw a card.\nWhenever this card is put into a graveyard from anywhere, shuffle.")) == 0
    assert trigger_abilities(database.find("Wilson, Refined Grizzly")) == 1 and trigger_abilities(database.find("Island")) == 0   # ward is a trigger
    lesson = {"kind": "event_trigger", "text": "Whenever you cast a Lesson spell, Aang gains lifelink until end of turn.", "on": {"event": "cast", "type": "Lesson", "who": "you"}}
    enters = {"kind": "event_trigger", "text": "When Aang enters, airbend up to one other target nonland permanent.", "on": {"event": "enters", "self": True, "who": "you"}}
    assert _incomplete(aang, [lesson]) == "its text has 2 triggered abilities and 1 are written" and _incomplete(aang, [lesson, enters]) is None
    # Every hook a pattern, and still not "fully described": its cast goes on being audited until the enters trigger is written too.
    assert not needs_nothing_written(aang, {aang.name: [lesson]}) and needs_nothing_written(aang, {aang.name: [lesson, enters]})


def test_the_auditor_is_told_which_permanents_have_fewer_hooks_than_triggers(database, tmp_path):
    library = tmp_path / "hooks.json"
    library.write_text(json.dumps({"Tymna the Weaver": [{"kind": "static", "controller": "its controller", "text": "Lifelink"}],
                                   "Rhystic Study": [{"kind": "event_trigger", "controller": "its controller", "on": {"event": "cast", "who": "opponent"},
                                                      "text": "Whenever an opponent casts a spell, you may draw a card unless that player pays {1}."}]}))
    pod = pod_by_hand(database, tmp_path, library)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    snapshot = pod.audits.auditor.snapshot(table)
    ids = [table.game.seats[me].library[0], table.game.seats[me].library[1]]
    table.game.objects[ids[0]].name, table.game.objects[ids[1]].name = "Tymna the Weaver", "Rhystic Study"
    table.patch([{"op": "move", "objs": ids, "to": "battlefield"}], "test")
    pod.audits.rehook()
    tymna = next(table.handles[None].of("c", i) for i in table.game.battlefield if table.game.objects[i].name == "Tymna the Weaver")
    assert pod.audits.incomplete() == {tymna: "its text has 1 triggered abilities and 0 are written"}
    told = pod.audits.auditor.prompt(table, snapshot, incomplete=pod.audits.incomplete()).split("THE TABLE NOW")[1]
    line = next(text for text in told.splitlines() if text.startswith("    - Tymna the Weaver ["))
    assert "(its hooks are incomplete, its text has 1 triggered abilities and 0 are written: write its hooks again)" in line and "(hooks written)" not in line
    assert "(hooks written)" in next(text for text in told.splitlines() if text.startswith("    - Rhystic Study ["))
    assert pod.audits.undescribed() == ["Tymna the Weaver"]   # and its turn's audit is not put off behind the next turn


def test_a_hook_that_names_a_player_is_not_kept_for_other_games(database, tmp_path):
    assert names_a_player({"text": "Whenever a creature dies, Wilhelt draws a card."}, ["Wilhelt", "Pir"], "Cryptbreaker\nWhenever ...") == "Wilhelt"
    assert names_a_player({"text": "Whenever Wilhelt attacks, create a Zombie."}, ["Wilhelt"], "Wilhelt, the Rotcleaver\n...") is None   # the card's own name
    assert names_a_player({"text": "At the beginning of seat 2's upkeep, draw."}, ["Wilhelt"], "") == "seat 2"
    library = tmp_path / "hooks.json"
    pod = pod_by_hand(database, tmp_path, library)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    first = table.game.seats[me].library[0]
    table.game.objects[first].name = "Rhystic Study"
    table.patch([{"op": "move", "objs": [first], "to": "battlefield"}], "test")
    handle = next(table.handles[None].of("c", i) for i in table.game.battlefield if table.game.objects[i].name == "Rhystic Study")
    hook = {"kind": "event_trigger", "handle": handle, "source": "Rhystic Study", "on": {"event": "cast", "who": "opponent"},
            "text": f"Whenever an opponent casts a spell, {NAMES[me]} may draw a card unless that player pays {{1}}."}
    for text, kept in ((hook["text"], False), ("Whenever an opponent casts a spell, you may draw a card unless that player pays {1}.", True)):
        verdict = {**OK, "hooks": [{**hook, "text": text}]}
        pod.audits.apply_verdict(verdict, Reply(data=verdict, text="", seconds=0.0), snapshot=("", [], len(table.events)), unit=[], end=len(table.events), turn=1)
        assert ("Rhystic Study" in pod.audits.known_hooks) == kept and library.is_file() == kept
        assert bool(pod.sitting.report["audits"][-1].get("hooks_refused")) != kept
    assert any(e["text"] == hook["text"] for e in table.game.ledger) is False and len(table.game.ledger) == 1   # this game's ledger has the latest


def test_an_audit_waits_only_for_a_permanent_it_still_owes_hooks(database, tmp_path):
    """In one game 5 of 28 turn-end audits ran in the background: most of the rest waited for a land that enters tapped, which no hook describes."""
    assert _hookless("({T}: Add {R} or {W}.)\nThis land enters tapped unless you control a Mountain or a Plains.", ())                 # Clifftop Retreat
    assert _hookless("({T}: Add {U} or {R}.)\nAs this land enters, you may pay 2 life. If you don't, it enters tapped.", ())            # Steam Vents
    assert _hookless("This land enters tapped.\nCycling {3} ({3}, Discard this card: Draw a card.)", ("Cycling",))                      # a Triome
    assert _hookless("Flying, haste", ("Flying", "Haste")) and _hookless("{T}, Sacrifice this token: Add one mana of any color.", ())
    assert _hookless("Norin enters with a +1/+1 counter on it.", (), "Norin, Swift Survivalist")
    assert not _hookless("Other Zombies you control get +1/+1.", ()) and not _hookless("Whenever this creature attacks, draw a card.", ())
    assert not _hookless("Prowess", ("Prowess",)) and not _hookless("Decayed", ("Flying",))                                              # keywords that trigger
    assert not _hookless("Creatures your opponents control enter tapped.", ())
    library = tmp_path / "hooks.json"
    study = {"kind": "event_trigger", "controller": "its controller", "on": {"event": "cast", "who": "opponent"},
             "text": "Whenever an opponent casts a spell, you may draw a card unless that player pays {1}."}
    upkeep = {"kind": "event_trigger", "controller": "its controller", "text": "At the beginning of each of your postcombat main phases, you may pay X life."}
    library.write_text(json.dumps({"Rhystic Study": [study], "Tymna the Weaver": [upkeep]}))
    pod = pod_by_hand(database, tmp_path, library)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active

    def arrives(name: str, token: dict | None = None) -> None:
        if token:
            table.patch([{"op": "create_token", "token": token, "controller": me}], "test")
        else:
            first = table.game.seats[me].library[0]
            table.game.objects[first].name = name
            table.patch([{"op": "move", "objs": [first], "to": "battlefield"}], "test")
        pod.audits.rehook()
    arrives("Halimar Depths")                                           # "When this land enters, look at the top three cards": a trigger nobody has described
    assert pod.audits.undescribed() == ["Halimar Depths"]
    table.game.objects[table.game.battlefield[-1]].entered_turn -= 1
    for name, token in (("Evolving Wilds", None), ("Shorikai, Genesis Engine", None), ("Drake", {"name": "Drake", "types": "Creature — Drake", "power": 2, "toughness": 2, "text": "Flying"}),
                        ("Rhystic Study", None), ("Tymna the Weaver", None)):
        arrives(name, token)   # activated abilities only; a token with a keyword; a card that took a pattern from the library; one that took its text
        assert pod.audits.undescribed() == [], name
    arrives("Zombie", DECAYED)
    assert pod.audits.undescribed() == ["Zombie"]                              # a token whose keyword is a trigger, made as no token in the library was


def test_what_a_permanent_copied_or_chose_as_it_entered_is_never_kept_for_another_game(database, tmp_path):
    """Sakashima the Impostor copied Archon of Cruelty in one game, and the library gave every later Sakashima, and Spark
    Double, Archon's trigger and told the auditor it owed nothing more; Herald's Horn favoured Dragons in a deck of Wizards."""
    archon = {"controller": "its controller", "kind": "event_trigger", "on": {"event": "enters", "self": True, "who": "you"},
              "text": "Whenever this creature enters or attacks, target opponent sacrifices a creature or planeswalker of their choice."}
    library = tmp_path / "hooks.json"
    library.write_text(json.dumps({"Sakashima the Impostor": [archon], "Spark Double": [archon]}))   # as the real one was
    pod = pod_by_hand(database, tmp_path, library)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    assert not {"Sakashima the Impostor", "Spark Double"} & set(pod.audits.known_hooks)
    assert not needs_nothing_written(database.find("Sakashima the Impostor"), {"Sakashima the Impostor": []})   # its cast is audited
    ids = table.game.seats[me].library[:2]
    table.game.objects[ids[0]].name, table.game.objects[ids[1]].name = "Sakashima the Impostor", "Herald's Horn"
    table.patch([{"op": "move", "objs": ids, "to": "battlefield"}], "test")
    pod.audits.rehook()
    assert table.game.ledger == [] and set(pod.audits.undescribed()) == {"Sakashima the Impostor", "Herald's Horn"}
    handle = {table.game.objects[i].name: table.handles[None].of("c", i) for i in table.game.battlefield}
    verdict = {**OK, "hooks": [{**archon, "handle": handle["Sakashima the Impostor"], "source": "Sakashima the Impostor"},
                               {"kind": "static", "handle": handle["Herald's Horn"], "source": "Herald's Horn",
                                "text": "Creature spells you cast of the chosen type (Wizard) cost {1} less to cast."}]}
    pod.audits.apply_verdict(verdict, Reply(data=verdict, text="", seconds=0.0), snapshot=("", [], len(table.events)), unit=[], end=len(table.events), turn=1)
    assert len(table.game.ledger) == 2 and pod.audits.undescribed() == ["Herald's Horn"]   # this game has both; the Horn's upkeep trigger is still owed
    assert not {"Sakashima the Impostor", "Herald's Horn"} & set(pod.audits.known_hooks)
    # Outside a game nothing has been chosen: the Horn's description is kept, and a copy's is not.
    generic = {"controller": "its controller", "kind": "static", "text": "Creature spells you cast of the chosen type cost {1} less to cast."}
    pod.audits.hooks.remember({"Herald's Horn": [generic], "Spark Double": [archon]})
    assert json.loads(library.read_text()) == {"Herald's Horn": [generic]}


CRYSTAL = ("Blue spells you cast cost {1} less to cast.\nIf an opponent would mill one or more cards, they mill that many cards plus four instead.\n"
           "{4}{U}{U}, {T}: Each opponent mills cards equal to the number of cards in your hand.")
PLUS_FOUR = {"kind": "replacement", "controller": "its controller", "on": {"event": "milled", "who": "opponent"}, "adjust": {"plus": 4},
             "text": "If an opponent would mill one or more cards, they mill that many cards plus four instead."}


def test_a_replacement_sentence_is_something_to_describe_and_is_kept_with_its_adjustment(database, tmp_path):
    crystal = card("The Water Crystal", CRYSTAL, "Legendary Artifact")
    assert replacement_effects(crystal) == 1 and trigger_abilities(crystal) == 0
    assert replacement_effects(card("Archive", "If you would gain life, you gain twice that much life instead.\nIf you would draw a card except the first one "
                                               "you draw in each of your draw steps, draw two cards instead.")) == 2
    # Not the permanent's own replacement effect: reminder text, what an activated or a triggered ability does, a card in a graveyard.
    assert replacement_effects(card("Bear", "Flying (If it would die, it dies instead.)\n{2}: If this creature would be destroyed this turn, regenerate it instead.\n"
                                            "When this enters, if you would draw a card this turn, draw two instead.\n"
                                            "If this card would be put into a graveyard from anywhere, exile it instead.")) == 0
    static = {"kind": "static", "text": "Blue spells you cast cost {1} less to cast."}
    as_words = {"kind": "static", "text": PLUS_FOUR["text"]}
    assert _incomplete(crystal, [static, as_words]) == 'its text has 1 replacement effect(s) ("If ... would ..., ... instead") and 0 are written as hooks of kind replacement'
    assert _incomplete(crystal, [static, PLUS_FOUR]) is None and _incomplete(crystal, [static, {"kind": "replacement", "text": PLUS_FOUR["text"]}]) is None
    # Written as data the table applies, the card needs nothing more of an audit; as words alone it is described, and still the auditor's to read.
    assert needs_nothing_written(crystal, {crystal.name: [PLUS_FOUR]}) and not needs_nothing_written(crystal, {crystal.name: [{"kind": "replacement", "text": "..."}]})
    # One hook for one effect: the same pattern and adjustment written twice in other words is one; another adjustment, or words alone, is another.
    other_words = {**PLUS_FOUR, "text": "Opponents mill four more."}
    assert _tidy([PLUS_FOUR, other_words, {**PLUS_FOUR, "adjust": {"times": 2}}, {"kind": "replacement", "text": "a"}, {"kind": "replacement", "text": "b"}]) == [
        PLUS_FOUR, {**PLUS_FOUR, "adjust": {"times": 2}}, {"kind": "replacement", "text": "a"}, {"kind": "replacement", "text": "b"}]
    # Described before a game, it is kept; and a permanent of that card has the hook, adjustment and all, from the moment it arrives.
    library = HookLibrary(tmp_path / "hooks.json", database)

    class Describes:
        def describe(self, names):
            return {"Rhystic Study": [{**PLUS_FOUR, "controller": None}]}, None
    assert describe_cards(["Rhystic Study"], Describes(), library)["written"] == ["Rhystic Study"]
    assert json.loads((tmp_path / "hooks.json").read_text())["Rhystic Study"] == [{k: v for k, v in PLUS_FOUR.items() if k != "controller"}]
    pod = pod_by_hand(database, tmp_path / "game", tmp_path / "hooks.json")
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    from test_briefing import _place
    _place(table, me, "battlefield", "Rhystic Study")
    pod.audits.rehook()
    entry, = table.game.ledger
    assert (entry["kind"], entry["on"], entry["adjust"], entry["controller"]) == ("replacement", PLUS_FOUR["on"], {"plus": 4}, me)
    assert "[the table applies it" in " ".join(table.events[-1]["public"])


def test_granted_land_trigger_stays_on_the_copy_across_audits_and_resume(database, tmp_path):
    from test_briefing import _place

    path = tmp_path / "hooks.json"
    grant = {"kind": "event_trigger", "on": {"event": "dies", "self": True}, "text": "When this land dies, return it tapped."}
    path.write_text(json.dumps({"Forest": [grant]}))
    pod = pod_by_hand(database, tmp_path, path)
    table = pod.sitting.table
    first, second = [_place(table, 0, "battlefield", "Forest")[0] for _ in range(2)]
    library = pod.audits.hooks
    assert library.ready(first) == []
    verdict = {**OK, "hooks": [{**grant, "source": "Forest", "handle": table.handles[None].of("c", first.id)}]}
    pod.audits.apply_verdict(verdict, Reply(data=verdict, text="", seconds=0), snapshot=("", [], len(table.events)), unit=[], end=len(table.events), turn=1)
    assert [entry["source"] for entry in table.game.ledger] == [first.id]
    assert library.ready(second) == [] and json.loads(path.read_text())["Forest"] == []
    resumed = HookLibrary(None, database)
    assert first.id in resumed.learn_ledger(table.game) and resumed.ready(second) == []
