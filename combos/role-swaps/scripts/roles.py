"""Scan for lookalikes of narrow pieces from popular Spellbook combos, role by role.

usage: python3 -I roles.py [ROLE ...] [--since YYYY-MM-DD] [--vcmax N] [--list]

Each role names the known pieces that fill it (from Spellbook's most popular combos of up to three
cards) and a regex over the card's text (own name replaced by ~, reminder text dropped). Prints the
Commander-legal cards that match, with Spellbook variant counts (sb_allcards.py's output), so cards
Spellbook doesn't know in that role stand out. Default: cards first printed since 2024-06-01 with
at most 3 known combos.
"""
import gzip, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data/scryfall/oracle-cards.jsonl.gz"
COUNTS = Path("/private/tmp/claude-501/s/956531501500/scratchpad/sb_allcards.jsonl")

ROLES = {
    # lifegain <-> life loss (Sanguine Bond / Exquisite Blood family)
    "gain->drain": ("Sanguine Bond, Vito, Bloodthirsty Conqueror, Marauding Blight-Priest, Enduring Tenacity",
                    r"whenever you gain life[^.]*(opponent|player)[^.]*loses?", None),
    "drain->gain": ("Exquisite Blood, Bloodthirsty Conqueror",
                    r"whenever (an|each|one or more) opponents? loses? life[^.]*you gain|whenever an opponent loses life", None),
    # draw punishers for Peer into the Abyss
    "draw-punisher": ("Sheoldred the Apocalypse, Underworld Dreams, Psychosis Crawler, Razorkin Needlehead, Nekusar, Bloodletter",
                      r"whenever (an opponent|a player|each opponent) draws? a card[^.]*(loses?|damage)|whenever you draw a card[^.]*each opponent loses", "second card"),
    # mill doublers and half-library mills
    "mill-doubler": ("Bruvac, Fraying Sanity, Riverchurn Monument",
                     r"(mill|put into (a|their) graveyard)[^.]*(twice|double)|if an opponent would mill|that many cards instead", None),
    "mill-half": ("Maddening Cacophony, Traumatize, Cut Your Losses, Jidoor, Fleet Swallower, Terisian Mindbreaker",
                  r"mills? half|half (of )?(their|that player.s|his or her) library|mills? cards equal to|until (they|that player) mills?", None),
    # draw <-> damage (Niv-Mizzet / Curiosity)
    "draw->damage": ("Niv-Mizzet Parun, Niv-Mizzet the Firemind, Psychosis Crawler",
                     r"whenever you draw a card[^.]*(damage|loses? \d+ life)", "second card"),
    "damage->draw": ("Curiosity, Ophidian Eye, Tandem Lookout, Niv-Mizzet Visionary",
                     r"whenever [^.]*deals (noncombat )?damage to an opponent[^.]*draw|whenever a source you control deals noncombat damage[^.]*draw", "combat damage to (a player|an opponent)"),
    # spell-cast bounce (Hullbreaker / Tidespout)
    "cast->bounce": ("Hullbreaker Horror, Tidespout Tyrant",
                     r"whenever you cast a spell[^.]*return target[^.]*(permanent|spell)[^.]*hand", None),
    # untap on noncreature cast (Valley Floodcaller)
    "cast->untap": ("Valley Floodcaller",
                    r"whenever you cast a noncreature spell[^.]*untap|: [^.]*untap[^.]*activate only as you cast", None),
    # copy-and-return instants (Narset's Reversal, Reiterate, Reverberate) and copy doublers
    "copy-spell-return": ("Narset's Reversal, Reiterate (buyback), Return the Favor",
                          r"copy target (instant|sorcery|spell)[^.]*\. (then )?return|return (it|that spell|target spell) to (its owner.s|your) hand[^.]*copy|buyback", None),
    "big-red-ritual": ("Jeska's Will, Mana Geyser, Seething Song",
                       r"add (\{r\}){4,}|add \{r\} for each|add x \{r\}|add (\{r\}|red mana) equal to", None),
    # -1/-1 counter loops (Blowfly Infestation / Nest of Scarabs / Hapatra)
    "minus-counter-death": ("Blowfly Infestation",
                            r"whenever a creature (you control )?with a -1/-1 counter on it dies[^.]*-1/-1 counter", None),
    "minus-counter->token": ("Nest of Scarabs, Hapatra",
                             r"whenever you put one or more -1/-1 counters on[^.]*create|-1/-1 counters? (is|are) put on[^.]*create", None),
    # enrage copy / damage on enter (Polyraptor + Marauding Raptor)
    "enter->damage-it": ("Marauding Raptor, Forerunner of the Empire",
                         r"whenever (another|a) creature (you control )?enters[^.]*deals? \d+ damage to (it|that creature|each creature)", None),
    "damaged->copy": ("Polyraptor",
                      r"(whenever|enrage)[^.]*(is )?dealt damage[^.]*create a token that.s a copy", None),
    # damage redirection (Repercussion, Toralf, Fall of Cair Andros)
    "creature-damage->player": ("Repercussion, Toralf, Fall of Cair Andros",
                                r"whenever a creature is dealt damage[^.]*(controller|player)|excess damage|whenever a creature an opponent controls is dealt (noncombat )?damage", None),
    # lifegain triggers -> +1/+1 counters on target creature (Heliod)
    "gain->counter": ("Heliod Sun-Crowned, The Destined White Mage, Spider-Man Peter Parker",
                      r"whenever you gain life[^.]*\+1/\+1 counter on (target|each|another)", "first time"),
    # counter removed -> damage (Walking Ballista) and lifelink givers
    "counter->ping": ("Walking Ballista, Triskelion",
                      r"remove (a|one|x) \+1/\+1 counters? from[^:]*: [^.]*deals? \d+ damage", None),
    # empty-library win and library exile
    "empty-lib-win": ("Thassa's Oracle, Laboratory Maniac, Jace Wielder of Mysteries",
                      r"(library has no cards|no cards in (your|it)|draw a card while your library|draw from an empty library|would draw a card while)[^.]*win the game|win the game[^.]*library", None),
    "exile-library": ("Demonic Consultation, Tainted Pact",
                      r"exile (all cards from )?your library|exile cards from the top of your library until|exile the top card of your library[^.]*repeat", None),
    # Food Chain and recastable-from-exile creatures
    "exile->mana": ("Food Chain",
                    r"exile a creature you control: add", None),
    "recast-from-exile": ("Eternal Scourge, Misthollow Griffin, Squee the Immortal",
                          r"you may cast ~ from exile|cast this card from exile|you may cast ~ from your graveyard or from exile", None),
    # extra combats from combat damage / attack (Aggravated Assault partners)
    "combat->treasure": ("Old Gnawbone, Ancient Copper Dragon, Cavern-Hoard Dragon",
                         r"deals combat damage to a player[^.]*create (that many|x|a number of|\w+) treasure", None),
    "untap-and-combat": ("Aggravated Assault, Hellkite Charger, Savage Ventmaw partners",
                         r"untap all creatures you control[^.]*additional combat|additional combat phase", "first combat|only once each turn"),
    # Kiki-Jiki / Splinter Twin and ETB untappers
    "token-copy-haste": ("Kiki-Jiki, The Jolly Balloon Man, Orthion",
                         r"create a token that.s a copy of (another )?target[^.]*creature[^.]*haste", None),
    "etb-untap": ("Zealous Conscripts, Pestermite, Village Bell-Ringer",
                  r"when ~ enters, untap (target|all|up to)|when ~ enters[^.]*gain control of target permanent[^.]*untap", None),
    # creature-tapping untap engines (High Alert / Axebane)
    "toughness-mana": ("Axebane Guardian, Arbor Adherent",
                       r"add x mana[^.]*(toughness|defender|number of creatures)", None),
    # enchantment / token copy engines (Ondu Spiritdancer / Secret Arcade)
    "enchantment-etb-copy": ("Ondu Spiritdancer",
                             r"whenever (an|another) enchantment (you control )?enters[^.]*create a token that.s a copy", None),
    # cast-from-hand discount on Approach
    "approach-like": ("Approach of the Second Sun", r"seventh from the top|if this spell was cast from your hand and you.ve cast another", None),
    # damage reflectors (Stuffy Doll, Pariah's Shield)
    "damage->damage": ("Stuffy Doll, Boros Reckoner, Jumbo Cactuar",
                       r"whenever ~ is dealt damage, it deals that much damage", None),
    # Mindcrank: opponent life loss -> mill
    "lifeloss->mill": ("Mindcrank", r"whenever an opponent loses life[^.]*mills?", None),
    "mill->lifeloss": ("Bloodchief Ascension, Syr Konrad",
                       r"whenever a card is put into an opponent.s graveyard from anywhere[^.]*loses|whenever (one or more )?cards? (leaves?|is put into) [^.]*graveyard[^.]*(loses?|damage)", None),
    "death->untap-pinger": ("Goblin Sharpshooter", r"whenever a creature dies, untap ~|whenever another creature dies, untap", None),
    "enter->damage-power": ("Terror of the Peaks, Miirym partners",
                            r"whenever (another|a) creature (you control )?enters[^.]*deals damage equal to its power", None),
    "pestilence": ("Pyrohemia, Pestilence", r"\{[^}]+\}: ~ deals \d+ damage to each creature and each player", None),
    "damage-boost": ("Ojer Axonil, Torbran, Fiery Emancipation",
                     r"if a (red )?source you control would deal (noncombat )?damage[^.]*(instead|plus|twice|triple)|deals damage equal to ~.s power instead", None),
    "dragon-enter-damage": ("Dragon Tempest", r"whenever a dragon (you control )?enters[^.]*deals? (x|\d+) damage", None),
    "undying-persist-grant": ("Mikaeus the Unhallowed, Rhythm of the Wild (riot)",
                              r"(have|has|gain|gains) (undying|persist)|other non-human creatures you control[^.]*undying", None),
    "plus-counter-on-enter": ("Metallic Mimic, The Great Henge, Rhythm of the Wild, Grumgully",
                              r"(creatures?|each other [^.]*creature) you control enters? with an additional \+1/\+1 counter|enters with an additional \+1/\+1 counter", None),
    "creature-enter->counter": ("Ivy Lane Denizen", r"whenever another [^.]*creature (you control )?enters, put a \+1/\+1 counter on target", None),
    "counter->token": ("Scurry Oak", r"whenever one or more \+1/\+1 counters are put on ~[^.]*create", None),
    "etb-untap-all": ("Village Bell-Ringer, Combat Celebrant (exert)", r"when ~ enters, untap all|untap all other creatures you control", None),
    "attack-pay-combat": ("Hellkite Charger, Savage Ventmaw", r"whenever ~ attacks, you may pay[^.]*untap all attacking creatures", None),
    "double-lifeloss": ("Bloodletter of Aclazotz", r"would lose life[^.]*(twice|double)", None),
    "half-life": ("Unstoppable Slasher", r"loses? half (their|his or her|that player.s) life", None),
    "treasure-win": ("Revel in Riches", r"(ten|10) or more treasures|win the game[^.]*treasure", None),
    "damage-reflect": ("Stuffy Doll, Boros Reckoner", r"whenever ~ is dealt damage, (it|~) deals that much damage", None),
    "nonlegendary-copy-on-death": ("Ratadrabik", r"whenever (another )?(nontoken )?legendary creature[^.]*dies[^.]*create a token that.s a copy", None),
    "dragon-copy": ("Miirym", r"whenever another nontoken [^.]*enters[^.]*create a token that.s a copy of it", None),
    "goblin-sac-mana": ("Skirk Prospector", r"sacrifice an? (goblin|elf|squirrel|zombie|cat|rat|soldier|human|wizard)[^:]*: add", None),
    "tribal-tap-mana": ("Priest of Titania, Elvish Archdruid, Wirewood Channeler",
                        r"\{t\}: add (\{[wubrg]\}|one mana of any color) for each [a-z]+ (you control|on the battlefield)", None),
    "commit-crime-return": ("Forsaken Miner", r"return ~ from your graveyard to the battlefield", None),
    "spell-cast-blink-self": ("Displacer Kitten (generic)", r"whenever you cast a noncreature spell, (you may )?exile", None),
    "draw->counter": ("Lyla Holographic Assistant, Wizard Class", r"whenever you draw a card, put a \+1/\+1 counter on target", None),
    "counter->draw": ("Fathom Mage, Pensive Professor",
                      r"whenever (a|one or more) \+1/\+1 counters? (is|are) put on ~[^.]*draw", None),
    "gain->draw": ("Drogskol Reaver", r"whenever you gain life, (you may )?draw a card", "first time|once each turn"),
    "draw->gain-or-drain": ("Queza, Starving Revenant", r"whenever you draw a card[^.]*(you gain|gain \d+ life|each opponent loses)", "second card"),
    "damage-doubler": ("Twinflame Tyrant, Fiendish Duo, Fiery Emancipation",
                       r"would deal damage to an opponent[^.]*(twice|double)|deals? double that damage|it deals twice that much", None),
    "damage-prevent-redirect": ("Phyrexian Vindicator", r"if damage would be dealt to ~, prevent that damage[^.]*deals that much damage", None),
    "guilty-conscience": ("Guilty Conscience", r"whenever enchanted creature deals damage, [^.]*deals that much damage to that creature", None),
    "end-step-loss": ("Wound Reflection", r"each opponent loses life equal to the (amount of )?life (they|that player) lost this turn", None),
    "token-on-death-any": ("Plague of Vermin partners (Ayara, Mirkwood Bats)",
                           r"whenever (a|another) [^.]*token[^.]*(enters|leaves|dies)[^.]*each opponent loses", None),
    "coin-flip-win": ("Frenetic Efreet, Okaun, Tavern Scoundrel", r"whenever you win a coin flip", None),
    "upkeep-copy-tokens": ("Mechanized Production", r"create a token that.s a copy of enchanted artifact", None),
    "persist-counter-adder": ("Murderous Redcap partners (Celes, Gev, Metallic Mimic, First Day of Class)",
                              r"(put|puts) a \+1/\+1 counter on (each|that|it)[^.]*(enters|whenever another creature)|whenever (another )?creature you control enters[^.]*\+1/\+1 counter on it", None),
}



def text(c):
    fs = c.get("card_faces") or [c]
    t = " // ".join(f.get("oracle_text", "") for f in fs)
    t = re.sub(r"\([^)]*\)", "", t)
    for n in sorted({c["name"], *c["name"].split(" // "), c["name"].split(",")[0]}, key=len, reverse=True):
        if len(n) > 2:
            t = t.replace(n, "~")
    t = re.sub(r"\bthis (creature|artifact|enchantment|permanent|land|card|vehicle|spacecraft|equipment|aura|saga|class|room)\b",
               "~", t, flags=re.I)
    return t


def arg(name, default, cast=str):
    if name in sys.argv:
        return cast(sys.argv[sys.argv.index(name) + 1])
    return default


def main():
    since = arg("--since", "2024-06-01")
    vcmax = arg("--vcmax", 3, int)
    if "--list" in sys.argv:
        for k, (ex, rx, neg) in ROLES.items():
            print(f"{k}: {ex}")
        return
    want = [a for a in sys.argv[1:] if a in ROLES] or list(ROLES)
    vc = {}
    if COUNTS.exists():
        for line in COUNTS.open():
            d = json.loads(line)
            vc[d["name"]] = d["variantCount"]
    cards = []
    for line in gzip.open(DATA, "rt"):
        c = json.loads(line)
        if c.get("legalities", {}).get("commander") != "legal":
            continue
        if c.get("layout") in ("token", "art_series", "emblem", "double_faced_token"):
            continue
        c["_t"] = text(c)
        c["_vc"] = vc.get(c["name"], 0)
        cards.append(c)
    for role in want:
        ex, rx, neg = ROLES[role]
        pat = re.compile(rx, re.I | re.S)
        npat = re.compile(neg, re.I | re.S) if neg else None
        hits = [c for c in cards if pat.search(c["_t"]) and not (npat and npat.search(c["_t"]))]
        new = [c for c in hits if c.get("released_at", "") >= since and not c.get("reprint") and c["_vc"] <= vcmax]
        known = sorted(hits, key=lambda c: -c["_vc"])[:6]
        print(f"\n## {role}  (known: {ex}; {len(hits)} match in all, {len(new)} new with <= {vcmax} combos)")
        print("   top matches by combos: " + "; ".join(f"{c['name']} {c['_vc']}" for c in known))
        for c in sorted(new, key=lambda c: c.get("edhrec_rank") or 99999):
            m = pat.search(c["_t"])
            s = c["_t"][max(0, m.start() - 120):m.end() + 140].replace("\n", " / ")
            price = (c.get("prices") or {}).get("usd")
            gc = " GC" if c.get("game_changer") else ""
            print(f"   - {c['name']} [{''.join(c.get('color_identity', []))} {c.get('mana_cost', '')} "
                  f"{c.get('released_at', '')[:7]} vc={c['_vc']} ${price}{gc}] {c.get('type_line', '')} :: {s}")


if __name__ == "__main__":
    main()
