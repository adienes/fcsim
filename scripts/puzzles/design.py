"""Has many models think up puzzles, each request with a context of its own, and proves what they hand in.

  design.py show N              what request N would say; no model is asked
  design.py run --calls 12 --max-cost 5 [--only opus] [--effort high] [--fixes 1]
                                the next requests, each proved and handed back for `fixes` more tries with what the prover said
  design.py told                what came of them, by model, effort and context

Left to itself a model takes the cards it knows best: 282 proved boards of one model had Holy Day in 25 and Go for the Throat in
25. So the cards are dealt: every legal one that Forge plays and no puzzle does yet, shuffled once, and a request gets the next off the
top; none comes twice before all have come. What else a request says is drawn too, each part by itself, from what the cards and
the suite are and not from a list of ideas; what the suite has least of comes most often.

designs/asked.jsonl has a line for each request, and designs/BY.json what came back, which `fcsim forge puzzles design` reads;
what is proved is in designed.jsonl, of which candidates.py picks."""
import argparse
import hashlib
import json
import random
import threading
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from candidates import BASICS, LEAST
from common import DATA, FORGE, LINE, ROOT, quota
from common import rows as read
from play import rows
from tools.text import told

from fcsim.agents import Budget, Halt, RunnerError, make_runner
from fcsim.cards import CardDatabase
from fcsim.files import add_line
from fcsim.forge.puzzles.library import played_cards
from fcsim.forge.puzzles.play import read_puzzle
from fcsim.forge.puzzles.prove import prove_designed
from fcsim.forge.puzzles.themes import playable

# none at "max": Opus and Haiku thought for half an hour each and were cut off, billed and unanswered (2026-12-26)
MAKERS = {"claude": {"claude-haiku-5-5": ("medium", "high"), "claude-sonnet-5-6": ("low", "medium", "high"), "claude-opus-5-6": ("low", "medium", "high"),
                     "claude-fable-5-2": ("medium", "high")},
          "codex": {"gpt-6-luna": ("medium", "high"), "gpt-6.2-astra": ("medium", "high")},
          "agy": {"gemini-4-neon": ("medium", "high"), "gemini-helium": ("medium", "high")}}
EACH = 3  # designs a request asks for
PROVING = threading.Lock()  # models are asked at the same time, Forge works for one after the other

SYSTEM = "You design Magic: The Gathering puzzles for experts and answer with the JSON asked for."
BRIEF = """Design @EACH@ puzzles. Each is a position at the start of the solver's first main phase. The solver sees everything (all hands, all boards, the order
of their own library, the first card on top) and has to win before an opponent takes a turn, whatever the opponents do. They may use every card
and every untapped land they have, and defend perfectly. The rules engine Forge proves each one against every defence.

A good one has an idea: something the cards do together that a strong player does not see at once. The plain ways fail, each for a reason that is
on the table, and the winning line looks wrong, or uses a card for what it is not played for. No puzzle needs to be long.

THE CARDS. Build each on at least @KEYS@ of the cards below that the winning line cannot do without. They were dealt at random, so most will not
fit: look for the few that do something odd together. Besides them you may use any other card legal in Commander, but choose ones that are seldom
seen; for removal, protection and tricks on either side too, not the few that come to mind first (@USUAL@).
@DEAL@
@CONTEXT@
WHAT GOES WRONG MOST OFTEN
- A shortcut: add up all damage and all attackers; if a plain way is enough, change the life totals until it is one short.
- The mana: count lands and colours. No land has been played this turn.
- An answer you forgot: every untapped land and every card in an opponent's hand can be used at any time it is legal.
- Luck: nothing may depend on a shuffle or on an unknown card.
- Too much to search: at most 5 cards in the solver's hand, 5 creatures a side, 3 cards in an opponent's hand, and no loops.

THE FORM. A side is {"life", "battlefield", "hand", "graveyard", "library"}, and "poison" for the counters it has; cards by their exact English names, one entry for each copy, and in
play "Name|Tapped", "Name|SummonSick" or "Name|Counters:P1P1=2" (LOYALTY=3 for a planeswalker).
@LINE@
"answers" are the lines against the defences you foresee: {"they": [...], "play": [...]}."""
AGAIN = """THE PROVER'S WORD on what you handed in is below. Mend what can be mended without losing the idea, or take another idea where it cannot, and hand
in these again, as many as there are; the others were proved and are kept.
"""

NAMES = {"type": "array", "items": {"type": "string"}}
SIDE = {"type": "object", "required": ["life", "battlefield", "hand"],
        "properties": {"life": {"type": "integer"}, "poison": {"type": "integer"}, **{zone: NAMES for zone in ("battlefield", "hand", "graveyard", "library")}}}
DESIGN = {"type": "object", "required": ["name", "idea", "me", "them", "play"],
          "properties": {"name": {"type": "string"}, "idea": {"type": "string"}, "me": SIDE, "them": {"type": "array", "items": SIDE}, "play": NAMES, "tap_by_hand": {"type": "boolean"},
                         "answers": {"type": "array", "items": {"type": "object", "required": ["they", "play"], "properties": {"they": NAMES, "play": NAMES}}}}}
FORM = {"type": "object", "required": ["designs"], "properties": {"designs": {"type": "array", "items": DESIGN}}}


class Requests:
    """What the requests say, in their order. Those made are kept, so that a card is dealt once however the suite grows."""

    def __init__(self) -> None:
        self.cards, self.pool = CardDatabase(), rows()
        self.suite = [read_puzzle(path) for path in sorted((ROOT / "puzzles").glob("*.json"))]
        self.made = [r for r in read("designs/asked.jsonl")]
        played = Counter(card for r in self.pool.values() for card in played_cards(r["book"]) - BASICS)
        self.usual = [card for card, n in played.most_common(12)]
        gone = {*played, *(card for r in self.made for card in r["cards"])}
        known = playable(FORGE)
        self.legal = [c for c in self.cards.all_cards() if c.legality == "legal" and c.front.name in known and not c.is_basic]
        self.left = sorted((c.name for c in self.legal if not {c.name, c.front.name} & gone), key=lambda name: hashlib.sha1(name.encode()).digest())
        on = Counter(word for c in self.legal for word in c.keywords)
        self.words = sorted(word for word, n in on.items() if n >= 5)  # and not the name that one card gives its ability
        self.ways = Counter("a card that says who wins or loses" if way.endswith(("an effect", "wins the game")) else way for p in self.suite for way in p["kind"]["won_by"]
                            if not way.startswith("living"))  # that one is another goal
        self.against = Counter(p["kind"]["opponents"] for p in self.suite)

    def next(self, n: int, maker: tuple[str, str, str]) -> dict:
        """Request `n`, and its cards are dealt: each part of its context is there or not by a draw of its own."""
        r = random.Random(n)

        def rare(of: Counter) -> object:
            return r.choices(list(of), [1 / count for count in of.values()])[0]

        said = {"deal": r.choice((60, 120, 240)), "keys": r.choice((1, 2, 3))}
        if r.random() < .5:
            said["won_by"] = rare(self.ways)
        if r.random() < .5:
            said["mechanics"] = r.sample(self.words, 2)
        if r.random() < .4:
            said["opponents"] = rare(self.against + Counter({2: 1, 3: 1}))
        if r.random() < .3:
            said["example"] = r.choice(sorted(k for k, row in self.pool.items() if row.get("idea") and row.get("design")))
        backend, model, effort = maker
        cards, self.left = self.left[:said["deal"]], self.left[said["deal"]:]
        return {"n": n, "by": f"{n:04}-{model}-{effort}", "backend": backend, "model": model, "effort": effort, "context": said, "cards": cards}

    def text(self, request: dict) -> str:
        said, context = request["context"], []
        if "won_by" in said:
            context.append(f"One of them at least is won by: {said['won_by']}.")
        if "mechanics" in said:
            context.append(f"Mechanics to look at, if they lead anywhere: {', '.join(said['mechanics'])}.")
        if said.get("opponents", 1) > 1:
            context.append(f"There are {said['opponents']} opponents, and all of them have to lose: \"them\" has a side for each.")
        if "example" in said:
            row = self.pool[said["example"]]
            shown = {k: row["design"][k] for k in ("name", "idea", "me", "them", "play") if k in row["design"]}
            context.append("One that was proved, for its form and depth and not for its cards or idea: " + json.dumps(shown, ensure_ascii=False))
        parts = {"EACH": str(EACH), "KEYS": str(said["keys"]), "USUAL": ", ".join(self.usual), "DEAL": "\n".join("- " + told(self.cards.find(name)) for name in request["cards"]),
                 "CONTEXT": "".join(f"\n{line}" for line in context) + "\n", "LINE": LINE}
        text = BRIEF
        for key, value in parts.items():
            text = text.replace(f"@{key}@", value)
        return text


def makers(only: str = "", effort: str = "") -> list[tuple[str, str, str]]:
    """Every model at every effort, in an order that changes the model from one to the next."""
    every = [(backend, model, e) for backend, models in MAKERS.items() for model, efforts in models.items() for e in efforts if only in f"{backend} {model}" and effort in ("", e)]
    return sorted(every, key=lambda m: hashlib.sha1("/".join(m).encode()).digest())


def verdicts(by: str) -> dict[str, dict]:
    return {r["name"]: r for r in read("designed.jsonl") if r.get("by") == by and "name" in r}


def prove(by: str, seconds: float, workers: int) -> dict[str, dict]:
    prove_designed([DATA / f"designs/{by}.json"], DATA / "designed.jsonl", max_seconds=seconds, workers=workers)
    return verdicts(by)


def run(requests: Requests, budgets: dict[str, Budget], request: dict, args: argparse.Namespace) -> None:
    """One request and what goes back for another try: what is proved is kept as it is, and only the others are asked for again."""
    named = {"model": f"{request['model']}-{request['effort']}"} if request["backend"] == "agy" else {"model": request["model"], "effort": request["effort"]}
    budget = budgets[request["backend"]].child()  # what this request took, also in calls that failed
    runner = make_runner(request["backend"], **named, budget=budget, timeout=1800)
    first = text = requests.text(request)
    won, failed, over = [], [], None
    for n in range(args.fixes + 1):
        try:
            reply = runner.ask(SYSTEM, text, schema=FORM)
        except RunnerError as exc:
            print(f"{request['by']}: {type(exc).__name__} {str(exc)[:200]}", flush=True)
            over = exc if isinstance(exc, Halt) else None
            break
        taken = {d["name"] for d in won}
        # the prover plays its line first and says where it fails; at the last try a board that another line wins is won all the same
        failed = [d | {"loose": n == args.fixes, "name": f"{d['name']} again" if d["name"] in taken else d["name"]} for d in reply.data["designs"]]
        with PROVING:
            (DATA / f"designs/{request['by']}.json").write_text(json.dumps([*won, *failed], ensure_ascii=False, indent=1))
            found = prove(request["by"], args.seconds, args.workers)
        said = {d["name"]: found.get(d["name"], {}).get("result", f"{d['name']}: not proved") for d in failed}
        for word in said.values():
            print(f"{request['by']}, try {n + 1}: {word[:230]}", flush=True)
        easy = [name for name, r in found.items() if "checked" in r and r["measure"]["score"] < LEAST]
        said |= {name: f"{said[name]}. It is won, but nearly any way to play it wins: there is a shortcut" for name in easy if name in said}
        won += [d for d in failed if "checked" in found.get(d["name"], {}) and d["name"] not in easy]
        failed = [d for d in failed if d not in won]
        if not failed:
            break
        text = f"{first}\n{AGAIN}{json.dumps([{'verdict': said[d['name']][:900]} | d for d in failed], ensure_ascii=False)}"
    with PROVING:
        designs = [*won, *failed]
        # the cards of a request that nobody answered go back to be dealt
        came = {"cost_usd": round(budget.cost_usd, 4), "lost": budget.lost_replies, "designs": [d["name"] for d in designs], "won": [d["name"] for d in won]}
        add_line(DATA / "designs/asked.jsonl", request | came | ({} if designs else {"cards": []}))
    if over:
        raise over


def outcome() -> None:
    """What the requests brought, by each thing that was varied."""
    made, by = read("designs/asked.jsonl"), defaultdict(lambda: [0, 0, 0.0, 0])
    for r in made:
        for what in (r["model"], f"effort {r['effort']}", f"{r['context']['deal']} cards", f"{r['context']['keys']} of them needed",
                     *(k for k in ("won_by", "mechanics", "opponents", "example") if k in r["context"])):
            row = by[what]
            row[0] += len(r["designs"])
            row[1] += len(r["won"])
            row[2] += r["cost_usd"]
            row[3] += r.get("lost", 0)
    for what, (designs, won, cost, lost) in sorted(by.items()):
        print(f"{what:28} {won:3} of {designs:3} proved  ${cost:.2f}" + (f", and {lost} calls that were cut off, at an unknown price" if lost else ""))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=("show", "run", "told"))
    ap.add_argument("n", nargs="?", type=int, default=1)
    ap.add_argument("--calls", type=int, default=12, help="requests")
    ap.add_argument("--max-cost", type=float, default=0, help="dollars for the models that tell their price; the others are held to --calls")
    ap.add_argument("--at-once", type=int, default=4, help="models asked at the same time")
    ap.add_argument("--fixes", type=int, default=1)
    ap.add_argument("--only", default="", help="a part of the backend's or the model's name")
    ap.add_argument("--effort", default="")
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--workers", type=int, default=2)
    args = ap.parse_args()
    if args.what == "told":
        outcome()
    elif args.what == "show":
        requests, turn = Requests(), makers(args.only, args.effort)
        request = requests.next(args.n, turn[args.n % len(turn)])
        print(request["by"], json.dumps(request["context"]), f"; {len(requests.legal)} cards can be dealt, {len(requests.left)} of them are left after these\n")
        print(requests.text(request))
    else:
        requests = Requests()
        turn = [m for m in makers(args.only, args.effort) if m[0] != "agy" or quota()]
        budgets = {backend: Budget(args.calls * (args.fixes + 1), args.max_cost if backend == "claude" else None) for backend in MAKERS}
        begin = 1 + max((r["n"] for r in requests.made), default=0)
        asked = [requests.next(n, turn[n % len(turn)]) for n in range(begin, begin + args.calls)]
        with ThreadPoolExecutor(args.at_once) as asking:
            jobs = [asking.submit(run, requests, budgets, request, args) for request in asked]
        for request, job in zip(asked, jobs, strict=True):
            if (exc := job.exception()) and not isinstance(exc, Halt):
                print(f"{request['by']}: {type(exc).__name__} {str(exc)[:300]}", flush=True)
        outcome()
