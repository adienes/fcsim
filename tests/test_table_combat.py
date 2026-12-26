"""Combat as the card data lets the table see it: who can't block or be blocked, damage that is poison, and what the
table says it cannot check. The cards are read from their oracle text by the card data's own reader."""

from __future__ import annotations

from fcsim.cards.model import combat_facts
from fcsim.table import ScriptedRunner, Table, mechanics
from fcsim.table.model import MECHANICS
from journals import card, dealt_in_order, in_play, main_phase, play_until
from test_table import combat_table, pass_until, seats, started, to_damage
from test_table_payment import facts

CARDS = {
    "Grizzly Bears": facts("Grizzly Bears", type_line="Creature — Bear", cost="{1}{G}") | {"power": "2", "toughness": "2"},
    "Hill Giant": facts("Hill Giant", type_line="Creature — Giant", cost="{3}{R}") | {"power": "3", "toughness": "3"},
    "Bloodghast": facts("Bloodghast", "This creature can't block.\nThis creature has haste as long as an opponent has 10 or less life.\nLandfall — Whenever a land you control "
                        "enters, you may return this card from your graveyard to the battlefield.", type_line="Creature — Vampire Spirit") | {"power": "2", "toughness": "1"},
    "Slither Blade": facts("Slither Blade", "This creature can't be blocked.", type_line="Creature — Snake Rogue") | {"power": "1", "toughness": "2"},
    "Aqueous Form": facts("Aqueous Form", "Enchant creature\nEnchanted creature can't be blocked.\nWhenever enchanted creature attacks, scry 1.", type_line="Enchantment — Aura"),
    "Plague Stinger": facts("Plague Stinger", "Flying\nInfect (This creature deals damage to creatures in the form of -1/-1 counters and to players in the form of poison "
                            "counters.)", type_line="Creature — Phyrexian Insect Horror") | {"power": "1", "toughness": "1", "keywords": ["Flying", "Infect"]},
    "Ichor Rats": facts("Ichor Rats", "Infect (This creature deals damage to creatures in the form of -1/-1 counters and to players in the form of poison counters.)\n"
                        "When this creature enters, each player gets a poison counter.", type_line="Creature — Phyrexian Rat") | {"power": "2", "toughness": "1"},
    "Blightbelly Rat": facts("Blightbelly Rat", "Toxic 1 (Players dealt combat damage by this creature also get a poison counter.)\nWhen this creature dies, proliferate.",
                             type_line="Creature — Phyrexian Rat") | {"power": "2", "toughness": "2"},
    "Grafted Exoskeleton": facts("Grafted Exoskeleton", "Equipped creature gets +2/+2 and has infect. (It deals damage to creatures in the form of -1/-1 counters and to players "
                                 "in the form of poison counters.)\nWhenever this Equipment becomes unattached from a permanent, sacrifice that permanent.\nEquip {2}",
                                 type_line="Artifact — Equipment"),
    "Malakir Bloodwitch": facts("Malakir Bloodwitch", "Flying, protection from white\nWhen this creature enters, each opponent loses life equal to the number of Vampires you "
                                "control. You gain life equal to the life lost this way.", type_line="Creature — Vampire Shaman") | {"power": "4", "toughness": "4", "keywords": ["Flying"]},
    "Nether Traitor": facts("Nether Traitor", "Haste\nShadow (This creature can block or be blocked by only creatures with shadow.)\nWhenever another creature is put into your "
                            "graveyard from the battlefield, you may pay {B}. If you do, return this card from your graveyard to the battlefield.",
                            type_line="Creature — Spirit") | {"power": "1", "toughness": "1", "keywords": ["Haste"]},
    "Doran, the Siege Tower": facts("Doran, the Siege Tower", "Each creature assigns combat damage equal to its toughness rather than its power.",
                                    type_line="Legendary Creature — Treefolk Shaman") | {"power": "0", "toughness": "5"},
}


def battle(ann: list[str], bob: list[str], *, mechanics: int | None = None) -> tuple[Table, ScriptedRunner]:
    """Ann's first main phase, with `ann` and `bob` on the battlefield since before this turn."""
    filler = [f"Filler {n}" for n in range(30)]
    table = Table([{"name": "Ann", "commanders": [], "library": [*ann, *filler]}, {"name": "Bob", "commanders": [], "library": [*bob, *filler]},
                   {"name": "Cat", "commanders": [], "library": filler}], seed=5, first=0, mechanics=mechanics, card_lookup=lambda name: CARDS.get(name))
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    moves = []
    for seat, names in ((0, ann), (1, bob)):
        for name in names:
            moves.append({"op": "move", "to": "battlefield", "controller": seat,
                          "obj": next(o.id for o in table.game.objects.values() if o.owner == seat and o.name == name and o.id not in [m["obj"] for m in moves])})
    table.patch(moves, "the position")
    for obj in table.game.objects.values():
        obj.entered_turn = 0 if obj.zone == "battlefield" else obj.entered_turn
    return table, runner


def replays(table: Table) -> bool:
    """Whether the journal replays to the same game, but for how long each permanent has been there, which `battle` set by hand."""
    def state(game) -> dict:
        return {**game.to_dict(), "objects": {i: {**obj, "entered_turn": None} for i, obj in game.to_dict()["objects"].items()}}
    return state(Table.replay(table.config, table.events, card_lookup=table.card_lookup).game) == state(table.game)


def attack(table: Table, runner: ScriptedRunner, *attackers: str, at: int = 1) -> dict:
    pass_until(table, runner, "begin_combat")
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    declared = runner.step(0, "declare_attackers", {"attacks": [{"attacker": f"@{name}", "target": {"seat": at}} for name in attackers]})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    return declared


def block(table: Table, runner: ScriptedRunner, *blocks: tuple[str, str], because: str = "", error: str | None = None) -> dict:
    declared = runner.step(1, "declare_blockers", {"blocks": [{"blocker": f"@{b}", "attacker": f"@{a}"} for b, a in blocks], **({"because": because} if because else {})}, error=error)
    for seat in (0, 1, 2) if error is None else ():
        runner.step(seat, "pass_priority")
    return declared


def test_a_creature_that_cant_block_is_not_declared_as_a_blocker():
    """"This creature can't block." is on 8 creatures in 16 of the 38 lists played, Bloodghast and Gravecrawler among them."""
    table, runner = battle(["Grizzly Bears"], ["Bloodghast"])
    attack(table, runner, "Grizzly Bears")
    refused = block(table, runner, ("Bloodghast", "Grizzly Bears"), error="say_why")
    assert refused["error"]["message"].startswith("Bloodghast can't block. If an effect allows this block all the same")
    block(table, runner, ("Bloodghast", "Grizzly Bears"), because="a test")                  # the player's word for an effect is still taken
    # A token with decayed can't block either: rule 702.147a defines the keyword as that.
    table, runner = battle(["Grizzly Bears"], [])
    table.patch([{"op": "create_token", "controller": 1, "token": {"name": "Zombie", "types": "Creature — Zombie", "power": "2", "toughness": "2", "text": "Decayed"}}], "a token")
    attack(table, runner, "Grizzly Bears")
    assert "Zombie can't block." in block(table, runner, ("Zombie", "Grizzly Bears"), error="say_why")["error"]["message"]


def test_a_creature_that_cant_be_blocked_is_not_blocked_whoever_says_so():
    table, runner = battle(["Slither Blade", "Grizzly Bears", "Hill Giant", "Aqueous Form"], ["Hill Giant"])
    runner.step(0, "act", {"because": "the Aura is on the Bears", "mutations": [{"op": "attach", "obj": "@Aqueous Form", "host": "@Grizzly Bears"},
                                                                            {"op": "annotate", "obj": "@Hill Giant", "text": "can't be blocked this turn (Rogue's Passage)", "expires": "eot"}]})
    attack(table, runner, "Slither Blade", "Grizzly Bears", "Hill Giant")
    giant = next(c["handle"] for c in table.view(1)["battlefield"] if c["name"] == "Hill Giant" and c["controller"] == 1)
    said = [table.act(1, "declare_blockers", {"blocks": [{"blocker": giant, "attacker": runner.handle(1, f"@{name}")}]})["error"]["message"].split(" If an effect")[0]
            for name in ("Slither Blade", "Grizzly Bears")]
    assert said == ["Slither Blade can't be blocked.", "Grizzly Bears can't be blocked (Aqueous Form says so)."]
    attacking = next(c["handle"] for c in table.view(1)["battlefield"] if c["name"] == "Hill Giant" and c["controller"] == 0)
    noted = table.act(1, "declare_blockers", {"blocks": [{"blocker": giant, "attacker": attacking}]})["error"]["message"]
    assert noted.startswith("Hill Giant carries the note \"can't be blocked this turn (Rogue's Passage)\".")
    # A note that only limits who may block it is nothing the table can check, and is not held against a block.
    table.game.objects[table.handles[1].resolve("c", attacking)].annotations[0]["text"] = "can't be blocked by creatures with power 2 or less"
    assert "error" not in table.act(1, "declare_blockers", {"blocks": [{"blocker": giant, "attacker": attacking}]})


def test_infect_and_toxic_are_dealt_as_the_rules_say():
    """Toxic is on 9 creatures and infect on 6 in the lists played, and a card that is only keywords gets no hook from the
    auditor: the table dealt their combat damage as life."""
    table, runner = battle(["Plague Stinger", "Blightbelly Rat", "Ichor Rats"], ["Hill Giant"])
    attack(table, runner, "Plague Stinger", "Blightbelly Rat", "Ichor Rats")
    block(table, runner, ("Hill Giant", "Ichor Rats"))
    offered = table.proposed_damage(0)
    assert offered["lines"] == ["Plague Stinger deals 1 to Bob as poison counters", "Blightbelly Rat deals 2 to Bob and gives 1 poison counter(s)",
                                "Ichor Rats deals 2 to Hill Giant as -1/-1 counters", "Hill Giant deals 3 to Ichor Rats", "Ichor Rats dies"] and not offered["unsure"]
    dealt = runner.step(0, "combat_damage", {"as_proposed": True})["log"]
    assert "Plague Stinger deals 1 to Bob as 1 poison counter(s) (infect: Bob has 1)." in dealt
    assert "Blightbelly Rat deals 2 to Bob (38 life), and gives 1 poison counter(s) (toxic: Bob has 2)." in dealt
    assert "Ichor Rats deals 2 to Hill Giant as 2 -1/-1 counter(s) (infect)." in dealt
    bob, giant = table.game.seats[1], next(o for o in table.game.objects.values() if o.name == "Hill Giant")
    assert (bob.life, bob.counters) == (38, {"poison": 2}) and (giant.counters, giant.damage) == ({"-1/-1": 2}, 0) and replays(table)
    assert any(a.get("poison") == 1 and a.get("infect") for a in table.events[-1]["args"]["assignments"])       # the journal says what the damage came to
    # Assigned by hand, the damage is dealt the same way; and under the rules of a game played before, it is life, as that game's journal has it.
    table, runner = battle(["Plague Stinger"], [])
    attack(table, runner, "Plague Stinger")
    block(table, runner)
    runner.step(0, "combat_damage", {"assignments": [{"source": "@Plague Stinger", "target": {"seat": 1}, "amount": 1}]})
    assert (table.game.seats[1].life, table.game.seats[1].counters) == (40, {"poison": 1})
    old, runner = battle(["Plague Stinger"], [], mechanics=12)
    attack(old, runner, "Plague Stinger")
    block(old, runner)
    runner.step(0, "combat_damage", {"as_proposed": True})
    assert (old.game.seats[1].life, old.game.seats[1].counters) == (39, {}) and replays(old)


def test_a_creature_given_enough_counters_by_infect_dies_and_infect_from_equipment_counts():
    table, runner = battle(["Grizzly Bears", "Grafted Exoskeleton"], ["Grizzly Bears"])
    runner.step(0, "act", {"because": "equipped", "mutations": [{"op": "attach", "obj": "@Grafted Exoskeleton", "host": "@Grizzly Bears"}]})
    attack(table, runner, "Grizzly Bears")
    blocker = next(c["handle"] for c in table.view(1)["battlefield"] if c["name"] == "Grizzly Bears" and c["controller"] == 1)
    table.act(1, "declare_blockers", {"blocks": [{"blocker": blocker, "attacker": next(c["handle"] for c in table.view(1)["battlefield"] if c.get("attached_to") is None
                                                                                   and c["name"] == "Grizzly Bears" and c["controller"] == 0)}]})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    dealt = runner.step(0, "combat_damage", {"as_proposed": True})["log"]
    assert "Grizzly Bears deals 2 to Grizzly Bears as 2 -1/-1 counter(s) (infect)." in dealt                  # the Equipment's +2/+2 is the auditor's to stamp; its infect is data
    assert "Grizzly Bears has toughness 0 or less and is put into its owner's graveyard (rule 704.5f)." in dealt
    assert [c["controller"] for c in table.view(0)["battlefield"] if c["name"] == "Grizzly Bears"] == []     # each killed the other: 2 damage on a 2/2, two counters on a 2/2


def test_what_the_table_cannot_apply_hands_the_damage_to_the_players_and_names_the_card():
    """Protection, shadow and "each creature assigns combat damage equal to its toughness" are nothing the table applies. It
    says so with the card's name, before anyone trusts its sums or its check of a block."""
    table, runner = battle(["Grizzly Bears", "Nether Traitor"], ["Malakir Bloodwitch"])
    assert table.bearing("combat") == []                                                           # nobody is in combat yet, and nothing in play speaks of others
    declared = attack(table, runner, "Grizzly Bears", "Nether Traitor")
    assert "lints" not in declared
    blocked = block(table, runner, ("Malakir Bloodwitch", "Nether Traitor"))
    assert blocked["lints"] == ["Malakir Bloodwitch says \"protection from white\", which the table does not check: the block stands only if that allows it.",
                                "Nether Traitor says \"Shadow\", which the table does not check: the block stands only if that allows it."]
    assert table.bearing("combat") == [{"source": "Malakir Bloodwitch", "controller": 1, "text": "protection from white"}]
    assert table.proposed_damage(0)["unsure"] == ['Malakir Bloodwitch says "protection from white"']
    # A permanent that speaks of every creature bears on a combat it is not in.
    table, runner = battle(["Grizzly Bears", "Doran, the Siege Tower"], [])
    attack(table, runner, "Grizzly Bears")
    block(table, runner)
    assert [b["source"] for b in table.bearing("combat")] == ["Doran, the Siege Tower"] and "assigns combat damage equal to its toughness" in table.proposed_damage(0)["unsure"][0]


def test_a_damage_step_with_attackers_standing_has_to_say_what_is_dealt():
    """A call with neither `as_proposed` nor `assignments` was taken to deal nothing, and ended the step."""
    table, runner = battle(["Grizzly Bears"], [])
    attack(table, runner, "Grizzly Bears")
    block(table, runner)
    refused = runner.step(0, "combat_damage", {}, error="no_damage")
    assert "`as_proposed`: true" in refused["error"]["message"] and "`assignments`" in refused["error"]["message"] and table.expected() == [(0, "combat_damage")]
    runner.step(0, "combat_damage", {"assignments": []})                         # said in so many words, no damage is a legal step: a Fog
    assert table.game.seats[1].life == 40 and table.game.turn.step == "combat_damage" and table.expected() == [(0, "priority")] and replays(table)


def test_a_token_that_is_a_copy_is_the_card_it_copies():
    """A copy was a card the table knew nothing of: it had no numbers for combat, no keywords, and made no mana."""
    from fcsim.table import mana, mechanics
    table, runner = battle(["Plague Stinger", "Hill Giant"], [])
    runner.step(0, "act", {"because": "copies", "mutations": [{"op": "create_token", "copy_of": "@Plague Stinger"},
                                                             {"op": "create_token", "copy_of": "@Hill Giant", "token": {"power": "5", "toughness": "5"}}]})
    stinger, giant = (next(o for o in table.game.objects.values() if o.token is not None and o.name == name) for name in ("Plague Stinger", "Hill Giant"))
    assert mechanics.stats(table.game, stinger, table.card_lookup) | {"power": 1, "toughness": 1, "keywords": {"flying"}} == mechanics.stats(table.game, stinger, table.card_lookup)
    assert mechanics.facts(table.game, stinger, table.card_lookup)["as_counters"] == "Plague Stinger"
    assert mechanics.stats(table.game, giant, table.card_lookup)["power"] == 5                      # what its definition changes, changed
    assert mana.source(table.game, giant, table.card_lookup) is None


def test_the_card_data_reads_what_a_permanent_says_of_combat():
    read = lambda text, name="": {k: v for k, v in combat_facts(text, name).items() if v and k != "host"} | {f"host {k}": v for k, v in combat_facts(text, name)["host"].items() if v}
    assert read("This creature can't block and can't be blocked.") == {"cant_block": True, "unblockable": True}
    assert read("Skrelv, Defector Mite can't block.\nToxic 1", "Skrelv, Defector Mite") == {"cant_block": True, "toxic": 1}
    assert read("Flying, infect") == {"as_counters": True} and read("Decayed") == {"cant_block": True}
    assert read("Equipped creature can't be blocked and has shroud.") == {"host unblockable": True}
    assert read("Enchanted creature can't attack or block.") == {"host cant_block": True, "host says": [{"text": "Enchanted creature can't attack or block.", "on": ["block", "attack"]}]}
    # A condition makes it nothing the table applies, and a sentence about other creatures is said of others.
    assert read("This creature can't be blocked as long as defending player has a rad counter.")["says"][0]["on"] == ["block", "damage"]
    assert read("This creature can't attack or block unless you control seven or more lands.")["says"][0]["on"] == ["block", "attack"]
    assert read("Creatures you control have skulk.") == {"others": [{"text": "Creatures you control have skulk.", "on": ["block", "damage"]}]}
    assert read("Prevent all noncombat damage that would be dealt to other creatures you control.") == {}
    # Triggers, activated abilities, what is granted in quotes and reminder text are not what a permanent always says.
    assert read("Whenever this creature attacks, it gets +1/+0.\n{4}, {T}: Target creature can't be blocked this turn.\nCreature tokens you control have \"This creature can't block.\"\n"
                "Ninjutsu {U} ({U}, Return an unblocked attacker you control to hand: Put this card onto the battlefield from your hand tapped and attacking.)") == {}


def test_auto_permanent_combat_and_commander_damage():
    table, runner = started()
    pass_until(table, runner, "main1")
    runner.step(0, "cast", {"card": "@Ann's Commander", "resolves": "auto_permanent"})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    assert table.view(1)["battlefield"][0]["name"] == "Ann's Commander" and table.expected() == [(0, "priority")]
    pass_until(table, runner, "begin_combat")
    runner.step(0, "pass_priority"), runner.step(1, "pass_priority"), runner.step(2, "pass_priority")
    attack = {"attacks": [{"attacker": "@Ann's Commander", "target": {"seat": 1}}]}
    assert "needs haste" in runner.step(0, "declare_attackers", attack)["lints"][0]
    assert table.view(0)["battlefield"][0]["tapped"]
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    assert table.expected() == [(1, "declare_blockers")]
    runner.step(1, "declare_blockers", {"blocks": []})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    runner.step(0, "combat_damage", {"assignments": [{"source": "@Ann's Commander", "target": {"seat": 1}, "amount": 21}]})
    view = table.view(2)
    assert view["seats"][1]["life"] == 19 and view["seats"][1]["commander_damage"] == {"Ann's Commander (Ann)": 21}
    assert view["warnings"] == []                                # the table has seen the loss for itself (rule 903.10a), and applied it
    assert "Bob loses (21 or more commander damage from Ann's Commander (Ann))" in " ".join(table.events[-1]["public"])
    assert table.view(2)["seats"][1]["status"] == "eliminated" and table.game.alive() == [0, 2]
    runner.step(1, "say", {"text": "gg"}, error="not_playing")
    runner.step(2, "concede")
    assert table.game.winner == 0 and table.expected() == []


def test_the_table_does_the_arithmetic_of_combat():
    table, runner, n = combat_table({"A1": {"power": "4", "toughness": "4", "keywords": ["Trample"]},
                                     "A2": {"power": "2", "toughness": "2", "keywords": ["Lifelink"]},
                                     "B1": {"power": "1", "toughness": "2", "keywords": ["Deathtouch"]}})
    to_damage(table, runner, [(n["A1"], 1), (n["A2"], 1)], [(n["B1"], n["A1"])])
    offered = table.proposed_damage(0)
    assert offered["lines"] == [f"{n['A1']} deals 2 to {n['B1']}", f"{n['A1']} deals 2 to Bob", f"{n['B1']} deals 1 to {n['A1']}",
                                f"{n['A2']} deals 2 to Bob", "Ann gains 2 (lifelink)", f"{n['B1']} dies", f"{n['A1']} dies"]
    assert offered["basis"] == ["printed values and counters"] and offered["needs_your_choice"] == []
    done = runner.step(0, "combat_damage", {"as_proposed": True})
    assert done["log"][0] == "Combat damage as the table worked it out from printed values and counters:"
    view = table.view(2)
    assert view["seats"][1]["life"] == 36 and view["seats"][0]["life"] == 42
    assert [c["name"] for c in view["seats"][0]["graveyard"]] == [n["A1"]] and [c["name"] for c in view["seats"][1]["graveyard"]] == [n["B1"]]
    assert table.game.turn.step != "combat_damage" or table.expected() != [(0, "combat_damage")]   # one step: nobody had first strike


def test_first_strike_makes_two_steps_only_when_someone_is_left_to_strike_second():
    table, runner, n = combat_table({"A1": {"power": "2", "toughness": "2", "keywords": ["First strike"]},
                                     "A2": {"power": "3", "toughness": "3"}, "B1": {"power": "2", "toughness": "2"}})
    to_damage(table, runner, [(n["A1"], 1), (n["A2"], 1)], [(n["B1"], n["A1"])])
    assert table.proposed_damage(0)["first_strike_step"] and table.proposed_damage(0)["lines"] == [f"{n['A1']} deals 2 to {n['B1']}", f"{n['B1']} dies"]
    runner.step(0, "combat_damage", {"as_proposed": True})
    for seat in (0, 1, 2):
        if table.expected() and table.expected()[0] == (seat, "priority"):
            runner.step(seat, "pass_priority")
    assert table.expected() == [(0, "combat_damage")]                       # the 3/3 has yet to strike
    assert table.proposed_damage(0)["lines"] == [f"{n['A2']} deals 3 to Bob"]
    runner.step(0, "combat_damage", {"as_proposed": True})
    assert table.view(0)["seats"][1]["life"] == 37 and n["A1"] in [c["name"] for c in table.view(0)["battlefield"]]
    # The next combat starts clean: on Ann's next turn the table works the damage out again.
    for _ in range(80):
        seat, kind = table.expected()[0]
        if table.game.turn.active == 0 and table.game.turn.step == "begin_combat" and table.game.turn.number > 1:
            break
        runner.step(seat, {"priority": "pass_priority", "discard": "finish_step", "declare_attackers": "declare_attackers"}.get(kind, kind))
    assert table.game.turn.damage_steps == 0 and table.game.turn.attackers == []
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    runner.step(0, "declare_attackers", {"attacks": [{"attacker": f"@{n['A2']}", "target": {"seat": 2}}]})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    while table.expected() and table.expected()[0][1] != "combat_damage":
        seat, kind = table.expected()[0]
        runner.step(seat, {"priority": "pass_priority"}.get(kind, kind))
    assert table.proposed_damage(0)["lines"] == [f"{n['A2']} deals 3 to Cat"]


def test_the_auditors_stamp_a_commander_and_what_the_table_refuses():
    table, runner, n = combat_table({"A1": {"power": "2", "toughness": "2"}, "A2": {"power": "1", "toughness": "1", "keywords": ["Flying"]},
                                     "B1": {"power": "3", "toughness": "3"}, "B2": {"power": "*", "toughness": "*"}})
    handles = {o["name"]: o["handle"] for o in table.view(None)["battlefield"]}
    table.apply_computed([{"handle": handles[n["A1"]], "power": "5", "toughness": "5", "keywords": ["indestructible"], "because": "an Equipment"}])
    pass_until(table, runner, "begin_combat")
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    table.game.objects[next(o.id for o in table.game.objects.values() if o.name == n["A2"])].entered_turn = table.game.turn.number
    sick = table.act(0, "declare_attackers", {"attacks": [{"attacker": table.view(0)["battlefield"][1]["handle"], "target": {"seat": 1}}]})
    assert sick["error"]["code"] == "say_why" and "no haste" in sick["error"]["message"]
    table.game.objects[next(o.id for o in table.game.objects.values() if o.name == n["A2"])].entered_turn = 0
    runner.step(0, "declare_attackers", {"attacks": [{"attacker": f"@{n['A1']}", "target": {"seat": 1}}, {"attacker": f"@{n['A2']}", "target": {"seat": 1}}]})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    grounded = table.act(1, "declare_blockers", {"blocks": [{"blocker": table.view(1)["battlefield"][2]["handle"], "attacker": table.view(1)["battlefield"][1]["handle"]}]})
    assert grounded["error"]["code"] == "say_why" and "has flying" in grounded["error"]["message"]
    runner.step(1, "declare_blockers", {"blocks": [{"blocker": f"@{n['B1']}", "attacker": f"@{n['A1']}"}]})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    offered = table.proposed_damage(0)
    assert f"{n['A1']} deals 5 to {n['B1']}" in offered["lines"] and f"{n['B1']} dies" in offered["lines"] and f"{n['A1']} dies" not in offered["lines"]
    assert any(b.startswith("the auditor's numbers as of turn 1") for b in offered["basis"])
    # A creature the table has no numbers for (a printed "*") in combat: no proposal, and the player deals damage by hand.
    table.game.turn.blockers.append({"blocker": next(o.id for o in table.game.objects.values() if o.name == n["B2"]), "attacker": table.game.turn.attackers[1]["attacker"]})
    assert table.proposed_damage(0) is None and table.act(0, "combat_damage", {"as_proposed": True})["error"]["code"] == "no_proposal"


def test_lethal_damage_kills_before_anyone_gets_priority_where_the_table_is_sure():
    table, runner, n = combat_table({"A1": {"power": "2", "toughness": "2"}, "A2": {"power": "3", "toughness": "3"},
                                     "B1": {"power": "1", "toughness": "1", "keywords": ["Indestructible"]}, "B2": {"power": "4", "toughness": "4"}})
    for obj in table.game.objects.values():     # the helper reaches into the state for Bob's creatures; give them their type lines too
        if obj.zone == "battlefield":
            obj.type_line = "Creature — Test"
    runner.step(0, "act", {"because": "a burn spell resolves", "mutations": [
        {"op": "damage", "obj": f"@{n['A1']}", "amount": 2}, {"op": "damage", "obj": f"@{n['A2']}", "amount": 2},
        {"op": "damage", "obj": f"@{n['B1']}", "amount": 5}, {"op": "annotate", "obj": f"@{n['B2']}", "text": "prevent all damage to it this turn"},
        {"op": "damage", "obj": f"@{n['B2']}", "amount": 9}]})
    runner.step(0, "pass_priority")     # the next time anyone would receive priority, the table applies what it is sure of
    told = " ".join(table.events[-1]["public"])
    assert f"{n['A1']} has lethal damage marked on it and is destroyed (rule 704.5g)." in told
    on_board = [o["name"] for o in table.view(0)["battlefield"]]
    assert n["A1"] not in on_board and n["A2"] in on_board          # 2 damage on a 3/3 is not lethal
    assert n["B1"] in on_board and n["B2"] in on_board              # indestructible; and a creature carrying a note is left to the players
    runner.step(1, "act", {"because": "-3/-3 until end of turn", "mutations": [{"op": "counters", "obj": f"@{n['A2']}", "kind": "-1/-1", "delta": 3}]})
    runner.step(1, "pass_priority")
    assert n["A2"] not in [o["name"] for o in table.view(0)["battlefield"]] and "toughness 0 or less" in " ".join(table.events[-1]["public"])


def test_a_lone_blocker_cannot_block_a_creature_with_menace():
    table, runner, n = combat_table({"A1": {"power": "3", "toughness": "3", "keywords": ["Menace"]}, "B1": {"power": "1", "toughness": "1"}, "B2": {"power": "1", "toughness": "1"}})
    pass_until(table, runner, "begin_combat")
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    runner.step(0, "declare_attackers", {"attacks": [{"attacker": f"@{n['A1']}", "target": {"seat": 1}}]})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    handles = {o["name"]: o["handle"] for o in table.view(1)["battlefield"]}
    alone = table.act(1, "declare_blockers", {"blocks": [{"blocker": handles[n["B1"]], "attacker": handles[n["A1"]]}]})
    assert alone["error"]["code"] == "say_why" and "menace" in alone["error"]["message"] and table.game.turn.blockers == []
    assert "error" not in table.act(1, "declare_blockers", {"blocks": [{"blocker": handles[n[b]], "attacker": handles[n["A1"]]} for b in ("B1", "B2")]})
    # What everyone is told must be what happened: for a whole batch of games every block was announced as "no blocks",
    # and the auditor, who reads the announcement, had correct combat "corrected".
    assert table.events[-1]["public"] == [f"Bob: {n['B1']} blocks {n['A1']}, {n['B2']} blocks {n['A1']}."]


def test_combat_damage_to_a_planeswalker_takes_its_loyalty_and_the_arithmetic_copes():
    table, runner, n = combat_table({"A1": {"power": "3", "toughness": "3"}, "B1": {"power": "0", "toughness": "0"}})
    oko = next(o for o in table.game.objects.values() if o.name == n["B1"])
    oko.type_line, oko.counters = "Legendary Planeswalker — Oko", {"loyalty": 4}
    pass_until(table, runner, "begin_combat")
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    runner.step(0, "declare_attackers", {"attacks": [{"attacker": f"@{n['A1']}", "target": {"object": f"@{n['B1']}"}}]})
    while table.expected()[0][1] != "combat_damage":
        seat, kind = table.expected()[0]
        runner.step(seat, {"priority": "pass_priority"}.get(kind, kind))
    assert table.proposed_damage(0)["lines"] == [f"{n['A1']} deals 3 to {n['B1']}"]          # this raised, and took a real game down with it
    done = runner.step(0, "combat_damage", {"as_proposed": True})
    assert f"{n['A1']} deals 3 to {n['B1']}, which has 1 loyalty left." in done["log"] and oko.id in table.game.objects


def test_printed_toughness_can_kill_only_when_its_own_static_modifier_is_accounted_for():
    from test_table_fixes import replays
    from test_table_payment import position

    creatures = [("Faeburrow Elder", "Faeburrow Elder gets +1/+1 for each color among permanents you control.", "0"),
                 ("Kird Ape", "This creature gets +1/+2 as long as you control a Forest.", "1"),
                 ("Basking Rootwalla", "{1}{G}: This creature gets +2/+2 until end of turn.", "1"),
                 ("Walking Ballista", "This creature enters with X +1/+1 counters on it.", "0")]
    cards = {name: facts(name, text, type_line="Creature") | {"power": size, "toughness": size} for name, text, size in creatures}
    table, runner = position([], list(cards), cards=cards)
    ids = {o.name: o.id for o in table.game.objects.values() if o.zone == "battlefield"}
    table.patch([{"op": "damage", "obj": ids[name], "amount": 1} for name in ("Kird Ape", "Basking Rootwalla")], "one damage each")
    runner.step(0, "pass_priority")
    remaining = {o["name"]: o["handle"] for o in table.view(None)["battlefield"]}
    assert set(remaining) == {"Faeburrow Elder", "Kird Ape"}
    table.apply_computed([{"handle": remaining["Kird Ape"], "power": 1, "toughness": 1, "because": "no Forest"},
                          {"handle": remaining["Faeburrow Elder"], "power": 2, "toughness": 2, "because": "two colors"}])
    runner.step(1, "pass_priority")
    assert [o["name"] for o in table.view(None)["battlefield"]] == ["Faeburrow Elder"] and replays(table)


def test_a_planeswalker_takes_all_of_a_steps_damage_before_it_leaves():
    """Game 1006, turn 28: five 1/1s attacked Ugin at 4 loyalty. The fourth hit removed it, the fifth found it "gone",
    and the step could not be dealt by the table at all; its player took the loyalty off by hand."""
    def attacked(mechanics: int | None = None):
        table, runner, n = combat_table({"A1": {"power": "3", "toughness": "3"}, "A2": {"power": "2", "toughness": "2"}, "B1": {"power": "0", "toughness": "0"}})
        if mechanics is not None:
            table.game.mechanics = mechanics
        oko = next(o for o in table.game.objects.values() if o.name == n["B1"])
        oko.type_line, oko.counters = "Legendary Planeswalker — Oko", {"loyalty": 2}
        pass_until(table, runner, "begin_combat")
        for seat in (0, 1, 2):
            runner.step(seat, "pass_priority")
        runner.step(0, "declare_attackers", {"attacks": [{"attacker": f"@{n[a]}", "target": {"object": f"@{n['B1']}"}} for a in ("A1", "A2")]})
        while table.expected()[0][1] != "combat_damage":
            seat, kind = table.expected()[0]
            runner.step(seat, {"priority": "pass_priority"}.get(kind, kind))
        return table, runner, n, oko
    table, runner, n, oko = attacked()
    done = runner.step(0, "combat_damage", {"as_proposed": True})
    dealt = [line for line in done["log"] if " deals " in line]
    assert dealt == [f"{n['A1']} deals 3 to {n['B1']}, which has 0 loyalty left.", f"{n['A2']} deals 2 to {n['B1']}, which has 0 loyalty left."]
    assert done["log"].index(f"{n['B1']} has no loyalty left and is put into its owner's graveyard (rule 704.5i).") > done["log"].index(dealt[-1])
    assert oko.id not in table.game.objects and n["B1"] in [c["name"] for c in table.view(0)["seats"][1]["graveyard"]]
    old = attacked(22)[0]                                   # as it was: the second attacker's damage had nothing to be dealt to
    assert old.act(0, "combat_damage", {"as_proposed": True})["error"]["code"] == "gone"


def test_an_additional_combat_made_during_combat_comes_after_that_combat_not_in_the_middle_of_it():
    table, runner = started()
    pass_until(table, runner, "main1")
    pass_until(table, runner, "declare_attackers")
    assert table.game.turn.step == "declare_attackers"
    combat = ["begin_combat", "declare_attackers", "declare_blockers", "combat_damage", "end_combat"]
    before = list(table.game.turn.remaining)
    rest = before.index("end_combat") + 1                  # what is left of this combat
    assert rest >= 1 and before[rest:] == ["main2", "end", "cleanup"]
    runner.step(0, "act", {"because": "Great Train Heist: after this phase, there is an additional combat phase", "mutations": [{"op": "extra_combat"}]})
    assert table.game.turn.remaining == before[:rest] + combat + ["main2"] + before[rest:]
    runner.step(0, "act", {"because": "Hellkite Charger again", "mutations": [{"op": "extra_combat"}]})       # a second one also waits for this combat to end
    assert table.game.turn.remaining == before[:rest] + (combat + ["main2"]) * 2 + before[rest:]
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()
    main = Table(seats(), seed=5, first=0)
    other = ScriptedRunner(main)
    for seat in range(3):
        other.step(seat, "keep")
    pass_until(main, other, "main1")
    other.step(0, "act", {"because": "Aggravated Assault: after this main phase", "mutations": [{"op": "extra_combat"}]})
    assert main.game.turn.remaining[:7] == ["begin_combat", "declare_attackers", "declare_blockers", "combat_damage", "end_combat", "main2", "begin_combat"]
    old = Table(seats(), seed=5, first=0, mechanics=5)      # a journal from before replays as it was played, wrong as that was
    before = ScriptedRunner(old)
    for seat in range(3):
        before.step(seat, "keep")
    pass_until(old, before, "declare_attackers")
    before.step(0, "act", {"because": "as it was", "mutations": [{"op": "extra_combat"}]})
    assert old.game.turn.remaining[:2] == ["begin_combat", "declare_attackers"]


def test_a_combat_nothing_attacks_in_leaves_the_next_one_its_blocks_and_its_damage():
    """Ann makes a second combat in her main phase (Aggravated Assault), attacks with nothing in the first and with a Bear
    in the second. Both combats had lost their blocks and damage, and the Bear dealt none."""
    cards = {"Forest": card("Forest", "Basic Land — Forest", produced="G"), "Bear": card("Bear", "Creature — Bear", "{1}{G}", power="2")}

    def attacked_in_the_second(mechanics: int) -> Table:
        table = dealt_in_order([{"name": name, "library": ["Bear"] + ["Forest"] * 30} for name in ("Ann", "Bob")], cards, mechanics=mechanics)
        runner = ScriptedRunner(table)
        for seat in (0, 1):
            runner.step(seat, "keep")
        main_phase(table, runner, 1)
        runner.step(0, "act", {"because": "set up", "mutations": [{"op": "move", "obj": "@Bear", "to": "battlefield"}]})
        main_phase(table, runner, 3)
        runner.step(0, "act", {"because": "Aggravated Assault", "mutations": [{"op": "extra_combat"}]})
        attacking = lambda holder, kind: kind == "declare_attackers"
        play_until(table, runner, attacking)
        runner.step(0, "declare_attackers", {"attacks": []})
        play_until(table, runner, attacking)
        runner.step(0, "declare_attackers", {"attacks": [{"attacker": in_play(table, 0, "Bear"), "target": {"seat": 1}}]})
        play_until(table, runner, lambda holder, kind: table.game.turn.number == 4)
        assert Table.replay(table.config, table.events, card_lookup=table.card_lookup).game.to_dict() == table.game.to_dict()
        return table
    assert attacked_in_the_second(MECHANICS).game.seats[1].life == 38
    assert attacked_in_the_second(28).game.seats[1].life == 40          # a journal from before replays as it was played


def test_a_permanent_has_what_its_level_gives_only_with_the_counters_for_it():
    """What a leveler or a station card has at a level reaches the table by level (`Card.table_facts`), and the table counts
    the counters: the keywords Scryfall lists for a leveler were its keywords at no level at all."""
    from test_cards import striated

    from fcsim.table import mana, mechanics
    cards = {**CARDS, **{name: striated(name).table_facts() for name in ("Student of Warfare", "Joraga Treespeaker", "Hada Spy Patrol", "Hearthhull, the Worldseed")}}
    table, runner = battle(["Student of Warfare", "Joraga Treespeaker", "Hada Spy Patrol", "Hearthhull, the Worldseed"], ["Grizzly Bears"])
    table.card_lookup = cards.get
    student, joraga, patrol, hearthhull, bears = (next(o.id for o in table.game.objects.values() if o.name == name and o.zone == "battlefield")
                                                  for name in ("Student of Warfare", "Joraga Treespeaker", "Hada Spy Patrol", "Hearthhull, the Worldseed", "Grizzly Bears"))
    at = lambda obj_id: table.game.objects[obj_id]
    known = lambda obj_id: mechanics.stats(table.game, at(obj_id), table.card_lookup)
    assert (known(student)["power"], known(student)["keywords"]) == (1, set()) and mana.ways(table.game, at(joraga), table.card_lookup) == []
    assert mechanics.block_problem(table.game, at(bears), at(patrol), table.card_lookup) is None and known(hearthhull)["keywords"] == set()
    table.patch([{"op": "counters", "obj": obj, "kind": kind, "set": n} for obj, kind, n in ((student, "level", 2), (joraga, "level", 1), (patrol, "level", 1), (hearthhull, "charge", 7))], "set up")
    assert (known(student)["power"], known(student)["toughness"], known(student)["keywords"]) == (3, 3, {"first strike"})
    assert [way["text"] for way in mana.ways(table.game, at(joraga), table.card_lookup)] == ["{T}: Add {G}{G}."] and sum(s["amount"] for s in table.mana_ready(0)) == 2
    assert mechanics.block_problem(table.game, at(bears), at(patrol), table.card_lookup) == "Hada Spy Patrol can't be blocked."
    assert known(hearthhull)["keywords"] == set()                                      # 7 charge counters: not the 8 its flying waits for
    table.patch([{"op": "counters", "obj": student, "kind": "level", "set": 7}, {"op": "counters", "obj": hearthhull, "kind": "charge", "set": 8}], "set up")
    assert (known(student)["power"], known(student)["keywords"]) == (4, {"double strike"}) and known(hearthhull)["keywords"] == {"flying", "vigilance", "haste"}


def test_the_table_says_who_could_attack_and_which_attacks_nothing_untapped_could_block():
    """What the pilot record and the briefing both ask: the combat facts are followed, since the table answers."""
    table, runner = battle(["Grizzly Bears", "Slither Blade", "Plague Stinger"], ["Hill Giant", "Bloodghast"])
    by_name = {o.name: o.id for o in table.game.objects.values() if o.zone == "battlefield"}
    assert [(a["name"], a["power"]) for a in table.attackers(0)] == [("Grizzly Bears", 2), ("Slither Blade", 1), ("Plague Stinger", 1)]
    card = lambda name: table.game.objects[by_name[name]]
    could_block = lambda blocker, attacker: mechanics.block_problem(table.game, card(blocker), card(attacker), table.card_lookup) is None
    assert could_block("Hill Giant", "Grizzly Bears") and not could_block("Hill Giant", "Slither Blade")      # it can't be blocked
    assert not could_block("Hill Giant", "Plague Stinger") and not could_block("Bloodghast", "Grizzly Bears")   # a flier; it can't block
    open_at = lambda: {attack["name"]: attack["at"] for attack in table.open_attacks(0)}
    assert open_at() == {"Grizzly Bears": [2], "Slither Blade": [1, 2], "Plague Stinger": [1, 2]}       # Cat has no creature; Bob's Giant stops only the Bears
    table.patch([{"op": "tap", "obj": by_name["Hill Giant"]}, {"op": "tap", "obj": by_name["Slither Blade"]}], "set up")
    assert open_at() == {"Grizzly Bears": [1, 2], "Plague Stinger": [1, 2]}                             # tapped, the Giant blocks nothing; and a tapped creature attacks nobody
    table.patch([{"op": "life", "seat": 2, "set": 0}], "set up")
    while table.game.seats[2].status == "alive":
        runner.step(table.expected()[0][0], "pass_priority")
    assert open_at()["Grizzly Bears"] == [1]                                                            # a player who has left is nobody to attack
