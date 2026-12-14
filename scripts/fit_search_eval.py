"""Fit the search pilot's position evaluator from recorded games.

The evaluator is a conditional logit: P(player i wins | position) = softmax over the living players of w . x_i, where x_i
are player i's standardized position features (forge-bridge PositionFeatures, recorded with `fcsim forge pod --positions`).
That is the same win-probability vector SearchEval returns, with weights fitted on who actually won instead of Forge's
GameStateEvaluator score and a fixed temperature.

Games are split into train and test by game. Games that hit the round cap have no winner and are left out: a capped
game ends by the clock, not by play, and sharing it among the living would teach the model that a stalled table is
even, when the cap is an artefact of the test, not of Magic.

Run with numpy and scipy, which the package itself does not need:

    uv run --with numpy --with scipy python scripts/fit_search_eval.py GAMES_DIR... --out forge-bridge/eval/position-weights.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from scipy.optimize import minimize

BUCKETS = [(1, 4), (5, 8), (9, 12), (13, 99)]
GSE_TEMPERATURE = 2000.0  # SearchConfig's default for the Forge evaluator
GSE_EXTRA_TURN = 300.0


def load(dirs: list[str]):
    """One record per (game, recorded position) with a winner: features of the living, the winner's index among them,
    the round, and Forge's scores."""
    names = None
    games = []
    skipped = {"draw": 0, "no positions": 0, "winner not seated": 0}
    for d in dirs:
        for pos in sorted(Path(d).rglob("positions.json")):
            res_path = pos.parent / "result.json"
            if not res_path.exists():
                continue
            res = json.loads(res_path.read_text())
            table = json.loads(pos.read_text())
            if names is None:
                names = table["features"]
            elif names != table["features"]:
                raise SystemExit(f"{pos}: a different feature list; record all games with the same bridge")
            winner = res.get("winner")
            if not winner:
                skipped["draw"] += 1
                continue
            if winner not in table["seats"]:
                skipped["winner not seated"] += 1
                continue
            w = table["seats"].index(winner)
            rows = []
            for row in table["rows"]:
                if row.get("final"):
                    continue
                living = [i for i, f in enumerate(row["f"]) if f is not None]
                if w not in living or len(living) < 2:
                    continue
                rows.append({
                    "x": np.array([row["f"][i] for i in living], dtype=float),
                    "y": living.index(w),
                    "round": row["round"],
                    "gse": np.array([(row["gse"][i] or 0) for i in living], dtype=float),
                    "extra": np.array([row["f"][i][names.index("extra_turns")] for i in living], dtype=float),
                })
            if not rows:
                skipped["no positions"] += 1
                continue
            key = str(pos.parent.relative_to(Path(d))) + str(res.get("seed"))
            games.append({"id": key, "rows": rows, "decks": table["seats"]})
    return names, games, skipped


def split(games, test_fraction=0.2, salt=""):
    """Games into (train, test) by a hash of each game's id: stable as games are added. A split inside the training
    games needs another salt, or it would only see the slice of hashes just above the outer cut."""
    train, test = [], []
    for g in games:
        h = int(hashlib.sha256((salt + g["id"]).encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
        (test if h < test_fraction else train).append(g)
    return train, test


def pack(games, mean=None, scale=None):
    """Padded arrays: X [rows, 4, d], mask [rows, 4], y [rows], round [rows], baseline logits [rows, 4]."""
    rows = [r for g in games for r in g["rows"]]
    d = rows[0]["x"].shape[1]
    n = len(rows)
    X = np.zeros((n, 4, d))
    M = np.zeros((n, 4), dtype=bool)
    y = np.zeros(n, dtype=int)
    rnd = np.zeros(n, dtype=int)
    B = np.zeros((n, 4))
    for k, r in enumerate(rows):
        m = len(r["x"])
        X[k, :m] = r["x"]
        M[k, :m] = True
        y[k] = r["y"]
        rnd[k] = r["round"]
        B[k, :m] = (r["gse"] + GSE_EXTRA_TURN * r["extra"]) / GSE_TEMPERATURE
    if mean is None:
        flat = X[M]
        mean = flat.mean(axis=0)
        scale = flat.std(axis=0)
        scale[scale == 0] = 1.0
    Xs = (X - mean) / scale
    Xs[~M] = 0
    return Xs, M, y, rnd, B, mean, scale


def log_softmax(logits, M):
    z = np.where(M, logits, -np.inf)
    zmax = z.max(axis=1, keepdims=True)
    lse = zmax + np.log(np.exp(z - zmax).sum(axis=1, keepdims=True))
    return np.where(M, z - lse, -np.inf)


# Monotone priors: more of a resource is never worse for its owner, more of a liability never better. They are bounds on
# the weights (the features are standardized by a positive scale, so the sign carries over). A feature not named here is
# free: its sign is the data's.
NONNEGATIVE = {
    "life", "life_log", "hand", "lands", "mana_sources", "mana", "creatures", "power", "evasive_power", "toughness",
    "creature_value", "noncreature_value", "planeswalkers", "loyalty", "artifacts", "enchantments", "commander_out",
    "extra_turns", "my_lethality", "power_over_table_life",
    "life_share", "hand_share", "lands_share", "mana_share", "creatures_share", "power_share", "evasive_power_share",
    "creature_value_share", "noncreature_value_share", "loyalty_share",
}
NONPOSITIVE = {"poison", "cmdr_damage_max", "threat_to_me"}
# Permanents counted one by one. With --deploy, each is worth at least as much as a card in hand: the model is fitted with
# "hand" replaced by the count of all of them and the hand together (a card cast stays a card), and these counts' own
# weights bounded >= 0, so a card put onto the battlefield never lowers its owner's value. Then mapped back to the features
# the bridge computes, which is exact (a linear change of variables).
DEPLOYED = ["lands", "creatures", "artifacts", "enchantments", "planeswalkers"]


def sign_bounds(names):
    out = []
    for nm in names:
        base = nm.split("*")[0]
        out.append((0.0, None) if base in NONNEGATIVE else (None, 0.0) if base in NONPOSITIVE else (None, None))
    return out


def fit(X, M, y, lam, bounds=None):
    n, _, d = X.shape

    def f(w):
        lp = log_softmax(X @ w, M)
        nll = -lp[np.arange(n), y].sum() / n
        p = np.where(M, np.exp(lp), 0.0)
        # gradient of the mean negative log-likelihood: E_p[x] - x_y
        g = (np.einsum("nk,nkd->d", p, X) - X[np.arange(n), y].sum(axis=0)) / n
        return nll + 0.5 * lam * w @ w, g + lam * w

    res = minimize(f, np.zeros(d), jac=True, method="L-BFGS-B", bounds=bounds, options={"maxiter": 2000})
    return res.x


def metrics(logits, M, y, rnd, uniform=False):
    """Held-out log-loss and top-1 accuracy, overall and by round. For the uniform guess top-1 is its expected
    accuracy, 1 over the number of living players (an argmax of equal logits would always name the first seat)."""
    lp = log_softmax(logits, M)
    n = len(y)
    out = {}
    for name, sel in [("all", np.ones(n, dtype=bool))] + [(f"rounds {a}-{b if b < 99 else '+'}", (rnd >= a) & (rnd <= b)) for a, b in BUCKETS]:
        if not sel.any():
            continue
        ll = -lp[sel][np.arange(sel.sum()), y[sel]].mean()
        if uniform:
            top = (1.0 / M[sel].sum(axis=1)).mean()
        else:
            top = (np.where(M[sel], logits[sel], -np.inf).argmax(axis=1) == y[sel]).mean()
        out[name] = {"positions": int(sel.sum()), "log_loss": round(float(ll), 4), "top1": round(float(top), 4)}
    return out


RAW_COUNT = 25  # PositionFeatures.RAW: the per-player features; then SHARED shares, then VERSUS
SHARED = ["life", "hand", "lands", "mana", "creatures", "power", "evasive_power", "creature_value", "noncreature_value", "loyalty"]


def features_from_raw(raw, names):
    """PositionFeatures.table's shares and comparisons, recomputed from the living players' raw features (rows of
    RAW_COUNT), so a move can be applied to a recorded position."""
    ri = {nm: i for i, nm in enumerate(names[:RAW_COUNT])}
    n = len(raw)
    tot = raw.sum(axis=0)
    out = np.zeros((n, len(names)))
    out[:, :RAW_COUNT] = raw
    k = RAW_COUNT
    for nm in SHARED:
        j = ri[nm]
        out[:, k] = raw[:, j] / tot[j] if tot[j] > 0 else 1.0 / n
        k += 1
    life, power = raw[:, ri["life"]], raw[:, ri["power"]]
    table_life = np.maximum(life, 0).sum()
    for i in range(n):
        others = [j for j in range(n) if j != i]
        max_opp_power = max((power[j] for j in others), default=0.0)
        weakest = min((life[j] for j in others), default=None)
        out[i, k] = min(5, max_opp_power / max(1, life[i]))
        out[i, k + 1] = 0 if weakest is None else min(5, power[i] / max(1, weakest))
        out[i, k + 2] = min(5, power[i] / max(1, table_life - max(life[i], 0)))
    return out


def move_values(games, names, keep, mean, scale, w):
    """The model's change in the mover's probability of winning for a few plain moves, applied to the active player of
    every test position from round 3 on: what the search sees when it compares a play with passing."""
    ri = {nm: i for i, nm in enumerate(names[:RAW_COUNT])}
    rows = [r for g in games for r in g["rows"] if r["round"] >= 3]
    allx = np.vstack([r["x_full"] for r in rows])
    cv = allx[:, ri["creature_value"]].sum() / max(1, allx[:, ri["creatures"]].sum())
    nv = allx[:, ri["noncreature_value"]].sum() / max(1, (allx[:, ri["artifacts"]] + allx[:, ri["enchantments"]]).sum())
    moves = {
        "land drop (hand -1, land +1)": {"hand": -1, "lands": 1, "mana": 1},
        f"3/3 creature cast (value {cv:.0f})": {"hand": -1, "creatures": 1, "power": 3, "toughness": 3, "creature_value": cv},
        f"mana rock cast (value {nv:.0f})": {"hand": -1, "mana_sources": 1, "mana": 1, "artifacts": 1, "noncreature_value": nv},
        "sorcery resolved, no lasting effect": {"hand": -1, "graveyard": 1},
        "draw a card": {"hand": 1, "library": -1},
        "extra turn pending": {"extra_turns": 1},
        "commander recast": {"commander_out": 1, "commander_casts": 1},
    }
    out = {}
    for label, delta in moves.items():
        diffs = []
        for r in rows:
            raw = r["x_full"][:, :RAW_COUNT].copy()
            act = [i for i in range(len(raw)) if raw[i, ri["is_active"]] == 1]
            if not act:
                continue
            i = act[0]
            if delta.get("hand", 0) < 0 and raw[i, ri["hand"]] < 1:
                continue
            before = features_from_raw(raw, names)
            raw2 = raw.copy()
            for nm, dv in delta.items():
                raw2[i, ri[nm]] += dv
            raw2[i, ri["life_log"]] = np.log1p(max(0, raw2[i, ri["life"]]))
            after = features_from_raw(raw2, names)
            p = []
            for feats in (before, after):
                z = ((feats[:, keep] - mean) / scale) @ w
                z = np.exp(z - z.max())
                p.append(z[i] / z.sum())
            diffs.append(100 * (p[1] - p[0]))
        out[label] = float(np.mean(diffs)) if diffs else float("nan")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dirs", nargs="+", help="directories holding games recorded with --positions")
    ap.add_argument("--out", help="write the fitted weights here (JSON)")
    ap.add_argument("--drop", nargs="*", default=[], help="features to leave out")
    ap.add_argument("--signs", action="store_true",
                    help="bound each resource feature's weight to be >= 0 and each liability's to be <= 0 (NONNEGATIVE, "
                    "NONPOSITIVE): a prior that more of a resource is never worse for its owner")
    ap.add_argument("--deploy", action="store_true",
                    help="a land, creature, artifact, enchantment or planeswalker on the battlefield is worth at least a card "
                    "in hand, per unit (DEPLOYED); implies --signs")
    ap.add_argument("--round-interactions", action="store_true",
                    help="also fit each feature times round/10 (named 'feature*round'), so a feature's weight can change as "
                    "the game goes on")
    args = ap.parse_args()

    names, games, skipped = load(args.dirs)
    if not games:
        raise SystemExit("no games with positions and a winner")
    keep = [i for i, nm in enumerate(names) if nm not in args.drop]
    for g in games:
        for r in g["rows"]:
            r["x_full"] = r["x"]
            r["x"] = r["x"][:, keep]
            if args.round_interactions:
                r["x"] = np.hstack([r["x"], r["x"] * (r["round"] / 10.0)])
    all_names = list(names)
    names = [names[i] for i in keep]
    if args.round_interactions:
        names = names + [f"{nm}*round" for nm in names]
    if args.deploy:
        if args.round_interactions:
            raise SystemExit("--deploy does not combine with --round-interactions")
        args.signs = True
        hand_at = names.index("hand")
        deployed_at = [names.index(nm) for nm in DEPLOYED if nm in names]
        for g in games:
            for r in g["rows"]:
                r["x_kept"] = r["x"]
                r["x"] = r["x"].copy()
                r["x"][:, hand_at] += r["x"][:, deployed_at].sum(axis=1)
    bounds = sign_bounds(names) if args.signs else None
    train, test = split(games)
    Xtr, Mtr, ytr, rtr, Btr, mean, scale = pack(train)
    Xte, Mte, yte, rte, Bte, _, _ = pack(test, mean, scale)

    # the L2 strength, chosen on a held-out fifth of the training games
    inner_train, inner_val = split(train, 0.25, salt="lambda:")
    Xa, Ma, ya, ra, _, ma, sa = pack(inner_train)
    Xv, Mv, yv, rv, _, _, _ = pack(inner_val, ma, sa)
    best = None
    for lam in (1e-4, 1e-3, 1e-2, 1e-1, 0.3, 1.0, 3.0):
        w = fit(Xa, Ma, ya, lam, bounds)
        ll = metrics(Xv @ w, Mv, yv, rv)["all"]["log_loss"]
        print(f"lambda {lam:g}: validation log-loss {ll}")
        if best is None or ll < best[1]:
            best = (lam, ll)
    lam = best[0]
    w = fit(Xtr, Mtr, ytr, lam, bounds)

    if args.deploy:
        # back to the bridge's features: hand's weight per card is the cards count's, each permanent count's adds to it
        u = w / scale
        u[deployed_at] += u[hand_at]
        for g in games:
            for r in g["rows"]:
                r["x"] = r["x_kept"]
        logits_before = Xte @ w
        Xtr, Mtr, ytr, rtr, Btr, mean, scale = pack(train)
        Xte, Mte, yte, rte, Bte, _, _ = pack(test, mean, scale)
        w = u * scale
        # the same model: each position's logits move by one constant (the means), which the softmax ignores
        shift = np.where(Mte, Xte @ w - logits_before, np.nan)
        assert np.nanmax(np.nanmax(shift, axis=1) - np.nanmin(shift, axis=1)) < 1e-6

    uniform = np.zeros_like(Bte)
    # Forge's score with its temperature fitted on the same training games, so the comparison is not just about T=2000
    a = fit(Btr[..., None], Mtr, ytr, 0.0)[0]
    report = {
        "learned": metrics(Xte @ w, Mte, yte, rte),
        "forge_gse_softmax": metrics(Bte, Mte, yte, rte),
        f"forge_gse_fitted_T{GSE_TEMPERATURE / a:.0f}": metrics(a * Bte, Mte, yte, rte),
        "uniform": metrics(uniform, Mte, yte, rte, uniform=True),
    }
    print(f"\n{len(games)} games with a winner ({len(train)} train, {len(test)} test); skipped {skipped}")
    print(f"positions: train {len(ytr)}, test {len(yte)}; lambda {lam:g}")
    for bucket in report["learned"]:
        cells = "  ".join(f"{k}: ll {v[bucket]['log_loss']:.3f} top1 {v[bucket]['top1']:.3f}" for k, v in report.items())
        print(f"{bucket:>12} (n={report['learned'][bucket]['positions']}): {cells}")
    order = np.argsort(-np.abs(w))
    print("\nlargest weights (per standard deviation):")
    for i in order[:15]:
        print(f"  {names[i]:>24} {w[i]:+.3f}")

    if not args.round_interactions:
        print("\nwhat a move is worth to its maker (mean change in P(win), percentage points, over test positions):")
        for label, dv in move_values(test, all_names, keep, mean, scale, w).items():
            print(f"  {label:>44}: {dv:+.2f}")

    if args.out:
        decks = sorted({dk for g in games for dk in g["decks"]})
        out = {
            "model": "conditional logit: P(i wins) = softmax over the living of sum_k weights[k] * (x_i[k] - mean[k]) / scale[k]",
            "features": names,
            "mean": [round(float(v), 6) for v in mean],
            "scale": [round(float(v), 6) for v in scale],
            "weights": [round(float(v), 6) for v in w],
            "fit": {
                "games": len(games), "train_games": len(train), "test_games": len(test), "positions_train": int(len(ytr)),
                "positions_test": int(len(yte)), "decks": len(decks), "skipped": skipped, "l2": lam, "test": report,
            },
        }
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(out, indent=1) + "\n")
        print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
