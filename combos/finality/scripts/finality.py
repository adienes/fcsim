"""Finality counters undone (round 9): tag returners, counter stoppers, counter removers and payoffs.

usage:
  python3 -I finality.py returners [--full]
      every card that returns or puts a card onto the battlefield with a finality counter, classified
      by when it works (death trigger, step trigger, attack, ETB, activated, cast-from-graveyard
      permission, one-shot spell), whether it repeats, its cost, its scope, and whether the counter is
      part of the return ("with a finality counter": an enters-with replacement that Solemnity stops)
  python3 -I finality.py markers
      other "return ... with a <kind> counter" engines where the counter is the once-only marker
  python3 -I finality.py stoppers
      statics that stop counters being put on a permanent (Solemnity's job), and self-stoppers
  python3 -I finality.py removers [--self] [--free]
      abilities that remove or move any kind of counter (not one named kind), classified by timing
      (etb, dies, activated, static/replacement, spell, combat) and cost; --self keeps ETB/dies
      triggers that can target the creature itself (no "another", target permanent/creature/you control)
  python3 -I finality.py villains [--full]
      Villain creatures and changelings (Thunderbolts Conspiracy returns Villains for free)
  python3 -I finality.py payoffs [--min N]
      ETB or death life gain of N or more (default 3), drains that scale with opponents, and
      "whenever a creature you control dies/enters" life payoffs
Text: every face's oracle text, reminder text dropped, the card's own name replaced by ~.
Counts: Spellbook variantCount from sb_allcards.jsonl (missing = 0 combos).
"""
import gzip, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data/scryfall/oracle-cards.jsonl.gz"
COUNTS = Path("/private/tmp/claude-501/s/956531501500/scratchpad/sb_allcards.jsonl")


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


def load():
    vc = {}
    if COUNTS.exists():
        for line in COUNTS.open():
            d = json.loads(line)
            vc[d["name"]] = d["variantCount"]
    for line in gzip.open(DATA, "rt"):
        c = json.loads(line)
        if c.get("legalities", {}).get("commander") != "legal":
            continue
        if c.get("layout") in ("token", "art_series", "emblem", "double_faced_token"):
            continue
        c["_t"] = text(c)
        c["_vc"] = vc.get(c["name"], vc.get(c["name"].split(" // ")[0], 0))
        yield c


def head(c):
    price = (c.get("prices") or {}).get("usd")
    gc = " GC" if c.get("game_changer") else ""
    return (f"{c['name']} [{''.join(c.get('color_identity', []))} {c.get('mana_cost', '')} "
            f"mv{int(c.get('cmc', 0))} {c.get('released_at', '')[:7]} vc={c['_vc']} ${price}{gc}] "
            f"{(c.get('type_line') or '').replace('Legendary ', 'L.')}")


def sentence(t, m):
    s = t.rfind("\n", 0, m.start()) + 1
    e = t.find("\n", m.end())
    # a modal bullet: include the ability's header line(s) above it
    while t[s:s + 1] == "\u2022" and s > 0:
        s = t.rfind("\n", 0, s - 1) + 1
    return t[s:e if e >= 0 else len(t)]


# ---------------------------------------------------------------- returners
WHEN = [
    ("dies", r"whenever [^.]*\bdies\b|whenever [^.]*put into (a|your) graveyard from the battlefield"),
    ("cast_gy", r"cast [^.]*from (your|a) graveyard|cast ~ from your graveyard"),
    ("endstep", r"beginning of (your|each|the next) end step"),
    ("upkeep", r"beginning of (your|each) upkeep"),
    ("combat", r"beginning of combat|deals? combat damage|whenever [^.]*attacks"),
    ("etb", r"when(ever)? [^.]*enters"),
    ("activated", r"(^|\n|// )[^\n:]*\{[^}]+\}[^\n:]*: (return|put)"),
    ("draw", r"whenever you draw"),
]


def returners(full):
    rows = []
    for c in load():
        t = c["_t"]
        m = re.search(r"finality counter", t, re.I)
        if not m:
            continue
        s = sentence(t, m)
        # context: the sentence plus the one before (trigger condition)
        start = t.rfind("\n", 0, max(0, t.rfind("\n", 0, m.start())))
        ctx = t[max(0, start):m.end()]
        when = [k for k, rx in WHEN if re.search(rx, ctx, re.I)] or ["spell/other"]
        form = "enters-with" if re.search(r"with a finality counter|enters with a finality counter", s, re.I) else "put-after"
        limit = []
        for k, rx in [("sorcery", r"only as a sorcery"), ("tap", r"\{T\}"), ("once/turn", r"once (during )?each|only once"),
                      ("life", r"pay \w+ life|lose life"), ("exile_later", r"exile (that creature|it) at|exile that creature"),
                      ("sac_later", r"sacrifice it at"), ("your turn", r"during your turn"), ("discard", r"discard")]:
            if re.search(rx, ctx, re.I):
                limit.append(k)
        rows.append((c, when, form, limit, ctx if full else s))
    order = {"dies": 0, "cast_gy": 1, "activated": 2, "etb": 3, "draw": 4, "upkeep": 5, "combat": 6, "endstep": 7, "spell/other": 8}
    rows.sort(key=lambda r: (order[r[1][0]], r[0].get("edhrec_rank") or 99999))
    for c, when, form, limit, s in rows:
        print(f"{'/'.join(when):<18} {form:<11} {','.join(limit):<20} {head(c)}\n      :: {s.strip().replace(chr(10), ' / ')}")
    print(f"({len(rows)} cards)")


# ---------------------------------------------------------------- markers
def markers():
    rx = re.compile(r"return[^.]{0,160}?to the battlefield[^.]{0,80}?with an? ([\w+/-]+) counters? on (it|them|him|her)", re.I)
    rows = []
    for c in load():
        for m in rx.finditer(c["_t"]):
            kind = m.group(1).lower()
            if kind == "finality":
                continue
            rows.append((kind, c, sentence(c["_t"], m)))
    rows.sort(key=lambda r: (r[0], r[1].get("edhrec_rank") or 99999))
    for kind, c, s in rows:
        print(f"{kind:<10} {head(c)}\n      :: {s.strip()}")
    print(f"({len(rows)} clauses)")


# ---------------------------------------------------------------- stoppers
STOP = (r"counters can't be put|can't have counters|can't have [^.]*\bcounters put|enters? without (any )?counters|"
        r"can't get counters|put half that many|instead put no|counters? (that would be|would be) put[^.]*instead|"
        r"if one or more counters would be put[^.]*instead")


def stoppers():
    for c in load():
        m = re.search(STOP, c["_t"], re.I)
        if m:
            print(f"{head(c)}\n      :: {sentence(c['_t'], m).strip()}")


# ---------------------------------------------------------------- removers
NAMED = (r"\+1/\+1|-1/-1|\+1/\+0|loyalty|charge|time|lore|oil|ki|quest|age|fade|page|storage|fuse|verse|gem|study|level|"
         r"hatchling|blood|bounty|brick|slime|soot|spore|flood|ice|wish|arrow|corpse|depletion|doom|energy|experience|"
         r"hourglass|ingenuity|landmark|luck|mining|net|pressure|rust|shell|sleep|tide|tower|vitality|wage|aim|feather|"
         r"isolation|incarnation|muster|night|oyster|petal|plague|polyp|prey|rope|scream|shield|stun|velocity|vow|blaze|"
         r"bore|bribery|carrion|coin|credit|crystal|cube|currency|delay|devotion|discovery|divinity|dream|echo|egg|elixir|"
         r"eon|eyeball|flame|flying|fungus|glyph|gold|growth|harmony|hit|hone|hope|hour|infection|intel|javelin|judgment|"
         r"kick|knowledge|lock|magnet|manifestation|mannequin|matrix|mine|mire|music|nest|omen|ore|paralyzation|phylactery|"
         r"pin|point|poison|potion|reprieve|ritual|rev|shred|silver|slumber|soul|strife|suspect|trap|treasure|unity|void|"
         r"volatile|vortex|wind|wound|acorn|chorus|chip|bait|burden|component|contested|despair|dreamshard|enlightened|"
         r"globe|healing|jaguar|keyword|necrodermis|takeover|training|valor|venom|wreck|aegis|arrowhead|awakening|"
         r"deathtouch|stash|loot|invitation|warp|collection|pupa|chi|bloodline|fetch|hack|crank|lifelink|integration|"
         r"defense|refine|feeding|menace|hexproof|indestructible|rad|vigilance|reach|trample|first strike|double strike|"
         r"impostor|finality|hoofprint|filibuster|scroll|ember|dread|spite|stash|fate|frost|harvest|hunger|husk|"
         r"incubation|bloodstain|ghostform|gestation|mint|plot|sparkle|stash|support|tower|wage|wish|wreck|blessing|"
         r"cage|chorus|dominion|enlightened|ingredient|memory|omen|origin|polyp|ritual|shell|spore|stash")
REM = re.compile(r"(remove|move)s? (all|a|an|one|two|three|four|five|x|up to (one|two|three|four|five|x)|any number of|that many|"
                 r"one or more|all but one|those) (counters?|of each kind)|loses all counters|counters? of each kind|"
                 r"remove (all|any number of) counters|(remove|move) (\w+ )?counters? from", re.I)


def removers(only_self, only_free):
    rows = []
    for c in load():
        t = c["_t"]
        for m in REM.finditer(t):
            s = sentence(t, m).strip()
            frag = t[m.start():m.start() + 60]
            if re.match(rf"(remove|move)s? (a|an|one|two|three|four|five|x|up to \w+|all|any number of|that many|those) ({NAMED}) counters?",
                        frag, re.I):
                continue
            if re.search(r"from (~|it|him|her)\b(?! or)", frag, re.I) and "target" not in frag:
                where = "self-only"
            else:
                where = ""
            if re.match(r"(when(ever)?|as) [^.]*\b(enters|dies)", s, re.I) or re.search(r"(when(ever)?|as) ~ enters", s, re.I):
                timing = "dies" if re.search(r"\bdies\b", s.split(",")[0], re.I) and "enters" not in s.split(",")[0] else "etb"
            elif re.search(r"combat damage|attacks", s, re.I):
                timing = "combat"
            elif re.search(r"beginning of", s, re.I):
                timing = "step"
            elif ":" in s and re.search(r"\{|Sacrifice|Pay|Remove|Exile|\bT\b", s.split(":")[0]):
                timing = "activated"
            elif re.search(r"Instant|Sorcery", c.get("type_line", "")):
                timing = "spell"
            else:
                timing = "other"
            cost = s.split(":")[0] if timing == "activated" else ""
            selftarget = timing in ("etb", "dies") and not re.search(r"another target|other target|an opponent controls|"
                                                                      r"opponent|from ~\b", s, re.I)
            if only_self and not selftarget:
                continue
            free = timing == "activated" and not re.search(r"\{[0-9X]\}|\{[WUBRGC]\}|\{T\}|\{Q\}|\{[WUBRG]/", cost)
            if only_free and not (free or selftarget):
                continue
            tag = timing + (" SELF-OK" if selftarget else "") + (" FREE" if free else "") + (" " + where if where else "")
            rows.append((tag, c, s))
            break
    rows.sort(key=lambda r: (r[0], r[1].get("edhrec_rank") or 99999))
    for tag, c, s in rows:
        print(f"{tag:<22} {head(c)}\n      :: {s}")
    print(f"({len(rows)} cards)")


# ---------------------------------------------------------------- villains
def villains(full):
    rows = []
    for c in load():
        tl = c.get("type_line", "")
        kw = c.get("keywords") or []
        if "Creature" not in tl and "Changeling" not in kw:
            continue
        if re.search(r"\bVillain\b", tl) or "Changeling" in kw or re.search(r"is every creature type|are every creature type", c["_t"]):
            rows.append(c)
    rows.sort(key=lambda c: c.get("edhrec_rank") or 99999)
    for c in rows:
        t = c["_t"].replace("\n", " / ")
        print(f"{head(c)}\n      :: {t if full else t[:260]}")
    print(f"({len(rows)} cards)")


# ---------------------------------------------------------------- payoffs
NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "x": 99}


def payoffs(nmin):
    gain = re.compile(r"(when(ever)? [^.]*?(enters|dies|leaves the battlefield|is put into a graveyard)[^.]*?)"
                      r"you gain (\d+|one|two|three|four|five|six|seven|eight|nine|ten|x) life", re.I)
    drain = re.compile(r"whenever [^.]*(creature|permanent)[^.]*(you control )?[^.]*(dies|enters)[^.]*each opponent loses (\d+) life"
                       r"[^.]*(you gain (life equal to|that much|\w+ life))?", re.I)
    for c in load():
        t = c["_t"]
        for m in gain.finditer(t):
            n = m.group(4).lower()
            n = int(n) if n.isdigit() else NUM.get(n, 0)
            if n >= nmin:
                print(f"GAIN{n:<3} {head(c)}\n      :: {sentence(t, m).strip()}")
                break
        m = drain.search(t)
        if m and m.group(5):
            print(f"DRAIN   {head(c)}\n      :: {sentence(t, m).strip()}")


def main():
    mode = sys.argv[1]
    if mode == "returners":
        returners("--full" in sys.argv)
    elif mode == "markers":
        markers()
    elif mode == "stoppers":
        stoppers()
    elif mode == "removers":
        removers("--self" in sys.argv, "--free" in sys.argv)
    elif mode == "villains":
        villains("--full" in sys.argv)
    elif mode == "payoffs":
        n = int(sys.argv[sys.argv.index("--min") + 1]) if "--min" in sys.argv else 3
        payoffs(n)


if __name__ == "__main__":
    main()
