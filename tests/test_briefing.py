"""What a seat is told at the start of a wake and when a wake carries on: sizes kept down, and facts counted for it."""

from __future__ import annotations

import json

from test_hooks import database, pod_by_hand  # noqa: F401 - `database` is the fixture

from fcsim.audit.suite import _place as _put


def _place(table, seat: int, zone: str, spec) -> list:
    """Put cards straight into a zone, as the audit suite sets its boards up, with the type line the table would have been told."""
    made = _put(table, seat, zone, spec)
    for obj in made:
        obj.type_line = (table.card_lookup(obj.name) or {}).get("type_line", "")
    return made


def cards_section(briefing: str) -> str:
    return briefing.split("CARDS IN PLAY")[1].split("YOUR NOTES")[0]


def test_cards_in_graveyards_and_exile_are_named_and_only_the_live_ones_are_given_in_full(database, tmp_path):  # noqa: F811
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    _place(table, me, "battlefield", "Rhystic Study")
    _place(table, me, "graveyard", "Counterspell")
    bolt, = _place(table, (me + 1) % 3, "graveyard", "Lightning Bolt")
    _place(table, me, "exile", "Time Warp")
    told = pod.sitting.briefing(me)
    assert "graveyard (top first): Counterspell" in told and "exile: Time Warp" in told                 # named, where the table is described
    assert "Rhystic Study {2}{U} — Enchantment" in cards_section(told) and "Whenever an opponent casts a spell" in cards_section(told)
    assert "Counter target spell." not in told and "Lightning Bolt deals 3 damage" not in told and "extra turn" not in told
    assert "lookup_card has their text" in told
    # A card something in play still speaks of is given in full: here a continuing effect on the ledger names it.
    table.game.ledger.append({"kind": "static", "text": "You may cast Lightning Bolt from a graveyard this turn.", "source": None, "controller": me})
    assert "Lightning Bolt deals 3 damage to any target." in cards_section(pod.sitting.briefing(me)) and "Counter target spell." not in pod.sitting.briefing(me)
    assert bolt.name in pod.sitting.reference(me) and "Counterspell" not in pod.sitting.reference(me)
    # A commander in its command zone has its handle beside its name: it is cast from there. One pilot wrote "c?" for it.
    mine = table.view(me)["seats"][me]["command"][0]
    assert f"  command: {mine['name']} [{mine['handle']}]" in told


def test_what_a_seat_alone_was_told_is_not_repeated_at_length_in_the_news(database, tmp_path):  # noqa: F811
    """A library looked through is ninety names in the result of the look, and was ninety names again in the news that
    headed the next result."""
    from fcsim.play import briefing as brief
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    seen = len(table.events)
    table.act(me, "act", {"because": "A made-up effect: look at my library.", "mutations": [{"op": "look", "from": {"seat": me, "zone": "library", "position": "top", "count": 90}}]})
    news = brief.news(table, me, seen)
    assert "look(s) at 90 card(s)" in news and "(the call's own result had the rest)" in news and len(news) < 700
    assert len(" ".join(table.events[-1]["private"][str(me)])) > 700               # the table told it all, once


def test_a_wake_that_carries_on_is_told_the_table_and_only_the_cards_that_are_new(database, tmp_path):  # noqa: F811
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    _place(table, me, "battlefield", "Rhystic Study")
    known = pod.sitting.shown(me)
    first, again = pod.sitting.briefing(me), pod.sitting.briefing(me, known=known)
    assert "THE TABLE (" in again and "YOUR HAND" in again and "STANDINGS" in again and "WHAT YOUR UNTAPPED MANA CAN PAY FOR" in again
    assert "CARDS IN PLAY" not in again and "YOUR NOTES" not in again and "WHAT YOU HAVE ALREADY DONE" not in again and "Whenever an opponent casts" not in again
    assert len(again) < len(first)
    _place(table, (me + 1) % 3, "battlefield", "Sol Ring")
    again = pod.sitting.briefing(me, known=known)
    assert again.split("CARDS NEW SINCE YOUR BRIEFING")[1].strip().splitlines() == ["Sol Ring {1} — Artifact", "    {T}: Add {C}{C}."]


def test_the_briefing_says_whether_the_land_for_the_turn_is_played_and_what_the_mana_pays_for_together(database, tmp_path):  # noqa: F811
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    assert "LAND FOR THE TURN: not played yet. You hold " in pod.sitting.briefing(me) and "LAND FOR THE TURN" not in pod.sitting.briefing((me + 1) % 3)
    land = next(c["handle"] for c in table.view(me)["seats"][me]["hand"]["cards"])
    table.act(me, "play_land", {"card": land})
    assert "LAND FOR THE TURN: you have played 1 this turn, and still hold " in pod.sitting.briefing(me)
    for seat in table.game.seats:   # a hand the sums can be checked on: four Islands in play, and three spells of one, two and three mana
        for i in list(seat.hand) if seat.index == me else []:
            seat.hand.remove(i)
            seat.library.append(i)
            table.game.objects[i].zone = "library"
    _place(table, me, "battlefield", {"card": "Island", "count": 3})
    for name in ("Opt", "Counterspell", "Rhystic Study"):
        _place(table, me, "hand", name)
    told = pod.sitting.briefing(me)
    assert "LAND FOR THE TURN: you have played 1 this turn." in told
    assert "Your untapped mana comes to 4 (of which could be U 3, G 1)." in told
    together = [line for line in told.splitlines() if line.startswith("- together: ")]
    assert together == ["- together: Opt + Rhystic Study (4 of the 4)", "- together: Opt + Pir, Imaginative Rascal (4 of the 4)",
                        "- together: Opt + Counterspell (3 of the 4)"]                     # the fullest first, and never three: that is six or more


def test_standings_and_lethal_are_counted_only_from_what_the_table_knows(database, tmp_path):  # noqa: F811
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    victim, other = (me + 1) % 3, (me + 2) % 3
    _place(table, me, "battlefield", {"card": "Llanowar Elves", "count": 4})
    table.game.seats[victim].life = 3
    table.game.seats[other].commander_damage["Talrand, Sky Summoner (Talrand)"] = 12
    told = pod.sitting.briefing(me)
    standings = told.split("STANDINGS")[1].split("\n\n")[0]
    assert f"- {table.game.seats[me].name} (you): 40 life; " in standings and "4 creature(s) with 4 power" in standings
    assert f"- {table.game.seats[victim].name}: 3 life; 7 card(s) in hand; 0 creature(s) with 0 power" in standings
    assert "12 commander damage from Talrand, Sky Summoner (Talrand) (9 more is lethal)" in standings
    before = told.split("BEFORE YOU ATTACK")[1].split("\n\n")[0]
    assert f"- LETHAL on {table.game.seats[victim].name}, by the table's numbers: all 4 of your creatures that can attack have 4 power" in before
    assert "4 gets through against 3 life" in before and f"LETHAL on {table.game.seats[other].name}" not in before and "Whatever attacks now without vigilance" in before
    # Two untapped creatures could each stop one attacker: two get through, which is not three. Nothing is claimed.
    blockers = _place(table, victim, "battlefield", {"card": "Llanowar Elves", "count": 2})
    assert "LETHAL" not in pod.sitting.briefing(me)
    for obj in blockers:
        obj.tapped = True
    assert "LETHAL on" in pod.sitting.briefing(me)
    # With an effect in play that could bend combat, the sum is not certain, and nothing is said.
    table.game.ledger.append({"kind": "static", "text": "Prevent all combat damage that would be dealt to you.", "source": None, "controller": victim})
    assert "LETHAL" not in pod.sitting.briefing(me)
    assert "LETHAL" not in pod.sitting.briefing(victim) and "BEFORE YOU ATTACK" not in pod.sitting.briefing(victim)   # only on one's own turn


def test_the_result_that_carries_a_wake_on_shows_the_table_again_but_not_the_cards_it_already_gave(database, tmp_path):  # noqa: F811
    from fcsim.tools import SeatTools
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    _place(table, me, "battlefield", "Rhystic Study")
    handle = table.open_wake(me, "priority")
    pod.sessions.current.update(tools=SeatTools(table, me, handle, database=database), token="t", wake=handle, seat=me, ended=False, replies=0, shown=pod.sitting.shown(me))
    _, call = pod.sessions.tools_for("t")
    result = call("r1", "pass_priority", {})                       # nobody has anything to do: the table moves on a step and waits for this seat again
    assert table.game.turn.step == "begin_combat" and "carry_on" in result and result["pen"]["seats"] == [me]
    assert "THE TABLE (" in result["table"] and "YOUR HAND" in result["table"] and "LAND FOR THE TURN" in result["table"]
    assert "CARDS IN PLAY" not in result["table"] and "YOUR NOTES" not in result["table"] and "Whenever an opponent casts" not in result["table"]


def test_mana_that_pays_only_for_some_things_is_told_apart_and_sums_the_table_is_unsure_of_are_said_to_be(database, tmp_path):  # noqa: F811
    from fcsim.play import briefing as brief
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    _place(table, me, "battlefield", "Sol Ring")
    _place(table, me, "hand", "Opt")
    assert "Your untapped mana comes to 2 (of which could be C 2)." in pod.sitting.briefing(me) and "not all of it counted" not in pod.sitting.briefing(me)
    told, only = table.card_lookup, {"restricted": True, "restriction": "Spend this mana only to cast artifact spells.", "spells": [["artifact"]]}
    table.card_lookup = lambda name: {**told(name), "mana": [{**ability, **only} for ability in told(name)["mana"]]} if name == "Sol Ring" else told(name)
    said = pod.sitting.briefing(me)
    assert "Your untapped mana comes to 0." in said and "gives 2 where its mana may be spent, and 0 of that pays for anything. Spend this mana only to cast artifact spells." in said
    assert "- nothing" in said.split("WHAT YOUR UNTAPPED MANA CAN PAY FOR")[1].split("Your untapped mana")[0]      # Opt is no artifact

    class Sums:
        """A table that has worked a damage step out."""
        def __init__(self, **more):
            self.more = more

        def proposed_damage(self, seat):
            return {"lines": ["Llanowar Elves deals 1 to Pir"], "first_strike_step": False, "basis": ["printed values and counters"], "changed": [],
                    "unsure": [], "needs_your_choice": [], **self.more}
    assert "Call combat_damage with as_proposed true to deal exactly this" in brief.arithmetic(Sums(), me)
    unsure = brief.arithmetic(Sums(unsure=['Fog Bank says "Prevent all combat damage that would be dealt to and dealt by this creature."']), me)
    assert "The table is NOT sure of these sums: Fog Bank says" in unsure and "give the `assignments` yourself" in unsure and "to deal exactly this" not in unsure
    assert "(changed as it is dealt: Pir: 1, times 2 for Furnace of Rath)" in brief.arithmetic(Sums(changed=["Pir: 1, times 2 for Furnace of Rath"]), me)


def test_a_pilot_is_told_which_cards_its_primer_speaks_of_that_its_list_no_longer_has_as_the_workshop_reads_a_primer(database, tmp_path):  # noqa: F811
    from fcsim.play import briefing as brief
    pod = pod_by_hand(database, tmp_path)
    decks, names = pod.sitting.decks, pod.sitting.names
    primer = "## Gameplan\nHold Counterspell for their bomb, and keep Rhystic Study out. Opt early. Do not Cultivate into a counter; Island is your only land."
    told = brief.system_prompt(0, names, decks, [primer, "", ""], "Always cultivate your mana before you attack.", database)
    notice = told.split("This guidance was written for an earlier list.")[1].split("\n")[0]
    # A one-word name is a card where it can hardly be a word (a capital in mid-sentence), and a word where the general guide uses it as one.
    assert "NOT in your deck now: Counterspell, Rhystic Study." in notice and "Opt" not in notice and "Island" not in notice
    assert "Cultivate" in brief.system_prompt(0, names, decks, [primer, "", ""], "", database).split("earlier list.")[1].split("\n")[0]
    assert "earlier list" not in brief.system_prompt(0, names, decks, ["Keep Island up.", "", ""], "", database)


def test_the_briefing_says_what_a_castable_card_costs_besides_and_the_pilot_record_tells_mana_alone_apart():
    from fcsim.play import briefing as brief
    from fcsim.play.pilotlog import MEASURES, render_pilot
    assert brief._beside_mana({"name": "Opt"}) == ""
    assert brief._beside_mana({"name": "Diabolic Intent", "also": "sacrifice a creature"}) == " (and its additional cost, which you can pay: sacrifice a creature)"
    assert "by mana alone: it also costs \"exile a creature card from your graveyard\", which the table could not check" in brief._beside_mana(
        {"name": "Pact", "also": "exile a creature card from your graveyard", "unchecked": True})
    assert brief._beside_mana({"name": "Opt", "costs": ["Treasure: it is sacrificed"]}) == " (as the table would pay: Treasure: it is sacrificed)"
    turn = {"turn": 3, "round": 1, "life": 40, "hand": 5, "lands": 3, "other_sources": 0, "played_land": True, "cast": [], "could_attack": [], "attacked_with": 0,
            "untapped_blockers": {}, "lands_in_hand_at_end": [], "untapped_sources": 3, "castable_left": [], "castable_left_at_instant_speed": [],
            "castable_by_mana_alone": ["Pact"], "hand_at_end": 5, "creatures_left_untapped": 0, "life_at_end": 40}
    assert not MEASURES["castable_left"].shows(turn)                                   # counted in nothing: the table cannot say it was castable
    totals = {"turns": 1, **{m.total: 0 for m in MEASURES.values()}, "life_lost_after_such_turns": 0}
    told = render_pilot({"seats": [{"name": "Ann", "kept": None, "turns": [turn], "left": None, "totals": totals}]}, 0)
    assert "ended with 3 mana source(s) untapped (the mana alone for Pact, whose additional cost the table cannot check)" in told


def _board(database, battlefield: list, hand: list[str]):  # noqa: F811
    from fcsim.audit import build
    return build({"id": "board", "about": "", "battlefield": {"Ann": battlefield}, "hand": {"Ann": hand}, "script": [], "expect": {}}, database)


def test_what_the_mana_pays_for_is_named_and_paid_by_the_table_and_a_set_is_given_payments_only_where_the_tables_own_choice_could_fail(database):  # noqa: F811
    """The payments printed for each card alone tapped the same lands, and a pilot that copied two of them was refused the
    second. Nothing is printed to copy: "auto" pays. What the block claims is played here, every order of every set."""
    from fcsim.play import briefing as brief
    lands, hand = ["Forest", "Island"], ["Sol Ring", "Opt", "Llanowar Elves", "Wrath of God"]
    table, runner = _board(database, lands, hand)
    said = brief._payable(table, 0)
    assert "Pay with \"payment\": \"auto\" and the table taps for you." in said[1] and "Treasures" not in said[1]
    assert said[2:6] == ["- Sol Ring", "- Opt", "- Llanowar Elves", "Your untapped mana comes to 2 (of which could be U 1, G 1)."]       # a name each, and no payment to copy
    sets = {tuple(line.split(": ")[1].split(" (")[0].split(" + ")): line for line in said[6:]}
    assert set(sets) == {("Sol Ring", "Opt"), ("Sol Ring", "Llanowar Elves"), ("Opt", "Llanowar Elves")}
    chosen = [names for names, line in sets.items() if "but only as paid here" in line]
    assert len(chosen) == 1 and "Sol Ring" in chosen[0]          # {1} is paid with one land or the other: one of the cards beside it would be left without its colour

    def cast(on, at, names, payments) -> list[dict]:
        return [on.act(0, "cast", {"card": at.handle(0, f"@{name}"), "payment": payment, "because": "tried"}) for name, payment in zip(names, payments, strict=True)]
    for names in sets:          # the table's own choice pays for every set not given payments, in either order, and in one order at least fails the set that is
        played = [cast(*_board(database, lands, hand), order, ["auto", "auto"]) for order in (names, names[::-1])]
        assert all("ok" in result for results in played for result in results) == (names not in chosen)
    given = [json.loads(part.split(" ", len(name.split()))[-1]) for name, part in zip(chosen[0], sets[chosen[0]].split("needs: ")[1].split("; "), strict=True)]
    assert given == [{"tap": offer["tap"]} for offer in table.payments_together(0, list(chosen[0]))]
    assert all("ok" in result for result in cast(table, runner, chosen[0], given))        # and the payments it is given are the table's, and work


def test_a_payment_the_table_chooses_taps_nothing_the_cost_is_paid_without_and_keeps_colours_only_for_what_could_still_be_cast(database):  # noqa: F811
    table, runner = _board(database, ["Forest", "Sol Ring"], ["Arcane Signet"])
    assert "tapping Sol Ring." in table.act(0, "cast", {"card": runner.handle(0, "@Arcane Signet"), "payment": "auto"})["log"][0]   # not the Forest as well: three mana for {2}
    # Counterspell and Time Warp cannot be cast this turn, so their four blue symbols are nothing to keep the Island for; the Elves can be, and want the Forest.
    table, runner = _board(database, ["Island", "Forest"], ["Sol Ring", "Llanowar Elves", "Counterspell", "Time Warp"])
    assert "tapping Island." in table.act(0, "cast", {"card": runner.handle(0, "@Sol Ring"), "payment": "auto"})["log"][0]
    assert [a["name"] for a in table.affordable(0)] == ["Llanowar Elves"]


def test_the_attacks_nothing_untapped_could_block_are_listed_as_the_table_counts_them_and_nothing_is_said_where_there_is_none(database, tmp_path):  # noqa: F811
    """In the first model run of the suite a pilot kept home a token it was to sacrifice at the end step although one
    opponent had no untapped creature. The briefing states which attacks are open; whether to make one stays the pilot's."""
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    bob, cat = (me + 1) % 3, (me + 2) % 3
    names, both = pod.sitting.names, " or ".join(pod.sitting.names[seat] for seat in sorted((bob, cat)))
    assert "Open attacks" not in pod.sitting.briefing(me)                                  # no creature: no line
    elves, = _place(table, me, "battlefield", "Llanowar Elves")
    handle = table.handles[me].of("c", elves.id)
    assert f"- Open attacks (nothing untapped of that player's could block it): Llanowar Elves [{handle}] (1 power) at {both}." in pod.sitting.briefing(me)
    blocker, = _place(table, bob, "battlefield", "Llanowar Elves")
    assert f"Llanowar Elves [{handle}] (1 power) at {names[cat]}." in pod.sitting.briefing(me)             # Bob has an untapped creature that could block it
    blocker.tapped = True
    assert f"at {both}." in pod.sitting.briefing(me)
    assert table.open_attacks(me) == [{"id": elves.id, "card": handle, "name": "Llanowar Elves", "power": 1, "at": sorted((bob, cat))}]
    elves.entered_turn = table.game.turn.number                                            # summoning sick: it could not attack at all
    assert "Open attacks" not in pod.sitting.briefing(me) and table.attackers(me) == []
    assert "Open attacks" not in pod.sitting.briefing(bob)                                 # and only on one's own turn, before attackers are declared
