"""Cards whose text does a Spellbook feature's job but which don't carry the feature tag.

usage: python3 -I untagged.py [--feature REGEX] [--full] [--recall] [--max-vc N] [--summary]

For each feature in FEATURES (feature name -> text regex, optional type-line regex, optional
negative regex), runs the regex over every Commander-legal card's normalized oracle text (own name
-> ~, reminder text dropped, faces joined by " // "). Matches are split into carriers (the card's
Spellbook features include the feature; from role-swaps' sb_allcards.jsonl) and untagged cards.
Cards absent from sb_allcards.jsonl have 0 combos and their features are unknown; they print as
vc=0? and must be checked with `sb.py c "Name"` before calling them untagged.
--recall prints the carriers the regex misses (to tune the pattern).
"""
import gzip, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data/scryfall/oracle-cards.jsonl.gz"
S = Path("/private/tmp/claude-501/s/956531501500/scratchpad")

M = r"(?:\{[0-9WUBRGCXS/]+\})+"           # a mana cost
ANY = r"[^.]*"                              # within one sentence
FEATURES = {
    # --- untap jobs ---
    'Permanent with "Pay Mana: Untap a creature"':
        (rf"{M}(?:, [^:\"]{{0,60}})?: untap (?:enchanted|equipped|target|another target|up to one target|it|this creature|~)(?![a-z])"
         rf"|has \"{M}(?:, [^:\"]{{0,40}})?: untap (?:this creature|~)", None, None),
    'Creature with "Pay Mana: Untap this creature"':
        (rf"(?:^|\n|\")\s*{M}(?:, [^:\"]{{0,40}})?: untap (?:~|this creature|it)(?![a-z])", r"Creature", None),
    'Creature with "{T}: Untap a permanent"':
        (rf"\{{T\}}[^:\n]{{0,60}}: untap (?:another |up to (?:one|two|three) (?:other )?|two (?:other )?|each )?(?:target|other target)",
         r"Creature", None),
    'Creature with ETB: "Untap another creature"':
        (rf"when(?:ever)? ~ (?:enters|is turned face up)[^.]*untap (?:another |up to \w+ (?:other )?|two |each |all )?(?:other )?(?:target )?(?:creature|permanent|artifact|nonland)",
         None, None),
    'Permanent with "When a permanent LTB, untap a permanent"':
        (rf"whenever (?:a|an|another|one or more)[^.]*(?:dies|leaves the battlefield|put into (?:a|your) graveyard from the battlefield)[^.]*untap",
         None, None),
    'Permanent with "Whenever a permanent enters, untap this / another permanent"':
        (rf"whenever (?:a|an|another|one or more)[^.]*enters[^.]*untap", None, None),
    'Permanent with "Whenever you cast a spell, untap this permanent"':
        (rf"whenever you cast[^.]*spell[^.]*untap", None, None),
    'Creature with Attack/Combat Damage Trigger: Untap permanent(s)':
        (rf"whenever ~ (?:attacks|deals combat damage)[^.]*untap (?!~)", None, None),
    'Creature with "Remove a -1/-1 counter from this creature: Untap it"':
        (rf"(?:put|remove) (?:a|one|\w+) -1/-1 counters? (?:on|from) ~[^:]*: untap ~|-1/-1 counter[^:]{{0,40}}: untap", None, None),
    'Creature with Inspired/Untap Ability':
        (rf"whenever ~ becomes untapped", None, None),
    'Creature with Notable Tap Trigger':
        (rf"whenever ~ becomes tapped", None, None),
    # --- combat ---
    'Card That Allows Paying Mana for Combat Phases':
        (rf"{M}[^:\n]{{0,40}}:[^\n]*additional combat phase|pay {M}[^.]*\. if you do[^.]*additional combat phase", None, None),
    'Creatures that Give Additional Combat Phases When Attacking':
        (rf"whenever ~ (?:attacks|deals combat damage)[^\n]*additional combat phase|exert[^\n]*additional combat phase", None, None),
    # --- life ---
    'Permanent with "Whenever an opponent loses life, gain life"':
        (rf"whenever (?:an opponent|a player|one or more opponents|each opponent) loses? life[^.]*you gain", None, None),
    'Permanent with "Whenever you gain life, an opponent loses life"':
        (rf"whenever you gain life[^.]*(?:opponent|that player|target player|each player)[^.]*loses?", None, None),
    'Permanent with "Whenever you draw a card, gain life"':
        (rf"whenever you draw a card[^.]*you gain", None, None),
    'Permanent with "Whenever you gain life, draw card(s)"':
        (rf"whenever you gain life[^.]*draw", None, None),
    'Doubler - Lifeloss':
        (rf"(?:would lose life|loses life)[^.]*(?:twice that much|double)|lose twice that much life", None, None),
    # --- draw / damage ---
    'Effect with "Whenever you draw a card, this deals damage"':
        (rf"whenever you draw a card[^.]*deals? (?:\w+ )?damage", None, None),
    'Permanent that causes you to draw a card when a creature deals damage':
        (rf"whenever (?:a|an|enchanted|equipped|another|target)?[^.]*creature[^.]*deals (?:combat )?damage[^.]*(?:you )?(?:may )?draw (?:a|that many) card",
         None, None),
    'Permanent with "Whenever an opponent draws a card, deal damage"':
        (rf"whenever (?:an opponent|a player|each opponent) draws (?:a|their \w+) card[^.]*(?:damage|loses? \w+ life)", None, None),
    'Creature with "When dealt damage, deal damage"':
        (rf"whenever ~ is dealt (?:combat )?damage[^.]*deals", None, None),
    'Permanent with "whenever you discard a card deal damage"':
        (rf"whenever you discard[^.]*(?:damage|loses? \w+ life)", None, None),
    # --- recursion / bodies ---
    'Creature That Returns Itself to Battlefield from GY':
        (rf"return ~ from your graveyard to the battlefield|cast ~ from your graveyard|~ from your graveyard onto the battlefield", r"Creature", None),
    'Creature with ETB: "Blink a creature"':
        (rf"when(?:ever)? ~ enters[^.]*exile[^.]*(?:target|other)[^.]*(?:creature|permanent|artifact)[^.]*(?:\. )?(?:then )?return (?:it|that card|them|those cards|the exiled card)",
         None, r"next end step|beginning of the next"),
    'Creature with ETB: Copy Spell':
        (rf"when(?:ever)? ~ enters[^.]*copy (?:target|up to \w+ target|each)[^.]*spell", None, None),
    'Instant/Sorcery That Creates One or More Copies of a Creature':
        (rf"create (?:a|one|two|\w+) tokens? that(?:'s| are) (?:a )?cop(?:y|ies) of (?:target|another target|up to one target|that) (?:creature|permanent|nonland|artifact or creature)",
         r"Instant|Sorcery", None),
    'Creature with ETB: "Return a permanent to hand" (Self-Bounce)':
        (rf"when ~ enters[^.]*return (?:a|an|another|target|up to one target)[^.]*(?:creature|permanent|land|artifact|enchantment)[^.]*you control[^.]*to (?:its owner's|your) hand",
         r"Creature", None),
    'Persist Creature':
        (rf"if it had no -1/-1 counters on it, return it", None, None),
    'Creature with ETB: Return card from graveyard to battlefield':
        (rf"when ~ enters[^.]*return[^.]*from your graveyard to the battlefield", r"Creature", None),
    # --- counters & tokens ---
    'Permanent Making Creature Tokens From Counter Placement or Removal':
        (rf"whenever (?:one or more |a |an )?[^.]*counters? (?:are|is) (?:put|placed|removed)[^.]*create", None, None),
    'Gives +1/+1 counter(s) to Creature upon ETB':
        (rf"whenever (?:a|an|another|one or more)[^.]*creatures?[^.]*enters?[^.]*put (?:a|\w+) \+1/\+1 counters? on (?:target|each|that|it|another)",
         None, None),
    'Creatures with "Remove a +1/+1 counter: Deal damage"':
        (rf"remove (?:a|\w+) \+1/\+1 counters? from ~[^:]*:[^.]*damage", None, None),
    'Permanent with "Remove a counter: Add mana"':
        (rf"remove (?:a|\w+) [^:]*counters? from ~[^:]*: add", None, None),
    'Creature with "{T}: Put a +1/+1 counter on this creature"':
        (rf"\{{T\}}[^:]*: put (?:a|\w+) \+1/\+1 counters? on (?:~|this creature)", None, None),
    'Permanent with "When you cast a spell, create a token"':
        (rf"whenever you cast [^.]*spell[^.]*create", None, None),
    'Permanent with "Whenever a nontoken creature ETB/cast, create a creature token"':
        (rf"whenever (?:a|another) nontoken creature[^.]*(?:enters|cast)[^.]*create", None, None),
    'Permanent with "Whenever an enchantment enters, create a creature token"':
        (rf"whenever (?:an|another) enchantment[^.]*enters[^.]*create", None, None),
    # --- mana ---
    'Creature That Taps for 2+ Mana':
        (rf"\{{T\}}: add (?:\{{[^}}]+\}}){{2,}}|\{{T\}}: add (?:\w+ )?mana equal to|\{{T\}}: add (?:two|three|x) mana|\{{T\}}: add an amount of",
         r"Creature", None),
    'Permanent with "Whenever you tap a creature for mana, add 1+ mana"':
        (rf"whenever (?:you tap )?(?:a|an) [^.]*creature[^.]*(?:for mana|tapped for mana)[^.]*add", None, None),
    'Creature that is Mana Neutral on ETB':
        (rf"when ~ enters[^.]*add (?:\{{|\w+ mana)", r"Creature", None),
    'Card with "When a creature ETB, add mana"':
        (rf"whenever (?:a|an|another)[^.]*creature[^.]*enters[^.]*add (?:\{{|\w+ mana|one mana)", None, None),
    # --- spells ---
    'Instant with "Copy Instant/Sorcery"':
        (rf"copy target (?:instant or sorcery|instant|sorcery) spell", r"Instant", None),
    'Instant/Sorcery that has Mana-Only Buyback Cost':
        (rf"buyback {M}", r"Instant|Sorcery", None),
    'Permanent with "Whenever you cast a spell, gain life"':
        (rf"whenever you cast[^.]*spell[^.]*gain (?:\w+ )?life", None, None),
    # --- misc high-popularity niches ---
    'Cards That Win the Game with an Empty Library':
        (rf"(?:library has no cards|no cards in (?:your|their) library|library is empty)[^.]*win the game", None, None),
    'Permanent with "Pay Mana: Deal damage to each creature and player"':
        (rf"{M}[^:]*: ~ deals \w+ damage to each creature and each player", None, None),
    'Card with "All damage dealt to you is dealt to a creature instead"':
        (rf"damage that would be dealt to you[^.]*(?:is dealt to|instead)", None, None),
    'Permanent with "Whenever a permanent ETB, draw a card"':
        (rf"whenever (?:a|an|another|one or more)[^.]*enters[^.]*draw a card", None, None),
    'Effect with "Whenever a creature you control dies, draw a card"':
        (rf"whenever (?:a|another) (?:nontoken )?creature you control dies[^.]*draw", None, None),
    'Permanent with "{T}: Create a token"':
        (rf"\{{T\}}: create", None, None),
    'Permanent with "Pay Mana: Create a token"':
        (rf"(?:^|\n){M}: create", None, None),
    'Card with "Pay Mana: Return a permanent from BF to hand"':
        (rf"(?:^|\n){M}[^:]*: return (?:target|another target)[^.]*(?:permanent|creature|artifact)[^.]*to its owner's hand", None, None),
    # --- added in pass 2 ---
    'Creature with ETB: "Blink a creature" (broad)':
        (rf"when(?:ever)? ~ (?:enters|is turned face up)[^\n]*exile (?:up to one )?(?:another|other|target)[^\n]*(?:creature|permanent|artifact)[^\n]*return (?:it|that card|them|those cards|the exiled card)",
         None, r"next end step|beginning of the next|until ~ leaves"),
    'Permanent with "Pay Mana: Blink a creature"':
        (rf"{M}[^:\n]*: exile (?:another |up to one )?(?:other )?target[^\n]*(?:creature|permanent)[^\n]*return (?:it|that card)",
         None, r"next end step|beginning of the next|until ~ leaves"),
    'Creature with ETB: Copy Spell (broad)':
        (rf"when(?:ever)? ~ enters[^\n]*copy[^\n]*spell", r"Creature", None),
    'Card with Magecraft/Cast Ability':
        (rf"whenever you cast[^.]*spell[^.]*add (?:\{{|one|two|three|x|\w+ mana)", None, None),
    'Permanent with "Remove a counter: Add mana" (broad)':
        (rf"remove [^:\n]*counters? from[^:\n]*: add", None, None),
    'Permanent with "pay mana, remove a +1/+1 counter from itself to create a token"':
        (rf"{M}[^:\n]*remove (?:a|\w+) \+1/\+1 counters? from ~[^:\n]*: [^\n]*create", None, None),
    'Creature with ETB: "Return card from GY to hand"':
        (rf"when ~ enters[^.]*return (?:up to one )?target[^.]*card from your graveyard to your hand", r"Creature", None),
    'Creature with "When this dies, return an instant or sorcery from graveyard to hand"':
        (rf"when ~ dies[^.]*return[^.]*(?:instant|sorcery)[^.]*to your hand", None, None),
    'Card that can Bounce Permanent(s) Once Per Turn':
        (rf"{M}[^:\n]*: return (?:another )?target[^.]*you control to its owner's hand", None, None),
    'Gain life on Creature Death (Blood Artist)':
        (rf"whenever (?:a|an|another|one or more)[^.]*creatures?[^.]*(?:dies|die)[^.]*(?:each opponent loses|target (?:player|opponent) loses|deals \w+ damage to each opponent)",
         None, None),
    'Artifact that Taps to Add Multiple Mana (Mana Rock)':
        (rf"(?:^|\n)\{{T\}}(?:, [^:\n]{{0,40}})?: add (?:\{{[^}}]+\}}){{2,}}|(?:^|\n)\{{T\}}(?:, [^:\n]{{0,40}})?: add (?:two|three|x|\w+ mana equal)", r"Artifact", r"Spend this mana only"),
    'Land that Taps to Add Multiple Mana':
        (rf"(?:^|\n)\{{T\}}: add (?:\{{[^}}]+\}}){{2,}}|(?:^|\n)\{{T\}}: add (?:two|three|x)", r"Land", r"Spend this mana only"),
    'Creature that taps for "any color"':
        (rf"\{{T\}}: add (?:one|two|three|x)? ?mana of any (?:one )?color", r"Creature", r"Spend this mana only"),
    'Permanent with "Whenever you gain life, an opponent loses life" (paragraph)':
        (rf"whenever you gain life[^\n]*(?:opponent|that player|target player|each player)[^\n]*loses?", None, None),
    'Permanent with "Whenever an opponent loses life, gain life" (paragraph)':
        (rf"whenever (?:an opponent|a player|one or more opponents|each opponent|another player)[^\n]*loses? life[^\n]*you gain", None, None),
    'Creature with "Whenever you gain life, put a +1/+1 counter on this creature"':
        (rf"whenever you gain life[^\n]*put (?:a|that many|\w+) \+1/\+1 counters? on (?:~|it|this creature)", None, None),
    'Food Chain Creature - Basic':
        (rf"(?:you may )?cast (?:~|this card) from (?:your graveyard or from |your graveyard or |anywhere other than your hand|)exile|cast (?:~|this card) from exile|you may cast ~ from your graveyard or from exile", r"Creature", None),
    'Creature that can Sacrifice Itself (free outlet)':
        (rf"(?:^|\n)sacrifice (?:a|another|an?|one or more) (?:creature|artifact or creature|permanent|nontoken creature|creature or artifact)[^:\n]{{0,40}}:", r"Creature", None),
    'Creature with ETB: Earthbend':
        (r"when (?:~|this creature) enters[^\n]*earthbend", r"Creature", None),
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


def type_line(c):
    fs = c.get("card_faces") or [c]
    return " // ".join(f.get("type_line", "") for f in fs) or c.get("type_line", "")


def load_cards():
    out = []
    for line in gzip.open(DATA, "rt"):
        c = json.loads(line)
        if c.get("legalities", {}).get("commander") != "legal":
            continue
        if c.get("layout") in ("token", "art_series", "emblem", "double_faced_token"):
            continue
        out.append(c)
    return out


def main():
    a = sys.argv
    fsel = re.compile(a[a.index("--feature") + 1], re.I) if "--feature" in a else None
    full, recall, summary = "--full" in a, "--recall" in a, "--summary" in a
    maxvc = int(a[a.index("--max-vc") + 1]) if "--max-vc" in a else 10**9
    sb = {}
    for l in (S / "sb_allcards.jsonl").open():
        d = json.loads(l)
        sb[d["name"]] = d
    cards = load_cards()
    for feat, (rx, typ, neg) in FEATURES.items():
        if fsel and not fsel.search(feat):
            continue
        pat = re.compile(rx, re.I | re.S)
        npat = re.compile(neg, re.I | re.S) if neg else None
        carriers = {n for n, d in sb.items() if feat in d["features"]}
        hit_t, hit_u = [], []
        for c in cards:
            t = text(c)
            if typ and not re.search(typ, type_line(c), re.I):
                continue
            m = pat.search(t)
            if not m or (npat and npat.search(t)):
                continue
            d = sb.get(c["name"])
            vc = d["variantCount"] if d else 0
            row = (c, vc, d is not None, t if full else t[max(0, m.start() - 100):m.end() + 100])
            (hit_t if c["name"] in carriers else hit_u).append(row)
        hit_u = [r for r in hit_u if r[1] <= maxvc]
        print(f"\n##### {feat}: carriers={len(carriers)} matched carriers={len(hit_t)} untagged matches={len(hit_u)}"
              f" (of them in Spellbook with other features: {sum(r[2] for r in hit_u)})")
        if recall:
            missed = sorted(carriers - {r[0]['name'] for r in hit_t})
            print("   carriers the pattern misses:", "; ".join(missed))
        if summary:
            continue
        hit_u.sort(key=lambda r: r[0].get("edhrec_rank") or 99999)
        for c, vc, insb, s in hit_u:
            price = (c.get("prices") or {}).get("usd")
            fl = ("feats=" + "|".join(sb[c["name"]]["features"])[:120]) if insb else "vc=0?"
            print(f"  {c.get('edhrec_rank') or '-':>6} {c['name']} [{''.join(c.get('color_identity', []))} {c.get('mana_cost') or ''}"
                  f" {c.get('released_at', '')[:7]} vc={vc} ${price}] {fl}\n         :: {s.replace(chr(10), ' / ')}")


if __name__ == "__main__":
    main()
