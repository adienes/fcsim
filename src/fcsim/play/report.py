"""A pod's report as Markdown: the standings, what each player said it was doing, rules health, the rubric, usage."""

from __future__ import annotations

from ..agents import cost_summary
from ..audit import SERIOUS
from . import rubric


def render(report: dict) -> str:
    lines = [f"# Pod: {', '.join(report['seats'])}", "",
             f"Seed {report['seed']}. {report.get('rounds', '?')} rounds ({report['turns_played']} table turns). "
             + (f"Winner: {report['winner']}." if report["winner"] else "No winner yet."),
             "", "| Seat | Status | Life | Hand | Permanents | Commander casts | Commander damage taken |", "| --- | --- | --- | --- | --- | --- | --- |"]
    lines += [f"| {s['name']} | {s['status']} | {s['life']} | {s['hand']} | {s['permanents']} | "
              f"{', '.join(f'{k}: {v}' for k, v in s['commander_casts'].items()) or '-'} | "
              f"{', '.join(f'{k}: {v}' for k, v in s['commander_damage'].items()) or '-'} |" for s in report["standings"]]
    lines += ["", "## What each player said they were doing", ""]
    for entry in report["wakes"]:
        summary = " ".join(entry["summary"].split())
        if summary and entry["kind"] != "mulligan":
            lines.append(f"- Turn {entry['turn']}, **{report['seats'][entry['seat']]}** ({entry['kind']}): {summary}"
                         + (f" _({entry['forced']})_" if entry["forced"] else ""))
    serious = [(a["turn"], f) for a in report["audits"] for f in a.get("findings", []) if f["kind"] in SERIOUS]
    # The judge's rulings: on a finding a player contested, and on one that would have taken a player out of the game uncontested.
    second = [r for r in report.get("rulings", []) if r.get("kind") == "second_ruling"]
    rulings = [r for r in report.get("rulings", []) if r not in second]

    def decided(found: list[dict]) -> str:
        return ", ".join(f"{n} {d}" for d in ("uphold", "overrule", "amend") if (n := sum(1 for r in found if r["decision"] == d)))
    lines += ["", "## Rules health", "",
              f"The journal {report.get('journal', 'was not checked')}. {len(report['audits'])} audits; {len(serious)} finding(s); "
              + (f"{len(rulings)} contested ({decided(rulings)}); " if rulings else "")
              + (f"{len(second)} looked at a second time before a player was removed ({decided(second)}); " if second else "") +
              f"{sum(len(w['tool_errors']) for w in report['wakes'])} rejected tool call(s); "
              f"{sum(1 for w in report['wakes'] if w['forced'])} wake(s) the driver had to finish."]
    lines += [f"- Turn {turn}, {f['kind']}: {f['summary']}" for turn, f in serious]
    if report.get("ending"):
        lines += ["", f"**The ending {report['ending']}**" + (" Nothing can be corrected in a game that is over: read the result with that in mind."
                                                           if report["ending"].startswith("contested") else "")]
    lines += [f"- Turn {r['turn']}, the judge ({r['decision']}) on {report['seats'][r['seat']]}'s contest: {r['explanation']}" for r in rulings]
    lines += [f"- Turn {r['turn']}, the judge ({r['decision']}), asked before {r['losing']} was removed for a finding nobody had contested: {r['explanation']}"
              + ("" if r["decision"] == "uphold" else " What had been done for the finding was undone, and the game went on.") for r in second]
    if report.get("rubric"):
        lines += ["", rubric.render_markdown(report["rubric"]).rstrip()]
    usage = report["usage"]
    lines += ["", "## Usage", "", (f"{report['wall_seconds'] / 60:.0f} minutes on the clock ({report['wall_seconds'] / max(report['turns_played'], 1):.0f} s a "
                                     "table turn); " if "wall_seconds" in report else "") + f"{usage['calls']} model calls, {usage['seconds']:.0f} seconds of model time, "
              f"{cost_summary(usage)}.",
              "", _questions(report), "", "`log.md` has the play-by-play, table talk included."]
    if report["stopped"]:
        lines += ["", f"**Stopped early:** {report['stopped']}"]
    if report.get("verdict_cut_short"):
        cut = report["verdict_cut_short"]
        lines += ["", f"The game stopped while the audit of turn {cut['turn']} was being put into effect, so its corrections may not all have been "
                      "made. A resume asks for that audit again. What it had found:",
                  *(f"- {f['kind']}: {f['summary']}" for f in cut.get("findings", []) if f["kind"] in SERIOUS)]
    return "\n".join(lines) + "\n"


def _questions(report: dict) -> str:
    """The questions put to seats without tools, and those the driver did not put, by the rule that spared each."""
    asked, spared = report.get("triage", []), report.get("spared", {})
    return (f"{len(asked)} questions without tools ({sum(1 for q in asked if q.get('respond'))} answered with a response), "
            f"{sum(q.get('seconds') or 0 for q in asked):.0f} seconds"
            + ("; " + str(sum(spared.values())) + " more were not asked: " + ", ".join(f"{count} for {why}" for why, count in spared.items()) if spared else "") + ".")
