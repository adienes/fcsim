"""Goldfish: how often a Sands of Time deck can win by a given turn, with no opponents interacting.

usage: python3 -I goldfish.py [--trials N] [--seed S] [--variant NAME] [--sands-first] [--naive] [--why T]
       (variants: see VARIANTS, each with its commander in VARIANT_COMMANDER; --sands-first makes
       the pilot get Sands out before any other line; --naive restores the old upkeep model below;
       --why T prints what was missing at the end of turn T in the games not won by turn T + 1)

The headline: python3 -I goldfish.py --variant zellix-v3+pilot --sands-first (the second version: zellix-fast;
with Vohar as commander: vohar-v3+pilot)

Counts are by round: an extra turn (Savor the Moment, Time Warp, Time Sieve) shares its round, so a win
in it counts a round early. Without extra turns, rounds are turns.

Commanders (COMMANDERS):
  zellix   Zellix, Sanity Flayer with the Background Scion of Halaster: wins with Sands and a copier
           alone (each copy untaps him; {1} mills three). Scion ({1}{B}, cast from the command zone
           after Zellix) looks at two on the first draw each turn while Zellix is on the battlefield.
  vohar    Vohar, Vodalian Desecrator alone (a 99-card library): each copy untaps him for a free loot, which
           draws the library while the loop's spare mana builds; Blue Sun's Zenith then draws each opponent
           out. He loots once a turn from the turn after he's cast (voharnl: he doesn't). The pilot casts
           Demonic Consultation only once the Zenith is in hand. +drumcmd: Springleaf Drum taps him instead.
           With no Zenith in the deck (vohar-v3nz), Walking Ballista or Tezzeret's Simulacrum cast beforehand
           is the payoff. +transit, +scour and the rest of VOHAR_TUTORS add one artifact tutor.
           vohar-v3lockN: N speed slots (Springleaf Drum, two lands, Mox Opal) become lock slots.

The lock window: every run prints, for won games, how many rounds of opponents' turns passed with Sands out
before the win, and the mana left at the end of those turns beyond the first copy's (the lock's budget).
+copylock: in a round the loop can't go next upkeep, each untapped copier copies a trigger in an
opponent's upkeep, paid from that mana (it then starts your next upkeep tapped).
  irulan   Princess Irulan Corrino: a payoff that needs a bank or finisher; digs two cards a turn.
  badgey   Badgey, Malicious Glitch (drains 1 each time a copy taps her) and
  reveka   Reveka, Wizard Savant (2 damage each time a copy untaps her) win with Sands and a copier.
  merieke  Merieke Ri Berit plays no part in the win, so the 99 must hold the payoff too.

The deck is modelled as its engine cards plus blanks (removal, stax, protection: cards that take a
slot but don't build a win). A greedy pilot each turn plays a land, casts mana that pays for itself,
then works on the win line it is closest to finishing: it casts that line's pieces from hand, or
casts a tutor for a missing piece. The commander comes from the command zone.

Win lines (the Irulan lines need her on the battlefield since the turn before):
  sands   Sands of Time + a copier + a payoff, all on the battlefield since the turn before; wins in
          the upkeep. Payoffs: a self-payoff commander; a bank (Coalition Relic, a storage land),
          Psychosis Crawler or Laboratory Maniac with Irulan; Tezzeret's Simulacrum or Walking
          Ballista with any commander. Three conditions the model before 2026-12-07 (--naive) left out:
          - The first copy is paid from mana left untapped at the end of the previous turn, since
            nothing untaps before the Sands trigger resolves. Thran Turbine's {C}{C} also pays it.
          - The copier must be untapped then. Under Sands an unused copier is toggled in each of your
            upkeeps, so one that sat through an upkeep without the loop starts the next one tapped.
            Scientist Supreme's copy of the trigger untaps it (and the lands).
          - Each pass must pay for itself: lands and rocks make at least the copy's cost plus {1}.
          The pilot holds back the last piece until it can also leave the first copy's cost open.
  scepter Isochron Scepter imprinting Dramatic Reversal, with rocks making {3}, and Zellix or Ballista.
  power   Power Artifact on Grim or Basalt Monolith (infinite colourless) + Walking Ballista, or + Gogo
          copying Zellix's mill X times (both since the turn began); no Sands, no upkeep wait.
  rings   Rings of Brighthearth + Basalt Monolith (infinite colourless) + the same payoffs.
  mom     Mind Over Matter: tap Irulan, discard to untap her; draw out, then Thassa's Oracle.
  kraken  Tolarian Kraken + Palladium Myr (the Myr since the turn before) and 2 more mana.
  troi    Troi, Winging It + Dire Undercurrents; Irulan's tap on your turn starts it.
  doom    Doctor Doom, Unrivaled (since the turn before) + Demonic Consultation; no Irulan needed.

Demonic Consultation as a tutor really exiles: if the named card is in the top six, the library is
gone and the game counts as lost. Spoils of the Vault exiles down to the card and costs that much life
(from 40). Beseech the Mirror bargains a spent rock (else the lowest) and casts
a card of mana value 4 or less free; otherwise the card goes to hand.

Mana: Chrome Mox imprints a blank, Mox Diamond discards a land, Mox Amber makes mana once Zellix is
out. Lotus Petal and the rituals are spent only when the extra mana lets the pilot take its next step.
Etherium Sculptor makes artifact spells cost {1} less. Necropotence replaces the draw with paying
life (down to 20) at the end of the turn until the line is in hand. Mox Opal needs three artifacts.
Springleaf Drum taps Disciple of Deceit, else Zellix or another creature that isn't a copier. Black
Market Connections makes a Treasure and draws a card each turn. Teferi's Isle phases every other turn
until Sands freezes it. Scorched Ruins replaces two basics. Urza's Saga taps for {C} for three turns,
then puts Sol Ring (or Mana Vault, Mox Opal, Thran Turbine, Springleaf Drum) onto the battlefield.
Gemstone Caverns starts on the battlefield in three games in four. Dark Ritual, Cabal Ritual and Lotus
Petal in hand count toward the first copy's mana (-oldpilot: they don't).

Extra turns: Savor the Moment only once Sands is out (its extra turn skips the untap step, so before
Sands it is no turn at all), Time Warp any time; either is cast after the last piece to start the loop
in the extra turn, or as soon as affordable for a turn of mana. Time Sieve only after the last piece,
sacrificing four rocks that the loop can spare. Power Artifact (Grim or Basalt Monolith) and Rings of
Brighthearth (Basalt) win in the main phase with Walking Ballista, or with Gogo copying Zellix's mill.

Pilot options, as variant parts: +pilot (all three of these), +mull (the free first mulligan also
throws back a hand with no fast mana, tutor or Sands), +ramptutorN (up to turn N, with no fast mana
held, a tutor finds Sol Ring, Mana Vault or Grim Monolith), +rampfirstN (up to turn N, a two-mana rock
before tutors and pieces), +chase (once the line is done, tutor for Savor the Moment).

Engines: Disciple of Deceit, once it has attacked (or Springleaf Drum has tapped it), discards a
card to find a wanted card of the same mana value at the start of each turn; the blanks carry the
mana values of the lock and protection suite (BLANK_MVS) so the discard can match. Dark Confidant
puts the top card into hand each upkeep. Entomb puts a creature copier into the graveyard when a
reanimation spell (Reanimate, Animate Dead) is in hand; Scion bins a creature copier on purpose then.

Simplifications: generic mana (colours ignored); a draw every turn; Irulan digs two cards a turn from
the second turn after she is cast; the mulligan keeps 2 to 5 lands (the first mulligan is free);
Mana Vault and the Monoliths make mana once until Sands is out, then every turn; rituals are not held
for the upkeep.
"""
import copy, random, sys
from collections import Counter

A, C, E, L, T, S, B, R = "artifact", "creature", "enchantment", "land", "tutor", "spell", "blank", "ritual"
RE = "reanimation"
X = "extra turn"
CMD = "(commander)"
CARDS = {
    "Chrome Mox": dict(kind=A, cost=0, rock=1, imprint=True),     # exiles a nonartifact, nonland card
    "Mox Diamond": dict(kind=A, cost=0, rock=1, diamond=True),    # discards a land card
    "Mox Amber": dict(kind=A, cost=0, rock=1, amber=True),        # mana only with a legendary creature
    "Lotus Petal": dict(kind=R, cost=0, ritual=1),
    "Dark Ritual": dict(kind=R, cost=1, ritual=3),
    "Cabal Ritual": dict(kind=R, cost=2, ritual=3),
    "Lim-Dûl's Vault": dict(kind=T, cost=2, how="top", find="any"),
    "Clutch of the Undercity": dict(kind=T, cost=3, lib_mv=4, how="hand", find="mv4"),
    "Necropotence": dict(kind=E, cost=3, necro=True),
    "Paradox Haze": dict(kind=E, cost=3, haze=True),
    "Gitaxian Probe": dict(kind=T, cost=0, dig=1),
    "Adric, Mathematical Genius": dict(kind=C, cost=2, copier=True, sick=True),   # {2}{U}, {T}: copy
    "Etherium Sculptor": dict(kind=C, cost=2),                  # artifact spells cost {1} less
    "Isochron Scepter": dict(kind=A, cost=2),
    "Thran Turbine": dict(kind=A, cost=1),                      # {C}{C} in your upkeep, not for spells
    "Scientist Supreme of A.I.M.": dict(kind=C, cost=2),        # 2 life: copy an artifact's ability, once a turn
    "Dramatic Reversal": dict(kind=S, cost=2),
    "Land": dict(kind=L, mana=1),
    "Ancient Tomb": dict(kind=L, mana=2),
    "Mishra's Workshop": dict(kind=L, workshop=3),
    "Inventors' Fair": dict(kind=L, mana=1, fair=True),
    "Dreadship Reef": dict(kind=L, mana=1, bank=True),
    "Calciform Pools": dict(kind=L, mana=1, bank=True),
    "Mage-Ring Network": dict(kind=L, mana=1, bank=True),
    "Sol Ring": dict(kind=A, cost=1, rock=2),
    "Mana Vault": dict(kind=A, cost=1, rock=3, oneshot=True),
    "Grim Monolith": dict(kind=A, cost=2, rock=3, oneshot=True),
    "Basalt Monolith": dict(kind=A, cost=3, rock=3, oneshot=True),
    "Arcane Signet": dict(kind=A, cost=2, rock=1),
    "Talisman": dict(kind=A, cost=2, rock=1),
    "Mind Stone": dict(kind=A, cost=2, rock=1),
    "Coalition Relic": dict(kind=A, cost=3, rock=1, bank=True),
    "Palladium Myr": dict(kind=A, cost=3, creature=True, sick=True),
    "Sands of Time": dict(kind=A, cost=4),
    "Abstruse Archaic": dict(kind=C, cost=4, copier=True, sick=True),
    "Gogo, Master of Mimicry": dict(kind=C, cost=3, copier=True, sick=True),
    "Strionic Resonator": dict(kind=A, cost=2, copier=True),
    "Lithoform Engine": dict(kind=A, cost=4, copier=True),
    "Tezzeret's Simulacrum": dict(kind=A, cost=3, sick=True, creature=True),
    "Walking Ballista": dict(kind=A, cost=2, lib_mv=0, no_bf_tutor=True, creature=True),
    "Psychosis Crawler": dict(kind=A, cost=5, creature=True),
    "Laboratory Maniac": dict(kind=C, cost=3),
    "Mind Over Matter": dict(kind=E, cost=6),
    "Tolarian Kraken": dict(kind=C, cost=6),
    "Troi, Winging It": dict(kind=C, cost=4),
    "Dire Undercurrents": dict(kind=E, cost=5),
    "Doctor Doom, Unrivaled": dict(kind=C, cost=4, sick=True),
    "Demonic Consultation": dict(kind=S, cost=1),
    "Demonic Consultation (as tutor)": dict(kind=T, cost=1, how="consult", find="any"),
    "Beseech the Mirror": dict(kind=T, cost=4, how="beseech", find="any"),
    "Spoils of the Vault": dict(kind=T, cost=1, how="spoils", find="any"),
    "Cruel Tutor": dict(kind=T, cost=3, how="top", find="any"),
    "Diabolic Tutor": dict(kind=T, cost=4, how="hand", find="any"),
    "Dimir House Guard": dict(kind=T, cost=3, lib_mv=4, how="hand", find="mv4"),
    "Shred Memory": dict(kind=T, cost=3, lib_mv=2, how="hand", find="mv2"),
    "Scheming Symmetry": dict(kind=T, cost=1, how="top", find="any"),
    "Wishclaw Talisman": dict(kind=T, cost=2, how="hand", find="any"),
    "Drift of Phantasms": dict(kind=T, cost=3, how="hand", find="mv3"),
    "Spellseeker": dict(kind=T, cost=3, body=True, how="hand", find="seeker"),
    "Power Artifact": dict(kind=E, cost=2),
    "Rings of Brighthearth": dict(kind=A, cost=3),
    "Demonic Tutor": dict(kind=T, cost=2, how="hand", find="any"),
    "Grim Tutor": dict(kind=T, cost=3, how="hand", find="any"),
    "Vampiric Tutor": dict(kind=T, cost=1, how="top", find="any"),
    "Imperial Seal": dict(kind=T, cost=1, how="top", find="any"),
    "Enlightened Tutor": dict(kind=T, cost=1, how="top", find="artench"),
    "Fabricate": dict(kind=T, cost=3, how="hand", find="artifact"),
    "Whir of Invention": dict(kind=T, cost=3, how="bf", find="artifact", plus_mv=True, improvise=True),
    "Transmute Artifact": dict(kind=T, cost=2, how="bf", find="artifact", sac=True, pay_diff=True),
    "Reshape": dict(kind=T, cost=2, how="bf", find="artifact", sac=True, plus_mv=True),
    "Tezzeret the Seeker": dict(kind=T, cost=5, how="bf", find="artifact", max_mv=4),
    "Perplex": dict(kind=T, cost=3, how="hand", find="mv3"),                   # {1}{U}{B}: mana value 3
    "Muddle the Mixture": dict(kind=T, cost=3, lib_mv=2, how="hand", find="mv2"),
    "Tribute Mage": dict(kind=T, cost=3, body=True, how="hand", find="mv2art"),
    "Trophy Mage": dict(kind=T, cost=3, how="hand", find="mv3art"),
    "Mystical Tutor": dict(kind=T, cost=1, how="top", find="instsorc"),
    "Merchant Scroll": dict(kind=T, cost=2, how="hand", find="blueinstant"),
    "Brainstorm": dict(kind=T, cost=1, dig=3),
    "Ponder": dict(kind=T, cost=1, dig=3),
    "Preordain": dict(kind=T, cost=1, dig=3),
    "Blank": dict(kind=B, cost=99),
    # blanks with the mana values of the lock and protection suite, for Disciple of Deceit's discard
    **{f"Blank (mv {k})": dict(kind=B, cost=99, lib_mv=k) for k in range(6)},
    "Disciple of Deceit": dict(kind=C, cost=2),     # inspired: discard a nonland card, find one of its mana value
    "Springleaf Drum": dict(kind=A, cost=1),        # {T}, tap an untapped creature you control: one mana
    "Dark Confidant": dict(kind=C, cost=2),         # upkeep: top card to hand, lose life equal to its mana value
    "Entomb": dict(kind=T, cost=1, how="grave", find="any"),
    "Reanimate": dict(kind=RE, cost=1, life=True),
    "Animate Dead": dict(kind=RE, cost=2),
    # extra turns: the round doesn't advance. Savor skips the extra turn's untap step, which under Sands
    # costs nothing, as the extra upkeep's Sands trigger untaps everything; before Sands it is no turn at all
    "Savor the Moment": dict(kind=X, cost=3, savor=True),
    "Time Warp": dict(kind=X, cost=5),
    "Time Sieve": dict(kind=A, cost=2, sieve=True),             # {T}, sacrifice five artifacts (itself too)
    # phasing happens in the untap step, so under Sands the Isle stops phasing: {U}{U} every turn
    "Teferi's Isle": dict(kind=L, mana=2, isle=True),
    "Mox Opal": dict(kind=A, cost=0, rock=1, opal=True),        # mana only with three artifacts
    "Black Market Connections": dict(kind=E, cost=3),           # each first main phase: Treasure and a card, 3 life
    "Scorched Ruins": dict(kind=L, mana=4, ruins=True),         # enters by sacrificing two untapped lands
    # a land for three turns; its chapter III puts Sol Ring, Mana Vault or another {0}/{1} artifact onto the battlefield
    "Urza's Saga": dict(kind=L, mana=1, saga=True),
    # three games in four (you're not the starting player): on the battlefield before turn one, exiling a card
    "Gemstone Caverns": dict(kind=L, mana=1, caverns=True),
    # Vohar's payoff: with the loop's spare mana, loot to it, then each opponent draws out (it shuffles back)
    "Blue Sun's Zenith": dict(kind=S, cost=4, finisher=True),
    # {T}: draw a card, then discard a card (in the 99: a looter from the turn after it's cast)
    "Vohar, Vodalian Desecrator": dict(kind=C, cost=2),
    # artifact tutors not yet in the list (Tinker is banned in Commander)
    "Transit Mage": dict(kind=T, cost=3, body=True, how="hand", find="mv45art"),      # a Wizard: an artifact of mana value 4 or 5
    "Scour for Scrap": dict(kind=T, cost=4, how="hand", find="artifact"),  # instant
    "Dimir Infiltrator": dict(kind=T, cost=3, lib_mv=2, how="hand", find="mv2"),   # transmute {1}{U}{B}
    "Dimir Machinations": dict(kind=T, cost=3, how="hand", find="mv3"),    # transmute {1}{B}{B}
    "Step Through": dict(kind=T, cost=2, lib_mv=5, how="hand", find="wizard"),     # wizardcycling {2}
    "Loyal Inventor": dict(kind=T, cost=3, how="top", find="artifact"),    # no Assassin: on top
    "Trinket Mage": dict(kind=T, cost=3, body=True, how="hand", find="mv1art"),       # a Wizard: Sol Ring, Mana Vault, a Mox
    # held, not cast early: with Demonic Consultation naming a card not in the deck, it wins for {U}{U} + {B}
    "Thassa's Oracle": dict(kind=S, cost=2, lib_mv=2),
    # held, never cast for value: flash, can't be countered; each spell you cast returns a nonland permanent to
    # its owner's hand, so two cheap permanents whose mana is more than their cost loop (HULL_PIECES)
    "Hullbreaker Horror": dict(kind=C, cost=7),
    "Ornithopter": dict(kind=A, cost=0, creature=True),          # a free cast for the Hullbreaker loop
    "Thran Dynamo": dict(kind=A, cost=4, rock=3),
    # enters tapped and sacrifices two lands (any): three mana of one colour from the next turn on
    "Lotus Field": dict(kind=L, mana=3, field=True),
    # sacrifice a creature as an additional cost: Ornithopter, Tezzeret's Simulacrum or a creature tutor's body
    "Diabolic Intent": dict(kind=T, cost=2, how="hand", find="any", sac_creature=True),
    "Jeweled Lotus": dict(kind=A, cost=0, jewel=True),          # three mana, only to cast the commander
    # {3}{B}{B}, and {B}{B}{B} back with two instants or sorceries in the graveyard (spell mastery)
    "Dark Petition": dict(kind=T, cost=5, how="hand", find="any", mastery=True),
}
WIZARDS = {"Gogo, Master of Mimicry", "Spellseeker", "Tribute Mage", "Transit Mage", "Trinket Mage"}
# the lock and protection suite by mana value: Pact of Negation; March of Swirling Mist, Sapphire Charm,
# Vision Charm, Stifle; Spectral Adversary, Reality Ripple, Mana Drain, Swiftfoot Boots, Conqueror's Flail;
# Vodalian Illusionist, Tangle Wire, Fierce Guardianship; Teferi, Padeem, Tidal Barracuda; Force of Will
BLANK_MVS = [0, 1, 1, 1, 1, 2, 2, 2, 2, 2, 3, 3, 3, 4, 4, 4, 5]
COPIERS = ["Strionic Resonator", "Gogo, Master of Mimicry", "Abstruse Archaic", "Lithoform Engine"]
# Hullbreaker Horror's loop: two cheap permanents, cast in turn, each cast returning the other; one must make more
# mana than it costs (Mox Amber does with Vohar out: {0} for {U} or {B}), the other no less
HULL_GAIN = ("Sol Ring", "Mana Vault", "Grim Monolith", "Mox Amber")
HULL_PIECES = HULL_GAIN + ("Basalt Monolith", "Ornithopter")
BANK_LANDS = ["Dreadship Reef", "Calciform Pools", "Mage-Ring Network"]
PAYOFFS = ["Walking Ballista", "Coalition Relic", "Tezzeret's Simulacrum", "Laboratory Maniac", "Psychosis Crawler"]

COMMANDERS = {
    "irulan": dict(name="Princess Irulan Corrino", cost=4, role="irulan", dig=2),
    "badgey": dict(name="Badgey, Malicious Glitch", cost=4, role="self"),
    "reveka": dict(name="Reveka, Wizard Savant", cost=4, role="self"),
    "merieke": dict(name="Merieke Ri Berit", cost=3, role=None),
    # Zellix's "{1}, {T}: Target player mills three cards" is the payoff; the Background Scion of
    # Halaster ({1}{B}, cast from the command zone) adds black and a look at two on the first draw
    "zellix": dict(name="Zellix, Sanity Flayer + Scion of Halaster", cost=3, role="self", background=2,
                   select=True, library=98),
    # the same pair with Scion's look at two switched off, to measure it
    "zellixns": dict(name="Zellix + Scion, without the look at two", cost=3, role="self", background=2, library=98),
    # Vohar, Vodalian Desecrator alone ({U}{B}, no Background, so a 99-card library): each copy untaps him,
    # and his free loot draws the library while the loop's spare mana builds; Blue Sun's Zenith then
    # makes each opponent draw out. He loots once a turn from the turn after he's cast.
    "vohar": dict(name="Vohar, Vodalian Desecrator", cost=2, role="self", loot=True,
                  finisher="Blue Sun's Zenith", library=99),
    # the same without the loot before the loop, to measure it
    "voharnl": dict(name="Vohar, without the loot before the loop", cost=2, role="self",
                    finisher="Blue Sun's Zenith", library=99),
}
BACKUP_PAYOFFS = ["Walking Ballista", "Tezzeret's Simulacrum"]
# instants and sorceries of mana value 2 or less among the tutors
SEEKER_TARGETS = {"Transmute Artifact", "Reshape", "Muddle the Mixture", "Mystical Tutor", "Merchant Scroll",
                  "Demonic Tutor", "Vampiric Tutor", "Imperial Seal", "Lim-Dûl's Vault",
                  "Demonic Consultation (as tutor)", "Dramatic Reversal"}
# the first copy in the winning upkeep is paid for from mana left untapped the turn before
COPY_COST = {"Abstruse Archaic": 1, "Strionic Resonator": 2, "Lithoform Engine": 2, "Gogo, Master of Mimicry": 2,
             "Adric, Mathematical Genius": 3}
ALL_COPIERS = COPIERS + ["Adric, Mathematical Genius"]

LANDS = ["Land"] * 24 + ["Ancient Tomb", "Mishra's Workshop", "Inventors' Fair"] + BANK_LANDS
FASTMANA = ["Sol Ring", "Mana Vault", "Grim Monolith", "Basalt Monolith"]
ROCKS = FASTMANA + ["Arcane Signet", "Talisman", "Talisman", "Talisman", "Mind Stone", "Coalition Relic"]
SANDS = ["Sands of Time"] + COPIERS + [p for p in PAYOFFS if p != "Coalition Relic"]
IRULAN_LINES = ["Mind Over Matter", "Tolarian Kraken", "Palladium Myr"]
EXTRA_LINES = ["Troi, Winging It", "Dire Undercurrents", "Doctor Doom, Unrivaled", "Demonic Consultation"]
TUTORS = ["Demonic Tutor", "Grim Tutor", "Vampiric Tutor", "Imperial Seal", "Enlightened Tutor",
          "Fabricate", "Whir of Invention", "Transmute Artifact", "Reshape", "Tezzeret the Seeker",
          "Perplex", "Muddle the Mixture", "Tribute Mage", "Trophy Mage"]
# mono-black: Strionic, Abstruse and Lithoform are colourless; Gogo is blue
COPIERS_C = ["Strionic Resonator", "Abstruse Archaic", "Lithoform Engine"]
TUTORS_B = ["Demonic Tutor", "Grim Tutor", "Vampiric Tutor", "Imperial Seal", "Beseech the Mirror",
            "Dimir House Guard", "Shred Memory", "Scheming Symmetry", "Wishclaw Talisman",
            "Demonic Consultation (as tutor)"]
TUTORS_U = ["Fabricate", "Whir of Invention", "Transmute Artifact", "Reshape", "Tezzeret the Seeker",
            "Muddle the Mixture", "Tribute Mage", "Drift of Phantasms", "Mystical Tutor", "Merchant Scroll",
            "Spellseeker"]
TUTORS_B14 = TUTORS_B + ["Spoils of the Vault", "Cruel Tutor", "Diabolic Tutor"]
TUTORS_UB = ["Demonic Tutor", "Grim Tutor", "Vampiric Tutor", "Imperial Seal", "Beseech the Mirror",
             "Fabricate", "Whir of Invention", "Transmute Artifact", "Reshape", "Tezzeret the Seeker",
             "Perplex", "Muddle the Mixture", "Tribute Mage", "Dimir House Guard"]
SELF_CORE = ["Sands of Time"] + BACKUP_PAYOFFS
MOXEN = ["Chrome Mox", "Mox Diamond", "Mox Amber", "Lotus Petal"]
RITUALS = ["Dark Ritual", "Cabal Ritual"]
TUTORS_MORE = ["Demonic Consultation (as tutor)", "Mystical Tutor", "Lim-Dûl's Vault", "Clutch of the Undercity",
               "Spellseeker", "Merchant Scroll"]
CANTRIPS = ["Brainstorm", "Ponder", "Preordain", "Gitaxian Probe"]
ZELLIX = LANDS + ROCKS + SELF_CORE + COPIERS + TUTORS_UB
less_lands = lambda deck, n: [c for i, c in enumerate(deck) if not (c == "Land" and i < n)]
SCEPTER = ["Isochron Scepter", "Dramatic Reversal"]
# the proposed build: 31 lands (the storage lands become ordinary lands), the rocks plus the zero-cost
# mana, Thran Turbine and two rituals, Sands with four copiers and the two backups, twenty tutors
# fast mana for the mulligan and the turn-one tutor
FAST_STARTS = {"Sol Ring", "Mana Vault", "Grim Monolith", "Chrome Mox", "Mox Diamond", "Lotus Petal", "Dark Ritual",
               "Ancient Tomb", "Mishra's Workshop", "Mox Opal"}
FAST = (["Land"] * 28 + ["Ancient Tomb", "Mishra's Workshop", "Inventors' Fair"] + ROCKS + MOXEN + ["Thran Turbine"]
        + RITUALS + SELF_CORE + COPIERS + TUTORS_UB + TUTORS_MORE)
# the open slots: Scorched Ruins and two lands (lands measure as well as anything), Springleaf Drum (with
# Zellix), Mox Opal, Savor the Moment, Black Market Connections; the B list swaps BMC and a land for cantrips
OPEN7 = ["Scorched Ruins", "Land", "Land", "Springleaf Drum", "Mox Opal", "Savor the Moment", "Black Market Connections"]
OPEN7B = ["Scorched Ruins", "Land", "Springleaf Drum", "Mox Opal", "Savor the Moment", "Brainstorm", "Ponder"]
OPEN_V3 = ["Scorched Ruins", "Urza's Saga", "Land", "Land", "Springleaf Drum", "Mox Opal", "Savor the Moment"]
without = lambda deck, cut: [c for c in deck if c not in cut]
# the lock4 build as listed (vohar/current.txt), less every Game Changer (Mana Vault, Grim Monolith, Ancient Tomb,
# Mishra's Workshop, Chrome Mox, Mox Diamond, the four black and blue tutors; Force of Will and Fierce Guardianship
# are blanks) and the reserved-list Scorched Ruins: BUDGET_CUT leaves their slots blank, BUDGET fills them with
# cheap artifact tutors, Thran Dynamo and Lotus Field
LOCK4 = less_lands(without(FAST + OPEN_V3, ["Springleaf Drum", "Mox Opal"]), 2) + ["Blue Sun's Zenith"]
GCS = ["Mana Vault", "Grim Monolith", "Ancient Tomb", "Mishra's Workshop", "Chrome Mox", "Mox Diamond",
       "Demonic Tutor", "Vampiric Tutor", "Imperial Seal", "Mystical Tutor"]
BUDGET_CUT = [("Land" if c in ("Ancient Tomb", "Mishra's Workshop") else "Lotus Field" if c == "Scorched Ruins" else c)
              for c in LOCK4 if c not in GCS or c in ("Ancient Tomb", "Mishra's Workshop")]
BUDGET = BUDGET_CUT + ["Transit Mage", "Trinket Mage", "Step Through", "Scour for Scrap", "Thran Dynamo"]
# screening the slots the budget build fills (the four Game Changer tutors and Transmute Artifact, reserved):
# each candidate alone over a base that leaves them blank
SCREEN_BASE = [c for c in BUDGET_CUT if c != "Transmute Artifact"] + ["Hullbreaker Horror", "Ornithopter"]
SCREEN = {"transit": "Transit Mage", "trinket": "Trinket Mage", "step": "Step Through", "scour": "Scour for Scrap",
          "dynamo": "Thran Dynamo", "cruel": "Cruel Tutor", "scheming": "Scheming Symmetry",
          "intent": "Diabolic Intent", "wishclaw": "Wishclaw Talisman", "diabolic": "Diabolic Tutor",
          "jeweled": "Jeweled Lotus", "sculptor": "Etherium Sculptor", "drum": "Springleaf Drum",
          "transmute": "Transmute Artifact", "relic2": "Talisman"}
# the budget list as written (vohar/current.txt, second version): the screen's best five in those slots, Thran
# Dynamo for the four Game Changer rocks, the eleventh slot chosen by FINAL_LAST; protection is blanks as before
FINAL = SCREEN_BASE + ["Scheming Symmetry", "Wishclaw Talisman", "Transit Mage", "Scour for Scrap", "Diabolic Tutor",
                       "Thran Dynamo"]
FINAL_LAST = {"cruel": "Cruel Tutor", "step": "Step Through", "relic2": "Talisman", "blank": None}
BUDGET_GC = {"vault": "Mana Vault", "tomb": "Ancient Tomb", "chrome": "Chrome Mox", "demonic": "Demonic Tutor",
             "vampiric": "Vampiric Tutor", "grim": "Grim Monolith"}
BUDGET_GC_SETS = [("vault",), ("tomb",), ("chrome",), ("demonic",), ("vampiric",), ("vault", "tomb"),
                  ("vault", "tomb", "chrome"), ("vault", "demonic", "vampiric"), ("vault", "tomb", "demonic")]


def with_gcs(deck, gcs):
    """The budget build with these Game Changers back, each in a blank's slot; Ancient Tomb in a land's."""
    deck = list(deck)
    for k in gcs:
        if BUDGET_GC[k] == "Ancient Tomb":
            deck.remove("Land")
        deck.append(BUDGET_GC[k])
    return deck


def final_gcs(gcs):
    """The budget list with these Game Changers back, each in place of the weakest fill (Step Through, Diabolic Tutor,
    Scour for Scrap, in that order); Ancient Tomb in a land's slot. The lock and protection slots stay as they are."""
    deck, weakest = FINAL + ["Step Through"], ["Step Through", "Diabolic Tutor", "Scour for Scrap"]
    for k in gcs:
        deck.remove("Land" if BUDGET_GC[k] == "Ancient Tomb" else weakest.pop(0))
        deck.append(BUDGET_GC[k])
    return deck


# the owner's Anhelo list (examples/anhelo.txt) has Demonic Tutor, Diabolic Intent and Dark Petition. OWNED: the
# budget list with Demonic Tutor for Step Through; then each Game Changer under $200 in place of the next weakest
# fill (OWNED_WEAKEST), Ancient Tomb in a land's
OWNED = [c for c in FINAL] + ["Demonic Tutor"]
OWNED_WEAKEST = ["Diabolic Tutor", "Scour for Scrap", "Thran Dynamo", "Transit Mage", "Wishclaw Talisman"]
OWNED_GC = {"tomb": "Ancient Tomb", "vault": "Mana Vault", "chrome": "Chrome Mox", "seal": "Imperial Seal",
            "vampiric": "Vampiric Tutor", "mystical": "Mystical Tutor", "grim": "Grim Monolith"}
OWNED_SETS = [(), ("tomb",), ("vault",), ("chrome",), ("seal",), ("vampiric",), ("mystical",), ("tomb", "vault"),
              ("tomb", "vampiric"), ("tomb", "vault", "vampiric"), ("tomb", "vault", "chrome"),
              ("tomb", "vault", "seal"), ("tomb", "vault", "vampiric", "chrome"), ("tomb", "vault", "vampiric", "seal"),
              ("tomb", "vault", "vampiric", "mystical"), ("tomb", "vault", "vampiric", "chrome", "seal")]


def owned_gcs(gcs, swap=None):
    deck, weakest = list(OWNED), list(OWNED_WEAKEST)
    if swap:
        deck[deck.index(swap[0])] = swap[1]
        weakest = [swap[1] if c == swap[0] else c for c in weakest]
    for k in gcs:
        deck.remove("Land" if OWNED_GC[k] == "Ancient Tomb" else weakest.pop(0))
        deck.append(OWNED_GC[k])
    return deck


VOHAR_TUTORS = {"transit": "Transit Mage", "scour": "Scour for Scrap", "infiltrator": "Dimir Infiltrator",
                "shred": "Shred Memory", "machinations": "Dimir Machinations", "drift": "Drift of Phantasms",
                "stepthrough": "Step Through", "inventor": "Loyal Inventor", "trinket": "Trinket Mage"}

VARIANTS = {
    "sands": LANDS + ROCKS + SANDS + TUTORS,
    "irulan": LANDS + ROCKS + SANDS + IRULAN_LINES + TUTORS,
    "full": LANDS + ROCKS + SANDS + IRULAN_LINES + EXTRA_LINES + TUTORS,
    "full-no-tutors": LANDS + ROCKS + SANDS + IRULAN_LINES + EXTRA_LINES,
    "irulan-no-tutors": LANDS + ROCKS + SANDS + IRULAN_LINES,
    "irulan-no-fast": [("Land" if c in ("Ancient Tomb", "Mishra's Workshop") else c) for c in LANDS]
                      + [c for c in ROCKS if c not in FASTMANA] + SANDS + IRULAN_LINES + TUTORS,
    "sands+mom": LANDS + ROCKS + SANDS + ["Mind Over Matter"] + TUTORS,
    "sands+kraken": LANDS + ROCKS + SANDS + ["Tolarian Kraken", "Palladium Myr"] + TUTORS,
    "irulan+chain": LANDS + ROCKS + SANDS + IRULAN_LINES + TUTORS + ["Mystical Tutor", "Merchant Scroll"],
    "irulan+cantrips": LANDS + ROCKS + SANDS + IRULAN_LINES + TUTORS + ["Brainstorm", "Ponder", "Preordain"],
    "irulan+both": LANDS + ROCKS + SANDS + IRULAN_LINES + TUTORS + ["Mystical Tutor", "Merchant Scroll",
                                                                     "Brainstorm", "Ponder", "Preordain"],
    "full-no-fast": [("Land" if c in ("Ancient Tomb", "Mishra's Workshop") else c) for c in LANDS]
                    + [c for c in ROCKS if c not in FASTMANA] + SANDS + IRULAN_LINES + EXTRA_LINES + TUTORS,
    "badgey": LANDS + ROCKS + SELF_CORE + COPIERS_C + TUTORS_B,
    "badgey+rings": LANDS + ROCKS + SELF_CORE + COPIERS_C + TUTORS_B + ["Rings of Brighthearth"],
    "badgey-no-tutors": LANDS + ROCKS + SELF_CORE + COPIERS_C,
    "reveka": LANDS + ROCKS + SELF_CORE + COPIERS + TUTORS_U,
    "reveka+power": LANDS + ROCKS + SELF_CORE + COPIERS + TUTORS_U + ["Power Artifact", "Rings of Brighthearth"],
    "merieke": LANDS + ROCKS + SELF_CORE + COPIERS + TUTORS,
    "badgey14": LANDS + ROCKS + SELF_CORE + COPIERS_C + TUTORS_B14,
    "zellix": LANDS + ROCKS + SELF_CORE + COPIERS + TUTORS_UB,
    "zellix+power": LANDS + ROCKS + SELF_CORE + COPIERS + TUTORS_UB + ["Power Artifact"],
    "zellix+rings": LANDS + ROCKS + SELF_CORE + COPIERS + TUTORS_UB + ["Rings of Brighthearth"],
    "zellix-no-tutors": LANDS + ROCKS + SELF_CORE + COPIERS,
    "zellix+moxen": ZELLIX + MOXEN,
    "zellix+rituals": ZELLIX + RITUALS,
    "zellix+tutors": ZELLIX + TUTORS_MORE,
    "zellix+cantrips": ZELLIX + CANTRIPS,
    "zellix+necro": ZELLIX + ["Necropotence"],
    "zellix+haze": ZELLIX + ["Paradox Haze"],
    "zellix-3lands": less_lands(ZELLIX, 3),
    "zellix+all": less_lands(ZELLIX, 3) + MOXEN + RITUALS + TUTORS_MORE + CANTRIPS + ["Necropotence"],
    "zellix+all30": ZELLIX + MOXEN + RITUALS + TUTORS_MORE + CANTRIPS + ["Necropotence"],
    "zellix+all32": ZELLIX + ["Land", "Land"] + MOXEN + RITUALS + TUTORS_MORE + CANTRIPS + ["Necropotence"],
    "zellix+mt": ZELLIX + MOXEN + TUTORS_MORE,
    "zellix+adric": ZELLIX + ["Adric, Mathematical Genius"],
    "zellix+sculptor": ZELLIX + ["Etherium Sculptor"],
    "zellix+scepter": ZELLIX + SCEPTER,
    "zellix-fast": FAST,
    "zellix-fast+cantrips": FAST + CANTRIPS,
    "zellix-fast+sculptor": FAST + ["Etherium Sculptor"],
    "zellix-fast-moxen": without(FAST, MOXEN),
    "zellix-fast-tutors": without(FAST, TUTORS_MORE),
    "zellix-fast-turbine": without(FAST, ["Thran Turbine"]),
    "zellix-fast+scepter": FAST + SCEPTER,
    "zellix-fast+necro": FAST + ["Necropotence"],
    "zellix-fast-rituals": [c for c in FAST if c not in RITUALS],
    "zellix-fast+adric": FAST + ["Adric, Mathematical Genius"],
    "zellix-fast-30lands": less_lands(FAST, 1),
    "irulan+fast": LANDS + ROCKS + SANDS + IRULAN_LINES + TUTORS + MOXEN + RITUALS + TUTORS_MORE
                   + ["Necropotence", "Thran Turbine"],
    "zellix+turbine": ZELLIX + ["Thran Turbine"],
    "zellix-fast+supreme": FAST + ["Scientist Supreme of A.I.M."],
    "zellixns-fast": FAST,
    "zellix-fast+disciple": FAST + ["Disciple of Deceit"],
    "zellix-fast+disciple+drum": FAST + ["Disciple of Deceit", "Springleaf Drum"],
    "zellix-fast+disciple+drum-noattack": FAST + ["Disciple of Deceit", "Springleaf Drum"],
    "zellix-fast+disciple-noattack": FAST + ["Disciple of Deceit"],
    "zellix-fast+bob": FAST + ["Dark Confidant"],
    "zellix-fast+grave": FAST + ["Entomb", "Reanimate", "Animate Dead"],
    "zellix-fast+1land": FAST + ["Land"],
    "zellix-fast+2lands": FAST + ["Land"] * 2,
    "zellix-fast+3lands": FAST + ["Land"] * 3,
    "zellix-fast+creative": FAST + ["Disciple of Deceit", "Springleaf Drum", "Entomb", "Reanimate", "Animate Dead"],
    "zellix-fast-oldpilot": FAST,
    "zellix-fast+savor": FAST + ["Savor the Moment"],
    "zellix-fast+timewarp": FAST + ["Time Warp"],
    "zellix-fast+sieve": FAST + ["Time Sieve"],
    "zellix-fast+isle": FAST + ["Teferi's Isle"],
    "zellix-fast+drum": FAST + ["Springleaf Drum"],
    "zellix-fast+opal": FAST + ["Mox Opal"],
    "zellix-fast+bmc": FAST + ["Black Market Connections"],
    "zellix-fast+ruins": FAST + ["Scorched Ruins"],
    "zellix-fast+power": FAST + ["Power Artifact"],
    "zellix-fast+rings": FAST + ["Rings of Brighthearth"],
    "zellix-fast+power+rings": FAST + ["Power Artifact", "Rings of Brighthearth"],
    "zellix-fast+savor+chase": FAST + ["Savor the Moment"],
    **{f"zellix-fast+{k}": FAST for k in ("ramptutor1", "ramptutor2", "ramptutor3", "rampfirst2", "rampfirst3",
                                            "mull", "mull+ramptutor2", "mull+ramptutor2+rampfirst3")},
    # the seven open slots filled with the best-measured speed cards
    "zellix-open7": FAST + OPEN7,
    "zellix-open7+mull+ramptutor2+rampfirst3": FAST + OPEN7,
    "zellix-open7lands+mull+ramptutor2+rampfirst3": FAST + ["Land"] * 7,
    "zellix-open7b+mull+ramptutor2+rampfirst3": FAST + OPEN7B,
    "zellix-fast+pilot": FAST,
    **{f"zellix-fast-{i}+pilot": [c for c in FAST if c != cut] + ["Blank"]
       for i, cut in enumerate(["Coalition Relic", "Basalt Monolith", "Lithoform Engine", "Mind Stone", "Arcane Signet",
                                "Cabal Ritual", "Mox Amber", "Lim-Dûl's Vault", "Clutch of the Undercity", "Spellseeker",
                                "Merchant Scroll", "Tezzeret the Seeker", "Reshape", "Gogo, Master of Mimicry",
                                "Abstruse Archaic", "Dimir House Guard", "Perplex", "Fabricate", "Tribute Mage",
                                "Beseech the Mirror", "Grim Tutor", "Mystical Tutor"])},
    "zellix-fast+saga+pilot": less_lands(FAST, 1) + ["Urza's Saga"],
    "zellix-fast+caverns+pilot": less_lands(FAST, 1) + ["Gemstone Caverns"],
    "zellix-fast+saga+caverns+pilot": less_lands(FAST, 2) + ["Urza's Saga", "Gemstone Caverns"],
    # the recommended third version: the open slots filled with OPEN_V3, played by the improved pilot
    "zellix-v3+pilot": FAST + OPEN_V3,
    "zellix-v3": FAST + OPEN_V3,
    "zellix-v3+vohar+pilot": FAST + OPEN_V3 + ["Vohar, Vodalian Desecrator"],
    "vohar-v3+pilot": FAST + OPEN_V3 + ["Blue Sun's Zenith"],
    "vohar-v3+pilot+drumcmd": FAST + OPEN_V3 + ["Blue Sun's Zenith"],
    "voharnl-v3+pilot": FAST + OPEN_V3 + ["Blue Sun's Zenith"],
    # Springleaf Drum has nothing to tap while Vohar loots: a land instead
    # Vohar with no finisher: only Walking Ballista and Tezzeret's Simulacrum, cast beforehand, win
    "vohar-v3nz+pilot": FAST + OPEN_V3,
    # one more artifact tutor in place of a lock or protection slot, then the best of them together
    **{f"vohar-v3+pilot+{k}": FAST + OPEN_V3 + ["Blue Sun's Zenith", c] for k, c in VOHAR_TUTORS.items()},
    "vohar-v3+pilot+tutors3": FAST + OPEN_V3 + ["Blue Sun's Zenith", "Transit Mage", "Step Through", "Scour for Scrap"],
    "vohar-v3+pilot+tutors5": FAST + OPEN_V3 + ["Blue Sun's Zenith", "Transit Mage", "Step Through", "Scour for Scrap",
                                                "Dimir Infiltrator", "Shred Memory"],
    "zellix-v3+pilot+tutors3": FAST + OPEN_V3 + ["Transit Mage", "Step Through", "Scour for Scrap"],
    # speed slots turned into lock slots: Springleaf Drum (nothing to tap while Vohar loots), then two lands,
    # then Mox Opal
    "vohar-v3lock1+pilot": without(FAST + OPEN_V3, ["Springleaf Drum"]) + ["Blue Sun's Zenith"],
    "vohar-v3lock3+pilot": less_lands(without(FAST + OPEN_V3, ["Springleaf Drum"]), 2) + ["Blue Sun's Zenith"],
    "vohar-v3lock4+pilot": less_lands(without(FAST + OPEN_V3, ["Springleaf Drum", "Mox Opal"]), 2) + ["Blue Sun's Zenith"],
    # the generic two-card win, for comparison: Consultation becomes a win piece, Thassa's Oracle takes a lock slot
    "vohar-v3+pilot+thoracle": [("Demonic Consultation" if c == "Demonic Consultation (as tutor)" else c)
                                for c in FAST + OPEN_V3] + ["Blue Sun's Zenith", "Thassa's Oracle"],
    "vohar-v3+pilot+copylock": FAST + OPEN_V3 + ["Blue Sun's Zenith"],
    "zellix-v3+pilot+copylock": FAST + OPEN_V3,
    "vohar-v3land+pilot": [("Land" if c == "Springleaf Drum" else c) for c in FAST + OPEN_V3] + ["Blue Sun's Zenith"],
    # the budget build (BUDGET): no Game Changer, no reserved-list card; then with Hullbreaker Horror, and with
    # some of the Game Changers back (BUDGET_GC: +vault, +tomb, +chrome, +demonic, +vampiric)
    "vohar-bud0+pilot": BUDGET_CUT,
    "vohar-bud+pilot": BUDGET,
    "vohar-budhull+pilot": BUDGET + ["Hullbreaker Horror", "Ornithopter"],
    "vohar-budhull1+pilot": BUDGET + ["Hullbreaker Horror"],
    **{f"vohar-scr+pilot+{k}": SCREEN_BASE + [v] for k, v in SCREEN.items()},
    "vohar-scr+pilot": SCREEN_BASE,
    **{"+".join(["vohar-own+pilot", *gcs]): owned_gcs(gcs) for gcs in OWNED_SETS},
    # the speed question: the list with a cheap two-card win in two lock slots, or the generic one for comparison
    "vohar-list+pilot": owned_gcs(("tomb", "vampiric")),
    "vohar-list+pilot+scepter": owned_gcs(("tomb", "vampiric")) + SCEPTER,
    "vohar-list+pilot+thoracle": [("Demonic Consultation" if c == "Demonic Consultation (as tutor)" else c)
                                  for c in owned_gcs(("tomb", "vampiric"))] + ["Thassa's Oracle"],
    "vohar-list+pilot+scepter+thoracle": [("Demonic Consultation" if c == "Demonic Consultation (as tutor)" else c)
                                          for c in owned_gcs(("tomb", "vampiric"))] + ["Thassa's Oracle"] + SCEPTER,
    "vohar-old+pilot+scepter": LOCK4 + SCEPTER,
    "vohar-own+pilot+petition": owned_gcs((), ("Diabolic Tutor", "Dark Petition")),
    "vohar-own+pilot+intent": owned_gcs((), ("Diabolic Tutor", "Diabolic Intent")),
    "vohar-own+pilot+intent4": owned_gcs((), ("Scour for Scrap", "Diabolic Intent")),
    **{f"vohar-final+pilot+{k}": FINAL + ([v] if v else []) for k, v in FINAL_LAST.items()},
    **{f"vohar-final+pilot+{'+'.join(gcs)}": final_gcs(gcs)
       for gcs in BUDGET_GC_SETS + [("vault", "tomb", "grim"), ("demonic", "vampiric")]},
    "vohar-v3lock4hull+pilot": less_lands(without(FAST + OPEN_V3, ["Springleaf Drum", "Mox Opal"]), 2)
                               + ["Blue Sun's Zenith", "Hullbreaker Horror", "Ornithopter"],
    **{f"vohar-bud{h}+pilot+{'+'.join(gcs)}": with_gcs(BUDGET + (["Hullbreaker Horror", "Ornithopter"] if h else []), gcs)
       for h in ("", "hull") for gcs in BUDGET_GC_SETS},
    "zellix-no-fast": [("Land" if c in ("Ancient Tomb", "Mishra's Workshop") else c) for c in LANDS]
                      + [c for c in ROCKS if c not in FASTMANA] + SELF_CORE + COPIERS + TUTORS_UB,
}
# Vohar's sacrifice recasting a tutor from the graveyard (+sac: whenever a piece is missing and no tutor in hand
# finds it; +saclast: only for the line's last missing piece; +sacplan: only if, played out with blank draws to the
# end of next turn, it wins sooner than not sacrificing; +sacplan3: to the end of the turn after)
VARIANTS.update({f"{v}+{k}": VARIANTS[v] for v in ("vohar-list+pilot", "vohar-v3lock4+pilot", "vohar-list+pilot+thoracle")
                 for k in ("sac", "saclast", "sacplan", "sacplan3")})
VARIANT_COMMANDER = {v: v.split("+")[0].split("-")[0] for v in VARIANTS
                     if v.split("+")[0].split("-")[0] in ("badgey", "reveka", "merieke", "zellix", "vohar", "voharnl")}
VARIANT_COMMANDER["badgey14"] = "badgey"
VARIANT_COMMANDER["zellixns-fast"] = "zellixns"


def card(n):
    return CARDS[n]


def cost(n):
    return card(n).get("cost", 0)


def mvlib(n):
    return card(n).get("lib_mv", cost(n))


def is_art(n):
    return card(n)["kind"] == A


def finds(tut, target):
    return {
        "any": True,
        "artifact": is_art(target),
        "artench": card(target)["kind"] in (A, E),
        "mv4": mvlib(target) == 4,
        "mv2": mvlib(target) == 2,
        "mv2art": is_art(target) and mvlib(target) == 2,
        "mv3": mvlib(target) == 3,
        "seeker": target in SEEKER_TARGETS,
        "mv3art": is_art(target) and mvlib(target) == 3,
        "mv45art": is_art(target) and mvlib(target) in (4, 5),
        "mv1art": is_art(target) and mvlib(target) <= 1,
        "wizard": target in WIZARDS,
        "instsorc": target in INSTSORC_TUTORS,
        "blueinstant": target in ("Whir of Invention", "Perplex", "Muddle the Mixture", "Mystical Tutor",
                                  "Clutch of the Undercity", "Lim-Dûl's Vault", "Dramatic Reversal", "Scour for Scrap"),
    }[card(tut)["find"]]


INSTSORC_TUTORS = {"Demonic Tutor", "Grim Tutor", "Vampiric Tutor", "Imperial Seal", "Enlightened Tutor",
                   "Fabricate", "Whir of Invention", "Transmute Artifact", "Reshape", "Perplex", "Muddle the Mixture",
                   "Demonic Consultation", "Demonic Consultation (as tutor)", "Lim-Dûl's Vault",
                   "Clutch of the Undercity", "Merchant Scroll", "Shred Memory", "Diabolic Tutor", "Cruel Tutor",
                   "Scheming Symmetry", "Spoils of the Vault", "Beseech the Mirror", "Dramatic Reversal",
                   "Scour for Scrap", "Dimir Machinations", "Step Through", "Diabolic Intent", "Dark Petition"}
# Vohar's "{2}, Sacrifice Vohar: You may cast target instant or sorcery card from your graveyard this turn" (sorcery
# speed; the spell is then exiled) recasts a tutor whose spell is the search. Not these: transmute and wizardcycling
# search from the hand, and their spell is a counter or a bounce; Consultation and Spoils exile too much to repeat
NOT_RECAST = {"Perplex", "Muddle the Mixture", "Clutch of the Undercity", "Shred Memory", "Dimir Infiltrator",
              "Dimir Machinations", "Dimir House Guard", "Drift of Phantasms", "Step Through",
              "Demonic Consultation (as tutor)", "Spoils of the Vault"}


class Game:
    def __init__(self, rng, deck, sands_first=False, commander="irulan"):
        self.rng, self.lib, self.deckset, self.sands_first = rng, list(deck), set(deck), sands_first
        rng.shuffle(self.lib)
        self.hand, self.lands, self.bf, self.topset = [], [], [], set()
        self.cast_turn, self.cmd, self.sands_since, self.spent = {}, None, None, set()
        self.cmdr, self.dead, self.bg, self.life = COMMANDERS[commander], False, None, 40
        self.mana = self.wmana = 0
        self.naive = False          # True: the old model (no mana or untapped copier needed to start)
        self.imprinted = False      # Dramatic Reversal under Isochron Scepter
        self.gy = []                # your graveyard: Scion's bin, Disciple's discards, Entomb
        self.drummed = None         # the turn Springleaf Drum last tapped Disciple of Deceit
        self.attack = True          # Disciple attacks once it can, so it untaps (and tutors) each turn
        self.hold_rituals = True    # count Dark Ritual, Cabal Ritual and Lotus Petal in hand toward the first copy
        self.savor_chase = False    # once the line is done, tutor for Savor the Moment to go off this round
        self.ramp_tutor = 0         # up to this turn, with no fast mana found, a tutor finds Sol Ring or Mana Vault
        self.ramp_first = 0         # up to this turn, two-mana rocks come before tutors and pieces
        self.mull = "lands"         # "speed": the free mulligan also throws back a hand without fast mana, tutor or Sands
        self.extra = False          # an extra turn follows this one
        self.drum_turn = None       # the turn Springleaf Drum last tapped a creature other than Disciple
        self.drum_cmd = False       # Springleaf Drum taps a looting commander instead of letting him loot
        self.copylock = False       # in a round the loop can't go next upkeep, copiers lock opponents' upkeeps
        self.cphase = {}            # copier -> its parity start after its last lock
        self.locks = []             # (round turn, copier) for each opponent upkeep locked
        self.spare = {}             # turn -> mana left at its end beyond the first copy's, with Sands out
        self.how = None             # "hull" for a game Hullbreaker Horror's loop won
        self.bodies = 0             # creatures a creature tutor left on the battlefield (Diabolic Intent's fodder)
        self.spells_gy = 0          # instants and sorceries in the graveyard (Dark Petition's spell mastery): tutors
                                    # and rituals cast, and blanks discarded (most of the lock and protection are instants)
        self.tax = 0                # command tax: {2} more for each time the commander has left the battlefield
        self.vsac = False           # Vohar's sacrifice recasts a tutor from the graveyard: True, or "last" (only for
                                    # the line's last missing piece)
        self.sacs = 0               # times Vohar was sacrificed this game
        self.horizon = 2            # with vsac "plan": the turns sac_pays plays out
        role = self.cmdr["role"]
        fin = self.cmdr.get("finisher")
        sands_slots = ([["Sands of Time"], ALL_COPIERS] if role == "self" and (fin is None or fin in self.deckset) else
                       [["Sands of Time"], ALL_COPIERS, PAYOFFS + BANK_LANDS] if role == "irulan" else
                       [["Sands of Time"], ALL_COPIERS, BACKUP_PAYOFFS])
        out = {
            "sands": sands_slots,
            "power": [["Power Artifact"], ["Grim Monolith", "Basalt Monolith"],
                      ["Walking Ballista", "Gogo, Master of Mimicry"]],
            "rings": [["Rings of Brighthearth"], ["Basalt Monolith"], ["Walking Ballista", "Gogo, Master of Mimicry"]],
            "scepter": [["Isochron Scepter"], ["Dramatic Reversal"]],
            "mom": [["Mind Over Matter"]],
            "kraken": [["Tolarian Kraken"], ["Palladium Myr"]],
            "troi": [["Troi, Winging It"], ["Dire Undercurrents"]],
            "doom": [["Doctor Doom, Unrivaled"], ["Demonic Consultation"]],
            "thoracle": [["Thassa's Oracle"], ["Demonic Consultation"]],
            "hull": [["Hullbreaker Horror"], list(HULL_GAIN), list(HULL_PIECES), ["Walking Ballista"]],
        }
        self.lines = {k: [[x for x in s if x in self.deckset] for s in v] for k, v in out.items()
                      if all(any(x in self.deckset for x in s) for s in v)}

    def draw(self, n=1):
        for _ in range(n):
            if self.lib:
                c = self.lib.pop()
                self.topset.discard(c)
                self.hand.append(c)

    def mulligan(self):
        self.mulled = False
        for size in (7, 7, 6, 5):
            self.lib += self.hand
            self.hand = []
            self.rng.shuffle(self.lib)
            self.draw(7)
            lands = sum(card(c)["kind"] == L for c in self.hand)
            fast = any(c in FAST_STARTS or card(c)["kind"] == T or c == "Sands of Time" for c in self.hand)
            if self.mull == "speed" and size == 7 and not self.mulled:
                self.mulled = True
                if not fast:
                    continue                       # the free mulligan
            if 2 <= lands <= 5 or size == 5:
                for _ in range(7 - size):
                    pick = next((c for c in self.hand if card(c)["kind"] == B), None) or max(
                        self.hand, key=lambda c: card(c)["kind"] == L)
                    self.hand.remove(pick)
                    self.lib.insert(0, pick)
                return

    def pregame(self):
        """Gemstone Caverns in the opening hand, when you're not the starting player (three games in four)."""
        if "Gemstone Caverns" in self.hand and self.rng.random() < 0.75:
            self.hand.remove("Gemstone Caverns")
            self.lands.append("Gemstone Caverns")
            self.cast_turn["Gemstone Caverns"] = 0
            junk = next((c for c in self.hand if card(c)["kind"] == B), None) or min(self.hand, key=self.worth)
            self.hand.remove(junk)

    def on(self, n, t=None, since=False):
        if n not in self.bf and n not in self.lands:
            return False
        return not since or self.cast_turn.get(n, 99) < t

    def held(self, n):
        if n == "Dramatic Reversal" and self.imprinted:
            return True
        return n in self.bf or n in self.lands or n in self.hand or n in self.topset

    def rock_live(self, c):
        """Does rock c make mana now? Mox Amber needs Zellix out, Mox Opal three artifacts."""
        ex = card(c)
        if ex.get("amber") and self.cmd is None:
            return False
        if ex.get("opal") and sum(is_art(x) for x in self.bf) < 3:
            return False
        return True

    def rock_mana(self):
        return sum(card(c).get("rock", 0) for c in self.bf if self.rock_live(c))

    def isle_mana(self, t):
        """Teferi's Isle enters tapped and phases out in each untap step, so before Sands it makes {U}{U}
        every second turn from the second turn after it was played. Sands freezes it as it was on the turn
        Sands was cast: phased in, it makes {U}{U} every turn; phased out, it is gone."""
        k = self.cast_turn["Teferi's Isle"]
        s = self.sands_since
        if s is not None and s <= k:
            return 2 if t > k else 0
        if s is not None and t > s:
            return 2 if (s - k) % 2 == 0 else 0
        return 2 if t > k and (t - k) % 2 == 0 else 0

    def land_value(self, c, t):
        if card(c).get("isle"):
            return self.isle_mana(t)
        if card(c).get("field") and self.cast_turn.get(c) == t:
            return 0                               # Lotus Field enters tapped
        return card(c).get("mana", 0)

    def land_mana(self, t=99):
        return sum(self.land_value(c, t) for c in self.lands)     # Workshop's mana pays only for artifact spells

    def price(self, c):
        return max(0, cost(c) - 1) if is_art(c) and "Etherium Sculptor" in self.bf else cost(c)

    def payoff_ok(self):
        """A commander that needs a finisher (Vohar) wins only while it is in hand or the library."""
        f = self.cmdr.get("finisher")
        return f is None or f in self.hand or f in self.lib

    def loots(self, t):
        """Does a looter tap to loot this turn? Vohar as commander (unless Springleaf Drum taps him for
        mana instead), or in the 99, from the turn after he's cast."""
        if self.cmdr.get("loot") and self.cmd is not None and self.cmd < t:
            return not (self.drum_cmd and self.on("Springleaf Drum"))
        return self.on("Vohar, Vodalian Desecrator", t, since=True)

    def missing(self, slots):
        miss = [s for s in slots if not any(self.held(x) for x in s)]
        if slots is self.lines.get("hull"):
            held = {x for x in HULL_PIECES if self.held(x)}
            if len(held) == 1 and slots[2] not in miss:     # one piece can't be both halves of the loop
                miss.append([x for x in slots[2] if x not in held])
        return miss

    def hull_ready(self):
        """Hullbreaker's loop has its two pieces, one gaining mana, on the battlefield or in hand, and Walking Ballista."""
        pieces = {x for x in HULL_PIECES if self.on(x) or x in self.hand}
        gain = {x for x in pieces if x != "Mox Amber" or self.cmd is not None} & set(HULL_GAIN)
        return bool(gain) and len(pieces) >= 2 and (self.on("Walking Ballista") or "Walking Ballista" in self.hand)

    def copier_untapped(self, c, u):
        """Is copier c untapped when the Sands trigger goes on the stack in upkeep u?

        Under Sands an unused copier is toggled in each of your upkeeps, so one that sat through an
        upkeep without the loop starts the next one tapped."""
        if self.naive:
            return True
        start = max(self.cast_turn[c], self.sands_since if self.sands_since is not None else u - 1)
        if c in self.cphase:              # used in an opponent's upkeep in round L: tapped at upkeep L + 1
            start = self.cphase[c]
        toggles = max(0, u - 1 - start)
        if self.on("Paradox Haze"):       # two upkeeps a turn: two toggles, so no change
            toggles = 0
        return toggles % 2 == 0

    def since(self, c, u):
        return self.on(c) and self.cast_turn[c] < u

    def held_bonus(self, base):
        """Extra mana for the first copy from cards held in hand, given base mana left untapped: Dark Ritual
        ({B} for {B}{B}{B}) and Cabal Ritual are instants; Lotus Petal is cast at the end of the turn."""
        if not self.hold_rituals:
            return 0
        bonus = 1 if "Lotus Petal" in self.hand else 0
        if "Dark Ritual" in self.hand and base + bonus >= 1:
            bonus += 2
        elif "Cabal Ritual" in self.hand and base + bonus >= 2:
            bonus += 1
        return bonus

    def start_mana(self, u):
        # mana sources left untapped at the end of the last turn (Mana Vault's upkeep untap costs {4}),
        # plus Thran Turbine's {C}{C} and the rituals held for it
        return self.mana + self.held_bonus(self.mana) + (2 if self.since("Thran Turbine", u) else 0)

    def free_start(self, c, u):
        """Scientist Supreme's copy of the Sands trigger untaps a copier Sands left tapped, and the lands."""
        return not self.naive and not self.copier_untapped(c, u) and self.since("Scientist Supreme of A.I.M.", u)

    def ready(self, u, extra=None):
        """Copiers that could start the loop in upkeep u (extra: a copier about to be cast this turn)."""
        out = []
        for c in ALL_COPIERS:
            if c == extra:
                out.append(c)
            elif self.on(c) and (not card(c).get("sick") or self.cast_turn[c] < u) and \
                    self.cast_turn[c] < u and (self.copier_untapped(c, u) or self.free_start(c, u)):
                out.append(c)
        return out

    def reserve(self, u, extra=None):
        if self.naive or self.since("Thran Turbine", u):
            return 0
        need = min((0 if c != extra and self.free_start(c, u) else COPY_COST[c] for c in self.ready(u, extra)),
                   default=2)
        return next(k for k in range(need + 1) if k + self.held_bonus(k) >= need)

    def line_done(self, u, extra=None):
        """Would the Sands line be on the battlefield for upkeep u, counting extra as cast now?"""
        if "sands" not in self.lines:
            return False
        has = lambda x: x == extra or self.on(x)
        if not (has("Sands of Time") and self.ready(u, extra if extra in ALL_COPIERS else None)):
            return False
        for s in self.lines["sands"][2:]:
            if not any(has(x) for x in s):
                return False
        if self.cmdr["role"] == "self":
            return (self.cmd is not None or extra == CMD) and self.payoff_ok() or any(has(x) for x in BACKUP_PAYOFFS)
        return True

    def won_upkeep(self, t):
        if not (self.sands_since is not None and self.sands_since < t):
            return False
        if not any(self.on(c, t, since=True) and c in self.ready(t) and
                   (self.naive or (self.start_mana(t) >= COPY_COST[c] or self.free_start(c, t)) and
                    self.land_mana(t) + self.rock_mana() >= COPY_COST[c] + 1) for c in ALL_COPIERS):
            return False
        if self.on("Tezzeret's Simulacrum", t, since=True) or self.on("Walking Ballista"):
            return True
        if self.cmd is None or self.cmd >= t:
            return False
        if self.cmdr["role"] == "self":
            return self.payoff_ok()
        if self.cmdr["role"] == "irulan":
            return any(self.on(c) for c in ["Coalition Relic", "Psychosis Crawler", "Laboratory Maniac"] + BANK_LANDS)
        return False

    def won_main(self, t):
        mill = not self.cmdr.get("finisher")       # the commander is Zellix, whose mill is the payoff
        loot = self.cmdr.get("loot") and self.cmd is not None and self.cmd < t   # untapped each pass, Vohar draws the library
        if self.imprinted and self.on("Isochron Scepter") and self.rock_mana() >= 3 and self.mana >= 2 and (
                mill and self.cmd is not None and self.cmd < t or loot or self.on("Walking Ballista")
                or "Walking Ballista" in self.hand):
            # Scepter's {2} casts Reversal, which untaps the rocks and Zellix: more mana each pass
            return True
        gogo = "Gogo, Master of Mimicry"
        gogo_mill = mill and self.on(gogo, t, since=True) and self.cmd is not None and self.cmd < t and (
            self.sands_since is None or self.sands_since >= t or self.copier_untapped(gogo, t + 1))
        if self.on("Walking Ballista") or "Walking Ballista" in self.hand or gogo_mill:
            # from a tapped Monolith: Power Artifact needs {2} to start, Rings needs {3} + {2}; then Ballista,
            # or Gogo copying Zellix's mill X times
            if self.on("Power Artifact") and (self.on("Grim Monolith") or self.on("Basalt Monolith")) \
                    and self.mana >= 2:
                return True
            if self.on("Rings of Brighthearth") and self.on("Basalt Monolith") and \
                    self.mana >= (5 if "Basalt Monolith" in self.spent else 2):
                return True
        irulan = self.cmdr["role"] == "irulan" and self.cmd is not None and self.cmd < t
        if irulan and self.on("Mind Over Matter"):
            return True
        if irulan and self.on("Tolarian Kraken") and self.on("Palladium Myr", t, since=True) and self.mana >= 2:
            return True
        if irulan and self.on("Troi, Winging It") and self.on("Dire Undercurrents"):
            return True
        if self.on("Doctor Doom, Unrivaled", t, since=True) and "Demonic Consultation" in self.hand and self.mana >= 1:
            return True
        if "Thassa's Oracle" in self.hand and "Demonic Consultation" in self.hand and self.mana >= 3:
            return True
        if "hull" in self.lines and ("Hullbreaker Horror" in self.hand or self.on("Hullbreaker Horror")) and self.hull_ready() \
                and self.mana >= (0 if self.on("Hullbreaker Horror") else 7) + 2:
            self.how = "hull"                      # {5}{U}{U}, then a spell to start the loop
            return True
        return False

    def pay(self, n, artifact):
        w = min(self.wmana, n) if artifact else 0
        if self.mana + w < n:
            return False
        self.wmana -= w
        self.mana -= n - w
        return True

    def afford(self, n, artifact):
        return self.mana + (self.wmana if artifact else 0) >= n

    def afford_keep(self, n, artifact, keep):
        w = min(self.wmana, n) if artifact else 0
        return self.mana + w >= n and self.mana - (n - w) >= keep

    def keep(self, t, x):
        """Mana to leave untapped if casting x completes the Sands line for the next upkeep."""
        if self.line_done(t + 1, x):
            return self.reserve(t + 1, x if x in ALL_COPIERS else None)
        return 0

    def can(self, x, t):
        if x == "Isochron Scepter" and "Dramatic Reversal" not in self.hand:
            return False
        return self.afford_keep(self.price(x), is_art(x), self.keep(t, x))

    def cmd_cost(self):
        return self.cmdr["cost"] + self.tax

    def cast_cmd(self, t):
        self.pay(self.cmd_cost(), False)
        self.cmd = t
        if "Mox Amber" in self.bf:
            self.mana += 1

    def put(self, c, t):
        self.bf.append(c)
        self.cast_turn[c] = t
        if c == "Isochron Scepter" and "Dramatic Reversal" in self.hand:
            self.hand.remove("Dramatic Reversal")
            self.imprinted = True
        r = card(c).get("rock")
        if r and not self.rock_live(c):
            r = 0
        if r:
            if card(c).get("oneshot"):
                self.spent.add(c)
            self.mana += r
        if c == "Sands of Time" and self.sands_since is None:
            self.sands_since = t

    def cast(self, c, t):
        if c not in self.hand or not self.pay(self.price(c), is_art(c)):
            return False
        self.hand.remove(c)
        self.put(c, t)
        return True

    def recastable(self):
        """Tutors in the graveyard that Vohar's sacrifice could cast again, while he's on the battlefield."""
        if not self.vsac or not self.cmdr.get("loot") or self.cmd is None:
            return []
        return sorted({c for c in self.gy if c in INSTSORC_TUTORS and c not in NOT_RECAST and card(c)["kind"] == T
                       and "find" in card(c)}, key=cost)

    def blind(self):
        """A copy of the game to plan on: its draws are blanks (the pilot doesn't know the library's order), except a
        card a tutor put on top. It doesn't sacrifice Vohar itself."""
        sim = copy.deepcopy(self)
        sim.vsac = False

        def draw(n=1):
            for _ in range(n):
                if sim.lib and sim.lib[-1] in sim.topset:
                    c = sim.lib.pop()
                    sim.topset.discard(c)
                    sim.hand.append(c)
                else:
                    sim.hand.append("Blank (mv 0)")
        sim.draw = draw
        return sim

    def win_turn(self, t, horizon):
        """Play out the rest of turn t and the turns after it, up to turn t + horizon - 1: the turn it wins in, or 99."""
        for _ in range(40):
            if self.won_main(t):
                return t
            if not self.act(t):
                break
        if self.won_main(t):
            return t
        for u in range(t + 1, t + horizon):
            self.extra = False
            if self.turn(u):
                return u
        return 99

    def sac_pays(self, wanted, t):
        """Would sacrificing Vohar now for a tutor in the graveyard win sooner than not, played out to the plan's
        horizon (2: by the end of next turn, which counts the loop set for the next upkeep) with no help from draws?"""
        base, sim = self.blind(), self.blind()
        sim.vsac = True
        if not sim.tutor_for(wanted, t, flash=True):
            return False
        sim.vsac = False
        return sim.win_turn(t, self.horizon) < base.win_turn(t, self.horizon)

    def tutor_for(self, wanted, t, flash=False):
        """Cast a tutor for one of wanted (or for a tutor that finds one). flash: if none in hand can, Vohar's
        sacrifice may cast one from the graveyard, for {2} more."""
        # second-order targets: a tutor in the library that would find a wanted card
        lib_tutors = [c for c in sorted(set(self.lib)) if card(c)["kind"] == T and "find" in card(c)
                      and card(c)["how"] != "grave"
                      and c not in self.topset and any(finds(c, w) for w in wanted if w in self.lib)]
        cands = [(c, False) for c in sorted((c for c in self.hand if card(c)["kind"] == T), key=cost)]
        if flash:
            cands += [(c, True) for c in self.recastable()]
        for tut, from_gy in cands:
            ex = card(tut)
            if ex.get("how") == "grave":
                continue                          # Entomb is played by act(), with a reanimation spell
            if ex.get("how") in ("consult", "spoils") and self.cmdr.get("finisher") in self.lib:
                continue                          # it would likely exile Vohar's finisher
            if ex.get("dig"):
                if self.afford(cost(tut), False):
                    self.pay(cost(tut), False)
                    self.hand.remove(tut)
                    top = self.lib[-ex["dig"]:]
                    hit = next((c for c in reversed(top) if c in wanted), None) or \
                          next((c for c in reversed(top) if c in lib_tutors), None) or top[-1] if top else None
                    if hit:
                        self.lib.remove(hit)
                        self.topset.discard(hit)
                        self.hand.append(hit)
                    return True
                continue
            for target in list(wanted) + lib_tutors:
                if target not in self.lib or target in self.topset or not finds(tut, target):
                    continue
                if ex.get("max_mv") and cost(target) > ex["max_mv"]:
                    continue
                if ex["how"] == "bf" and (card(target).get("no_bf_tutor") or card(target)["kind"] == L):
                    continue
                if ex["how"] in ("bf", "beseech") and target == "Isochron Scepter" and \
                        "Dramatic Reversal" not in self.hand:
                    continue
                n, sac = cost(tut), None
                bargain = None
                if ex["how"] == "beseech" and mvlib(target) <= 4 and card(target)["kind"] != L:
                    fodder = [c for c in self.bf if card(c).get("rock") and c != "Coalition Relic"]
                    if fodder:
                        bargain = min(fodder, key=lambda c: (0 if c in self.spent else card(c)["rock"], -cost(c)))
                if ex.get("sac"):
                    rocks = [c for c in self.bf if card(c).get("rock") and c != "Coalition Relic"]
                    if not rocks:
                        continue
                    sac = min(rocks, key=lambda c: (0 if c in self.spent else card(c)["rock"], -cost(c)))
                    if ex.get("pay_diff"):
                        n += max(0, cost(target) - cost(sac))
                if ex.get("plus_mv"):
                    n += cost(target)
                fodder = None
                if ex.get("sac_creature"):
                    fodder = next((c for c in ("Ornithopter", "Tezzeret's Simulacrum") if c in self.bf),
                                  "body" if self.bodies else "Ornithopter" if "Ornithopter" in self.hand else None)
                    if fodder is None:
                        continue
                if ex.get("improvise"):
                    n = max(3, n - sum(1 for c in self.bf if is_art(c) and not card(c).get("rock")))
                if from_gy:
                    n += 2                                 # Vohar's {2}
                onto_bf = ex["how"] == "bf" or bargain
                if not self.afford_keep(n, False, self.keep(t, target) if onto_bf else 0):
                    continue
                self.pay(n, False)
                if from_gy:
                    # sacrifice Vohar (to the command zone: {2} more to cast him again); the tutor is cast from
                    # the graveyard and then exiled
                    self.gy.remove(tut)
                    self.spells_gy -= 1
                    self.cmd, self.tax, self.sacs = None, self.tax + 2, self.sacs + 1
                else:
                    self.hand.remove(tut)
                if ex.get("mastery") and self.spells_gy >= 2:
                    self.mana += 3
                if not from_gy and tut in INSTSORC_TUTORS:
                    self.spells_gy += 1
                    self.gy.append(tut)
                if ex.get("body"):
                    self.bodies += 1
                if fodder == "body":
                    self.bodies -= 1
                elif fodder in self.bf:
                    self.bf.remove(fodder)
                elif fodder:
                    self.hand.remove(fodder)           # cast for {0}, then sacrificed
                if sac:
                    self.bf.remove(sac)
                if ex["how"] == "spoils":
                    # reveal down to the named card, exiling the rest and losing 1 life for each
                    pos = len(self.lib) - 1 - self.lib.index(target)
                    self.life -= pos
                    if self.life <= 0:
                        self.dead = True
                        return True
                    if pos:
                        gone = self.lib[len(self.lib) - pos:]
                        del self.lib[len(self.lib) - pos:]
                        self.topset -= set(gone)
                    self.lib.remove(target)
                    self.hand.append(target)
                    return True
                if ex["how"] == "consult":
                    # exile the top six, then reveal down to the named card, exiling the rest
                    pos = len(self.lib) - 1 - self.lib.index(target)   # cards above the target
                    if pos < 6:
                        self.lib, self.dead = [], True                 # named card exiled: library gone
                        self.topset.clear()
                        return True
                    gone = self.lib[len(self.lib) - pos:]
                    del self.lib[len(self.lib) - pos:]
                    self.topset -= set(gone)
                    self.lib.remove(target)
                    self.hand.append(target)
                    return True
                self.lib.remove(target)
                if ex["how"] == "beseech":
                    if bargain:
                        self.bf.remove(bargain)
                        self.put(target, t)
                    else:
                        self.hand.append(target)
                elif ex["how"] == "hand":
                    self.hand.append(target)
                elif ex["how"] == "top":
                    self.lib.append(target)
                    self.topset.add(target)
                else:
                    self.put(target, t)
                return True
        if "Inventors' Fair" in self.lands and sum(is_art(c) for c in self.bf) >= 3 and self.afford(5, False):
            for target in wanted:
                if is_art(target) and target in self.lib and target not in self.topset:
                    self.pay(5, False)
                    self.lands.remove("Inventors' Fair")
                    self.lib.remove(target)
                    self.hand.append(target)
                    return True
        return False

    def worth(self, c):
        name, slots, miss = self.best_line()
        if card(c).get("finisher"):
            return 5
        if c in self.topset or any(c in s for s in miss):
            return 4
        k = card(c)["kind"]
        if k == T:
            return 3
        if k == L:
            return 2 if len(self.lands) + sum(card(x)["kind"] == L for x in self.hand) < 5 else 0
        return 1 if card(c).get("rock") else 0

    def sands_needed_now(self):
        return not self.held("Sands of Time")

    def best_line(self):
        best = None
        if self.sands_first and self.sands_since is None and "sands" in self.lines and not any(
                not self.missing(v) for k, v in self.lines.items() if k != "sands"):
            slots = self.lines["sands"]           # unless another line is all in hand or on the battlefield
            return "sands", slots, self.missing(slots)
        for name, slots in self.lines.items():
            miss = self.missing(slots)
            todo = sum(min(cost(x) for x in s) for s in slots if not any(self.on(x) for x in s))
            score = (len(miss), todo)
            if best is None or score < best[0]:
                best = (score, name, slots, miss)
        return best[1:]

    def reanimatable(self, c):
        """Would putting c in the graveyard be as good as drawing it? A creature copier, with a
        reanimation spell in hand, while no copier is ready."""
        return card(c)["kind"] == C and c in ALL_COPIERS and any(card(x)["kind"] == RE for x in self.hand) \
            and not any(self.on(x) for x in ALL_COPIERS)

    def disciple(self):
        """Disciple of Deceit untapped: discard a nonland card, find a wanted card of the same mana value
        (a missing piece, else a tutor that finds one)."""
        name, slots, miss = self.best_line()
        wanted = [x for s in miss for x in s if x in self.lib and x not in self.topset]
        if not wanted:
            return
        lib_tutors = sorted((c for c in set(self.lib) if card(c)["kind"] == T and "find" in card(c)
                             and card(c)["how"] != "grave" and c not in self.topset and any(finds(c, w) for w in wanted)), key=lambda c: (cost(c), c))
        keep = {x for s in slots for x in s} | set(ALL_COPIERS) | set(BACKUP_PAYOFFS) | {
            "Sands of Time", "Disciple of Deceit", "Springleaf Drum"}
        order = {B: 0, A: 1, R: 1, T: 2}
        for target in wanted + lib_tutors:
            fodder = [c for c in self.hand if card(c)["kind"] != L and c not in keep and c != target
                      and mvlib(c) == mvlib(target)]
            if fodder:
                f = min(fodder, key=lambda c: (order.get(card(c)["kind"], 3), c))
                self.hand.remove(f)
                self.gy.append(f)
                self.lib.remove(target)
                self.hand.append(target)
                return

    def necro_dig(self):
        # Necropotence: pay life for cards (they arrive at the end step) until the line is in hand
        name, slots, miss = self.best_line()
        n = 0
        while self.lib and self.life > 20 and n < 15 and self.missing(slots):
            self.life -= 1
            n += 1
            self.draw()

    def turn(self, t):
        if self.won_upkeep(t):
            return True
        necro = self.on("Necropotence")      # skips the draw step
        if not necro and self.cmdr.get("select") and self.bg is not None and self.bg < t and \
                self.cmd is not None and self.cmd < t and len(self.lib) >= 2:
            # Scion of Halaster: look at the top two, bin one, draw the other
            if self.worth(self.lib[-2]) > self.worth(self.lib[-1]):
                self.lib[-1], self.lib[-2] = self.lib[-2], self.lib[-1]
            if self.reanimatable(self.lib[-1]) and not self.reanimatable(self.lib[-2]):
                self.lib[-1], self.lib[-2] = self.lib[-2], self.lib[-1]
            binned = self.lib.pop(-2)
            self.gy.append(binned)
            if binned not in self.lib:
                self.topset.discard(binned)
        if self.on("Dark Confidant") and self.cast_turn["Dark Confidant"] < t and self.lib:
            c = self.lib.pop()
            self.topset.discard(c)
            self.hand.append(c)
            self.life -= mvlib(c) if card(c)["kind"] != L else 0
        if self.on("Disciple of Deceit") and (self.drummed == t - 1 or
                                              self.attack and self.cast_turn["Disciple of Deceit"] <= t - 2):
            self.disciple()
        if not necro:
            self.draw()
        if self.cmdr.get("dig") and self.cmd is not None and self.cmd < t - 1:
            self.draw(self.cmdr["dig"])
        if self.loots(t) and self.lib:
            self.draw()
            name, slots, miss = self.best_line()
            pieces = {x for v in self.lines.values() for sl in v for x in sl} | set(ALL_COPIERS) | {"Sands of Time"}
            junk = min(self.hand, key=lambda c: 4 if c in pieces else self.worth(c))
            self.hand.remove(junk)
            self.gy.append(junk)
            self.spells_gy += card(junk)["kind"] == B or junk in INSTSORC_TUTORS
        if self.sands_since is not None and self.sands_since < t:
            self.spent.clear()
        lands = [c for c in self.hand if card(c)["kind"] == L]
        if lands:
            name, slots, miss = self.best_line()
            def score(c):
                ex = card(c)
                s = ex.get("mana", 0) + ex.get("workshop", 0)
                if ex.get("saga") and t <= 3:
                    s = 1.5                        # the sooner it's down, the sooner chapter III
                if ex.get("isle") and self.sands_since is None:
                    s = -1                         # phases out next turn; wait for Sands if there's another land
                if ex.get("ruins"):
                    s = 4 - 2 if sum(x == "Land" for x in self.lands) >= 2 else -99
                if ex.get("field"):
                    s = 0.5 if sum(x == "Land" for x in self.lands) >= 2 else -99
                if ex.get("bank") and name == "sands" and len(slots) > 2 and c in slots[2] \
                        and not any(self.on(x) for x in slots[2]):
                    s += 10
                if ex.get("fair") and miss:
                    s += 5
                return s
            c = max(lands, key=score)
            if score(c) > -99:
                self.hand.remove(c)
                if card(c).get("ruins") or card(c).get("field"):
                    for _ in range(2):
                        self.lands.remove("Land")
                self.lands.append(c)
                self.cast_turn[c] = t
        self.mana = self.land_mana(t)
        self.wmana = sum(card(c).get("workshop", 0) for c in self.lands)
        if "Urza's Saga" in self.lands and self.cast_turn["Urza's Saga"] == t - 2:
            # chapter III after the draw step; the Saga has already tapped for its {C} and is then sacrificed
            self.lands.remove("Urza's Saga")
            pick = next((c for c in ("Sol Ring", "Mana Vault", "Mox Opal", "Thran Turbine", "Springleaf Drum",
                                     "Mox Amber") if c in self.lib and c not in self.topset), None)
            if pick:
                self.lib.remove(pick)
                self.put(pick, t)
                if self.rock_live(pick) and not card(pick).get("oneshot"):
                    self.mana -= card(pick).get("rock", 0)   # put() counted it, and so does the rock loop below
        if self.on("Black Market Connections") and self.cast_turn["Black Market Connections"] < t:
            self.mana += 1                         # a Treasure for 1 life
            self.life -= 1
            if self.life > 15:
                self.draw()                        # a card for 2 life
                self.life -= 2
        for c in self.bf:
            ex = card(c)
            if not self.rock_live(c):
                continue
            if ex.get("rock"):
                if ex.get("oneshot"):
                    if c in self.spent:
                        continue
                    self.spent.add(c)
                self.mana += ex["rock"]
            if c == "Palladium Myr" and self.cast_turn[c] < t:
                self.mana += 2
        self.drum(t)
        for _ in range(40):
            if self.won_main(t):
                return True
            if not self.act(t):
                break
        if self.won_main(t):
            return True
        if self.on("Necropotence"):
            self.necro_dig()
        if self.sands_since is not None and not self.extra:
            # what the lock could spend without slowing the combo: in opponents' turns (it comes back in
            # your upkeep) or on your own turn for a lock permanent
            self.spare[t] = self.mana - (self.reserve(t + 1) if self.line_done(t + 1) else 0)
        if self.copylock:
            self.lock_round(t)
        return False

    def lock_round(self, t):
        """With Sands out and the loop unable to go next upkeep, each copier that is untapped now copies a
        trigger in an opponent's upkeep (Sands's, which keeps their attackers tapped, or Tangle Wire's,
        which taps that many more of their permanents), paid from mana left over. It is then tapped at
        your next upkeep, and the toggle untaps it, so skipping the lock one round makes it ready."""
        if self.sands_since is None or self.extra or self.line_done(t + 1):
            return
        for c in sorted((c for c in ALL_COPIERS if self.on(c)), key=lambda c: COPY_COST[c]):
            if card(c).get("sick") and self.cast_turn[c] >= t:
                continue                              # a creature cast this turn can't tap yet
            fresh = self.cast_turn[c] == t or self.sands_since == t
            if not fresh and self.copier_untapped(c, t):
                continue                              # Sands tapped it in this upkeep
            if self.mana < COPY_COST[c]:
                continue
            self.mana -= COPY_COST[c]
            self.cphase[c] = t - 1
            self.locks.append((t, c))

    def drum(self, t):
        """Springleaf Drum taps Disciple of Deceit (so it untaps and tutors next turn), else Zellix or another
        creature that isn't a copier (a tapped copier would miss the next upkeep). Returns True if it made mana."""
        if not self.on("Springleaf Drum"):
            return False
        if self.on("Disciple of Deceit"):
            if self.drummed != t:
                self.drummed = t
                self.mana += 1
                return True
            return False
        if self.drum_turn != t and (self.cmd is not None and (not self.cmdr.get("loot") or self.drum_cmd) or any(
                self.on(c) for c in ("Walking Ballista", "Tezzeret's Simulacrum", "Dark Confidant", "Palladium Myr"))):
            self.drum_turn = t
            self.mana += 1
            return True
        return False

    def extra_turn(self, t, finishing):
        """Cast an extra-turn card: to start the loop this round (finishing: the line is done and its first
        copy's mana must stay held), or under Sands as a whole extra turn of mana, a draw and a land drop."""
        if self.extra:
            return False
        keep = self.reserve(t + 1) if finishing else 0
        savor = "Savor the Moment"
        if finishing and self.savor_chase and savor not in self.hand and savor in self.lib and savor not in self.topset:
            # tutor for Savor to start the loop this round
            for tut in sorted((c for c in self.hand if card(c)["kind"] == T and card(c).get("how") == "hand"
                               and "find" in card(c) and finds(c, savor)), key=cost):
                if self.afford_keep(cost(tut) + cost(savor), False, keep):
                    self.pay(cost(tut), False)
                    self.hand.remove(tut)
                    self.lib.remove(savor)
                    self.hand.append(savor)
                    break
        for c in ("Savor the Moment", "Time Warp"):
            if c in self.hand and (self.sands_since is not None or c != "Savor the Moment") and \
                    self.afford_keep(cost(c), False, keep):
                self.pay(cost(c), False)
                self.hand.remove(c)
                self.extra = True
                return True
        if finishing and ("Time Sieve" in self.hand and self.afford_keep(2, True, keep) or self.on("Time Sieve")):
            keepers = {"Sands of Time", "Thran Turbine", "Walking Ballista", "Tezzeret's Simulacrum", "Time Sieve"} | \
                      set(ALL_COPIERS)
            fodder = sorted((c for c in self.bf if is_art(c) and c not in keepers),
                            key=lambda c: (card(c).get("rock", 0) if c not in self.spent else 0, c))[:4]
            if len(fodder) < 4:
                return False
            rest = self.rock_mana() - sum(card(c).get("rock", 0) for c in fodder if self.rock_live(c))
            if self.land_mana(t + 1) + rest < 3:
                return False
            if "Time Sieve" in self.hand:
                self.cast("Time Sieve", t)
            for c in fodder + ["Time Sieve"]:
                self.bf.remove(c)
            self.extra = True
            return True
        return False

    def next_need(self, t, miss):
        """The smallest mana total that would let the pilot take its next step, if more than it has."""
        h, needs = self.hand, []
        if "Sands of Time" in h:
            needs.append(max(0, self.price("Sands of Time") - self.wmana) + self.keep(t, "Sands of Time"))
        for c in ALL_COPIERS:
            if c in h and not self.ready(t + 1):
                needs.append(max(0, self.price(c) - (self.wmana if is_art(c) else 0)) + self.keep(t, c))
        if self.cmd is None:
            needs.append(self.cmd_cost() + self.keep(t, CMD))
        if miss:
            needs += [cost(c) for c in h if card(c)["kind"] == T and card(c).get("how") in ("hand", "top")]
        return min((n for n in needs if n > self.mana), default=None)

    def act(self, t):
        h = self.hand
        if self.drum(t):
            return True
        if "Jeweled Lotus" in h and self.cmd is None and self.mana + 3 >= self.cmd_cost():
            h.remove("Jeweled Lotus")
            self.mana += min(3, self.cmd_cost())   # three mana, only for the commander
            self.cast_cmd(t)
            return True
        for c in ("Sol Ring", "Mana Vault", "Grim Monolith", "Mox Amber", "Mox Opal"):
            if c in h and self.afford(cost(c), True):
                return self.cast(c, t)
        if "Springleaf Drum" in h and self.cmd is not None and (not self.cmdr.get("loot") or self.drum_cmd) \
                and self.afford(1, True):
            return self.cast("Springleaf Drum", t)
        if "Chrome Mox" in h and any(card(c)["kind"] == B for c in h):
            h.remove(next(c for c in h if card(c)["kind"] == B))   # imprint a lock or protection card
            return self.cast("Chrome Mox", t)
        if "Mox Diamond" in h and any(card(c)["kind"] == L for c in h):
            h.remove(next(c for c in h if card(c)["kind"] == L))
            return self.cast("Mox Diamond", t)
        if "Thran Turbine" in h and self.afford(1, True):
            return self.cast("Thran Turbine", t)
        if "Etherium Sculptor" in h and self.sands_since is None and self.afford(2, False):
            return self.cast("Etherium Sculptor", t)
        if self.line_done(t + 1):
            return self.extra_turn(t, True)        # hold the mana for the first copy
        name, slots, miss = self.best_line()
        if t <= self.ramp_first:
            for c in ("Arcane Signet", "Talisman", "Mind Stone"):
                if c in h and self.afford(cost(c), True):
                    return self.cast(c, t)
        if t <= self.ramp_tutor and not any(self.held(c) for c in FAST_STARTS):
            # Sol Ring or Mana Vault now is worth more than Sands found a turn sooner
            want = [c for c in ("Sol Ring", "Mana Vault", "Grim Monolith") if c in self.lib and c not in self.topset]
            if want and self.tutor_for(want, t):
                return True
        if self.sands_first and self.sands_since is None:
            if "Sands of Time" in h and self.can("Sands of Time", t):
                return self.cast("Sands of Time", t)
            if self.sands_needed_now() and self.tutor_for(["Sands of Time"], t):
                return True
        for c in ("Disciple of Deceit", "Springleaf Drum", "Dark Confidant", "Vohar, Vodalian Desecrator"):
            if c in h and (c != "Springleaf Drum" or self.held("Disciple of Deceit")) and self.afford(cost(c), is_art(c)):
                self.cast(c, t)
                self.drum(t)
                return True
        if not any(self.on(x) for x in ALL_COPIERS):
            spells = sorted((x for x in h if card(x)["kind"] == RE), key=cost)
            dead = [x for x in self.gy if card(x)["kind"] == C and x in ALL_COPIERS]
            x = min(dead, key=lambda c: COPY_COST[c]) if dead else None
            if spells and dead and self.afford_keep(cost(spells[0]), False, self.keep(t, x)):
                self.pay(cost(spells[0]), False)
                h.remove(spells[0])
                self.gy.remove(x)
                if card(spells[0]).get("life"):
                    self.life -= cost(x)
                self.put(x, t)
                return True
            if spells and not dead and "Entomb" in h and self.afford(1 + cost(spells[0]), False):
                x = next((c for c in ("Abstruse Archaic", "Gogo, Master of Mimicry", "Adric, Mathematical Genius")
                          if c in self.lib and c not in self.topset), None)
                if x:
                    self.pay(1, False)
                    h.remove("Entomb")
                    self.lib.remove(x)
                    self.gy.append(x)
                    return True
        cc, role = self.cmd_cost(), self.cmdr["role"]
        wants_cmd = role == "self" and name == "sands" or role == "irulan" and name in ("sands", "mom", "kraken", "troi")
        if wants_cmd and self.cmd is None and self.afford_keep(cc, False, self.keep(t, CMD)) and not (
                name == "sands" and "Sands of Time" in h and self.afford(4, True)):
            self.cast_cmd(t)
            return True
        for s in slots:
            if set(s) <= set(ALL_COPIERS) and self.ready(t + 1) or \
                    not set(s) <= set(ALL_COPIERS) and any(self.on(x) for x in s):
                continue
            for x in sorted((x for x in s if x in h and card(x)["kind"] not in (S, L)), key=cost):
                if x == "Power Artifact" and not (self.on("Grim Monolith") or self.on("Basalt Monolith")):
                    continue
                if x == "Hullbreaker Horror":
                    continue                       # held for the turn it wins (won_main)
                if self.can(x, t):
                    return self.cast(x, t)
        if miss:
            wanted = [x for s in miss for x in s]
            if self.tutor_for(wanted, t, flash=self.vsac in (True, "last") and (self.vsac != "last" or len(miss) == 1)):
                return True
            if self.vsac == "plan" and self.recastable() and self.sac_pays(wanted, t):
                return self.tutor_for(wanted, t, flash=True)
        if miss and "Necropotence" in h and self.afford(3, False):
            return self.cast("Necropotence", t)
        if "Paradox Haze" in h and self.sands_since is not None and self.afford(3, False):
            return self.cast("Paradox Haze", t)
        if self.cmd is None and self.afford_keep(cc, False, self.keep(t, CMD)):
            self.cast_cmd(t)
            return True
        bgc = self.cmdr.get("background")
        if bgc and self.bg is None and self.cmd is not None and self.afford(bgc, False):
            self.pay(bgc, False)
            self.bg = t
            return True
        if self.extra_turn(t, False):
            return True
        for c in ("Arcane Signet", "Talisman", "Mind Stone", "Coalition Relic", "Basalt Monolith", "Thran Dynamo", "Palladium Myr",
                  "Scientist Supreme of A.I.M.", "Springleaf Drum", "Black Market Connections"):
            if c in h and self.afford(cost(c), True):
                return self.cast(c, t)
        need = self.next_need(t, miss)
        for c in sorted((c for c in h if card(c)["kind"] == R), key=lambda c: card(c)["ritual"] - cost(c)):
            if need is not None and self.mana >= cost(c) and need <= self.mana - cost(c) + card(c)["ritual"]:
                h.remove(c)
                self.mana += card(c)["ritual"] - cost(c)
                self.spells_gy += 1
                return True
        return False


def why(g, t):
    """What stops the Sands line from going off in upkeep t + 1, for a game not yet won."""
    if g.dead:
        return "library exiled or life gone"
    if g.sands_since is None:
        return "Sands not cast (in hand)" if "Sands of Time" in g.hand else "Sands not found"
    if not any(g.on(c) for c in ALL_COPIERS):
        return "no copier cast (one in hand)" if any(c in g.hand for c in ALL_COPIERS) else "no copier found"
    if not g.ready(t + 1):
        return "copier left tapped by Sands"
    if not g.payoff_ok() and not any(g.on(c) for c in BACKUP_PAYOFFS):
        return "finisher exiled"
    if g.cmd is None:
        return g.cmdr["name"].split(",")[0].split(" +")[0] + " not cast"
    if g.start_mana(t + 1) < min(COPY_COST[c] for c in g.ready(t + 1)):
        return "no mana held for the first copy"
    return "other"


def run(trials, seed, variant, sands_first=False, naive=False, why_turn=None):
    commander = VARIANT_COMMANDER.get(variant, "irulan")
    deck = list(VARIANTS[variant])
    blanks = COMMANDERS[commander].get("library", 99) - len(deck)
    assert blanks >= 0, f"{variant}: {len(deck)} cards for a {COMMANDERS[commander].get('library', 99)}-card library"
    deck += [f"Blank (mv {BLANK_MVS[i % len(BLANK_MVS)]})" for i in range(blanks)]
    rng = random.Random(seed)
    sands_by, win_by, whys, hull_by = Counter(), Counter(), Counter(), Counter()
    window, locked_rounds, lock_count, won_games = Counter(), 0, 0, 0
    spares, sacked = [], 0
    for _ in range(trials):
        g = Game(rng, deck, sands_first, commander)
        g.naive = naive
        g.attack = "noattack" not in variant
        g.hold_rituals = "oldpilot" not in variant
        g.savor_chase = "chase" in variant
        g.drum_cmd = "drumcmd" in variant
        g.copylock = "copylock" in variant
        for k in variant.split("+"):
            if k.startswith("ramptutor"):
                g.ramp_tutor = int(k[-1])
            if k.startswith("rampfirst"):
                g.ramp_first = int(k[-1])
            if k == "mull":
                g.mull = "speed"
            if k == "pilot":
                g.mull, g.ramp_tutor, g.ramp_first = "speed", 2, 3
            if k in ("sac", "saclast"):
                g.vsac = True if k == "sac" else "last"
            if k.startswith("sacplan"):
                g.vsac, g.horizon = "plan", int(k[7:] or 2)
        g.mulligan()
        g.pregame()
        reason, won, rnd, rounds = None, None, 1, {}
        for t in range(1, 40):                     # the counts are by round: an extra turn shares its round
            if g.dead or rnd > 10:
                break
            rounds[t] = rnd
            g.extra = False
            if g.turn(t):
                win_by[rnd] += 1
                hull_by[rnd] += g.how == "hull"
                won = t
                break
            if t == why_turn:
                reason = why(g, t)
            if not g.extra:
                rnd += 1
        sacked += g.sacs > 0
        if reason and won != why_turn + 1:
            whys[reason] += 1
        if g.sands_since is not None:
            sands_by[rounds[g.sands_since]] += 1
        if won and g.sands_since is not None:
            # rounds with Sands out and opponents taking turns before the win: the lock's window
            w = rounds[won] - rounds[g.sands_since]
            window[w] += 1
            won_games += 1
            locked_rounds += len({rounds[t] for t, c in g.locks})
            lock_count += len(g.locks)
            spares += [m for tt, m in g.spare.items() if tt < won]
    cum = lambda c, u: sum(v for k, v in c.items() if k <= u) / trials
    print(f"variant {variant} ({COMMANDERS[commander]['name']}){' (Sands first)' if sands_first else ''}"
          f"{' (old model)' if naive else ''}: {trials} games, seed {seed}, {blanks} blank slots")
    hull = any(hull_by.values())
    print("round  Sands out by end of round  won by round" + ("  (by Hullbreaker)" if hull else ""))
    for t in range(3, 11):
        print(f"{t:>4}   {cum(sands_by, t):>12.0%}             {cum(win_by, t):>6.0%}"
              + (f"        {cum(hull_by, t):>6.0%}" if hull else ""))
    if sacked:
        print(f"Vohar sacrificed to recast a tutor in {sacked / trials:.0%} of games")
    if won_games:
        mean = sum(k * v for k, v in window.items()) / won_games
        dist = ", ".join(f"{k}: {v / won_games:.0%}" for k, v in sorted(window.items()) if k <= 5)
        print(f"lock window in won games (rounds of opponents' turns with Sands out): mean {mean:.1f}; {dist}")
        if spares:
            n = len(spares)
            print(f"mana left over in those rounds: mean {sum(spares) / n:.1f}; "
                  + ", ".join(f"{k}+: {sum(m >= k for m in spares) / n:.0%}" for k in (1, 2, 3, 4)))
        if lock_count:
            print(f"copier locks per won game: {lock_count / won_games:.2f}; rounds with a lock: "
                  f"{locked_rounds / max(1, sum(k * v for k, v in window.items())):.0%} of the window")
    if why_turn:
        print(f"not won by turn {why_turn + 1}: what was missing at the end of turn {why_turn}")
        for k, v in whys.most_common():
            print(f"  {v / trials:>5.1%}  {k}")


if __name__ == "__main__":
    a = sys.argv[1:]
    get = lambda k, d: a[a.index(k) + 1] if k in a else d
    run(int(get("--trials", 20000)), int(get("--seed", 1)), get("--variant", "full"), "--sands-first" in a,
        "--naive" in a, int(get("--why", 0)) or None)
