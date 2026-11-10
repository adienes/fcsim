"""What the driver remembers for a seat about each opponent: read from the journal, and never more than the seat was shown."""

from __future__ import annotations

from test_briefing import _place
from test_hooks import database, pod_by_hand  # noqa: F401 - `database` is the fixture

from fcsim.play import memory


def a_turn_with_secrets(database, tmp_path):  # noqa: F811
    """The active player aims a spell at the next player's creature and a face-down one at the third, talks to the next
    player, looks at that player's hand, and holds a card nobody has seen."""
    pod = pod_by_hand(database, tmp_path)
    table = pod.sitting.table
    a, b, c = table.game.turn_order_from(table.game.turn.active)
    bolt, warp, _ = (_place(table, a, "hand", name)[0] for name in ("Lightning Bolt", "Time Warp", "Counterspell"))
    dwarves, = _place(table, b, "battlefield", "Seven Dwarves")
    _place(table, b, "hand", "Wrath of God")
    at = lambda obj: table.handles[a].of("c", obj.id)  # noqa: E731
    assert table.act(a, "cast", {"card": at(bolt), "targets": [{"object": at(dwarves)}], "payment": {"note": "free, for the test"}})["ok"]
    assert table.act(a, "cast", {"card": at(warp), "face_down": True, "targets": [{"seat": c}], "payment": {"note": "free"}, "because": "a test"})["ok"]
    assert table.act(a, "say", {"text": "Leave me alone and I leave you alone.", "to": [b]})["ok"]
    elves, = _place(table, a, "battlefield", "Llanowar Elves")
    assert table.act(a, "add_trigger", {"text": "A made-up trigger: put a counter on it.", "targets": [{"object": at(elves)}]})["ok"]
    assert table.act(a, "act", {"because": "A made-up effect.", "mutations": [{"op": "look", "seat": b, "because": "a made-up effect"}]})["ok"]
    for tool, args in (("declare_attackers", {"attacks": [{"attacker": 1, "target": {"seat": b}}, {"attacker": 2, "target": {"seat": b}}]}),
                       ("combat_damage", {"assignments": [{"source": 1, "target": {"seat": b}, "amount": 3}, {"source": 2, "target": {"obj": 5}, "amount": 2}]})):
        table.events.append({"n": len(table.events), "seat": a, "tool": tool, "args": args, "turn": 1, "step": tool, "public": ["(combat)"], "private": {},
                             "lints": [], "random": []})
    return pod, a, b, c


def test_each_opponent_is_remembered_in_a_few_lines_from_what_the_journal_shows(database, tmp_path):  # noqa: F811
    pod, a, b, c = a_turn_with_secrets(database, tmp_path)
    names = pod.sitting.names
    told, = [line for line in memory.opponents(pod.sitting.table, b) if line.startswith(f"- {names[a]}:")]
    assert "aimed at others: turn 1, Lightning Bolt at Seven Dwarves (yours); turn 1, a face-down spell at " + names[c] in told
    assert "Llanowar Elves" not in told                                              # aimed at its controller's own creature: not remembered
    assert 'said: turn 1, to you: "Leave me alone and I leave you alone."' in told and "combat damage dealt: 3 to you in 2 attack(s)" in told
    # The player who was spoken to remembers it against the speaker, and the speaker against whom it spoke to.
    mine, = [line for line in memory.opponents(pod.sitting.table, a) if line.startswith(f"- {names[b]}:")]
    assert 'said: turn 1, you to them: "Leave me alone' in mine and "in their hand, as you have seen: " in mine and "Wrath of God" in mine
    assert f"you alone saw: turn 1, The card(s) in {names[b]}'s hand: " in mine
    assert [line for line in memory.opponents(pod.sitting.table, a) if line.startswith(f"- {names[c]}:")] == [f"- {names[c]}: nothing of note yet."]
    # It opens a wake's briefing, above the seat's own notes, and is not said again when the wake carries on.
    briefing = pod.sitting.briefing(b)
    assert briefing.index("WHAT EACH OPPONENT HAS DONE THIS GAME") < briefing.index("YOUR NOTES") and told in briefing
    assert "WHAT EACH OPPONENT HAS DONE" not in pod.sitting.briefing(b, known=set())


def test_nothing_is_remembered_for_a_seat_that_the_seat_was_not_shown(database, tmp_path, monkeypatch):  # noqa: F811
    pod, a, b, c = a_turn_with_secrets(database, tmp_path)
    table, names = pod.sitting.table, pod.sitting.names
    for viewer in (a, b, c):
        text = "\n".join(memory.opponents(table, viewer))
        shown = " ".join(line for e in table.events for line in [*e["public"], *e["private"].get(str(viewer), [])])
        for obj in table.game.objects.values():
            if not obj.face_known_to(viewer) and obj.name not in shown:
                assert obj.name not in text, (names[viewer], obj.name)
    watcher = "\n".join(memory.opponents(table, c))
    assert "Time Warp" not in watcher and "Wrath of God" not in watcher and "Counterspell" not in watcher      # cast face down; looked at by another; never shown
    assert "a face-down spell at you" in watcher and f"Lightning Bolt at Seven Dwarves ({names[b]})" in watcher
    assert "Counterspell" not in "\n".join(memory.opponents(table, b)) and "Time Warp" not in "\n".join(memory.opponents(table, b))
    # An event a rewind abandoned is nobody's memory.
    spoken = next(e["n"] for e in table.events if e["tool"] == "say")
    monkeypatch.setattr(type(table), "undone", staticmethod(lambda events: {spoken}))
    assert "Leave me alone" not in "\n".join(memory.opponents(table, b))
