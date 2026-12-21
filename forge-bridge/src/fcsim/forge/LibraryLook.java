package fcsim.forge;

import forge.game.ability.ApiType;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;

import java.util.Set;

/**
 * What a spell or ability lets someone see of one player's library, read from its script: a search of all of it
 * ({@code search}), a search for lands only ({@code landSearch}: fetchlands, Land Tax, landcycling), or its top
 * {@code topDepth} cards ({@code topReason}: scry, surveil, dig or draw; null for none). Read from the script and not from
 * the cards offered, so what it says never depends on which card sits in a slot.
 */
record LibraryLook(boolean search, boolean landSearch, int topDepth, String topReason, boolean complexSubAbility) {

    /** What {@code rootSa} and its sub-abilities show of {@code owner}'s library. */
    static LibraryLook of(SpellAbility rootSa, Player owner) {
        boolean byOwner = rootSa.getActivatingPlayer() != null
                && owner.getName().equals(rootSa.getActivatingPlayer().getName());
        boolean search = false;
        boolean landSearch = false;
        int depth = 0;
        String reason = null;
        boolean complex = false;
        for (SpellAbility sa = rootSa; sa != null; sa = sa.getSubAbility()) {
            ApiType api = sa.getApi();
            if (api == null) continue;
            boolean originHasLibrary = false;
            for (String part : sa.getParamOrDefault("Origin", "").split(",")) {
                originHasLibrary |= "Library".equalsIgnoreCase(part.trim());
            }
            if ((api == ApiType.ChangeZone || api == ApiType.ChangeZoneAll) && originHasLibrary) {
                if (!byOwner && !canSearchOpponentLibrary(sa, owner)) {
                    continue;
                }
                // Check if EVERY comma-separated ChangeType clause is strictly a land type (fixes fetchlands!)
                if (isStrictLandOnlyChangeType(sa.getParamOrDefault("ChangeType", ""))) {
                    landSearch = true;
                } else {
                    search = true;
                }
            } else if (byOwner && api == ApiType.Scry) {
                depth = Math.max(depth, parseDepth(sa.getParam("ScryNum"), 4));
                reason = "scry";
            } else if (byOwner && api == ApiType.Surveil) {
                depth = Math.max(depth, parseDepth(sa.getParam("Amount"), 4));
                reason = "surveil";
            } else if (byOwner && api == ApiType.Dig) {
                depth = Math.max(depth, parseDepth(sa.getParam("DigNum"), 7));
                reason = "dig";
            } else if (byOwner && api == ApiType.Draw) {
                int nDraw = parseDepth(sa.getParam("NumCards"), 1);
                if (nDraw >= 2 || rootSa.getSubAbility() != null) {
                    depth = Math.max(depth, nDraw);
                    reason = "draw";
                }
            } else if (sa != rootSa) {
                complex = true;
            }
        }
        return new LibraryLook(search, landSearch, depth, reason, complex);
    }

    private static final Set<String> LAND_TYPES = Set.of(
            "land", "plains", "island", "swamp", "mountain", "forest",
            "desert", "gate", "locus", "cave", "sphere", "town");

    /** True iff an opponent's library-searching ChangeZone sub-ability can search {@code target}'s library. */
    private static boolean canSearchOpponentLibrary(SpellAbility sa, Player target) {
        if (sa.usesTargeting()) {
            if (sa.getTargets() != null && !sa.getTargets().isEmpty()) {
                return sa.getTargets().contains(target);
            }
            return true;
        }
        // In Forge ChangeZone scripts, omitted Defined$ (or Defined$ You) searches only the activating player.
        String defined = sa.getParamOrDefault("Defined", "").trim().toLowerCase();
        if (!defined.isEmpty() && !defined.equals("you")) {
            return true;
        }
        String ct = sa.getParamOrDefault("ChangeType", "").toLowerCase();
        return ct.contains("oppown") || ct.contains("targeted");
    }

    /** True iff ChangeType is non-empty and EVERY comma-separated alternative is strictly a land type (incl. basic subtypes). */
    static boolean isStrictLandOnlyChangeType(String changeType) {
        if (changeType == null || changeType.isBlank()) return false;
        String[] clauses = changeType.split(",");
        boolean sawAny = false;
        for (String raw : clauses) {
            String c = raw.trim().toLowerCase();
            if (c.isEmpty()) continue;
            sawAny = true;
            boolean hasLandType = false;
            for (String tok : c.split("\\.")) {
                String t = tok.trim();
                if (t.isEmpty()) continue;
                if (t.equals("nonland") || t.startsWith("!land")) {
                    return false;
                }
                if (LAND_TYPES.contains(t)) {
                    hasLandType = true;
                }
            }
            if (!hasLandType) {
                return false;
            }
        }
        return sawAny;
    }

    private static int parseDepth(String raw, int fallback) {
        if (raw == null || raw.isBlank()) return fallback;
        try {
            return Math.max(1, Integer.parseInt(raw.trim()));
        } catch (NumberFormatException ignored) {
            return fallback;
        }
    }
}
