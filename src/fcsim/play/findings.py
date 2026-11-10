"""What became of each finding an auditor made, read from a game's directory with no model.

A finding in `audits.jsonl` is what one auditor said of one stretch of play, on the day. The same directory often holds
what happened to it next, and a reader that counts findings, or gives them to a model as evidence, has to know:

- where the journal put it to its player: the `queue_trigger` or `open_correction` made for it (`applied`);
- whether the player contested it and what the judge ruled (`ruling`): a finding the judge overruled was held against
  nobody, and one it amended was wrong as the auditor stated it;
- whether the judge looked at it a second time because what was done for it would take a player out of the game
  (`second`): one it did not uphold was taken back, by a rewind of the journal;
- whether a player disputed the events that carried it out (`disputes`), and what was answered. In games from before
  every objection went to the judge, a dispute was answered by the auditor, which was then judging its own finding:
  "it stands" from that quarter is no second opinion, and is told as what it is. A dispute it agreed with took the
  finding back;
- whether it was put to its player in a part of the game that is void (`void`, see `play.void`).

The journal names the findings an event is for (`of` in a `queue_trigger` or an `open_correction`: the audit by its
table turn and the stretch it read, the findings by their places in its verdict), and a ruling's record names its
finding the same way: a finding is found by that. A journal from before holds no such name, and there a finding is
known again by how its summary begins, since the journal carries it with its basis and its fix after it.
`stands` is the one answer most readers want: the finding is no note, and nothing above undid it.

An audit that read events a later rewind took back is of a line of play that happened to nobody, and its findings
are none: a game taken up again from before a wrong ruling (`pod --resume GAME --rewind-to EVENT`) is read without
them, and what still stands of such a stretch is audited again as the game is taken up.
"""

from __future__ import annotations

from ..table import Table
from .void import Believed

_HEAD = 80                                             # how much of a summary is looked for, in a journal that names no finding
_PUT = ("queue_trigger", "open_correction")            # the calls by which a finding reaches its player
_OF_A_FINDING = (*_PUT, "add_trigger", "contest", "rule")   # the events that can carry a finding's words
_RULED = ("decision", "explanation")


def _key(named: dict, index: int) -> tuple:
    """One finding, as an event's or a ruling's `of` names it and as its audit's record does: (table turn, first event, end, place)."""
    return (named.get("turn"), *(named.get("events") or ()), index)


def _ruled(rulings: list[dict], kind: str, key: tuple, head: str) -> dict | None:
    """The judge's ruling of this kind on a finding: the one whose record names it, or, in a record that names none, begins as its summary does."""
    return next((r for r in rulings if r["kind"] == kind and (key[-1] in r["of"]["findings"] and _key(r["of"], key[-1]) == key if r.get("of")
                                                               else bool(head) and head in str(r.get("finding", "")))), None)


def findings(directory: Believed) -> list[dict]:
    """Every finding of a game's audits, notes among them, in the order made, each with what became of it (see the
    module). The whole journal is read for where a finding was applied, so that one applied in a void part is known
    for that; an audit of a stretch that is itself past the event the game is void from is left out altogether, and so
    is one of a stretch a rewind took back."""
    records = directory.lines("audits.jsonl")
    journal = directory.whole()
    gone = Table.undone(journal)
    put: dict[tuple, list[tuple[int, str]]] = {}       # by the finding an event names: the events that put it to its player
    for event in journal:
        named = event["args"].get("of") if event["tool"] in _PUT else None
        for index in (named or {}).get("findings", []):
            put.setdefault(_key(named, index), []).append((event["n"], event["tool"]))
    carrying = [(event["n"], event["tool"], " ".join(event.get("public") or [])) for event in journal if event["tool"] in _OF_A_FINDING and "of" not in event["args"]]
    rulings = [record for record in records if record.get("kind") in ("ruling", "second_ruling")]
    raised = [dispute for record in records for dispute in record.get("disputes") or []]

    def over(dispute: dict) -> set:
        """The events a dispute is about: the one it names, and the one the journal says it was raised over."""
        named = dispute.get("event")
        raised_at = journal[named] if isinstance(named, int) and 0 <= named < len(journal) else None
        return {named, raised_at["args"].get("event") if raised_at and raised_at["tool"] == "dispute" else None} - {None}
    found = []
    for audit in records:
        stretch = audit.get("events") or [0, 0]
        began = stretch[0]   # nothing carries a finding before the stretch it is about: the same words of an earlier turn are another finding
        if "kind" in audit or not directory.before_the_cut(audit) or any(n in gone for n in range(*stretch[:2])):
            continue
        for index, finding in enumerate(audit.get("findings", [])):
            key, head = _key(audit, index), str(finding.get("summary", ""))[:_HEAD]
            if key in put:
                # Named by the journal: the events made for it, and those that answered the trigger it queued (the audit's own record says which).
                waiting = {done.get("pending") for done in audit.get("applied", []) if done.get("finding") == index} - {None}
                carried = put[key] + [(event["n"], event["tool"]) for event in journal if event["tool"] in ("add_trigger", "skip_trigger") and event["args"].get("pending") in waiting]
            else:
                carried = [(n, tool) for n, tool, text in carrying if head and head in text and n >= began]
            applied = next((n for n, tool in carried if tool in _PUT), None)
            ruling, second = (_ruled(rulings, kind, key, head) for kind in ("ruling", "second_ruling"))
            # A dispute is about this finding if an event it is about carried the finding.
            disputes = [{key: dispute.get(key) for key in ("event", "upheld", "answer")} for dispute in raised if over(dispute) & {n for n, _ in carried}]
            void = directory.cut is not None and applied is not None and applied >= directory.cut
            undone = void or (ruling or {}).get("decision") == "overrule" or (second or {"decision": "uphold"})["decision"] != "uphold" or any(dispute["upheld"] for dispute in disputes)
            found.append({"turn": audit["turn"], "kind": finding["kind"], "seat": finding.get("seat"), "summary": finding.get("summary", ""),
                          "event": finding.get("event"), "applied": applied, "disputes": disputes, "void": void,
                          "ruling": {key: ruling.get(key) for key in _RULED} if ruling else None,
                          "second": {key: second.get(key) for key in (*_RULED, "losing")} if second else None,
                          "stands": finding["kind"] != "note" and not undone})
    return found


def held_against_play(found: list[dict]) -> list[dict]:
    """The findings that were held against play: every one that stands."""
    return [finding for finding in found if finding["stands"]]


def undone(found: list[dict]) -> list[dict]:
    """The findings that were made and then did not stand: overruled, taken back, or made in a part of the game that is void."""
    return [finding for finding in found if finding["kind"] != "note" and not finding["stands"]]


def became(finding: dict) -> str:
    """What became of a finding, in words for whoever is about to rely on it; nothing for one that was simply applied."""
    told = []
    if finding["void"]:
        told.append(f"NOT BELIEVED: it was put to its player at event {finding['applied']}, in the part of the game that is void")
    ruling = finding["ruling"]
    if ruling:
        told.append({"overrule": "CONTESTED, AND THE JUDGE OVERRULED IT: it is evidence of nothing", "amend": "contested, and the judge amended it: the auditor's account was not right as stated",
                     "uphold": "contested, and the judge upheld it"}.get(ruling["decision"], f"contested; the judge: {ruling['decision']}")
                    + (f" (\"{' '.join(str(ruling['explanation']).split())}\")" if ruling.get("explanation") else ""))
    second = finding["second"]
    if second:
        told.append((f"looked at a second time by the judge before {second['losing']} was removed, and upheld" if second["decision"] == "uphold" else
                     f"LOOKED AT A SECOND TIME BY THE JUDGE before {second['losing']} was removed, AND NOT UPHELD: what had been done for it was taken back")
                    + (f" (\"{' '.join(str(second['explanation']).split())}\")" if second.get("explanation") else ""))
    for dispute in finding["disputes"]:
        told.append(f"DISPUTED at event {dispute['event']}, AND THE AUDITOR TOOK IT BACK: it is evidence of nothing" if dispute["upheld"] else
                    f"disputed at event {dispute['event']}; the auditor that made the finding answered that it stands, and no judge ruled on it")
    return "; ".join(told)
