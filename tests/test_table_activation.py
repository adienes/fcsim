"""An activated ability's own cost, paid by the table as the ability is activated (R46, rules version 15).

Game 0211: Scalding Tarn was activated and stayed on the battlefield untapped, and Windbrisk Heights was tapped for
mana after its own "{W}, {T}" ability had been used without tapping it. The cards are read from their text by the
card data's own reader, so each test runs from oracle text to the table."""

from __future__ import annotations

import pytest

from fcsim.cards.model import Card, activated_abilities, cost_facts
from fcsim.table import ScriptedRunner, Table, ledger, mana
from test_table_fixes import replays
from test_table_payment import facts, in_play, position, tapped

FETCH = "{T}, Pay 1 life, Sacrifice this land: Search your library for an Island or Mountain card, put it onto the battlefield, then shuffle."
HEIGHTS = "{W}, {T}: You may play the exiled card without paying its mana cost if you attacked with three or more creatures this turn."
OVERSEER = "{T}: Put a +1/+1 counter on each artifact creature you control."
PING = "Remove a +1/+1 counter from this creature: It deals 1 damage to any target."
SEER = "Sacrifice a creature: Scry 1."
ARISTOCRAT = "Sacrifice another creature: This creature gains protection from the color of your choice until end of turn."
ZOMBIES = "Tap three untapped Zombies you control: You draw a card and you lose 1 life."
STATION_2 = "{1}, {T}, Sacrifice a land: Draw two cards. You may play an additional land this turn."
MORE = {
    "Scalding Tarn": facts("Scalding Tarn", FETCH, type_line="Land"),
    "Windbrisk Heights": facts("Windbrisk Heights", "This land enters tapped.\n{T}: Add {W}.\n" + HEIGHTS, type_line="Land", produced="W"),
    "Steel Overseer": facts("Steel Overseer", OVERSEER, type_line="Artifact Creature — Construct", cost="{2}", power="1", toughness="1"),
    "Walking Ballista": facts("Walking Ballista", "This creature enters with X +1/+1 counters on it.\n{4}: Put a +1/+1 counter on this creature.\n" + PING,
                              type_line="Artifact Creature — Construct", cost="{X}{X}", power="0", toughness="0"),
    "Viscera Seer": facts("Viscera Seer", SEER + " (Look at the top card of your library. You may put that card on the bottom.)", type_line="Creature — Vampire Wizard", cost="{B}",
                          power="1", toughness="1"),
    "Cartel Aristocrat": facts("Cartel Aristocrat", ARISTOCRAT, type_line="Creature — Human Advisor", cost="{W}{B}", power="2", toughness="2"),
    "Cryptbreaker": facts("Cryptbreaker", "{1}{B}, {T}, Discard a card: Create a 2/2 black Zombie creature token.\n" + ZOMBIES, type_line="Creature — Zombie", cost="{B}",
                          power="1", toughness="1"),
    "Hearthhull, the Worldseed": facts("Hearthhull, the Worldseed", "Station (Tap another creature you control: Put charge counters equal to its power on this Spacecraft. Station "
                                       "only as a sorcery. It's an artifact creature at 8+.)\n2+ | " + STATION_2 + "\n8+ | Flying, vigilance, haste\nWhenever you sacrifice a land, "
                                       "each opponent loses 2 life.", type_line="Legendary Artifact — Spacecraft", cost="{1}{B}{R}{G}", power="6", toughness="7", keywords=["Station"]),
    "Tezzeret the Seeker": facts("Tezzeret the Seeker", "+1: Untap up to two target artifacts.\n−X: Search your library for an artifact card with mana value X or less, put it onto "
                                 "the battlefield, then shuffle.\n−5: Artifacts you control become artifact creatures with base power and toughness 5/5 until end of turn.",
                                 type_line="Legendary Planeswalker — Tezzeret", cost="{3}{U}{U}", loyalty="4"),
    "Renewed Faith": facts("Renewed Faith", "You gain 6 life.\nCycling {1}{W} ({1}{W}, Discard this card: Draw a card.)\nWhen you cycle this card, you may gain 2 life.",
                           type_line="Instant", cost="{2}{W}", keywords=["Cycling"]),
    "Lightning Greaves": facts("Lightning Greaves", "Equipped creature has haste and shroud. (It can't be the target of spells or abilities.)\nEquip {0}",
                               type_line="Artifact — Equipment", cost="{2}", keywords=["Equip"]),
    "Mind Stone": facts("Mind Stone", "{T}: Add {C}.\n{1}, {T}, Sacrifice this artifact: Draw a card.", cost="{2}", produced="C"),
    "Fire Nation Turret": facts("Fire Nation Turret", "{R}: Put a charge counter on this artifact.\nRemove fifty charge counters from this artifact: It deals 50 damage to any target.",
                                cost="{2}{R}"),
}
ZOMBIE = {"name": "Zombie", "types": "Creature — Zombie", "power": "2", "toughness": "2"}
CLUE = {"name": "Clue", "types": "Artifact — Clue", "text": "{2}, Sacrifice this token: Draw a card."}


def at(hand: list[str], battlefield: list[str], *, mechanics: int | None = None, later: bool = False) -> tuple[Table, ScriptedRunner]:
    """`position`, with the cards above; with `later`, on Ann's next turn, when what she has in play has been hers since it began."""
    table, runner = position(hand, battlefield, mechanics=mechanics, cards=MORE)
    turn = table.game.turn.number
    while later and not (table.game.turn.number > turn and table.game.turn.active == 0 and table.game.turn.step == "main1" and table.expected() == [(0, "priority")]):
        holder, kind = table.expected()[0]
        runner.step(holder, {"priority": "pass_priority", "declare_attackers": "declare_attackers", "combat_damage": "combat_damage", "discard": "finish_step"}[kind])
    return table, runner


def graveyard(table: Table, seat: int = 0) -> list[str]:
    return sorted(card["name"] for card in table.view(seat)["seats"][seat]["graveyard"])


def counters(table: Table, name: str) -> dict:
    return next(card.get("counters", {}) for card in table.view(0)["battlefield"] if card.get("name") == name)


def test_the_reader_reads_a_cost_as_what_a_table_can_pay():
    assert cost_facts("{T}, Pay 1 life, Sacrifice this land") | {"owed": []} == cost_facts("{T}, Pay 1 life, Sacrifice this land") \
        and {k: v for k, v in cost_facts("{T}, Pay 1 life, Sacrifice this land").items() if v} == {"taps": True, "life": 1, "sacrifice": True}

    def read(cost: str, name: str = "") -> dict:
        return {key: value for key, value in cost_facts(cost, name).items() if value not in (False, "", 0, None, [])}
    assert read("{2}{U}, {Q}") == {"untaps": True, "mana": "{2}{U}"}
    assert read("{X}, Remove X +1/+1 counters from Marath", "Marath, Will of the Wild") == {"mana": "{X}", "counters": [{"kind": "+1/+1", "delta": "-X"}]}
    assert read("Remove fifty charge counters from this artifact") == {"counters": [{"kind": "charge", "delta": -50}]}
    assert read("Put a -0/-1 counter on this creature") == {"counters": [{"kind": "-0/-1", "delta": 1}]}
    assert cost_facts("+1")["loyalty"] == 1 and cost_facts("−5")["loyalty"] == -5 and cost_facts("0")["loyalty"] == 0 and cost_facts("−X")["loyalty"] == "-X"
    assert cost_facts("{2}")["loyalty"] is None                                                    # a cost of mana is no loyalty cost
    assert read("{1}{B}, {T}, Discard a card") == {"taps": True, "mana": "{1}{B}", "gives": [{"discard": 1, "types": []}]}
    assert read("Sacrifice another creature")["gives"] == [{"sacrifice": 1, "types": [["creature"]], "other": True}]
    assert read("Sacrifice two other artifacts and/or creatures")["gives"] == [{"sacrifice": 2, "types": [["artifact"], ["creature"]], "other": True}]
    assert read("Tap three untapped Zombies you control")["gives"] == [{"tap": 3, "types": [["Zombie"]]}]
    assert read("Tap another untapped creature you control")["gives"] == [{"tap": 1, "types": [["creature"]], "other": True}]
    # A card's own name parts no cost at its comma, and what nobody reads is owed in the card's words.
    assert read("{1}{R}{G}, Exile Wilson, Ardent Bear from your graveyard", "Wilson, Ardent Bear") == {"mana": "{1}{R}{G}", "exile": True}
    assert read("{T}, Exile two cards from your graveyard, Pay {E}{E}") == {"taps": True, "owed": ["Exile two cards from your graveyard", "Pay {E}{E}"]}
    assert read("Discard a card at random")["owed"] == ["Discard a card at random"] and read("Sacrifice X creatures")["owed"] == ["Sacrifice X creatures"]


def test_every_activated_ability_of_a_card_is_read_keywords_and_level_bars_too():
    def costs(text: str, name: str = "") -> dict:
        return {ability["text"]: ability["cost"] for ability in activated_abilities(text, name)}
    assert costs("Flying\nEquip {2} ({2}: Attach to target creature you control. Equip only as a sorcery.)\nEquip legendary creature {1}\nCycling {1}{W}\nBasic landcycling {2}"
                 "\nLevel up {3}\nCrew 3\nStation\nOutlast {W}\nEquip—Pay 3 life.") == {
        "Equip {2}": "{2}", "Equip legendary creature {1}": "{1}", "Cycling {1}{W}": "{1}{W}, Discard this card", "Basic landcycling {2}": "{2}, Discard this card",
        "Level up {3}": "{3}", "Crew 3": "Tap any number of other untapped creatures you control with total power 3 or greater", "Station": "Tap another untapped creature you control",
        "Outlast {W}": "{W}, {T}", "Equip—Pay 3 life.": "Pay 3 life"}
    assert costs("Channel — {3}{U}, Discard this card: Return target creature to its owner's hand.\nLands you control have \"{T}: Add one mana of any color.\"") == {
        "Channel — {3}{U}, Discard this card: Return target creature to its owner's hand.": "{3}{U}, Discard this card"}                  # what it grants in quotes is another's
    talent = Card.from_scryfall({"oracle_id": "t", "name": "Stormchaser's Talent", "type_line": "Enchantment — Class", "mana_cost": "{U}", "oracle_text":
                                 "(Gain the next level as a sorcery to add its ability.)\nWhen this Class enters, create a 1/1 blue and red Otter creature token with prowess.\n"
                                 "{3}{U}: Level 2\nWhen this Class becomes level 2, return target instant or sorcery card from your graveyard to your hand.\n{5}{U}: Level 3\n"
                                 "Whenever you cast an instant or sorcery spell, create a 1/1 blue and red Otter creature token with prowess."}).table_facts()
    assert [(a["text"], a["price"]["mana"], a["level"]) for a in talent["abilities"]] == [("{3}{U}: Level 2", "{3}{U}", 2), ("{5}{U}: Level 3", "{5}{U}", 3)]
    stone = MORE["Mind Stone"]                                                                       # a mana ability is in `mana`, with its price, and nowhere twice
    assert [a["text"] for a in stone["abilities"]] == ["{1}, {T}, Sacrifice this artifact: Draw a card."] and stone["mana"][0]["price"]["taps"] and not stone["mana"][0]["price"]["mana"]
    hull = MORE["Hearthhull, the Worldseed"]
    assert [a["text"] for a in hull["abilities"]] == ["Station"] and [a["text"] for a in hull["levels"][0]["abilities"]] == [STATION_2]
    assert MORE["Tezzeret the Seeker"]["loyalty"] == "4" and [a["price"]["loyalty"] for a in MORE["Tezzeret the Seeker"]["abilities"]] == [1, "-X", -5]


def test_a_fetch_land_is_tapped_paid_for_and_sacrificed_as_it_is_activated():
    table, runner = at([], ["Scalding Tarn", "Island"])
    tarn = runner.handle(0, "@Scalding Tarn")
    done = runner.step(0, "activate", {"source": tarn, "ability": FETCH})
    assert done["log"][1:] == ["Scalding Tarn is tapped for it.", "Ann pays 1 life for Scalding Tarn's ability (39 life).", "Scalding Tarn is sacrificed."] and "lints" not in done
    assert in_play(table) == ["Island"] and graveyard(table) == ["Scalding Tarn"] and table.game.seats[0].life == 39
    paid = table.events[-1]["args"]["payment"]["paid"]                                              # what was charged is in the journal, and a replay charges that
    assert [sorted(charge) for charge in paid] == [["cost", "obj", "tap"], ["cost", "life", "obj"], ["cost", "obj", "sacrifice"]] and replays(table)
    # Sacrificed once more by hand, by the handle it had: the card is where it belongs, and nothing is seen to happen a second time.
    again = table.act(0, "act", {"because": "the cost", "mutations": [{"op": "move", "obj": tarn, "to": "graveyard"}]})
    assert again["log"][-1] == "Scalding Tarn is already in Ann's graveyard: nothing was moved." and table.events[-1]["facts"] == [] and replays(table)
    old, runner = at([], ["Scalding Tarn"], mechanics=14)                                           # as it was played before: the cost was its player's
    runner.step(0, "activate", {"source": "@Scalding Tarn", "ability": FETCH})
    assert in_play(old) == ["Scalding Tarn"] and tapped(old) == [] and old.game.seats[0].life == 40 and replays(old)


def test_a_land_tapped_for_its_own_ability_cannot_be_tapped_again_for_mana():
    table, runner = at(["Opt"], ["Windbrisk Heights", "Plains", "Island"])
    runner.step(0, "activate", {"source": "@Windbrisk Heights", "ability": HEIGHTS, "payment": {"tap": ["@Plains"]}})
    assert tapped(table) == ["Plains", "Windbrisk Heights"]
    again = runner.step(0, "activate", {"source": "@Windbrisk Heights", "ability": HEIGHTS, "payment": {"pool": "W", "note": "white from an effect"}}, error="already_tapped")
    assert "Windbrisk Heights is already tapped, and this ability taps it." in again["error"]["message"]
    runner.step(0, "cast", {"card": "@Opt", "payment": {"tap": ["@Windbrisk Heights"]}}, error="already_tapped")
    # The mana is held to what the card states: {W} is not paid with an Island.
    table, runner = at([], ["Windbrisk Heights", "Plains", "Island"])
    runner.step(0, "activate", {"source": "@Windbrisk Heights", "ability": HEIGHTS, "payment": {"tap": ["@Island"]}}, error="cannot_pay")
    chosen = runner.step(0, "activate", {"source": "@Windbrisk Heights", "ability": HEIGHTS, "payment": "auto"})          # and never with the land itself
    assert "tapping Plains" in chosen["log"][0] and tapped(table) == ["Plains", "Windbrisk Heights"] and replays(table)


def test_a_permanent_named_among_what_is_tapped_for_its_own_ability_is_tapped_as_the_cost_says():
    """As players have always written it: {1}, {T}, Sacrifice this artifact, paid with a land and the Mind Stone itself."""
    table, runner = at([], ["Mind Stone", "Island"])
    done = runner.step(0, "activate", {"source": "@Mind Stone", "ability": "{1}, {T}, Sacrifice this artifact: Draw a card.", "payment": {"tap": ["@Island", "@Mind Stone"]}})
    assert done["log"][1:] == ["Mind Stone is tapped for it.", "Mind Stone is sacrificed."] and "tapping Island;" not in done["log"][0] and "tapping Island" in done["log"][0]
    payment = table.events[-1]["args"]["payment"]
    assert len(payment["tap"]) == 1 and in_play(table) == ["Island"] and tapped(table) == ["Island"] and replays(table)
    table, runner = at([], ["Mind Stone", "Island"])                                                # the Stone makes no mana toward its own {1}
    alone = runner.step(0, "activate", {"source": "@Mind Stone", "ability": "{1}, {T}, Sacrifice this artifact: Draw a card.", "payment": {"tap": ["@Mind Stone"]}}, error="cannot_pay")
    assert "Mind Stone is tapped for the ability itself" in alone["error"]["message"]
    runner.step(0, "activate", {"source": "@Mind Stone", "ability": "{1}, {T}, Sacrifice this artifact: Draw a card."}, error="cannot_pay")      # nor is {1} paid by saying nothing
    named = runner.step(0, "activate", {"source": "@Mind Stone", "ability": "{1}, {T}, Sacrifice this artifact: Draw a card.",
                                        "payment": {"tap": ["@Island"], "sacrifice": ["@Mind Stone"]}})                                       # named as what is sacrificed: once
    assert named["log"][1:] == ["Mind Stone is tapped for it.", "Mind Stone is sacrificed."] and in_play(table) == ["Island"] and replays(table)


def test_a_creature_that_came_this_turn_cannot_pay_a_tap_of_its_own():
    table, runner = at([], ["Steel Overseer"])
    refused = runner.step(0, "activate", {"source": "@Steel Overseer", "ability": OVERSEER}, error="summoning_sick")
    assert "rule 302.6" in refused["error"]["message"] and tapped(table) == [] and not table.game.stack
    runner.step(0, "activate", {"source": "@Steel Overseer", "ability": OVERSEER, "payment": {"note": "haste from Lightning Greaves"}})
    assert tapped(table) == ["Steel Overseer"] and replays(table)
    table, runner = at([], ["Steel Overseer"], later=True)                                           # hers since her turn began
    runner.step(0, "activate", {"source": "@Steel Overseer", "ability": OVERSEER})
    assert tapped(table) == ["Steel Overseer"]
    # What it wears gives it haste, which the card data reads: no note is needed, for its {T} or for its attack.
    table, runner = at([], ["Steel Overseer", "Lightning Greaves"])
    assert MORE["Lightning Greaves"]["combat"]["host"]["haste"] and [a["name"] for a in table.attackers(0)] == []
    runner.step(0, "act", {"because": "equip", "mutations": [{"op": "attach", "obj": "@Lightning Greaves", "host": "@Steel Overseer"}]})
    assert [a["name"] for a in table.attackers(0)] == ["Steel Overseer"]
    runner.step(0, "activate", {"source": "@Steel Overseer", "ability": OVERSEER})
    assert tapped(table) == ["Steel Overseer"]


def test_a_tap_made_as_a_cost_is_a_fact_a_trigger_can_wait_on():
    table, runner = at([], ["Steel Overseer"], later=True)
    table.apply_hooks([{"kind": "event_trigger", "source": "Steel Overseer", "text": "Whenever this creature becomes tapped, you gain 1 life.", "on": {"event": "tapped", "self": True}}])
    runner.step(0, "activate", {"source": "@Steel Overseer", "ability": OVERSEER})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority") if table.expected() == [(seat, "priority")] else None
    assert [t["text"] for t in table.view(0)["waiting_triggers"]] == ["Whenever this creature becomes tapped, you gain 1 life. (because Steel Overseer became tapped)"]


def test_a_player_who_has_lost_cannot_be_targeted_before_the_table_removes_them():
    # A goldfish at -1 life was pinged twice more by a Walking Ballista: the player had left before anyone got priority (rule 704.3).
    table, runner = at([], ["Walking Ballista"])
    runner.step(0, "act", {"because": "it entered with two", "mutations": [{"op": "counters", "obj": "@Walking Ballista", "kind": "+1/+1", "set": 2}]})
    runner.step(0, "act", {"because": "an effect", "mutations": [{"op": "life", "seat": 1, "set": 0}]})
    refused = runner.step(0, "activate", {"source": "@Walking Ballista", "ability": PING, "targets": [{"seat": 1}]}, error="player_gone")
    assert "Bob has lost and is out of the game" in refused["error"]["message"] and counters(table, "Walking Ballista") == {"+1/+1": 2}
    runner.step(0, "activate", {"source": "@Walking Ballista", "ability": PING, "targets": [{"seat": 2}], "pass": False})
    assert counters(table, "Walking Ballista") == {"+1/+1": 1} and replays(table)


def test_counters_are_taken_off_the_permanent_and_an_ability_with_too_few_is_refused():
    table, runner = at([], ["Walking Ballista", "Fire Nation Turret"])
    runner.step(0, "act", {"because": "it entered with two", "mutations": [{"op": "counters", "obj": "@Walking Ballista", "kind": "+1/+1", "set": 2}]})
    done = runner.step(0, "activate", {"source": "@Walking Ballista", "ability": PING, "targets": [{"seat": 1}]})
    assert done["log"][1] == "Walking Ballista now has 1 +1/+1 counter(s): 1 taken off for it." and counters(table, "Walking Ballista") == {"+1/+1": 1}
    runner.step(0, "activate", {"source": "@Walking Ballista", "ability": PING, "targets": [{"seat": 1}], "pass": False})
    assert counters(table, "Walking Ballista") == {}
    refused = runner.step(0, "activate", {"source": "@Walking Ballista", "ability": PING, "targets": [{"seat": 1}]}, error="cannot_pay")
    assert "has 0 +1/+1 counter(s) (rule 118.3)" in refused["error"]["message"] and len(table.game.stack) == 2 and replays(table)
    runner.step(0, "activate", {"source": "@Fire Nation Turret", "ability": "Remove fifty charge counters from this artifact: It deals 50 damage to any target."}, error="cannot_pay")


def test_a_planeswalker_enters_with_its_printed_loyalty_and_its_abilities_cost_loyalty():
    table, runner = at(["Tezzeret the Seeker"], ["Island", "Island", "Island", "Island", "Island"])
    runner.step(0, "cast", {"card": "@Tezzeret the Seeker", "payment": "auto", "resolves": "auto_permanent"})
    for seat in (0, 1, 2):
        entered = runner.step(seat, "pass_priority")
    assert "Tezzeret the Seeker enters with 4 loyalty counter(s) (rule 306.5b)." in entered["log"] and counters(table, "Tezzeret the Seeker") == {"loyalty": 4}
    plus = runner.step(0, "activate", {"source": "@Tezzeret the Seeker", "ability": "+1: Untap up to two target artifacts."})
    assert plus["log"][1] == "Tezzeret the Seeker now has 5 loyalty counter(s): 1 put on for it." and counters(table, "Tezzeret the Seeker") == {"loyalty": 5}
    while table.game.stack or table.game.resolution:                                                # nobody responds; its player finishes it
        holder, kind = table.expected()[0]
        runner.step(holder, "finish_resolution" if kind == "resolution" else "pass_priority")
    search = "−X: Search your library for an artifact card with mana value X or less, put it onto the battlefield, then shuffle."
    refused = runner.step(0, "activate", {"source": "@Tezzeret the Seeker", "ability": search, "x": 6}, error="cannot_pay")
    assert "has 5 loyalty counter(s) (rule 606.6)" in refused["error"]["message"]
    unsaid = runner.step(0, "activate", {"source": "@Tezzeret the Seeker", "ability": search, "pass": False})        # no X said: the counters are its player's
    assert "X is not said" in unsaid["lints"][0] and counters(table, "Tezzeret the Seeker") == {"loyalty": 5}
    runner.step(0, "activate", {"source": "@Tezzeret the Seeker", "ability": search, "x": 3})
    assert counters(table, "Tezzeret the Seeker") == {"loyalty": 2} and replays(table)
    # Whoever puts it there may say how many, and a game of before the rule plays as it did: with none.
    table, runner = at(["Tezzeret the Seeker"], [])
    runner.step(0, "act", {"because": "an effect", "mutations": [{"op": "move", "obj": "@Tezzeret the Seeker", "to": "battlefield", "enters": {"counters": {"loyalty": 7}}}]})
    assert counters(table, "Tezzeret the Seeker") == {"loyalty": 7}
    old, runner = at(["Tezzeret the Seeker"], [], mechanics=14)
    runner.step(0, "act", {"because": "an effect", "mutations": [{"op": "move", "obj": "@Tezzeret the Seeker", "to": "battlefield"}]})
    assert counters(old, "Tezzeret the Seeker") == {} and replays(old)


def test_loyalty_put_on_is_left_to_its_player_where_an_effect_speaks_of_counters():
    table, runner = at(["Tezzeret the Seeker"], ["Rest in Peace"])
    table.apply_hooks([{"kind": "replacement", "source": "Rest in Peace", "text": "If you would put one or more counters on a permanent or player, put twice that many instead."}])
    entered = runner.step(0, "act", {"because": "an effect", "mutations": [{"op": "move", "obj": "@Tezzeret the Seeker", "to": "battlefield"}]})
    assert counters(table, "Tezzeret the Seeker") == {} and "which the table has not put on it" in " ".join(entered["log"])
    runner.step(0, "act", {"because": "306.5b, doubled", "mutations": [{"op": "counters", "obj": "@Tezzeret the Seeker", "kind": "loyalty", "set": 8}]})
    plus = runner.step(0, "activate", {"source": "@Tezzeret the Seeker", "ability": "+1: Untap up to two target artifacts."})
    assert "put 1 loyalty counter(s) on Tezzeret the Seeker" in plus["lints"][0] and counters(table, "Tezzeret the Seeker") == {"loyalty": 8}


def test_what_a_cost_has_its_player_give_up_is_named_in_the_payment_and_held_to_the_cost():
    table, runner = at(["Opt"], ["Viscera Seer", "Cartel Aristocrat", "Island"])
    table.patch([{"op": "create_token", "controller": 0, "token": ZOMBIE}], "a token")
    unnamed = runner.step(0, "activate", {"source": "@Viscera Seer", "ability": SEER, "pass": False})
    assert "the payment names nothing to sacrifice" in unnamed["lints"][0] and in_play(table) == ["Cartel Aristocrat", "Island", "Viscera Seer", "Zombie"]
    runner.step(0, "activate", {"source": "@Viscera Seer", "ability": SEER, "payment": {"sacrifice": ["@Island"]}}, error="cannot_pay")       # a land is no creature
    runner.step(0, "activate", {"source": "@Cartel Aristocrat", "ability": ARISTOCRAT, "payment": {"sacrifice": ["@Cartel Aristocrat"]}}, error="cannot_pay")   # "another"
    done = runner.step(0, "activate", {"source": "@Cartel Aristocrat", "ability": ARISTOCRAT, "payment": {"sacrifice": ["@Zombie"]}, "pass": False})
    assert "Zombie is sacrificed." in done["log"] and "lints" not in done
    itself = runner.step(0, "activate", {"source": "@Viscera Seer", "ability": SEER, "payment": {"sacrifice": ["@Viscera Seer"]}})            # "a creature" may be itself
    assert in_play(table) == ["Cartel Aristocrat", "Island"] and "lints" not in itself and replays(table)


def test_a_discard_asked_for_and_the_cards_own_discard_are_carried_out():
    table, runner = at(["Opt", "Renewed Faith"], ["Cryptbreaker", "Swamp", "Swamp", "Plains", "Plains"], later=True)
    token = runner.step(0, "activate", {"source": "@Cryptbreaker", "ability": "{1}{B}, {T}, Discard a card: Create a 2/2 black Zombie creature token.",
                                        "payment": {"tap": ["@Swamp", "@Swamp#2"], "discard": ["@Opt"]}, "pass": False})
    assert token["log"][1:] == ["Cryptbreaker is tapped for it.", "Ann discards Opt."] and graveyard(table) == ["Opt"]
    cycled = runner.step(0, "activate", {"source": "@Renewed Faith", "ability": "Cycling {1}{W} ({1}{W}, Discard this card: Draw a card.)", "payment": "auto"})
    assert "tapping Plains, Plains" in cycled["log"][0] and cycled["log"][1] == "Ann discards Renewed Faith." and graveyard(table) == ["Opt", "Renewed Faith"] and replays(table)


def test_a_keywords_cost_is_held_to_what_the_card_states():
    table, runner = at([], ["Lightning Greaves", "Steel Overseer", "Island"])
    done = runner.step(0, "activate", {"source": "@Lightning Greaves", "ability": "Equip {0}", "targets": [{"object": "@Steel Overseer"}], "payment": "auto"})
    assert tapped(table) == [] and "lints" not in done                                              # {0}: the table knows the cost, and taps nothing for it
    old, runner = at([], ["Lightning Greaves", "Steel Overseer", "Island"], mechanics=14)            # before, it did not know a keyword's cost at all
    runner.step(0, "activate", {"source": "@Lightning Greaves", "ability": "Equip {0}", "targets": [{"object": "@Steel Overseer"}], "payment": "auto"}, error="cannot_pay")


def test_creatures_tapped_because_the_cost_asks_for_them_are_named_in_the_payment():
    table, runner = at([], ["Cryptbreaker", "Hearthhull, the Worldseed", "Llanowar Elves", "Forest"])
    table.patch([{"op": "create_token", "controller": 0, "token": ZOMBIE, "count": 2}], "tokens")
    few = runner.step(0, "activate", {"source": "@Cryptbreaker", "ability": ZOMBIES, "payment": {"tap": ["@Zombie", "@Zombie#2"]}}, error="cannot_pay")
    assert "taps 2 of the 3 it asks for" in few["error"]["message"]
    # All three came this turn, Cryptbreaker among them: rule 302.6 keeps a creature from its own {T}, and from nothing else.
    done = runner.step(0, "activate", {"source": "@Cryptbreaker", "ability": ZOMBIES, "payment": {"tap": ["@Zombie", "@Zombie#2", "@Cryptbreaker"]}, "pass": False})
    assert done["log"][1:] == ["Zombie is tapped for it.", "Zombie is tapped for it.", "Cryptbreaker is tapped for it."] and "lints" not in done
    assert table.events[-1]["args"]["payment"]["tap"] == [] and tapped(table) == ["Cryptbreaker", "Zombie", "Zombie"]
    station = runner.step(0, "activate", {"source": "@Hearthhull, the Worldseed", "ability": "Station (tap Llanowar Elves, power 1: put 1 charge counter)",
                                          "payment": {"tap": ["@Llanowar Elves"]}, "pass": False})
    assert "Llanowar Elves is tapped for it." in station["log"] and "lints" not in station and replays(table)
    bare = runner.step(0, "activate", {"source": "@Hearthhull, the Worldseed", "ability": "Station"})
    assert "the payment taps nothing for that part" in bare["lints"][0]


def test_a_creature_with_no_mana_ability_tapped_in_a_payment_is_not_held_to_rule_302_6():
    """Game 0042, event 1795, as a live call would have met it: three Zombies tapped for Cryptbreaker were refused as creatures "that cannot be tapped for mana"."""
    old, runner = at([], ["Cryptbreaker"], mechanics=14)
    old.patch([{"op": "create_token", "controller": 0, "token": ZOMBIE, "count": 3}], "tokens")
    runner.step(0, "activate", {"source": "@Cryptbreaker", "ability": ZOMBIES, "payment": {"tap": ["@Zombie", "@Zombie#2", "@Zombie#3"]}})
    assert tapped(old) == ["Zombie", "Zombie", "Zombie"]
    table, runner = at(["Opt"], ["Llanowar Elves"])                                                 # one that would be tapped for its mana still is
    runner.step(0, "cast", {"card": "@Opt", "payment": {"tap": ["@Llanowar Elves"]}}, error="summoning_sick")


def test_an_ability_the_card_has_only_at_a_level_is_refused_below_it():
    table, runner = at([], ["Hearthhull, the Worldseed", "Forest", "Swamp"], later=True)
    refused = runner.step(0, "activate", {"source": "@Hearthhull, the Worldseed", "ability": "2+ | " + STATION_2, "payment": {"tap": ["@Swamp"], "sacrifice": ["@Forest"]}},
                          error="not_at_level")
    assert "only with 2 or more charge counters on it, and it has 0" in refused["error"]["message"]
    runner.step(0, "act", {"because": "stationed", "mutations": [{"op": "counters", "obj": "@Hearthhull, the Worldseed", "kind": "charge", "delta": 2}]})
    done = runner.step(0, "activate", {"source": "@Hearthhull, the Worldseed", "ability": "2+ | " + STATION_2, "payment": {"tap": ["@Swamp"], "sacrifice": ["@Forest"]}})
    assert done["log"][1:] == ["Hearthhull, the Worldseed is tapped for it.", "Forest is sacrificed."] and in_play(table) == ["Hearthhull, the Worldseed", "Swamp"] and replays(table)


def test_a_tokens_ability_is_read_from_its_definition():
    table, runner = at([], ["Island", "Island"])
    table.patch([{"op": "create_token", "controller": 0, "token": CLUE}], "a Clue")
    done = runner.step(0, "activate", {"source": "@Clue", "ability": "{2}, Sacrifice this token: Draw a card.", "payment": "auto"})
    assert done["log"][1:] == ["Clue is sacrificed."] and in_play(table) == ["Island", "Island"] and tapped(table) == ["Island", "Island"] and replays(table)


def test_a_cost_read_in_part_is_paid_in_part_and_the_rest_is_named():
    cards = {"Grim Lavamancer": facts("Grim Lavamancer", "{R}, {T}, Exile two cards from your graveyard: This creature deals 2 damage to any target.",
                                      type_line="Creature — Human Wizard", cost="{R}", power="1", toughness="1")}
    table, runner = position([], ["Grim Lavamancer", "Mountain"], cards={**MORE, **cards})
    done = runner.step(0, "activate", {"source": "@Grim Lavamancer", "ability": "{R}, {T}, Exile two cards from your graveyard: This creature deals 2 damage to any target.",
                                       "payment": {"tap": ["@Mountain"], "note": "haste"}})
    assert done["log"][1] == "Grim Lavamancer is tapped for it." and tapped(table) == ["Grim Lavamancer", "Mountain"]
    assert done["lints"] == ["Grim Lavamancer's ability costs \"{R}, {T}, Exile two cards from your graveyard\", and the table has not paid this part of it, which is yours to pay: "
                             "Exile two cards from your graveyard."] and replays(table)


def test_an_ability_the_card_data_does_not_have_is_paid_by_its_player_and_the_result_says_so():
    table, runner = at([], ["Steel Overseer", "Island"], later=True)
    granted = runner.step(0, "activate", {"source": "@Steel Overseer", "ability": "{1}, {T}, Sacrifice this creature: Draw a card. (granted by an Aura)", "payment": {"tap": ["@Island"]}})
    assert granted["lints"] == ["The table does not find this ability on Steel Overseer as the card data has it, and has paid none of its cost but the mana: "
                                "\"{T}, Sacrifice this creature\" is yours to pay."]
    assert tapped(table) == ["Island"] and in_play(table) == ["Island", "Steel Overseer"] and replays(table)


def test_a_sacrifice_is_left_to_its_player_while_an_effect_speaks_of_where_it_goes():
    table, runner = at([], ["Scalding Tarn", "Rest in Peace"])
    table.apply_hooks([{"kind": "replacement", "source": "Rest in Peace", "text": "If a card or token would be put into a graveyard from anywhere, exile it instead."}])
    done = runner.step(0, "activate", {"source": "@Scalding Tarn", "ability": FETCH})
    assert tapped(table) == ["Scalding Tarn"] and table.game.seats[0].life == 39 and "sacrifice Scalding Tarn: the table has not moved it" in done["lints"][0]


def test_an_instead_about_drawing_leaves_a_sacrifice_to_the_table():
    """Game 8954, event 1569: Pavel Chekov's "If you would draw a card, you may instead ..." kept the table from moving a
    sacrificed Verdant Catacombs, and would have kept it from burying a creature with lethal damage."""
    said = {"kind": "replacement", "source": "Abundance", "text": "If you would draw a card, you may instead choose land or nonland and reveal cards from the top "
                                                                  "of your library until you reveal a card of the chosen kind."}
    table, runner = at([], ["Scalding Tarn", "Abundance"])
    table.apply_hooks([said])
    done = runner.step(0, "activate", {"source": "@Scalding Tarn", "ability": FETCH})
    assert done["log"][-1] == "Scalding Tarn is sacrificed." and "lints" not in done and in_play(table) == ["Abundance"] and replays(table)
    assert ledger.bearing(table.game, "death") == [] and ledger.bearing(table.game, "sacrifice") == []
    old, runner = at([], ["Scalding Tarn", "Abundance"], mechanics=25)                              # as it was played before: left to its player
    old.apply_hooks([said])
    done = runner.step(0, "activate", {"source": "@Scalding Tarn", "ability": FETCH})
    assert "sacrifice Scalding Tarn: the table has not moved it" in done["lints"][0] and in_play(old) == ["Abundance", "Scalding Tarn"] and replays(old)


GUILD = {"Tinkers' Guild": facts("Tinkers' Guild", "(Gain the next level as a sorcery to add its ability.)\nWhen this Class enters, draw a card.\n{1}: Level 2\n{T}: Add {G}.\n"
                                 "{2}: Level 3\nWhen this Class becomes level 3, create a 1/1 colorless Thopter artifact creature token with flying.",
                                 type_line="Enchantment — Class", cost="{G}", produced="G")}


def test_a_class_becomes_the_level_its_own_ability_gives_it_and_the_table_then_knows_it():
    """A Class's level is a designation no counter shows (rule 716.2b). Its level ability is printed with its cost, which the table now reads, and "this Class's level
    becomes N" leaves nothing to choose (716.2a): the table resolves it, and from then on counts what the Class has at that level."""
    table, runner = position([], ["Tinkers' Guild", "Island", "Island", "Island"], cards={**MORE, **GUILD})

    def guild(of: Table = table) -> dict:
        return next(card for card in of.view(0)["battlefield"] if card["name"] == "Tinkers' Guild")
    table.apply_hooks([{"kind": "event_trigger", "source": "Tinkers' Guild", "text": "When this Class becomes level 3, create a Thopter.", "on": {"event": "level", "self": True, "nth": 3}}])
    assert "level" not in guild() and [s for s in table.mana_ready(0) if s["card"] == guild()["handle"]] == []         # at level 1 it makes no mana
    early = runner.step(0, "activate", {"source": "@Tinkers' Guild", "ability": "{2}: Level 3", "payment": "auto"}, error="not_at_level")
    assert "is level 1 as the table has it, and its level 3 ability can be activated only at level 2 (rule 716.2a)" in early["error"]["message"]
    runner.step(0, "activate", {"source": "@Tinkers' Guild", "ability": "{1}: Level 2", "payment": "auto"})
    for seat in (0, 1, 2):
        done = runner.step(seat, "pass_priority")
    assert "Tinkers' Guild (Ann) has resolved: it is now level 2 (rule 716.2a)." in done["log"] and table.expected() == [(0, "priority")]      # nobody was asked to resolve it
    assert guild()["level"] == 2 and [s["colors"] for s in table.mana_ready(0) if s["card"] == guild()["handle"]] == [["G"]] and not table.view(0)["waiting_triggers"]
    runner.step(0, "activate", {"source": "@Tinkers' Guild", "ability": "{2}: Level 3", "payment": "auto"})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    assert guild()["level"] == 3 and [t["text"] for t in table.view(0)["waiting_triggers"]] == ["When this Class becomes level 3, create a Thopter. (because Tinkers' Guild became level 3)"]
    assert replays(table)
    runner.step(0, "skip_trigger", {"pending": table.view(0)["waiting_triggers"][0]["handle"]})
    runner.step(0, "act", {"because": "bounced and replayed", "mutations": [{"op": "move", "obj": "@Tinkers' Guild", "to": "hand"}]})
    runner.step(0, "act", {"because": "bounced and replayed", "mutations": [{"op": "move", "obj": "@Tinkers' Guild", "to": "battlefield"}]})
    assert "level" not in guild()                                                                    # a new object: level 1 again
    # A level gained some other way is said in the payment's note; and a game of before resolves the ability by hand, as it did.
    said = runner.step(0, "activate", {"source": "@Tinkers' Guild", "ability": "{2}: Level 3", "payment": {"note": "level 2 was given by an effect; paid with floating mana"}})
    assert "lints" not in said
    old, runner = position([], ["Tinkers' Guild", "Island"], cards={**MORE, **GUILD}, mechanics=14)
    runner.step(0, "activate", {"source": "@Tinkers' Guild", "ability": "{1}: Level 2", "payment": {"tap": ["@Island"]}})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    assert old.expected() == [(0, "resolution")] and "level" not in guild(old) and replays(old)


DRAIN = "Whenever you sacrifice a land, each opponent loses 2 life."
SACRIFICED = {"event": "moved", "from": "battlefield", "to": "graveyard", "type": "Land", "who": "you"}


def _hull(counters: int, *, mechanics: int | None = None, hook: bool = True) -> tuple[Table, ScriptedRunner]:
    """Ann with Hearthhull at that many charge counters and three Forests, and (with `hook`) the hook the library held for its drain: no condition in it at all."""
    table, runner = at([], ["Hearthhull, the Worldseed", "Forest", "Forest", "Forest"], mechanics=mechanics)
    runner.step(0, "act", {"because": "stationed", "mutations": [{"op": "counters", "obj": "@Hearthhull, the Worldseed", "kind": "charge", "set": counters}]})
    if hook:
        table.apply_hooks([{"kind": "event_trigger", "source": "Hearthhull, the Worldseed", "text": DRAIN, "on": SACRIFICED}])
    return table, runner


def _sacrifice_a_land(table: Table, runner: ScriptedRunner) -> list[str]:
    runner.step(0, "act", {"because": "sacrificed", "mutations": [{"op": "move", "obj": "@Forest", "to": "graveyard"}]})
    runner.step(0, "pass_priority")
    return [t["text"] for t in table.view(0)["waiting_triggers"]]


def test_a_hook_for_an_ability_of_a_level_is_matched_only_at_that_level():
    """Games 0021, 0041, 0051, 0061 and 0071: the table offered Hearthhull's drain below 8 charge counters, 8 times."""
    table, runner = _hull(2)
    assert _sacrifice_a_land(table, runner) == [] and table.expected() == [(1, "priority")] and replays(table)
    table, runner = _hull(8)
    assert _sacrifice_a_land(table, runner) == [DRAIN + " (because Forest died)"]
    old, runner = _hull(2, mechanics=14)                                                             # a game of before was offered it, and replays so
    assert _sacrifice_a_land(old, runner) == [DRAIN + " (because Forest died)"] and replays(old)
    # A step trigger of a level waits for the level as well.
    table, runner = _hull(2, hook=False)
    table.apply_hooks([{"kind": "step_trigger", "source": "Hearthhull, the Worldseed", "step": "end", "whose": "each", "text": DRAIN}])
    while table.game.turn.step != "cleanup" and table.game.turn.number == 1:
        holder, kind = table.expected()[0]
        assert kind != "triggers"
        runner.step(holder, {"priority": "pass_priority", "declare_attackers": "declare_attackers", "discard": "finish_step"}[kind])


def test_a_trigger_put_on_the_stack_by_hand_below_its_level_is_remarked_on():
    """Games 0021, 0033, 0061 and 0071: 29 times the drain went on the stack below 8 charge counters with a script, and the table resolved it."""
    table, runner = _hull(2, hook=False)
    runner.step(0, "act", {"because": "sacrificed", "mutations": [{"op": "move", "obj": "@Forest", "to": "graveyard"}]})
    said = runner.step(0, "add_trigger", {"source": "@Hearthhull, the Worldseed", "text": DRAIN + " (Forest sacrificed)", "script": [{"op": "life", "who": "each_opponent", "delta": -2}]})
    assert said["lints"] == ["Hearthhull, the Worldseed has \"" + DRAIN + "\" only with 8 or more charge counters on it (rule 721.2a), and it has 2: the ability did not trigger "
                             "unless something else gives it to Hearthhull, the Worldseed. Take it off the stack if it should not be there."] and replays(table)
    table, runner = _hull(8, hook=False)
    assert "lints" not in runner.step(0, "add_trigger", {"source": "@Hearthhull, the Worldseed", "text": DRAIN})
    # The auditor's trigger names no permanent: the table finds the one of that player's whose level's ability the words are, and says so in the result and the journal.
    gated = Table([{"name": name, "commanders": [], "library": ["Hearthhull, the Worldseed", *[f"{name} card {n}" for n in range(20)]]} for name in ("Ann", "Bob")], seed=3, first=0,
                  gated=True, card_lookup=MORE.get)
    runner = ScriptedRunner(gated)
    for seat in (0, 1):
        runner.step(seat, "keep")
    hull = next(obj for obj in gated.game.objects.values() if obj.name == "Hearthhull, the Worldseed" and obj.owner == 0)
    gated.patch([{"op": "move", "obj": hull.id, "to": "battlefield"}], "the position")
    while not gated.awaiting_audit:                                                                  # something to audit, and then the checkpoint
        holder, kind = gated.expected()[0]
        runner.step(holder, "act", {"because": "an effect", "mutations": [{"op": "life", "seat": 0, "delta": 1}]}) if kind == "priority" and gated.game.seats[0].life == 40 else \
            runner.step(holder, "pass_priority")
    queued = gated.queue_trigger(0, "Hearthhull, the Worldseed: whenever you sacrifice a land, each opponent loses 2 life (missed for the Forest).")
    assert "only with 8 or more charge counters on it (rule 721.2a), and it has 0" in queued["lints"][0] and gated.events[-1]["lints"] == queued["lints"]


def test_a_class_whose_level_the_table_has_not_seen_is_offered_its_triggers_and_one_it_has_seen_is_held_to_it():
    table, runner = position([], ["Tinkers' Guild", "Island", "Island", "Island"], cards={**MORE, **GUILD})
    thopter = "When this Class becomes level 3, create a 1/1 colorless Thopter artifact creature token with flying."
    unseen = runner.step(0, "add_trigger", {"source": "@Tinkers' Guild", "text": thopter, "pass": False})
    assert "only at level 3 or greater (rule 716.2a), and it has gained no level that the table has seen" in unseen["lints"][0]
    table.apply_hooks([{"kind": "event_trigger", "source": "Tinkers' Guild", "text": thopter, "on": {"event": "tapped", "self": True}}])
    runner.step(0, "act", {"because": "to see it", "mutations": [{"op": "tap", "objs": ["@Tinkers' Guild"]}]})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority") if table.expected() == [(seat, "priority")] else None
    assert [t["text"] for t in table.view(0)["waiting_triggers"]] == [thopter + " (because Tinkers' Guild became tapped)"]     # not sure of its level: offered, as it was
    table, runner = position([], ["Tinkers' Guild", "Island", "Island", "Island"], cards={**MORE, **GUILD})
    table.apply_hooks([{"kind": "event_trigger", "source": "Tinkers' Guild", "text": thopter, "on": {"event": "tapped", "self": True}}])
    runner.step(0, "activate", {"source": "@Tinkers' Guild", "ability": "{1}: Level 2", "payment": "auto"})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    runner.step(0, "act", {"because": "to see it", "mutations": [{"op": "tap", "objs": ["@Tinkers' Guild"]}]})
    runner.step(0, "pass_priority")
    assert table.view(0)["waiting_triggers"] == [] and table.expected() == [(1, "priority")]             # level 2, which the table saw it become: no level 3 ability yet


@pytest.mark.parametrize("kinds, line, fits", [([["Elve"]], "Creature — Elf Warrior", True), ([["Mercenarie"]], "Creature — Human Mercenary", True),
                                               ([["Zombie"]], "Creature — Zombie", True), ([["Elve"]], "Creature — Eldrazi", False), ([["Sphinxe"]], "Creature — Sphinx", True)])
def test_a_kind_named_in_the_plural_is_the_word_whose_plural_it_was(kinds, line, fits):
    assert mana.of_a_kind(line, kinds) is fits
