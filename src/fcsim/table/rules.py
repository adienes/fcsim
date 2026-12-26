"""The table's own rules, each with the version it came with.

A journal replays under the rules it was played with (`Game.mechanics`), so everything the table does by itself is
asked for here, by name: `rules.commander_goes_home(game)`. Each rule's version is stated once, in this file, and
the code that carries a rule out never compares version numbers. `MECHANICS`, the current version, is one more than
nothing: the highest version any rule below names.
"""

from __future__ import annotations

from collections.abc import Callable

from .model import Game

Rule = Callable[[Game], bool]
VERSIONS: dict[str, int] = {}  # every rule by name, for the tests and for anyone asking what a version brought


def _since(version: int, name: str, doc: str) -> Rule:
    def applies(game: Game) -> bool:
        return game.mechanics >= version
    applies.__name__, applies.__doc__ = name, f"{doc} (since version {version})"
    VERSIONS[name] = version
    return applies


def brought(version: int) -> list[str]:
    """What the given version added to the table's own rules, one sentence a rule."""
    return [str(globals()[name].__doc__) for name, since in VERSIONS.items() if since == version]


rad_trigger = _since(1, "rad_trigger", "The rad counter trigger (rule 728.1) is the table's to queue")
hooks_are_one_set = _since(2, "hooks_are_one_set", "A permanent's hooks are one set, replaced when it is described again")
triggers_grouped = _since(2, "triggers_grouped", "Identical triggers queued together are one waiting item with a count")
scripts_resolve = _since(3, "scripts_resolve", "A trusted scripted trigger goes on the stack and resolves by itself")
sure_deaths = _since(4, "sure_deaths", "A creature with lethal damage, or no toughness left, dies before anyone gets priority")
alternatives_alone = _since(5, "alternatives_alone", "Where a hook lists alternatives they alone decide; the `event` beside them is no pattern")
loyalty_death = _since(5, "loyalty_death", "A planeswalker dealt combat damage down to no loyalty is put into its owner's graveyard")
given_script_must_act = _since(6, "given_script_must_act", "A script a player gave for one trigger that does nothing is no resolution")
cast_not_moved = _since(6, "cast_not_moved", "A card gets onto the stack by being cast, never by a move")
combat_after_phase = _since(6, "combat_after_phase", "An additional combat phase comes after the phase it was made in, not after the step")
keeper_holds_mana = _since(6, "keeper_holds_mana", "A pool is left alone while a permanent of its owner's speaks of unspent mana")
losers_not_removed_by_players = _since(6, "losers_not_removed_by_players",
                                       "With an auditor, a player who lost by a state-based action is not removed by another player")
hand_remembers = _since(6, "hand_remembers", "A card that goes to a hand stays known to everyone who knew it")
kept_mana_needs_keeper = _since(7, "kept_mana_needs_keeper", "Mana \"kept\" goes with the first step that ends after nothing of its owner's keeps it")
commander_goes_home = _since(8, "commander_goes_home", "A commander goes to the command zone however it left play (rule 903.9), unless its owner says it stays")
rad_by_table = _since(9, "rad_by_table", "The table resolves rad counters itself when it knows every card in that library")
last_triggers = _since(10, "last_triggers", "A permanent that leaves has its triggers matched before its hooks are dropped")
strikers_remembered = _since(10, "strikers_remembered", "A combat remembers who struck first, so the regular damage step follows")
stamp_follows_counters = _since(10, "stamp_follows_counters", "The auditor's stamp moves with +1/+1 and -1/-1 counters put on after it")
face_down_is_secret = _since(10, "face_down_is_secret", "A spell cast face down enters face down, and a face-down object is nameless to the facts")
hidden_trip_keeps_knowledge = _since(10, "hidden_trip_keeps_knowledge",
                                     "A card moved between hidden zones is known to those who knew it, not to whoever moved it")
hooks_follow_controller = _since(10, "hooks_follow_controller", "A permanent's hooks follow it to a new controller")
concession_before_keeping = _since(10, "concession_before_keeping", "A player who concedes before keeping is not waited for")
question_ends_damage = _since(10, "question_ends_damage", "A question asked as combat damage is dealt ends that step when answered")
modifiers_apply = _since(11, "modifiers_apply", "What the table does by itself is adjusted by the replacement effects the ledger holds as data, "
                                                "and left to a player where an effect it cannot apply speaks of it")
countered_card_has_a_zone = _since(11, "countered_card_has_a_zone", "A spell taken off the stack has its card put into its owner's graveyard, or where its player says")
table_applies_losses = _since(11, "table_applies_losses", "A player who has lost by a state-based action is removed by the table (once audited, "
                                                          "in a game with an auditor) and is given no priority meanwhile")
cards_conserved = _since(11, "cards_conserved", "Nothing the table accepts leaves a card in no zone; a leaving player's spell that is another's card is exiled")
patterns_know_when = _since(12, "patterns_know_when", "A trigger's pattern can say when: the step, whether the turn is its player's own, which card of the "
                                                      "step a draw is, and an exception (`except`) for what fits a narrower pattern")
sources_pay = _since(13, "sources_pay", "A mana ability's own costs are paid by the table as its permanent is used in a payment: a Treasure is "
                                        "sacrificed, life is paid, a Talisman tapped for a color deals its damage")
poison_dealt = _since(13, "poison_dealt", "Combat damage from a creature with infect is dealt as poison counters and -1/-1 counters, and toxic gives "
                                          "its poison counters with the damage (rules 702.90 and 702.164)")
every_object_named = _since(13, "every_object_named", "A mutation that names several objects changes every one of them, where counters, notes and six more "
                                                      "changed the first and said nothing of the rest")
delayed_knows_its_card = _since(13, "delayed_knows_its_card", "A delayed trigger remembers the card it was made about, which a script written for it calls \"self\"")
scripts_return_the_dead = _since(13, "scripts_return_the_dead", "A script that returns a card to the battlefield finds it in a graveyard as well as in exile")
created_from_nowhere = _since(14, "created_from_nowhere", "A token that is created comes from no zone, and fits no pattern that asks where a permanent came from")
activations_pay = _since(15, "activations_pay", "An activated ability's own cost is paid by the table where the card data reads it: its permanent is tapped, "
                                                "untapped, sacrificed or exiled, life is paid, counters come off it or go on, its card is discarded")
suspend_ticks = _since(15, "suspend_ticks", "A suspended card loses a time counter in its owner's upkeep by the table's own trigger (rule 702.62a), and the cast "
                                            "when the last comes off waits for its owner")
targets_seen = _since(15, "targets_seen", "A spell or ability put on the stack with a target is a fact for each target, which a trigger's pattern can wait on "
                                          "(`targeted`)")
doings_recorded = _since(15, "doings_recorded", "A journal event holds what the table saw happen in it (`facts`), each with what it was the doing of, and a "
                                                "player's leaving with its reason")
class_levels = _since(15, "class_levels", "A Class's level ability resolves by the table: the Class becomes that level (rule 716.2a), which the table then knows")
levels_hold_triggers = _since(15, "levels_hold_triggers", "A hook whose text is an ability its permanent has only at a level is matched only at that level, and such a "
                                                          "trigger put on the stack by hand below the level is remarked on")
owner_chooses_home = _since(15, "owner_chooses_home", "A commander another player's effect puts into its owner's hand or library goes there, and its owner is asked "
                                                      "whether it goes to the command zone instead (rule 903.9b is a may)")
no_move_to_where_it_is = _since(15, "no_move_to_where_it_is", "A card moved to the graveyard it is already in stays as it is, and nothing is seen to happen")
loyalty_at_entry = _since(15, "loyalty_at_entry", "A planeswalker enters with as many loyalty counters as its printed loyalty (rule 306.5b), unless whoever puts it "
                                                  "there says how many")
names_search = _since(16, "names_search", "A place that names a card ({zone: \"library\", name}) is the cards of that name in the caller's own library, which is a "
                                          "search of it; before, a name in a place was not read, and the top card was taken")
scripts_say_more = _since(16, "scripts_say_more", "A script can add mana to its controller's pool, say how a token it creates enters, and name the tokens it has "
                                                  "made (\"token\"); before, a hook's script that said any of it was not kept")
pass_waits_for_triggers = _since(16, "pass_waits_for_triggers", "Where triggers are found as a player passes priority and one of them goes on the stack, that player has "
                                                                "priority again once they are answered (rules 117.3c and 603.3b); before, priority went on to the next")
timed_effects = _since(17, "timed_effects", "Effects on a player or object can expire as a named player's next turn begins")
modal_lands = _since(17, "modal_lands", "A spell with a land on its back produces that land's mana only when played as the land")
adventures = _since(17, "adventures", "An Adventure can be cast for its own cost and goes to exile on resolution")
delve_pays = _since(18, "delve_pays", "Each card chosen for delve is exiled from the caster's graveyard to pay one generic mana")
payment_choices = _since(19, "payment_choices", "A pay-or-decline answer spends the mana as it is given. A draw unless a spell's caster pays waits for that decision on resolution")
tapped_entry = _since(20, "tapped_entry", "A permanent whose own face says it enters tapped does so as it arrives, unless its entry state is specified")
recognize_stacked_triggers = _since(21, "recognize_stacked_triggers", "A player reporting an ability the table already triggered acknowledges its stack item")
answer_mutations = _since(22, "answer_mutations", "An ordinary answer and the respondent's own mutations commit together")
damage_dealt_together = _since(23, "damage_dealt_together", "A planeswalker left without loyalty by combat damage leaves once all of that step's damage is dealt (rule 510.2)")
static_toughness = _since(24, "static_toughness", "An unstamped creature whose own static ability modifies its toughness cannot be buried on printed toughness alone")
trigger_payments = _since(25, "trigger_payments", "A fixed payment offered to a drawer or caster is theirs to answer before the unpaid effect resolves")
split_spells = _since(25, "split_spells", "A split instant or sorcery is cast as one half with that half's cost and characteristics")
deaths_read_closely = _since(26, "deaths_read_closely", "An effect's \"instead\" keeps the table from burying a creature only in a sentence of dying, a graveyard or damage, and a sacrifice is left to its player only for where it goes")
permanent_spells_enter = _since(27, "permanent_spells_enter", "A permanent spell whose resolution is finished with nowhere named enters the battlefield (rule 608.3)")
copies_enter_as_copies = _since(27, "copies_enter_as_copies", "A permanent that enters as a copy of another (`enters`: copy_of) is what it copies to the table (rule 707.2)")
cast_copies = _since(28, "cast_copies", "A copy of a card can be cast (`cast` with `copy`), as Mizzix's Mastery or Surge to Victory has its player do: the card stays where it is, and the copy ceases to exist as it leaves the stack (rules 707.12, 704.5e)")
each_combat_its_own = _since(29, "each_combat_its_own", "A combat nothing attacks in skips its own blocks and damage, and not those of an additional combat after it (rule 508.8)")
