"""What every list a tuning run plays is held to, and what it needs to know of the cards."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from collections.abc import Set as AbstractSet
from pathlib import Path
from typing import Any

from ...cards import CardDatabase, Decklist, Entry, normalize_name, parse_decklist, read_decklist, resolve
from ...cards.brackets import classify_bracket, fits_bracket
from ...workshop.project import DeckProject, deck_argument
from ...workshop.static import primary_type, roles
from ..engine.worker import ForgeWorker

BASIC_LANDS: frozenset[str] = frozenset(
    {
        "Plains",
        "Island",
        "Swamp",
        "Mountain",
        "Forest",
        "Wastes",
        "Snow-Covered Plains",
        "Snow-Covered Island",
        "Snow-Covered Swamp",
        "Snow-Covered Mountain",
        "Snow-Covered Forest",
        "Snow-Covered Wastes",
    }
)
_BASIC_LANDS_NORM: frozenset[str] = frozenset(normalize_name(n) for n in BASIC_LANDS)
_BRACKET_LIMITS: dict[int, tuple[int | None, int | None]] = {
    # bracket: (max_game_changers, max_permanent_fast_mana); None = unlimited
    1: (0, 0),
    2: (0, 0),
    3: (3, 0),
    4: (6, 3),
    5: (None, None),
}
_INTERACTION_ROLES = frozenset({"removal", "counterspell", "wipe"})

# Cards that wait in hand for something to answer: interaction, and protection cast at instant speed. Held unplayed and
# seldom cast is how they look when they work, so neither counts against them.
_REACTIVE_ROLES = _INTERACTION_ROLES | {"protection"}
_PROTECTION = re.compile(r"\b(?:gains?|have|has)\b[^.]*?\b(?:hexproof|indestructible|shroud|protection from)\b|\bphases? out\b",
                         re.IGNORECASE)


def grants_protection(oracle_text: str) -> bool:
    """Whether a card's text protects permanents or a player: hexproof, indestructible, shroud, protection, phasing out."""
    return bool(_PROTECTION.search(oracle_text))


def _card_roles(card: Any) -> set[str]:
    """`workshop.static.roles`, and `protection` for a protection spell cast at instant speed (Heroic Intervention,
    Teferi's Protection): an equipment that grants hexproof is not held for a response."""
    found = roles(card)
    if ("Instant" in card.types or "Flash" in card.keywords) and grants_protection(card.text):
        found.add("protection")
    return found


DECK_SIZE = 100  # a Commander deck: its commanders and its main deck together

# The rules text that lifts the singleton rule for a card: "A deck can have any number of cards named Relentless Rats",
# "A deck can have up to nine cards named Nazgûl".
_COPY_LIMIT = re.compile(r"\bA deck can have (?:any number of|up to (\w+)) cards? named\b", re.IGNORECASE)
_NUMBER_WORDS = {word: n for n, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen".split())}


def copy_limit(oracle_text: str) -> int | None:
    """How many cards of one name a deck may have by the card's own text: None for any number, 1 when the text says
    nothing (the singleton rule). A number the text spells in a way not understood here counts as 1, the strict reading."""
    found = _COPY_LIMIT.search(oracle_text)
    if found is None:
        return 1
    if found.group(1) is None:
        return None
    word = found.group(1).lower()
    return int(word) if word.isdigit() else _NUMBER_WORDS.get(word, 1)


def _bracket_signals(card_names: Sequence[str], card_db: CardDatabase | None) -> tuple[bool, int]:
    """Detect mass land denial and extra-turn card counts when `card_db` is available."""
    if card_db is None:
        return False, 0
    has_mld = False
    extra_turns = 0
    for name in card_names:
        card = card_db.find(name)
        if card is None:
            continue
        card_roles = roles(card)
        if "mass_land_denial" in card_roles:
            has_mld = True
        if "extra_turn" in card_roles:
            extra_turns += 1
    return has_mld, extra_turns


def two_card_combo_present(card_names: Sequence[str], combos: Sequence[Sequence[str]] | None) -> bool | None:
    """Whether a declared two-card combo is wholly in the deck; None when no combos were declared (unchecked)."""
    if combos is None:
        return None
    names = {normalize_name(card) for card in card_names}
    return any(len(combo) == 2 and all(normalize_name(card) in names for card in combo) for combo in combos)


def combo_locks(combos: Sequence[Sequence[str]] | None, main_cards: Sequence[str]) -> frozenset[str]:
    """The pieces of the declared combos that the deck runs. Locked, so no mutation or crossover splits a combo: a combo
    piece is judged by its combo, which a per-card cut cannot see."""
    in_deck = {normalize_name(card): card for card in main_cards}
    return frozenset(in_deck[norm] for combo in combos or () for card in combo if (norm := normalize_name(card)) in in_deck)


def classify_deck_bracket(card_names: Sequence[str], *, card_db: CardDatabase | None = None,
                          combos: Sequence[Sequence[str]] | None = None) -> dict:
    """Classify a Commander deck under Dec 14, 2026 WotC bracket rules via `fcsim.cards.brackets`."""
    has_mld, extra_turns = _bracket_signals(card_names, card_db)
    return classify_bracket(card_names, has_mld=has_mld, extra_turn_count=extra_turns,
                            has_two_card_combo=two_card_combo_present(card_names, combos))


def check_bracket_compliance(
    card_names: Sequence[str],
    target_bracket: int,
    *,
    card_db: CardDatabase | None = None,
    combos: Sequence[Sequence[str]] | None = None,
) -> tuple[bool, list[str]]:
    """Return `(ok, reasons)` checking whether `card_names` fits `target_bracket`."""
    if target_bracket not in _BRACKET_LIMITS:
        return False, [f"Unknown target bracket {target_bracket!r}; expected 1..5."]
    has_mld, extra_turns = _bracket_signals(card_names, card_db)
    return fits_bracket(card_names, target_bracket, has_mld=has_mld, extra_turn_count=extra_turns,
                        has_two_card_combo=two_card_combo_present(card_names, combos))


def load_pool_file(path: str | Path) -> list[str]:
    """Load candidate pool card names from a plain list or MTGO/Moxfield decklist file.

    Ignores blank lines and `#` / `//` comment lines, strips optional quantities and set tags,
    and deduplicates while preserving order.
    """
    raw_text = Path(path).read_text(encoding="utf-8-sig")
    cleaned_lines: list[str] = []
    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        cleaned_lines.append(line)
    if not cleaned_lines:
        return []
    dl = parse_decklist("\n".join(cleaned_lines))
    names: list[str] = []
    seen: set[str] = set()
    for entry in (*dl.main, *dl.sideboard, *dl.commanders):
        norm = normalize_name(entry.name)
        if norm not in seen:
            seen.add(norm)
            names.append(entry.name)
    return names


def validate_pool_cards(
    pool_cards: Sequence[str],
    commanders: Sequence[str],
    *,
    card_db: CardDatabase | None = None,
    forge_root: str | Path | None = None,
    check_forge: bool = False,
) -> tuple[list[str], list[str]]:
    """Filter a candidate gene pool for singleton, color identity, Commander legality, and Forge DB availability.

    Returns `(valid_cards, rejection_notes)`.
    """
    commander_norms = {normalize_name(c) for c in commanders}
    commander_identity: frozenset[str] = frozenset()
    if card_db is not None and commanders:
        colors: set[str] = set()
        for cname in commanders:
            card = card_db.find(cname)
            if card is not None:
                colors.update(card.color_identity)
        commander_identity = frozenset(colors)

    valid: list[str] = []
    rejected: list[str] = []
    seen: set[str] = set()

    for raw_name in pool_cards:
        name = raw_name.strip()
        if not name:
            continue
        norm = normalize_name(name)
        if norm in seen:
            rejected.append(f"{name}: duplicate in pool")
            continue
        if norm in commander_norms:
            rejected.append(f"{name}: already in command zone")
            continue
        seen.add(norm)

        if card_db is not None:
            card = card_db.find(name) or card_db.alias(name, online=False)
            if card is None:
                rejected.append(f"{name}: unknown card in CardDatabase")
                continue
            if card.legality != "legal":
                rejected.append(f"{card.name}: not legal in Commander ({card.legality})")
                continue
            if commanders and (extra := set(card.color_identity) - commander_identity):
                rejected.append(f"{card.name}: color identity {'/'.join(sorted(extra))} outside commander identity")
                continue
            canonical_norm = normalize_name(card.name)
            if canonical_norm in commander_norms:
                rejected.append(f"{card.name}: already in command zone")
                continue
            valid.append(card.name)
        else:
            valid.append(name)

    if check_forge and valid:
        with ForgeWorker(forge_root) as worker:
            res = worker.check_cards(valid)
        missing = {normalize_name(m) for m in (res.get("missing") or [])}
        if missing:
            kept: list[str] = []
            for card_name in valid:
                if normalize_name(card_name) in missing:
                    rejected.append(f"{card_name}: missing in MTG Forge card database")
                else:
                    kept.append(card_name)
            valid = kept

    return valid, rejected


def is_basic_land(name: str, card_db: CardDatabase | None = None) -> bool:
    if normalize_name(name) in _BASIC_LANDS_NORM:
        return True
    if card_db is not None:
        card = card_db.find(name)
        if card is not None:
            return card.is_basic
    return False


def is_land_name(
    name: str,
    *,
    card_db: CardDatabase | None = None,
    land_cards: AbstractSet[str] | None = None,
    role_map: dict[str, Any] | None = None,
) -> bool:
    norm = normalize_name(name)
    if land_cards is not None and (name in land_cards or norm in {normalize_name(c) for c in land_cards}):
        return True
    if role_map is not None:
        info = role_map.get(name)
        if isinstance(info, str):
            if info.casefold() == "land":
                return True
        elif isinstance(info, dict):
            if info.get("is_land") is True or str(info.get("role", "")).casefold() == "land":
                return True
            if info.get("is_land") is False:
                return False
    if card_db is not None:
        card = card_db.find(name)
        if card is not None:
            return card.is_land
    return norm in _BASIC_LANDS_NORM


def extract_role_and_mv(
    name: str,
    *,
    role_map: dict[str, Any] | None = None,
    card_db: CardDatabase | None = None,
) -> tuple[str, float | None, bool]:
    """Return `(coarse_role, mana_value_or_none, is_land)` for a card."""
    if role_map is not None and name in role_map:
        entry = role_map[name]
        if isinstance(entry, str):
            r = entry.casefold()
            return r, None, (r == "land")
        if isinstance(entry, dict):
            r = str(entry.get("role") or "synergy").casefold()
            mv = entry.get("mana_value")
            mv_f = float(mv) if mv is not None else None
            is_l = bool(entry.get("is_land", r == "land"))
            return r, mv_f, is_l

    if card_db is not None:
        card = card_db.find(name)
        if card is not None:
            if card.is_land:
                return "land", 0.0, True
            found = _card_roles(card)
            if "ramp" in found:
                coarse = "ramp"
            elif found & _INTERACTION_ROLES:
                coarse = "interaction"
            elif "draw" in found:
                coarse = "draw"
            elif "tutor" in found:
                coarse = "tutor"
            else:
                coarse = "synergy"
            return coarse, float(card.mana_value), False

    if normalize_name(name) in _BASIC_LANDS_NORM:
        return "land", 0.0, True
    return "synergy", None, False


def build_role_map(card_names: Iterable[str], card_db: CardDatabase | None = None) -> dict[str, dict]:
    """Classify cards into functional roles (`land`, `ramp`, `interaction`, `draw`, `tutor`, `synergy`) + mana value."""
    out: dict[str, dict] = {}
    for name in card_names:
        if name in out:
            continue
        if card_db is not None and (card := card_db.find(name)) is not None:
            found = _card_roles(card)
            if card.is_land:
                coarse = "land"
            elif "ramp" in found:
                coarse = "ramp"
            elif found & _INTERACTION_ROLES:
                coarse = "interaction"
            elif "draw" in found:
                coarse = "draw"
            elif "tutor" in found:
                coarse = "tutor"
            else:
                coarse = "synergy"
            out[name] = {
                "role": coarse,
                "roles": sorted(found),
                "is_land": card.is_land,
                "mana_value": float(card.mana_value),
                "primary_type": primary_type(card),
            }
        else:
            is_l = normalize_name(name) in _BASIC_LANDS_NORM
            out[name] = {
                "role": "land" if is_l else "synergy",
                "roles": [],
                "is_land": is_l,
                "mana_value": 0.0 if is_l else None,
                "primary_type": "Land" if is_l else "Other",
            }
    return out


def format_decklist_mtgo(commanders: Sequence[str], main_cards: Sequence[str]) -> str:
    """Serialize `(commanders, main_cards)` into canonical MTGO decklist text."""
    main_counts = Counter(main_cards)
    cmd_entries = tuple(Entry(1, name, 0) for name in commanders)
    main_entries = tuple(Entry(count, name, 0) for name, count in main_counts.items())
    return Decklist(commanders=cmd_entries, main=main_entries).to_mtgo()


def deck_diff_vs_base(base_main: Sequence[str], cand_main: Sequence[str]) -> dict[str, list[str]]:
    """Compute exact multiset diff `(removed, added)` of `cand_main` relative to `base_main`."""
    base_c = Counter(base_main)
    cand_c = Counter(cand_main)
    removed = sorted((base_c - cand_c).elements())
    added = sorted((cand_c - base_c).elements())
    return {"removed": removed, "added": added}


def deck_signature(main_cards: Sequence[str]) -> tuple[str, ...]:
    return tuple(sorted(normalize_name(c) for c in main_cards))


def validate_candidate(
    commanders: Sequence[str],
    main_cards: Sequence[str],
    *,
    target_bracket: int | None = 3,
    locked_cards: AbstractSet[str] = frozenset(),
    land_bounds: tuple[int, int] | None = None,
    card_db: CardDatabase | None = None,
    land_cards: AbstractSet[str] | None = None,
    role_map: dict[str, Any] | None = None,
    combos: Sequence[Sequence[str]] | None = None,
) -> tuple[bool, list[str]]:
    """Validate a candidate Commander deck against size, singleton, locked cards, land bounds, legality, and bracket rules.
    `combos` are the base deck's declared combos (deck.toml): without them two-card combos go unchecked."""
    issues: list[str] = []

    if not commanders:
        issues.append("Deck must have at least 1 commander.")
    elif len(commanders) > 2:
        issues.append(f"Deck has {len(commanders)} commanders; maximum is 2.")

    total = len(commanders) + len(main_cards)
    if total != DECK_SIZE:
        issues.append(f"Deck has {total} cards including commanders; expected exactly {DECK_SIZE}.")

    # Singleton check: basic lands are exempt, and a card's own text may allow more copies (when card_db is available)
    norm_counts: Counter[str] = Counter()
    display_name: dict[str, str] = {}
    for name in (*commanders, *main_cards):
        norm = normalize_name(name)
        norm_counts[norm] += 1
        display_name.setdefault(norm, name)

    for norm, count in norm_counts.items():
        if count <= 1:
            continue
        name = display_name[norm]
        if is_basic_land(name, card_db=card_db):
            continue
        card = card_db.find(name) if card_db is not None else None
        limit = copy_limit(card.text) if card is not None else 1
        if limit is None or count <= limit:
            continue
        allowed = "" if limit == 1 else f" (its text allows {limit})"
        issues.append(f"Singleton violation: {count} copies of {name}{allowed}.")

    # Locked cards check
    if locked_cards:
        present = set(norm_counts.keys())
        for locked in sorted(locked_cards):
            if normalize_name(locked) not in present:
                issues.append(f"Locked card missing: {locked}.")

    # Land bounds check
    if land_bounds is not None:
        lo, hi = land_bounds
        n_lands = sum(
            1
            for name in main_cards
            if is_land_name(name, card_db=card_db, land_cards=land_cards, role_map=role_map)
        )
        if not (lo <= n_lands <= hi):
            issues.append(f"Land count {n_lands} outside allowed bounds [{lo}, {hi}].")

    # CardDatabase legality & color identity check (only for cards present in card_db)
    if card_db is not None:
        cmd_cards = [card_db.find(c) for c in commanders]
        resolved_cmds = [c for c in cmd_cards if c is not None]
        identity = frozenset(col for c in resolved_cmds for col in c.color_identity) if resolved_cmds else None
        for name in main_cards:
            card = card_db.find(name)
            if card is None:
                continue
            if card.legality != "legal":
                issues.append(f"{card.name} is not legal in Commander ({card.legality}).")
            if identity is not None and (extra := set(card.color_identity) - identity):
                issues.append(
                    f"{card.name} color identity ({'/'.join(sorted(extra))}) outside commander identity."
                )

    # Dec 14, 2026 WotC Bracket compliance check
    if target_bracket is not None:
        ok_b, b_reasons = check_bracket_compliance([*commanders, *main_cards], target_bracket, card_db=card_db,
                                                   combos=combos)
        if not ok_b:
            issues.extend(b_reasons)

    return len(issues) == 0, issues


def reactive_cards(
    card_names: Iterable[str],
    *,
    role_map: dict[str, Any] | None = None,
    card_db: CardDatabase | None = None,
) -> frozenset[str]:
    """The reactive cards among `card_names`: removal, counterspells, wipes and instant-speed protection."""
    found: set[str] = set()
    for name in card_names:
        entry = role_map.get(name) if role_map is not None else None
        if isinstance(entry, str):
            card_roles = {entry.casefold()}
        elif isinstance(entry, dict):
            card_roles = {str(entry.get("role") or "").casefold(), *map(str, entry.get("roles") or ())}
        elif card_db is not None and (card := card_db.find(name)) is not None:
            card_roles = _card_roles(card)
        else:
            card_roles = set()
        if card_roles & (_REACTIVE_ROLES | {"interaction"}):
            found.add(name)
    return frozenset(found)


def load_base_deck(
    base_deck_path: Path,
    card_db: CardDatabase | None,
) -> tuple[list[str], list[str], DeckProject | None]:
    """Load commanders and flat main-deck card list from a deck project or `.txt` file."""
    list_path, project = deck_argument(base_deck_path)
    dl = read_decklist(list_path)
    if card_db is not None:
        resolved = resolve(dl, card_db, online=False)
        if not resolved.unknown and resolved.commanders:
            commanders = [c.name for c in resolved.commanders]
            main_cards = [c.name for c, qty in resolved.cards for _ in range(qty)]
            return commanders, main_cards, project
    commanders = [e.name for e in dl.commanders for _ in range(e.count)]
    main_cards = [e.name for e in dl.main for _ in range(e.count)]
    return commanders, main_cards, project
