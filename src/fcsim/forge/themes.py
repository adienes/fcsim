"""What composed puzzles are about: for each theme, the cards each side may hold and where, as data for `compose`.

A slot is (zone, how many at least, at most, the pool drawn from). A pool is a query over every card that is legal in
Commander and that Forge can play (`stocked` looks them up), by what the card says: until 2026-12-23 the pools were lists
written by hand, and all puzzles were made of the same 608 cards. Nothing here says how a puzzle is won: the search finds
that, or that it is not.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path

from fcsim.cards import CardDatabase
from fcsim.cards.search import matching

def either(*queries: str) -> str:
    return " or ".join(queries)


def spells(terms: str) -> str:
    """Instants and sorceries with these terms."""
    return either(f"t:instant {terms}", f"t:sorcery {terms}")


def permanents(terms: str) -> str:
    return f"{terms} -t:instant -t:sorcery -t:land"


BURN = either(spells(r"o:/deals? \d+ damage to (any target|target (player|opponent)|each opponent)/ mv<=5"), spells(r"o:/(target (player|opponent)|each opponent) loses \d+ life/ mv<=5"))
X_BURN = either(spells(r"o:/deals? (twice |half )?x damage/ o:/any target|player|opponent/"), spells(r"o:/loses? (x|half|life equal)/"), spells(r"o:/damage to (any target|target (player|opponent)|each opponent) equal to|damage equal to .* to (any target|target (player|opponent)|each opponent)/ mv<=6"))
HARD_COUNTERS = r"t:instant o:/counter target spell/ mv<=5"
SOFT_COUNTERS = r"t:instant o:/counter target .*spell/ -o:/counter target spell\.$/ mv<=4"
REDIRECT = r"o:/choose new targets for|change the target/ -o:/copy/ mv<=5"
COPY = r"o:/copy target .*(spell|ability)|copy (that|this) spell|copy it/ mv<=5 -t:land"
SHIELD = either(r"o:/can't be countered/ -t:land mv<=4", r"o:/(players|opponents?|player) can't (cast|activate)/ -t:land mv<=5", r"t:instant o:/hexproof|protection from/ mv<=3")
DISCARD = r"o:/(target (player|opponent)|each opponent) (reveals (their|his or her) hand|discards?)/ mv<=4 -t:land"
REMOVAL = either(spells(r"o:/(destroy|exile) target .*(creature|permanent)/ mv<=5"), spells(r"o:/deals? (\d+|x) damage to target .*creature/ mv<=4"), r"t:instant o:/target creature gets -/ mv<=4")
DISENCHANT = either(r"o:/(destroy|exile) target .*(artifact|enchantment|nonland permanent)/ mv<=4 -t:land", r"t:instant o:/return target .*(permanent|artifact|creature).* owner's hand/ mv<=4")
LOCKS = either(permanents(r"o:/can't (attack|be the target|lose|win|gain life|cast|activate|be sacrificed|draw|untap)/ mv<=8"), permanents(r"o:/prevent .*damage|damage .*dealt .*instead/ mv<=8"),
               permanents(r"o:/(you|creatures|permanents|other .*) (you control )?(have|has) (hexproof|indestructible|shroud|protection)/ mv<=8"), permanents(r"o:/enter.* (don't|doesn't) cause|enters? tapped|costs? .* more/ mv<=6"))
TUTORS = r"o:/search your library for (a|an|up to \w+) .*cards?/ -o:/basic|land card/ mv<=5 -t:land"
CREATURE_TUTORS = r"o:/search your library for (a|an|up to \w+) .*(creature|permanent) card/ mv<=7"
REGROWTH = r"o:/(return|cast|play|copy).* from your graveyard|cards? in your graveyard (gains?|has|have) flashback/ -o:/return this card from your graveyard|creature card from your graveyard to the battlefield/ mv<=6 -t:land"
REANIMATE = r"o:/(return|put) .*(creature|permanent|artifact|enchantment|legendary) card.* from (your|a|target player's) graveyard (onto|to) the battlefield/ mv<=6 -t:land"
FATTIES = either(r"t:creature mv>=5 pow>=4", r"t:creature mv>=4 o:/when(ever)? .* (enters|attacks|deals combat damage)/")
RITUALS = either(spells(r"o:/add (\{|x|that much|\w+ mana)/ mv<=4"), r"t:artifact mv<=1 o:/add/", r"o:/exile this card from your hand: add|sacrifice .*: add/ -t:land mv<=4", r"t:instant o:/untap .*lands?/ mv<=4", r"o:/create .*treasure/ mv<=4 -t:land")
STORM = either(r"kw:storm", r"o:/whenever you cast (an? )?(instant|noncreature|your second|another|spell)/ mv<=6 -t:land", r"o:/for each (other )?(spell|instant).* cast this turn/ -t:land")
CANTRIPS = spells(r"o:/draw (a|two|three|x) cards?|exile the top .* you may play/ mv<=3")
FLING = r"o:/sacrifice (a|another|x|one or more|any number of) .*(creature|artifact|permanent)s?/ o:/damage|loses? .* life|gets? \+/ mv<=6"
OUTLETS = r"o:/sacrifice (a|another|x|two) .*(creature|artifact|permanent|token)s?.*:/ -t:land -t:instant -t:sorcery mv<=5"
DEATH_PAYOFFS = permanents(r"o:/whenever .*(creature|permanent|artifact|token).* (dies|die|is put into a graveyard|sacrificed)|whenever you sacrifice/ mv<=6")
FODDER = either(r"t:creature mv<=4 o:/when .* dies|return this card from your graveyard/", r"t:creature mv<=4 kw:/undying|persist|afterlife|embalm|unearth|escape|encore|blitz|evoke/", r"o:/create (two|three|x|\d) .*tokens?/ mv<=5")
STEAL = r"o:/gain control of (target|up to \w+ target|all|each)/ mv<=7 -t:land"
PUMP = either(r"t:instant o:/target creature.* gets? \+/ mv<=4", spells(r"o:/double strike|double (its|target|the) .*power|trample|can't be blocked/ mv<=4"), r"t:equipment mv<=4", r"t:aura o:/enchanted creature gets \+/ mv<=4", spells(r"o:/creatures you control get \+/ mv<=5"))
ATTACKERS = either(r"t:creature pow>=2 mv<=5", r"t:creature mv<=6 kw:/haste|double strike|menace|trample|flying|prowess|exalted|battle cry|raid|dash/")
BLOCKERS = r"t:creature tou>=2 mv<=7"
TRICKS = r"t:instant mv<=4"
INFECT = either(r"kw:/infect|toxic/ mv<=6", r"o:/poison counter/ mv<=6")
PROLIFERATE = r"kw:proliferate mv<=5"
MILL = r"o:/(target (player|opponent)|each opponent|each player|that player) mills|mills? (half|x|that many|cards equal)|put.* the top .* cards? of (their|his or her) library/ mv<=7 -t:land"
MAKE_DRAW = r"o:/(target player|target opponent|each player|each opponent|that player|players) (each )?(draws?|may draw)/ mv<=6 -t:land"
ORACLES = either(r"o:/you win the game|loses the game/ mv<=7 -t:land", r"o:/exile (all|your|the top .*) .*library|exile your library/ mv<=6 -t:land", r"o:/draw .* cards? .*library has no cards|empty library/")
ENGINES = either(permanents(r"o:/whenever .* (gains?|loses?) life/ mv<=6"), permanents(r"o:/whenever .*\+1\/\+1 counter.* (put|placed)|remove .* counter.*: / mv<=6"), permanents(r"o:/pay \d+ life: |: .*(deals? \d+ damage|loses? \d+ life|you gain \d+ life)/ mv<=6"))
GAIN = either(r"o:/gains? (\d+|x|that much|life equal)/ mv<=5 -t:land", r"kw:lifelink mv<=5")
FLICKER = r"o:/exile .*(target|another|up to).* return .* to the battlefield/ mv<=6 -t:land"
ENTERS = either(r"t:creature o:/when .* enters/ mv<=6", r"t:enchantment o:/when .* enters/ mv<=5", r"t:artifact o:/when .* enters/ mv<=5")
CLONES = r"o:/copy of (a|an|target|that|another|up to|the|enchanted|equipped|it)|copy it|becomes? a copy/ mv<=6 -t:land"
COMBATS = either(r"o:/additional combat phase|untap (all|each) .*creatures? (you control|that attacked)|additional upkeep|extra turn/ mv<=8 -t:land", r"o:/attacks? again|untap target creature/ mv<=5 -t:land")
WALKERS = r"t:planeswalker mv<=6"
WALKER_HELP = r"o:/planeswalker|loyalty/ -t:planeswalker mv<=6 -t:land"
LAND_TRICKS = r"t:land o:/(damage|creature|destroy|exile|draw|life|copy|target|token|mills?)/ -t:basic"
LAND_TUTORS = r"o:/search your library for .*land|(return|put) .*land cards?.* (onto|to) the battlefield|additional land/ mv<=6 -t:land"
STIFLE = r"o:/counter target .*ability|counter (target|all|each) .*abilit|abilities .* can't be activated/ mv<=5 -t:land"
FREE = either(r"o:/rather than pay this spell's mana cost|without paying (its|this spell's) mana cost|if .* you may cast this (spell|card) (for|without)/ -t:land", r"mv=0 -t:land", r"kw:/convoke|delve|improvise|affinity|emerge|evoke|mutate|madness|suspend|miracle/ -t:land")
FOGS = either(r"t:instant o:/prevent (all|the next)|phases? out|gains? indestructible|can't attack|end the turn|remove .* from combat/ mv<=6", r"o:/prevent all .*damage/ mv<=5 -t:land")
WIPES = r"o:/(destroy|exile|return|tap) all .*(creatures|permanents|artifacts|enchantments)|deals? (\d+|x) damage to each .*creature|all creatures get -|each player sacrifices/ mv<=7 -t:land"
VEHICLES = r"t:vehicle mv<=6"
ARTIFACTS = r"t:artifact -t:creature -t:vehicle mv<=5"
ARTIFACT_PAYOFFS = r"o:/artifacts? you control|whenever .*artifact|affinity|improvise|metalcraft/ mv<=6 -t:land"
AURAS = r"t:aura mv<=5"
ENCHANTMENTS = r"t:enchantment -t:aura mv<=5"
SAGAS = r"t:saga mv<=5"
COUNTERS = r"o:/\+1\/\+1 counters? on/ mv<=5 -t:land"
FROM_ELSEWHERE = r"kw:/flashback|escape|adventure|foretell|plot|suspend|disturb|embalm|unearth|jump-start|retrace|aftermath|encore|harmonize|warp|rebound|cascade|discover|madness/ mv<=7 -t:land"
SELF_DISCARD = r"o:/discard (a|your|two|x|any number of|one or more).* cards?|cycling/ mv<=5 -t:land"
FLASH = either(r"kw:flash t:creature mv<=5", r"kw:flash t:enchantment mv<=5", r"kw:flash t:artifact mv<=5")
TOKENS = r"o:/create .*creature tokens?/ mv<=6 -t:land"
GO_WIDE = r"o:/(creatures|tokens|other .*s) you control (get|have|gain)|for each creature you control|whenever .*creatures? you control attacks?/ mv<=7 -t:land"
LANDFALL = r"o:/landfall|whenever a land .*enters|lands you control|play .*additional land/ mv<=6 -t:land"
COLORLESS = r"id=c -t:land mv<=7"
MULTICOLOR = r"o:/./ mv<=6 -t:land is:commander"
# sizes that are counted, what makes something of a size, and what moves the counts: every play changes what the next is worth
COUNTED = either(r"t:creature mv<=6 o:/(power|toughness)( and toughness)?( are each| is| are)? equal to (the|your|twice|1 plus)/", r"t:creature mv<=5 o:/this creature gets? \+\d\/\+\d for each/", r"t:equipment mv<=4 o:/gets? \+\d\/\+\d for each/",
                 r"t:enchantment mv<=4 o:/gets? \+\d\/\+\d for each|\+x\/\+x, where x is/")
MEASURED = either(spells(r"o:/(damage|life|gets? \+x\/\+[x0]).* (equal to|where x is) (the|its|that|your|half|twice)/ mv<=5"), spells(r"o:/(damage|life|\+\d\/\+\d).* for each (card|creature|land|artifact|permanent|swamp|mountain|forest|other)/ mv<=5"))
MOVERS = either(spells(r"o:/you mill|mills? (two|three|four|five) cards|discard (a|two|your)|create (two|three)|sacrifice (a|two|any)|draws? (two|three|seven)|exile .* graveyard/ mv<=3"),
                r"o:/(sacrifice|discard) (a|another|two|this|your)[^.]*:/ mv<=3 -t:land")
# what does something to every creature, and what makes one of them an exception: a land that is a creature for the turn keeps its size
# whatever it becomes a copy of. A strong model that knows the rule planned on "whichever is not blocked" twice (2026-12-24)
ALL_ALIKE = either(spells(r"o:/(each|all|any number of target|other) creatures?.* becomes? (a )?cop(y|ies)/ mv<=6"), r"o:/creatures you control (have|become|each have|with).*base power and toughness/ mv<=6 -t:land",
                   spells(r"o:/(creatures you control|attacking creatures|all creatures|each creature you control) (get|gain|have|gets|gains) / mv<=6"), r"o:/creatures you control (get|gain) .* until end of turn/ mv<=5 -t:land")
BUT_ONE = either(r"t:land o:/becomes? an? .*\d\/\d.* creature/", r"t:creature kw:/morph|megamorph|disguise|manifest|cloak/ mv<=5", r"t:vehicle mv<=4", permanents(r"o:/(has|have|with|becomes? .*) base power and toughness \d\/\d/ mv<=4"), permanents(r"o:/switch .*power and toughness/ mv<=4"))
MAKE_ONE = either(spells(r"o:/base power and toughness \d\/\d/ mv<=4"), spells(r"o:/switch .*power and toughness/ mv<=4"), spells(r"o:/(land|artifact|enchantment)s?.* becomes? .*\d\/\d .*creature/ mv<=4"))
# what leaves the choice to the opponent: a plan has to win whichever they take (2026-12-24)
UNLESS = r"o:/loses? \d+ life unless|sacrifices (it|this creature|a creature|that creature|them) unless (they|that player|any player)|any (player|opponent) may (pay|have|sacrifice|discard)|(target|an|each) opponent may (have|pay|sacrifice|discard)|opponent chooses (one|two|a card|a creature)|unless (that player|they|target opponent|an opponent|any player) (pays?|sacrifices?|discards?|has|have) (?!\{)/"
THEIR_CHOICE = spells(UNLESS + " mv<=6")
CHOICE_ON_BOARD = permanents(UNLESS + " mv<=5")
ANY_SPELL = spells("mv<=7")
ANY_CREATURE = r"t:creature mv<=7"
ANY_PERMANENT = either(ANY_CREATURE, r"t:artifact mv<=6", r"t:enchantment mv<=6", r"t:planeswalker mv<=6")
ANYTHING = either(ANY_SPELL, ANY_PERMANENT)
JUNK = either(r"t:artifact mv<=4", r"t:enchantment -t:aura mv<=4", r"t:creature mv<=3")


@dataclass(frozen=True)
class Theme:
    """A kind of puzzle. `tight` is what is turned up until the win only just exists: a side's life, library or poison."""

    name: str
    colors: str
    mine: tuple[tuple[str, int, int, str | tuple[str, ...]], ...]  # a query, or once `stocked` the cards it finds
    theirs: tuple[tuple[str, int, int, str | tuple[str, ...]], ...] = ()
    lands: tuple[int, int] = (3, 6)
    their_colors: str = "U"
    their_lands: tuple[int, int] = (0, 3)  # untapped
    opponents: tuple[int, int] = (1, 1)
    tight: str = "life"
    span: tuple[int, int] = (1, 20)
    goal: str = "win"
    key: int = 0  # which of `mine` holds the cards the puzzle is about: its solution has to use one

    @cached_property
    def about(self) -> frozenset[str]:
        """The cards it is about."""
        return frozenset(c.split("|")[0] for c in self.mine[self.key][3])


THEMES = [
    Theme("counter war", "UR", (("hand", 2, 3, either(BURN, X_BURN)), ("hand", 1, 3, either(HARD_COUNTERS, SOFT_COUNTERS))),
          (("hand", 2, 3, either(HARD_COUNTERS, SOFT_COUNTERS)),), (4, 7), "U", (2, 4), key=1),
    Theme("shield the spell", "WUBRG", (("hand", 1, 2, either(BURN, X_BURN)), ("hand", 1, 2, SHIELD), ("hand", 1, 1, SOFT_COUNTERS), ("battlefield", 0, 1, ATTACKERS)),
          (("hand", 2, 2, either(HARD_COUNTERS, SOFT_COUNTERS)), ("battlefield", 0, 1, BLOCKERS)), (4, 6), "U", (2, 4), key=1),
    Theme("take the right card", "BR", (("hand", 1, 2, DISCARD), ("hand", 2, 3, either(BURN, X_BURN)), ("battlefield", 0, 1, ATTACKERS)),
          (("hand", 2, 4, either(HARD_COUNTERS, SOFT_COUNTERS, TRICKS)), ("battlefield", 0, 1, BLOCKERS)), (3, 6), "WU", (1, 3)),
    Theme("remove the right piece", "WRG", (("hand", 1, 2, either(REMOVAL, DISENCHANT)), ("hand", 1, 2, either(BURN, PUMP)), ("battlefield", 1, 3, ATTACKERS)),
          (("battlefield", 1, 2, LOCKS), ("battlefield", 1, 2, BLOCKERS), ("hand", 0, 1, TRICKS)), (3, 6), "WG", (0, 2)),
    Theme("the right tutor target", "UBR", (("hand", 1, 2, TUTORS), ("hand", 0, 2, either(RITUALS, BURN)), ("library", 6, 9, either(BURN, X_BURN, STORM, REANIMATE, COPY, STEAL, DISCARD)),
          ("battlefield", 0, 2, ATTACKERS), ("graveyard", 1, 3, FATTIES)),
          (("battlefield", 1, 2, BLOCKERS), ("hand", 0, 1, either(SOFT_COUNTERS, TRICKS))), (4, 7), "U", (0, 2)),
    Theme("fetch a creature", "GWU", (("hand", 1, 2, CREATURE_TUTORS), ("battlefield", 2, 3, either(FODDER, ATTACKERS)), ("library", 6, 9, either(FATTIES, ENTERS, ATTACKERS)), ("hand", 0, 1, either(FLICKER, PUMP))),
          (("battlefield", 1, 3, BLOCKERS), ("hand", 0, 1, TRICKS)), (4, 7), "W", (0, 2)),
    Theme("out of the graveyard", "URB", (("hand", 1, 2, REGROWTH), ("graveyard", 5, 8, either(BURN, X_BURN, RITUALS, COPY, DISCARD, SOFT_COUNTERS)), ("hand", 0, 2, either(BURN, RITUALS))),
          (("hand", 0, 2, either(SOFT_COUNTERS, HARD_COUNTERS)), ("battlefield", 0, 1, BLOCKERS)), (4, 8), "U", (0, 3)),
    Theme("which one to raise", "BRG", (("hand", 1, 2, REANIMATE), ("graveyard", 4, 7, FATTIES), ("battlefield", 1, 2, either(ATTACKERS, OUTLETS)), ("hand", 0, 1, either(FLING, PUMP, STEAL))),
          (("battlefield", 1, 3, BLOCKERS), ("graveyard", 0, 2, FATTIES), ("hand", 0, 1, TRICKS)), (3, 6), "W", (0, 2)),
    Theme("copy on the stack", "UR", (("hand", 1, 2, COPY), ("hand", 1, 2, either(BURN, X_BURN)), ("hand", 0, 1, either(SOFT_COUNTERS, REDIRECT))),
          (("hand", 1, 2, either(BURN, HARD_COUNTERS, SOFT_COUNTERS)),), (4, 7), "UR", (1, 3)),
    Theme("turn it around", "UR", (("hand", 1, 2, either(REDIRECT, COPY)), ("hand", 1, 2, either(BURN, STIFLE)), ("battlefield", 0, 1, ATTACKERS)),
          (("hand", 1, 3, either(BURN, SOFT_COUNTERS, TRICKS)), ("battlefield", 0, 1, BLOCKERS)), (3, 6), "UR", (1, 3)),
    Theme("rituals and storm", "BR", (("hand", 1, 2, STORM), ("hand", 3, 5, either(RITUALS, CANTRIPS)), ("library", 3, 5, either(BURN, RITUALS))),
          (("hand", 0, 1, SOFT_COUNTERS),), (2, 4), "U", (0, 2)),
    Theme("throw it", "RBG", (("hand", 1, 2, FLING), ("hand", 1, 2, either(PUMP, STEAL)), ("battlefield", 1, 3, ATTACKERS)),
          (("battlefield", 1, 3, either(BLOCKERS, FATTIES)), ("hand", 1, 2, TRICKS)), (3, 6), "WU", (1, 2)),
    Theme("death by sacrifice", "BRW", (("battlefield", 1, 1, OUTLETS), ("battlefield", 1, 2, DEATH_PAYOFFS), ("battlefield", 2, 4, FODDER), ("hand", 1, 2, either(FODDER, REANIMATE, FLING))),
          (("battlefield", 1, 2, BLOCKERS), ("hand", 0, 2, TRICKS)), (2, 5), "WR", (0, 2)),
    Theme("every number moves", "BRG", (("battlefield", 1, 2, COUNTED), ("hand", 1, 2, MEASURED), ("hand", 1, 2, MOVERS), ("battlefield", 1, 2, either(OUTLETS, MOVERS, ATTACKERS)), ("graveyard", 2, 5, ANYTHING)),
          (("battlefield", 1, 2, BLOCKERS), ("graveyard", 0, 3, ANYTHING), ("hand", 0, 1, either(TRICKS, REMOVAL))), (3, 6), "WUB", (1, 2), span=(4, 40)),
    Theme("all but one", "GWUR", (("hand", 1, 2, ALL_ALIKE), ("battlefield", 1, 2, BUT_ONE), ("battlefield", 2, 3, ATTACKERS), ("hand", 0, 1, either(MAKE_ONE, PUMP))),
          (("battlefield", 2, 3, either(BLOCKERS, FATTIES)), ("hand", 0, 1, TRICKS)), (5, 8), "WUG", (0, 2), span=(3, 40)),
    Theme("their choice", "BRG", (("hand", 1, 2, THEIR_CHOICE), ("hand", 0, 2, either(BURN, PUMP, FLING, CHOICE_ON_BOARD)), ("battlefield", 1, 2, either(ENGINES, OUTLETS, CHOICE_ON_BOARD)), ("battlefield", 1, 2, ATTACKERS)),
          (("battlefield", 1, 3, BLOCKERS), ("hand", 0, 2, either(TRICKS, ANYTHING))), (4, 7), "WUG", (0, 2), span=(3, 40)),
    Theme("borrow and give back", "BR", (("hand", 1, 2, STEAL), ("battlefield", 1, 2, either(OUTLETS, ATTACKERS)), ("hand", 1, 1, either(FLING, COMBATS, PUMP))),
          (("battlefield", 2, 3, either(FATTIES, BLOCKERS)), ("hand", 0, 1, TRICKS)), (4, 7), "WU", (0, 2)),
    Theme("tricks in combat", "RWG", (("hand", 2, 3, PUMP), ("battlefield", 2, 3, ATTACKERS)),
          (("battlefield", 2, 3, BLOCKERS), ("hand", 1, 2, TRICKS)), (2, 5), "WR", (1, 2)),
    Theme("poison", "UGB", (("battlefield", 1, 2, INFECT), ("hand", 2, 3, either(PUMP, PROLIFERATE))),
          (("battlefield", 1, 2, BLOCKERS), ("hand", 0, 2, TRICKS)), (3, 6), "WR", (0, 2), tight="poison", span=(0, 9)),
    Theme("an empty library", "UB", (("hand", 1, 3, MILL), ("hand", 1, 2, MAKE_DRAW), ("hand", 0, 1, either(COPY, SOFT_COUNTERS))),
          (("hand", 0, 2, either(SOFT_COUNTERS, HARD_COUNTERS)),), (4, 7), "U", (0, 3), tight="library", span=(2, 25)),
    Theme("the oracle", "UBG", (("hand", 2, 3, ORACLES), ("hand", 1, 2, either(SOFT_COUNTERS, SHIELD)), ("library", 3, 6, either(CANTRIPS, BURN))),
          (("hand", 1, 2, either(HARD_COUNTERS, STIFLE, TRICKS)),), (4, 7), "UW", (1, 3), tight="lands", span=(2, 8)),
    Theme("gain and drain", "WBG", (("battlefield", 1, 2, ENGINES), ("hand", 1, 2, either(ENGINES, GAIN)), ("battlefield", 0, 2, ATTACKERS)),
          (("battlefield", 1, 2, BLOCKERS), ("hand", 0, 2, TRICKS)), (4, 7), "WR", (0, 2), span=(4, 40)),
    Theme("in and out", "WUR", (("hand", 1, 2, FLICKER), ("hand", 1, 1, ENTERS), ("battlefield", 1, 3, either(ENTERS, ATTACKERS))),
          (("battlefield", 1, 3, BLOCKERS), ("hand", 0, 1, TRICKS)), (4, 7), "WR", (0, 2)),
    Theme("copies of creatures", "URB", (("hand", 1, 2, CLONES), ("battlefield", 1, 3, either(ENTERS, ATTACKERS, FATTIES)), ("hand", 0, 1, either(FLING, BURN))),
          (("battlefield", 1, 3, either(FATTIES, BLOCKERS)), ("hand", 0, 1, TRICKS)), (4, 7), "WU", (0, 2)),
    Theme("another combat", "RWB", (("hand", 1, 2, COMBATS), ("battlefield", 2, 3, ATTACKERS), ("hand", 0, 2, either(PUMP, REMOVAL))),
          (("battlefield", 1, 3, BLOCKERS), ("hand", 0, 1, TRICKS)), (4, 8), "WG", (0, 2), span=(4, 40)),
    Theme("planeswalkers", "RBG", (("battlefield", 1, 2, WALKERS), ("hand", 1, 2, either(WALKERS, WALKER_HELP, BURN)), ("battlefield", 0, 1, ATTACKERS)),
          (("battlefield", 1, 2, BLOCKERS), ("hand", 0, 1, TRICKS)), (4, 7), "WU", (0, 2)),
    Theme("lands that win", "RGB", (("hand", 1, 2, LAND_TUTORS), ("battlefield", 1, 2, LAND_TRICKS), ("library", 5, 8, LAND_TRICKS), ("battlefield", 1, 2, ATTACKERS)),
          (("battlefield", 1, 2, BLOCKERS), ("hand", 0, 1, TRICKS)), (4, 7), "WU", (0, 2)),
    Theme("stop the trigger", "UBW", (("hand", 1, 2, either(STIFLE, SOFT_COUNTERS)), ("hand", 1, 2, either(FATTIES, REANIMATE, BURN)), ("graveyard", 2, 4, FATTIES), ("battlefield", 1, 2, ATTACKERS)),
          (("battlefield", 1, 2, either(LOCKS, BLOCKERS)), ("hand", 1, 2, TRICKS)), (4, 7), "WU", (1, 3)),
    Theme("for free", "URB", (("hand", 3, 5, FREE), ("hand", 1, 2, BURN), ("battlefield", 1, 2, ATTACKERS)),
          (("battlefield", 1, 2, BLOCKERS), ("hand", 1, 2, either(SOFT_COUNTERS, TRICKS))), (1, 4), "UW", (1, 2)),
    Theme("three at the table", "BRW", (("hand", 2, 3, either(X_BURN, BURN, DEATH_PAYOFFS)), ("battlefield", 1, 3, either(ATTACKERS, DEATH_PAYOFFS)), ("hand", 0, 1, either(SHIELD, DISCARD))),
          (("hand", 0, 1, either(SOFT_COUNTERS, TRICKS)), ("battlefield", 0, 1, BLOCKERS)), (5, 8), "UW", (0, 2), opponents=(2, 3), span=(1, 14)),
    Theme("live through their turn", "WUG", (("hand", 2, 3, either(FOGS, HARD_COUNTERS, SOFT_COUNTERS, REMOVAL, TRICKS)), ("battlefield", 1, 2, BLOCKERS)),
          (("hand", 1, 2, either(PUMP, BURN)), ("hand", 0, 1, SOFT_COUNTERS), ("battlefield", 1, 2, ATTACKERS)), (2, 5), "URG", (3, 5), tight="my life", span=(1, 20), goal="survive"),
    Theme("break up the combo", "UBW", (("hand", 2, 3, either(STIFLE, HARD_COUNTERS, SOFT_COUNTERS, REMOVAL, DISCARD)), ("battlefield", 0, 1, BLOCKERS)),
          (("hand", 2, 3, either(ORACLES, ENGINES, X_BURN, BURN)), ("hand", 1, 2, SOFT_COUNTERS), ("battlefield", 0, 2, ENGINES)), (3, 5), "UB", (4, 6), tight="my life", span=(1, 20), goal="survive"),
    Theme("wipe the board first", "RBW", (("hand", 1, 1, WIPES), ("hand", 1, 2, either(BURN, PUMP, REANIMATE)), ("battlefield", 2, 3, either(ATTACKERS, FODDER)), ("graveyard", 1, 3, FATTIES)),
          (("battlefield", 2, 4, BLOCKERS), ("hand", 0, 1, TRICKS)), (4, 7), "WG", (0, 2)),
    Theme("vehicles and machines", "WUBRG", (("battlefield", 1, 2, VEHICLES), ("battlefield", 1, 2, ARTIFACTS), ("battlefield", 1, 2, ATTACKERS), ("hand", 2, 3, either(ARTIFACT_PAYOFFS, PUMP, REMOVAL))),
          (("battlefield", 1, 3, BLOCKERS), ("hand", 1, 2, either(TRICKS, DISENCHANT))), (3, 7), "WR", (1, 3)),
    Theme("auras", "WUBRG", (("hand", 2, 3, AURAS), ("battlefield", 1, 3, ATTACKERS), ("battlefield", 0, 2, ENCHANTMENTS), ("hand", 0, 2, either(SHIELD, PUMP))),
          (("battlefield", 1, 3, BLOCKERS), ("hand", 1, 2, either(TRICKS, DISENCHANT))), (3, 6), "WUB", (1, 3)),
    Theme("counters on creatures", "WUBRG", (("hand", 2, 3, COUNTERS), ("battlefield", 2, 3, either(COUNTERS, ATTACKERS)), ("hand", 0, 2, either(PROLIFERATE, PUMP, FLING))),
          (("battlefield", 1, 3, BLOCKERS), ("hand", 1, 2, TRICKS)), (3, 7), "WUBR", (1, 3)),
    Theme("cast from elsewhere", "WUBRG", (("graveyard", 2, 4, FROM_ELSEWHERE), ("hand", 1, 3, either(FROM_ELSEWHERE, SELF_DISCARD)), ("battlefield", 1, 2, ATTACKERS)),
          (("battlefield", 1, 2, BLOCKERS), ("hand", 1, 2, either(TRICKS, SOFT_COUNTERS))), (4, 8), "UB", (1, 3)),
    Theme("discard for value", "UBR", (("hand", 1, 2, SELF_DISCARD), ("battlefield", 1, 2, SELF_DISCARD), ("hand", 1, 3, either(FROM_ELSEWHERE, BURN)), ("battlefield", 0, 2, ATTACKERS)),
          (("battlefield", 1, 2, BLOCKERS), ("hand", 1, 2, TRICKS)), (3, 7), "UW", (1, 3)),
    Theme("at instant speed", "WUBG", (("hand", 2, 3, FLASH), ("hand", 1, 2, TRICKS), ("battlefield", 1, 3, ATTACKERS)),
          (("battlefield", 1, 3, BLOCKERS), ("hand", 1, 2, TRICKS)), (4, 7), "UBR", (1, 3)),
    Theme("many small ones", "WGRB", (("hand", 1, 2, TOKENS), ("hand", 1, 2, GO_WIDE), ("battlefield", 2, 4, either(FODDER, ATTACKERS)), ("battlefield", 0, 1, GO_WIDE)),
          (("battlefield", 1, 3, BLOCKERS), ("hand", 1, 2, either(TRICKS, WIPES))), (4, 8), "WRB", (1, 3)),
    Theme("lands entering", "GRWU", (("battlefield", 1, 2, LANDFALL), ("hand", 1, 3, LAND_TUTORS), ("hand", 1, 2, either(PUMP, BURN)), ("library", 2, 4, LAND_TRICKS), ("battlefield", 1, 2, ATTACKERS)),
          (("battlefield", 1, 3, BLOCKERS), ("hand", 1, 2, TRICKS)), (4, 8), "WUB", (1, 3)),
    Theme("sagas and enchantments", "WUBRG", (("battlefield", 1, 3, ENCHANTMENTS), ("hand", 1, 2, either(SAGAS, ENCHANTMENTS)), ("battlefield", 1, 2, ATTACKERS), ("hand", 1, 2, either(BURN, PUMP, REMOVAL))),
          (("battlefield", 1, 3, BLOCKERS), ("hand", 1, 2, either(TRICKS, DISENCHANT))), (4, 7), "WUB", (1, 3)),
    Theme("no colour at all", "WUBRG", (("hand", 2, 3, COLORLESS), ("battlefield", 2, 4, COLORLESS), ("hand", 0, 2, ANY_SPELL)),
          (("battlefield", 1, 3, BLOCKERS), ("hand", 1, 2, TRICKS)), (4, 9), "WUBR", (1, 3)),
    Theme("legends", "WUBRG", (("battlefield", 2, 3, MULTICOLOR), ("hand", 1, 2, MULTICOLOR), ("hand", 1, 3, ANY_SPELL)),
          (("battlefield", 1, 3, MULTICOLOR), ("hand", 1, 2, TRICKS)), (4, 8), "WUBR", (1, 3)),
    Theme("any spells", "WUBRG", (("hand", 3, 5, ANY_SPELL), ("battlefield", 1, 3, ANY_CREATURE)),
          (("battlefield", 1, 2, ANY_CREATURE), ("hand", 1, 3, TRICKS)), (4, 8), "WUBRG", (1, 4)),
    Theme("any permanents", "WUBRG", (("battlefield", 3, 5, ANY_PERMANENT), ("hand", 2, 4, ANYTHING)),
          (("battlefield", 1, 4, ANY_PERMANENT), ("hand", 1, 2, TRICKS)), (4, 8), "WUBRG", (1, 4)),
]


# What a position somebody designed may be given besides: things to be misled by, and more for them to answer with.
DESIGNED = Theme("designed", "WUBRG", (("hand", 1, 1, ANY_SPELL), ("hand", 1, 1, TRICKS), ("battlefield", 1, 1, ANY_PERMANENT)),
                 (("hand", 1, 1, TRICKS), ("hand", 1, 1, either(REMOVAL, SOFT_COUNTERS, FOGS)), ("battlefield", 1, 1, BLOCKERS), ("battlefield", 1, 1, either(LOCKS, OUTLETS))))


def playable(forge: Path) -> frozenset[str]:
    """The names of the cards Forge has a script for."""
    names = set()
    for script in (forge / "forge-gui" / "res" / "cardsfolder").glob("*/*.txt"):
        with script.open(encoding="utf-8", errors="replace") as fh:
            first = fh.readline()
        if first.startswith("Name:"):
            names.add(first[5:].strip())
    return frozenset(names)


def stocked(database: CardDatabase, forge: Path, kinds: Sequence[Theme] = THEMES) -> tuple[list[Theme], tuple[str, ...], dict[str, frozenset[str]]]:
    """The themes with the cards their queries find, what else may lie about on a battlefield, and every card's colours."""
    known = playable(forge)
    found: dict[str, tuple[str, ...]] = {}
    colors: dict[str, frozenset[str]] = {}

    def cards(query: str, zone: str) -> tuple[str, ...]:
        if (query, zone) not in found:
            names = []
            for card in matching(query, database):
                name = card.name if card.layout == "split" else card.front.name
                if card.front.name in known and not card.is_basic:
                    colors[name] = frozenset(card.color_identity)
                    loyalty = card.front.loyalty if zone == "battlefield" else None
                    names.append(f"{name}|Counters:LOYALTY={loyalty}" if loyalty and loyalty.isdigit() else name)
            if not names:
                raise ValueError(f"no card is found by {query}")
            found[query, zone] = tuple(names)
        return found[query, zone]

    def side(slots: tuple) -> tuple:
        return tuple((zone, lo, hi, cards(query, zone)) for zone, lo, hi, query in slots)

    themes = [replace(t, mine=side(t.mine), theirs=side(t.theirs)) for t in kinds]
    return themes, cards(JUNK, "battlefield"), colors
