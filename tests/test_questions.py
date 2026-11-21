"""Who is asked a question without tools, and who is passed for unasked: a seat is asked only what it could answer otherwise."""

from __future__ import annotations

import re

from test_briefing import _place
from test_hooks import pod_by_hand
from test_plan import Scripted, main_phase, play

from fcsim.play.options import nothing_to_counter, options


def test_what_a_seat_could_do_is_read_from_its_mana_its_cards_and_its_permanents(database, tmp_path):
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    seat = (me + 1) % 3

    def could():
        return options(table, database, seat)
    assert not could() and could().said() == "nothing"                         # seven lands in hand and nothing in play
    _place(table, seat, "hand", "Opt")
    _place(table, seat, "hand", "Time Warp")
    assert not could()                                                          # an instant, and no mana for it
    island, second = _place(table, seat, "battlefield", {"card": "Island", "count": 2})
    assert could().cast == ["Opt"] and not could().use and not could().unsure   # the instant its mana pays for; a sorcery is no response
    island.tapped = second.tapped = True
    assert not could()
    # An activated ability: its tap, its mana, and whatever else it costs taken to be payable. A mana ability is no response.
    delta, = _place(table, seat, "battlefield", "Polluted Delta")
    _place(table, seat, "battlefield", "Sol Ring")
    assert could().use == ["Polluted Delta ({T}, Pay 1 life, Sacrifice this land)"] and could().said() == "activate Polluted Delta ({T}, Pay 1 life, Sacrifice this land)"
    delta.tapped = True
    assert not could()
    hero, = _place(table, seat, "battlefield", "Thrasios, Triton Hero")
    assert not could()                                                          # {4}, and Sol Ring makes two
    island.tapped = second.tapped = False
    assert could().use == ["Thrasios, Triton Hero ({4})"] and could().cast == ["Opt"]
    table.game.objects.pop(hero.id) and table.game.battlefield.remove(hero.id)
    # What the table cannot read is said, and the seat is asked for it: a permanent turned face down, a card with a note on it in exile.
    island.face_down = True
    assert could().unsure == ["a face-down permanent"] and could().said() == "cast Opt; not read by the table: a face-down permanent"
    island.face_down = False
    bolt, = _place(table, seat, "exile", {"card": "Lightning Bolt", "notes": ["May be played this turn."]})
    assert could().unsure == ["Lightning Bolt (from exile)"]
    table.game.objects.pop(bolt.id) and table.game.seats[seat].exile.remove(bolt.id)
    # An effect of its own that keeps unspent mana makes tapping for mana something to do.
    table.game.ledger.append({"kind": "static", "text": "You don't lose unspent blue mana as steps and phases end.", "source": second.id, "controller": seat})
    assert "its mana (an effect of its own keeps unspent mana)" in could().use
    table.game.ledger.clear()
    # Where the table's count of the mana may be short, a card it cannot pay for is not ruled out.
    island.tapped = second.tapped = True
    table.game.objects[next(i for i in table.game.battlefield if table.game.objects[i].name == "Sol Ring")].tapped = True
    assert not could()
    table.game.ledger.append({"kind": "static", "text": "Instant spells you cast cost {1} less to cast.", "source": second.id, "controller": seat})
    assert could().unsure == ["Opt (what it costs here)"]


def test_a_card_that_only_counters_a_spell_is_no_option_without_a_spell_it_could_counter(database, tmp_path):
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    seat = (me + 1) % 3
    _place(table, seat, "hand", "Counterspell")
    _place(table, seat, "battlefield", {"card": "Island", "count": 2})
    assert not options(table, database, seat)                                   # an empty stack
    table.act(me, "add_trigger", {"text": "Whenever a test begins, draw a card."})
    assert not options(table, database, seat)                                   # an ability is no spell
    ring = _place(table, me, "hand", "Sol Ring")[0]
    table.act(me, "cast", {"card": table.handles[me].of("c", ring.id), "payment": {"note": "this test pays"}, "because": "this test casts it above the trigger"})
    assert options(table, database, seat).cast == ["Counterspell"]
    # What a card says of the spell it counters is held to the spells on the stack only where it is a card type.
    assert not nothing_to_counter(table, "Counter target noncreature spell.") and nothing_to_counter(table, "Counter target creature spell.")
    assert not nothing_to_counter(table, "Counter target artifact spell.") and nothing_to_counter(table, "Counter target nonartifact spell. Draw a card.")
    assert not nothing_to_counter(table, "Counter target blue spell.") and not nothing_to_counter(table, "Counter target spell or ability.")
    assert not nothing_to_counter(table, "Destroy target creature.") and not nothing_to_counter(table, "Choose one —\n• Counter target spell.\n• Draw two cards.")


def test_where_and_when_an_ability_can_be_activated_is_the_card_datas_to_read_and_the_drivers_to_ask():
    """What a seat could activate was parsed from each card's text by the driver, reminder text and all. The table is told
    every activated ability with its cost as facts (`Card.table_facts`); the zone an ability functions in and whether it
    is a sorcery's in its timing are read there too, a keyword's from its rule, and the driver asks."""
    from fcsim.cards.model import activated_abilities
    text = ("Flying\nCycling {2} ({2}, Discard this card: Draw a card.)\n{1}{R}, {T}: This creature deals 1 damage to any target.\n"
            "Channel — {1}{G}, Discard this card: Destroy target artifact.\nEquip {2} ({2}: Attach to target creature you control. Equip only as a sorcery.)\n"
            "Lands you control have \"{T}: Add one mana of any color.\"\n−2: Draw a card.\nUnearth {B}\n{2}{B}: Return this card from your graveyard to your hand.\n"
            "{G}: Regenerate this creature. Activate only during your turn.\n{3}, Exile this card from your hand: Draw a card. Activate only as a sorcery.")
    assert [(a["cost"], a["zone"], a["timing"]) for a in activated_abilities(text, "A Made-Up Card")] == [
        ("{2}, Discard this card", "hand", None), ("{1}{R}, {T}", "battlefield", None), ("{1}{G}, Discard this card", "hand", None), ("{2}", "battlefield", "sorcery"),
        ("−2", "battlefield", "sorcery"), ("{B}", "graveyard", "sorcery"), ("{2}{B}", "graveyard", None), ("{G}", "battlefield", "own_turn"),
        ("{3}, Exile this card from your hand", "hand", "sorcery")]


def test_an_ability_is_an_option_only_where_its_card_is_and_when_it_can_be_activated(database, tmp_path):
    from test_table_payment import facts
    made_up = {"Cycler": facts("Cycler", "Draw two cards.\nCycling {U} ({U}, Discard this card: Draw a card.)", type_line="Instant", cost="{4}{U}", keywords=["Cycling"]),
               "Boots": facts("Boots", "Equipped creature has haste.\nEquip {0}", type_line="Artifact — Equipment", cost="{2}", keywords=["Equip"]),
               "Walker": facts("Walker", "+1: Draw a card.\n−2: Target player draws a card.", type_line="Legendary Planeswalker — Jace", cost="{1}{U}{U}", loyalty="3"),
               "Pinger": facts("Pinger", "{4}: Put a +1/+1 counter on this creature.\nRemove a +1/+1 counter from this creature: It deals 1 damage to any target.",
                               type_line="Artifact Creature — Construct", cost="{X}{X}", power="0", toughness="0")}
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    seat, told = (me + 1) % 3, table.card_lookup
    table.card_lookup = table.game._lookup = lambda name: made_up.get(name) or told(name)

    def could():
        return options(table, database, seat)
    _place(table, seat, "battlefield", {"card": "Island", "count": 3})
    cycler, = _place(table, seat, "hand", "Cycler")
    assert could().use == ["Cycler ({U}, Discard this card, from its hand)"] and not could().cast      # five mana to cast it, and three Islands: it can be cycled
    table.game.seats[seat].hand.remove(cycler.id)
    table.game.seats[seat].graveyard.append(cycler.id)
    cycler.zone, cycler.public = "graveyard", True
    assert not could()                                                           # cycling functions in a hand, and nowhere else
    _place(table, seat, "battlefield", "Boots")
    _place(table, seat, "battlefield", {"card": "Walker", "counters": {"loyalty": 3}})
    assert not could()                                                           # equip is a sorcery's in its timing, and so is a loyalty ability: neither is a response
    pinger, = _place(table, seat, "battlefield", "Pinger")
    assert not could()                                                           # {4} with three Islands, and no counter on it to take off
    pinger.counters["+1/+1"] = 1
    assert could().use == ["Pinger (Remove a +1/+1 counter from this creature)"]
    table.game.seats[seat].life = 0                                              # what a cost has its player pay in life it must have
    delta, = _place(table, seat, "battlefield", "Polluted Delta")
    assert could().use == ["Pinger (Remove a +1/+1 counter from this creature)"]
    table.game.seats[seat].life = 1
    assert "Polluted Delta ({T}, Pay 1 life, Sacrifice this land)" in could().use


def cast_a_rock(pod, me, at, others: Scripted, *more) -> None:
    """`me` casts Sol Ring, and whatever `more` its script goes on to do: the others are asked whether they respond, or passed for."""
    play(pod, me, Scripted(lambda tool, _: [tool("cast", card=at["Sol Ring"], payment="auto", resolves="auto_permanent"), *(step(tool) for step in more)]), others)


def test_a_seat_with_nothing_it_could_do_is_passed_for_and_one_that_holds_an_instant_is_asked(database, tmp_path):
    pod, me, at, _ = main_phase(database, tmp_path)
    table, holder, other = pod.sitting.table, (me + 1) % 3, (me + 2) % 3
    _place(table, holder, "hand", "Opt")
    _place(table, holder, "battlefield", "Island")
    _place(table, other, "battlefield", {"card": "Island", "count": 3})         # untapped lands, a hand of lands: the old rule asked
    others = Scripted()
    cast_a_rock(pod, me, at, others)
    asked = pod.sitting.report["triage"]
    assert [(r["seat"], r["about"], r["holding"]) for r in asked] == [(holder, "Sol Ring", ["Opt"])] and "You could cast now: Opt." in others.prompts[0]
    assert pod.sitting.report["spared"] == {"nothing it could do": 1}
    assert "Sol Ring" in {table.game.objects[i].name for i in table.game.battlefield}       # both passed, one of them unasked


def test_an_ability_activated_again_in_a_turn_is_asked_about_once_unless_the_seat_wants_asking_again(database, tmp_path):
    def again(tool):
        return [tool("activate", source=at["Llanowar Elves"], ability="{0}: This creature gets +0/+0 until end of turn."), tool("resolve", finish=True)]
    for ask_again, questions in ((False, 1), (True, 3)):
        pod, me, at, _ = main_phase(database, tmp_path / str(ask_again))
        table, holder = pod.sitting.table, (me + 1) % 3
        _place(table, holder, "hand", "Opt")
        _place(table, holder, "battlefield", "Island")
        others = Scripted(answers={"respond": {"respond": False, "ask_again": ask_again, "why": "scripted"}})
        play(pod, me, Scripted(lambda tool, _: [again(tool), again(tool), again(tool)]), others)
        asked = pod.sitting.report["triage"]
        assert [(r["seat"], r["about"]) for r in asked] == [(holder, "Llanowar Elves")] * questions
        assert "activated again this turn, the table passes for you again unasked" in others.prompts[0]
        assert pod.sitting.report["spared"].get("an ability it let resolve, activated again", 0) == 3 - questions
        assert sum(1 for e in table.events if e["tool"] == "activate") == 3 and not table.game.stack       # all three resolved


def test_an_ability_let_by_is_asked_about_again_when_it_is_aimed_at_the_seat(database, tmp_path):
    pod, me, at, _ = main_phase(database, tmp_path)
    table, holder = pod.sitting.table, (me + 1) % 3
    _place(table, holder, "hand", "Opt")
    _place(table, holder, "battlefield", "Island")

    def ping(tool, **more):
        return [tool("activate", source=at["Llanowar Elves"], ability="{0}: This creature deals 1 damage to any target.", **more), tool("resolve", finish=True)]
    others = Scripted()                                                         # it passes, and does not ask to be asked again
    play(pod, me, Scripted(lambda tool, _: [ping(tool, targets=[{"seat": (me + 2) % 3}]), ping(tool, targets=[{"seat": (me + 2) % 3}]), ping(tool, targets=[{"seat": holder}])]), others)
    assert [r["seat"] for r in pod.sitting.report["triage"]] == [holder, holder] and len(others.prompts) == 2    # the first, and the one aimed at it
    assert pod.sitting.report["spared"] == {"nothing it could do": 3, "an ability it let resolve, activated again": 1}


def test_a_seat_that_wants_its_tools_for_its_triggers_is_asked_once_and_then_woken(database, tmp_path):
    """A seat that answered "wake" to the question about its waiting triggers inside another player's session was asked the
    same question again by the main loop, three times in one game."""
    pod, me, at, _ = main_phase(database, tmp_path)
    table, other = pod.sitting.table, (me + 1) % 3

    def wakes(prompt: str) -> dict:
        return {"triggers": [{"pending": handle, "action": "wake", "because": "it has a target"} for handle in re.findall(r"^- \[(t\d+)\]", prompt, re.M)]}
    others = Scripted(answers={"triggers": wakes})
    table.queue_trigger(other, "Whenever a player casts an artifact spell, you may have target player draw a card.")
    cast_a_rock(pod, me, at, others)
    assert [r["about"] for r in pod.sitting.report["triage"]] == ["its waiting triggers"] and table.expected() == [(other, "triggers")]
    assert pod.scheduler.settle() == "wake" and len(pod.sitting.report["triage"]) == 1 and len(others.prompts) == 1      # the main loop does not ask again
    assert pod.sitting.report["spared"] == {"its waiting triggers, which it had asked its tools for": 1}


def test_blue_mana_keeps_priority_for_the_blue_half_of_fire_ice(database, tmp_path):
    table = pod_by_hand(database, tmp_path).sitting.table
    seat = (table.game.turn.active + 1) % 3
    card, = _place(table, seat, "hand", "Fire // Ice")
    _place(table, seat, "battlefield", {"card": "Island", "count": 2})
    assert options(table, database, seat).cast == ["Ice (cast with half=Ice)"]
    assert [offer["half"] for offer in table.affordable(seat) if offer["name"] == card.name] == ["Ice"]
    spell = {"card": table.handles[seat].of("c", card.id), "payment": "auto"}
    while table.expected() != [(seat, "priority")]:
        assert table.act(table.expected()[0][0], "pass_priority")["ok"]
    assert table.act(seat, "cast", spell)["error"]["code"] == "bad_half"
    assert table.act(seat, "cast", {**spell, "half": "Ice"})["ok"]
    assert table.game.stack[-1].source_name == "Ice"
