"""Evaluator v2 for the search pilot: gradient-boosted trees with monotone constraints, one utility per player, and a
softmax over the living players (a conditional logit), fitted on positions recorded with `fcsim forge pod --positions`.

usage: uv run --with lightgbm python scripts/fit_search_eval_gbm.py DIR [DIR ...] [--td 0.8] [--out FILE]

Each player's utility u(x_i) is a sum of trees over its own features (PositionFeatures: life, cards, board, and how they
compare with the table). P(i wins) = softmax over the living of u(x_i). The trees are constrained to be monotone in the
features a player is never worse off for having more of (life, cards, lands, mana, creatures, power, loyalty, extra
turns...) and never better off for (poison, commander damage, threat to it). "hand" enters as "cards", the cards in hand
and on the battlefield together, so a card moved from the hand to the battlefield is never worth less than it was in hand.

Targets: who won (plain outcomes), or with --td LAMBDA the TD(lambda) return: each position's target is the model's own
next-position probabilities blended with what follows, lambda^k down the game, ending in who won. The bootstrapped
predictions are out-of-fold (a model never predicts a game it was fitted on). Games are split into train and test by a
hash of the game's id; test metrics are always against who won.

The export is JSON the bridge evaluates (LearnedEval, "kind": "gbm"): every tree as flat arrays, and a few rows with the
utility LightGBM gives them, which the bridge checks on load.
"""
import argparse
import hashlib
import json
from pathlib import Path

try:
    import numpy as np
except ImportError:  # allows importing load() in minimal stdlib-only test environments
    np = None

INCREASING = {
    "life", "cards", "lands", "mana_sources", "mana", "creatures", "power", "evasive_power", "toughness",
    "creature_value", "noncreature_value", "planeswalkers", "loyalty", "artifacts", "enchantments", "commander_out",
    "extra_turns", "my_lethality", "power_over_table_life",
    "life_share", "lands_share", "mana_share", "creatures_share", "power_share", "evasive_power_share",
    "creature_value_share", "noncreature_value_share", "loyalty_share",
    # the tempo features (PositionFeatures.TEMPO), when recorded.
    # Held interaction features (untapped_mana, instants_in_hand) are intentionally left unconstrained (0) so a
    # refit model does not get a monotone incentive to hoard mana/instants instead of casting spells.
    "mana_next", "attack_power_next", "castable_next", "turns_soon",
}
DECREASING = {"poison", "cmdr_damage_max", "threat_to_me"}
# Left out: life_log (a tree needs no monotone transform of life), hand and hand_share (replaced by cards), library and
# graveyard (they move with every draw and every spell cast, so what they pick up is which decks draw and cast, not what
# a draw or a cast is worth), commander_casts (the tax; it rises when a commander dies, which is not what recasting does),
# my_lethality (power over the weakest opponent's life: it falls when that opponent is knocked out, so it paid the search
# to keep a player on 4 life alive rather than finish them).
DROPPED = {"life_log", "hand", "hand_share", "library", "graveyard", "commander_casts", "my_lethality"}
# cards = the hand plus the permanents counted one by one (PositionFeatures computes the same)
CARD_PARTS = ["hand", "lands", "creatures", "artifacts", "enchantments", "planeswalkers"]


def _load_jsonl(path: Path):
    lines = path.read_text(encoding="utf-8").splitlines()
    for idx, raw_line in enumerate(lines):
        line = raw_line.strip()
        if not line:
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            if idx == len(lines) - 1:
                continue
            raise
        if isinstance(data, dict):
            yield data


def load(dirs):
    """Games with a winner: per game its positions in order, each with the living seats, their features (all recorded
    features plus "cards"), the winner's seat, the round, and which input directory it came from.

    Supports both standard layout (`games/<id>/positions.json` + `result.json`) and `--compact-jsonl` layout
    (`results*.jsonl` + `positions/<game_id>.json`)."""
    names, games, skipped = None, [], {"draw": 0, "no positions": 0}
    seen_pos: set[Path] = set()
    seen_game_keys: set[tuple[Path, str]] = set()

    def ingest(pos: Path, res: dict, game_id_str: str, src_name: str, dedup_key: tuple[Path, str] | None = None):
        nonlocal names
        rp = pos.resolve()
        if rp in seen_pos or (dedup_key is not None and dedup_key in seen_game_keys):
            return
        seen_pos.add(rp)
        if dedup_key is not None:
            seen_game_keys.add(dedup_key)
        table = json.loads(pos.read_text(encoding="utf-8"))
        if names is None:
            names = list(table["features"])
        elif names != table["features"]:
            raise SystemExit(f"{pos}: a different feature list; fit games recorded by the same bridge together")
        winner = res.get("winner")
        if not winner or winner not in table["seats"]:
            skipped["draw"] += 1
            return
        w = table["seats"].index(winner)
        rows = []
        for row in table["rows"]:
            if row.get("final"):
                continue
            living = [i for i, f in enumerate(row["f"]) if f is not None]
            if w not in living or len(living) < 2:
                continue
            raw_x = [[float(v) for v in row["f"][i]] for i in living]
            rows.append({"living": living, "x": np.array(raw_x, dtype=float) if np is not None else raw_x,
                         "round": row["round"]})
        if not rows:
            skipped["no positions"] += 1
            return
        games.append({"id": game_id_str, "src": src_name,
                      "winner": w, "seats": len(table["seats"]), "rows": rows})

    for src in dirs:
        src_path = Path(src)
        for pos in sorted(src_path.rglob("positions.json")):
            res_path = pos.parent / "result.json"
            if not res_path.exists():
                continue
            res = json.loads(res_path.read_text(encoding="utf-8"))
            gid = res.get("game_id") or pos.parent.name
            dedup_key = (pos.parent.parent.parent.resolve(), str(gid)) if pos.parent.parent.name == "games" else None
            ingest(pos, res, str(pos.parent.relative_to(src_path)) + str(res.get("seed")), src_path.name, dedup_key)
        for jfile in sorted(src_path.rglob("results*.jsonl")):
            batch_root = jfile.parent
            pos_dir = batch_root / "positions"
            if not pos_dir.is_dir():
                continue
            for res in _load_jsonl(jfile):
                if res.get("kind", "game_result") != "game_result":
                    continue
                gid = res.get("game_id")
                if not gid:
                    continue
                pos = pos_dir / f"{gid}.json"
                if not pos.is_file():
                    continue
                game_id_str = str((batch_root / "games" / str(gid)).relative_to(src_path)) + str(res.get("seed"))
                ingest(pos, res, game_id_str, src_path.name, (batch_root.resolve(), str(gid)))

    if names is not None and "cards" not in names:
        at = [names.index(n) for n in CARD_PARTS]
        for g in games:
            for r in g["rows"]:
                if np is not None:
                    r["x"] = np.hstack([r["x"], r["x"][:, at].sum(axis=1, keepdims=True)])
                else:
                    r["x"] = [row + [sum(row[i] for i in at)] for row in r["x"]]
        names = names + ["cards"]
    return names, games, skipped


def split(games, fraction, salt=""):
    a, b = [], []
    for g in games:
        h = int(hashlib.sha256((salt + g["id"]).encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
        (b if h < fraction else a).append(g)
    return a, b


class Flat:
    """The rows of some games flattened to one row per (position, living player), grouped by position."""

    def __init__(self, games, cols):
        xs, grp, y, rnd, src = [], [], [], [], []
        k = 0
        for g in games:
            for r in g["rows"]:
                xs.append(r["x"][:, cols])
                grp.append(np.full(len(r["living"]), k))
                y.append(np.array([s == g["winner"] for s in r["living"]], dtype=float))
                rnd.append(r["round"])
                src.append(g["src"])
                k += 1
        self.X = np.vstack(xs)
        self.group = np.concatenate(grp)
        self.y = np.concatenate(y)
        self.round = np.array(rnd)
        self.src = np.array(src)
        self.n = k

    def softmax(self, u):
        m = np.full(self.n, -np.inf)
        np.maximum.at(m, self.group, u)
        e = np.exp(u - m[self.group])
        return e / np.bincount(self.group, e, self.n)[self.group]

    def log_loss(self, u, sel=None):
        p = self.softmax(u)
        ll = -np.bincount(self.group, self.y * np.log(np.maximum(p, 1e-12)), self.n)
        top = np.full(self.n, -np.inf)
        np.maximum.at(top, self.group, u)
        hit = np.bincount(self.group, self.y * (u >= top[self.group]), self.n) > 0
        sel = np.ones(self.n, dtype=bool) if sel is None else sel
        return float(ll[sel].mean()), float(hit[sel].mean())


def objective(flat, target):
    def obj(preds, _data):
        p = flat.softmax(preds)
        return p - target, np.maximum(p * (1 - p), 1e-6)
    return obj


PARAMS = {
    "learning_rate": 0.05, "num_leaves": 15, "min_data_in_leaf": 200, "lambda_l2": 1.0, "feature_fraction": 0.8,
    "bagging_fraction": 0.8, "bagging_freq": 1, "monotone_constraints_method": "advanced", "verbose": -1,
    "num_threads": 2, "seed": 1, "deterministic": True, "force_row_wise": True,
}


def train(flat, target, feats, rounds, valid=None):
    """Boosts `rounds` trees; with a validation set, returns the booster and the round with the best validation
    log-loss (against who won)."""
    import lightgbm as lgb

    mono = [1 if f in INCREASING else -1 if f in DECREASING else 0 for f in feats]
    params = dict(PARAMS, monotone_constraints=mono, objective=objective(flat, target))
    ds = lgb.Dataset(flat.X, label=flat.y, feature_name=feats, free_raw_data=False)
    best = [None, float("inf")]

    def track(env):
        if valid is not None and (env.iteration + 1) % 5 == 0:
            ll, _ = valid.log_loss(env.model.predict(valid.X, num_iteration=env.iteration + 1))
            if ll < best[1]:
                best[:] = [env.iteration + 1, ll]

    booster = lgb.train(params, ds, num_boost_round=rounds, callbacks=[track])
    return booster, best[0]


def td_targets(games, flat, u, lam):
    """TD(lambda) targets for the rows of `flat` (built from `games` in the same order), from the utilities u."""
    p = flat.softmax(u)
    out = np.zeros_like(p)
    start = np.searchsorted(flat.group, np.arange(flat.n))
    k = 0
    for g in games:
        idx = list(range(k, k + len(g["rows"])))
        k += len(g["rows"])
        full_next = np.zeros(g["seats"])
        full_next[g["winner"]] = 1.0  # after the last position: who won
        for t in reversed(idx):
            r = g["rows"][t - idx[0]]
            living = r["living"]
            tgt = full_next[living]
            tgt = tgt / tgt.sum() if tgt.sum() > 0 else np.full(len(living), 1 / len(living))
            out[start[t]:start[t] + len(living)] = tgt
            v = np.zeros(g["seats"])
            v[living] = p[start[t]:start[t] + len(living)]
            full_next = (1 - lam) * v + lam * full_next
    return out


def tree_export(booster, feats):
    trees = []
    for t in booster.dump_model()["tree_info"]:
        feat, thr, left, right, leaves = [], [], [], [], []

        def walk(node):
            if "leaf_index" in node or "leaf_value" in node and "split_feature" not in node:
                leaves.append(node["leaf_value"])
                return -len(leaves)  # ~leaf
            assert node["decision_type"] == "<=" and node.get("missing_type", "None") in ("None", "NaN"), node
            i = len(feat)
            feat.append(node["split_feature"])
            thr.append(node["threshold"])
            left.append(0)
            right.append(0)
            left[i] = walk(node["left_child"])
            right[i] = walk(node["right_child"])
            return i

        root = walk(t["tree_structure"])
        if root < 0:  # a single leaf
            trees.append({"feature": [], "threshold": [], "left": [], "right": [], "leaf": leaves})
        else:
            trees.append({"feature": feat, "threshold": thr, "left": left, "right": right, "leaf": leaves})
    return trees


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--td", type=float, default=None, help="TD(lambda) targets with this lambda (default: who won)")
    ap.add_argument("--td-iterations", type=int, default=2)
    ap.add_argument("--rounds", type=int, default=600, help="most trees; the number is chosen on a validation split")
    ap.add_argument("--compare", help="a linear weights file (position-weights.json) to score on the same test positions")
    ap.add_argument("--out")
    args = ap.parse_args()

    names, games, skipped = load(args.dirs)
    feats = [f for f in names if f not in DROPPED]
    cols = [names.index(f) for f in feats]
    train_games, test_games = split(games, 0.2)
    fit_games, val_games = split(train_games, 0.2, salt="valid:")
    tr, te, fit_f, val_f = (Flat(g, cols) for g in (train_games, test_games, fit_games, val_games))
    print(f"{len(games)} games ({len(train_games)} train, {len(test_games)} test), skipped {skipped}; "
          f"positions train {tr.n}, test {te.n}; {len(feats)} features")

    _, rounds = train(fit_f, fit_f.y, feats, args.rounds, valid=val_f)
    print(f"trees: {rounds} (best validation log-loss on who won)")
    target, label = tr.y, "who won"
    if args.td is not None:
        folds = 3
        for it in range(args.td_iterations):
            u = np.zeros(len(tr.y))
            k = 0
            offs = []
            for g in train_games:
                offs.append((k, k + sum(len(r["living"]) for r in g["rows"])))
                k = offs[-1][1]
            fold_of = [int(hashlib.sha256(("fold:" + g["id"]).encode()).hexdigest()[:8], 16) % folds for g in train_games]
            for f in range(folds):
                inside = np.zeros(len(tr.y), dtype=bool)
                for (a, b), fo in zip(offs, fold_of):
                    inside[a:b] = fo != f
                sub = Flat([g for g, fo in zip(train_games, fold_of) if fo != f], cols)
                sub_target = target[inside]
                b, _ = train(sub, sub_target, feats, rounds)
                u[~inside] = b.predict(tr.X[~inside])
            target = td_targets(train_games, tr, u, args.td)
            label = f"TD({args.td:g}), iteration {it + 1}"
            print(f"  targets: {label}")
    booster, _ = train(tr, target, feats, rounds)
    u_te = booster.predict(te.X)

    def report(u, flat):
        out = {"all": flat.log_loss(u)}
        for s in sorted(set(flat.src)):
            out[s] = flat.log_loss(u, flat.src == s)
        for a, b in [(1, 4), (5, 8), (9, 99)]:
            out[f"rounds {a}-{b}"] = flat.log_loss(u, (flat.round >= a) & (flat.round <= b))
        return out

    rep = report(u_te, te)
    uniform = report(np.zeros(len(te.y)), te)
    for k in rep:
        print(f"  {k:>22}: log-loss {rep[k][0]:.4f} top1 {rep[k][1]:.3f}   (uniform {uniform[k][0]:.4f})")
    if args.compare:
        lin = json.loads(Path(args.compare).read_text())
        lte = Flat(test_games, [names.index(f) for f in lin["features"]])
        u_lin = (lte.X - np.array(lin["mean"])) / np.where(np.array(lin["scale"]) == 0, 1, lin["scale"]) @ np.array(lin["weights"])
        old = report(u_lin, lte)
        for k in old:
            print(f"  {'linear ' + k:>22}: log-loss {old[k][0]:.4f} top1 {old[k][1]:.3f}")
    imp = booster.feature_importance("gain")
    order = np.argsort(-imp)
    print("gain: " + ", ".join(f"{feats[i]} {imp[i] / imp.sum():.2f}" for i in order[:12]))

    if args.out:
        trees = tree_export(booster, feats)
        rng = np.random.default_rng(0)
        pick = rng.choice(len(te.y), 8, replace=False)
        check = [{"x": [float(v) for v in te.X[i]], "u": float(u_te[i])} for i in pick]
        out = {
            "kind": "gbm",
            "model": "conditional logit: P(i wins) = softmax over the living of the sum of the trees' leaves for x_i",
            "features": feats,
            "monotone": {f: (1 if f in INCREASING else -1 if f in DECREASING else 0) for f in feats},
            "trees": trees,
            "check": check,
            "fit": {"targets": label, "games": len(games), "train_games": len(train_games), "test_games": len(test_games),
                    "positions_train": tr.n, "positions_test": te.n, "trees": rounds, "params": {k: v for k, v in PARAMS.items()},
                    "dirs": [Path(d).name for d in args.dirs],
                    "test": {k: {"log_loss": round(v[0], 4), "top1": round(v[1], 4)} for k, v in rep.items()}},
        }
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(out) + "\n")
        print(f"wrote {args.out} ({Path(args.out).stat().st_size // 1024} KiB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
