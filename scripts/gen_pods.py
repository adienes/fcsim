"""Random 3-opponent pods from the opponent decks already used in fcsim-forge pods files. Usage: gen_pods.py N FIRST_SEED OUT_FILE"""
import glob, json, random, sys
REPO = str(__import__("pathlib").Path(__file__).resolve().parents[1]) + "/"
n, seed0, out = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
names = {}
for f in glob.glob(REPO + "games/*/pods.json"):
    try:
        for p in json.load(open(f)):
            for path, name in zip(p["paths"], p["opponents"]): names[path] = name
    except Exception: pass
pool = sorted(p for p in names if "gandalf" not in p)
pods = []
for i in range(n):
    r = random.Random(seed0 + i)
    pick = r.sample(pool, 3)
    pods.append({"pod_idx": i + 1, "seed": seed0 + i, "opponents": [names[p] for p in pick], "paths": pick})
json.dump(pods, open(out, "w"), indent=1)
print(f"{n} pods from a pool of {len(pool)} decks -> {out}")
