"""Pair every counter-keyed untap with every repeater (round 9).

For each untap source U (the counter-keyed untaps found by counter_untaps.py) and each repeater R (the
tap copiers and other repeaters from round 8's list), checks from the card data:

  - source:  R's restriction admits U's ability (creature, legendary non-commander, colourless,
             artifact, enchantment, triggered only, activated only)
  - untaps:  U's untapped group includes R (creatures, or any permanent), given a counter on R
  - cost:    R's mana cost per copy, and the mana M the countered permanents must make each pass
             for the loop to gain (M > cost)
  - colours: the pair's combined colour identity

Rows that pass all three checks are loops; the rest print the first check that fails. Activation
limits ("only once each turn"), finite counters and type-changing setups are noted by hand in NOTE.

usage: python3 -I combos/counter-untaps/scripts/pairings.py   (run from the repo root)
"""
import gzip, json

DATA = "data/scryfall/oracle-cards.jsonl.gz"

# untap source: (kind of ability, group it untaps)
UNTAPS = {
    "Xolatoyac, the Smiling Flood": ("triggered", "permanent"),   # end step, any counter
    "The Thirteenth Doctor": ("triggered", "creature"),           # end step, any counter
    "Vigean Graftmage": ("activated", "one creature"),            # {1}{U}, +1/+1 counter, one target
    "Akki Battle Squad": ("triggered", "creature"),               # modified creatures; once each turn
    "Ivorytusk Fortress": ("static", "creature"),                 # other players' untap steps
    "Unity of Purpose": ("spell", "creature"),                    # instant, +1/+1 counters
}

# repeater: (restriction, cost per copy in mana, copies per activation, note)
REPEATERS = {
    "Echo, Perceptive Prodigy": ("creature", 1, 1, ""),
    "Gogo, Master of Mimicry": ("any", 2, 1, "X=1"),
    "Adric, Mathematical Genius": ("any", 3, 1, "{2}{U}"),
    "The Peregrine Dynamo": ("legendary-noncommander", 1, 1, "haste"),
    "Strionic Resonator": ("triggered", 2, 1, ""),
    "Lithoform Engine": ("any", 2, 1, ""),
    "Peter Parker's Camera": ("any", 2, 1, "three film counters: finite"),
    "Mister Fantastic": ("triggered", 4, 2, "{R}{G}{W}{U}"),
    "Weaver of Harmony": ("enchantment", 1, 1, "{G}"),
    "Abstruse Archaic": ("colourless", 1, 1, ""),
    "Tawnos, Urza's Apprentice": ("artifact", 2, 1, "{U}{R}, haste"),
    "Scientist Supreme of A.I.M.": ("artifact", 0, 1, "once each turn"),
    "Kirol, Attentive First-Year": ("triggered", 0, 1, "once each turn"),
    "Verrak, Warped Sengir": ("life-paid", 0, 1, "activated with a life cost only"),
    "Illusionist's Bracers": ("equipped-activated", 0, 1, ""),
    "Rings of Brighthearth": ("activated", 2, 1, "nonmana"),
    "Lwaxana Troi, Charming Guest": ("doubler", 2, 1, "one extra trigger, not a copy on demand"),
    "Roaming Throne": ("doubler", 0, 1, "one extra trigger"),
    "Elite Arcanist": ("instant", 4, 1, "recasts an exiled instant"),
}


def load():
    want = set(UNTAPS) | set(REPEATERS)
    cards = {}
    for line in gzip.open(DATA, "rt"):
        c = json.loads(line)
        n = c["name"]
        if n in want or n.split(" // ")[0] in want:
            cards[n.split(" // ")[0]] = c
    return cards


def colours(c):
    cols = c.get("colors")
    if cols is None and c.get("card_faces"):
        cols = c["card_faces"][0].get("colors", [])
    return cols or []


def admits(restr, ukind, uc):
    tl = uc.get("type_line", "")
    if restr == "any":
        return ukind in ("triggered", "activated"), "not an ability on the stack"
    if restr == "creature":
        return "Creature" in tl and ukind in ("triggered", "activated"), "source isn't a creature"
    if restr == "legendary-noncommander":
        return "Legendary" in tl and ukind in ("triggered", "activated"), "source isn't legendary"
    if restr == "triggered":
        return ukind == "triggered", "not a triggered ability"
    if restr == "activated":
        return ukind == "activated", "not an activated ability"
    if restr == "enchantment":
        return "Enchantment" in tl, "source isn't an enchantment"
    if restr == "artifact":
        return "Artifact" in tl, "source isn't an artifact"
    if restr == "colourless":
        return not colours(uc), "source isn't colourless"
    if restr == "instant":
        return ukind == "spell", "not an instant"
    return False, f"{restr}: doesn't copy this kind of ability"


def untapped(group, rc):
    tl = rc.get("type_line", "")
    if group == "permanent":
        return True, ""
    if group == "creature":
        return "Creature" in tl, "the untap misses a noncreature repeater"
    if group == "one creature":
        return False, "one target: the copy can't untap the repeater and a mana source"
    return False, group


def main():
    cards = load()
    n = ok = 0
    for u, (ukind, group) in UNTAPS.items():
        uc = cards[u]
        for r, (restr, cost, copies, note) in REPEATERS.items():
            rc = cards[r]
            n += 1
            ident = "".join(sorted(set(uc.get("color_identity", [])) | set(rc.get("color_identity", [])), key="WUBRG".index)) or "C"
            good, why = admits(restr, ukind, uc)
            if good and ukind == "static":
                good, why = False, "static: nothing to copy"
            if good:
                good, why = untapped(group, rc)
            if good and ("once each turn" in note or "finite" in note):
                good, why = False, note
            if good and restr == "instant":
                good, why = False, "Elite Arcanist + Dramatic Reversal (listed) untaps more for less"
            if good:
                ok += 1
                need = f"M > {cost * 1}" if copies == 1 else f"{copies}M > {cost}"
                print(f"LOOP  | {u} + {r} | {ident} | {cost} a copy, {copies} a time | gains when {need} | {note}")
            else:
                print(f"no    | {u} + {r} | {ident} | {why}")
    print(f"# {n} pairings, {ok} loops", flush=True)


if __name__ == "__main__":
    main()
