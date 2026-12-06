"""Save the live demo state as the new seed (data/seed.json), so Reset demo and the nightly reset keep it.

Exports from Firestore: every SOP area's published history (live + retired versions; open drafts are left out,
so a reset never leaves a draft blocking Train Saathi), settings modes/labels, and limits. Areas listed in
--promote are drafts that become live v<n> in the seed (recorded as published with their latest test result).

    .venv/bin/python -m scripts.export_seed --promote product_questions            # writes data/seed.json
    .venv/bin/python -m scripts.export_seed --promote product_questions --dry-run  # summary only
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from google.cloud import firestore

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app import config  # noqa: E402

SEED = ROOT / "data" / "seed.json"
RUNTIME_LIMIT_KEYS = {"published_at"}


def clean(d: dict) -> dict:
    return json.loads(json.dumps(d, default=str))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--promote", default="", help="comma list of draft-only SOP areas to seed as live")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    promote = {x.strip() for x in a.promote.split(",") if x.strip()}
    db = firestore.Client(project=config.PROJECT)
    seed = json.loads(SEED.read_text())
    out: list[str] = []

    # ---- SOPs
    vers = [clean(d.to_dict()) for d in db.collection("sop_versions").stream()]
    by_area: dict[str, list[dict]] = {}
    for v in vers:
        by_area.setdefault(v["area"], []).append(v)
    old = {(s["area"], s["version"]): s for s in seed["sops"]}
    old_live = {s["area"]: s["version"] for s in seed["sops"] if s["status"] == "live"}
    order = list(dict.fromkeys([s["area"] for s in seed["sops"]] + sorted(by_area)))
    new_sops: list[dict] = []
    now = int(time.time() * 1000)
    for area in order:
        vs = sorted(by_area.get(area, []), key=lambda v: v["version"])
        live = [v for v in vs if v["status"] == "live"]
        if not live and area in promote:
            d = [v for v in vs if v["status"] == "draft"][-1]
            t = d.get("last_test") or {}
            tested = bool(t)
            d.update(status="live", published_at=now, published_by="Manager (demo seed, 6 Dec)",
                     tests_passed=t.get("passed_count") if tested else None, tests_total=t.get("total") if tested else None,
                     tests_label=f"{t.get('passed_count')} of {t.get('total')} tests passing" if tested else "not tested",
                     published_with_override=not t.get("passed", False),
                     override_note="Saved as live in the demo seed (6 Dec)")
            live = [d]
        if not live:
            out.append(f"SOP {area}: no live version, left out")
            continue
        keep = [v for v in vs if v["status"] == "retired" or v is live[0] or v.get("version") == live[0]["version"]]
        keep = sorted({v["version"]: v for v in keep}.values(), key=lambda v: v["version"])
        for v in keep:
            v.pop("id", None)
        new_sops += keep
        lv = live[0]["version"]
        if area not in old_live:
            out.append(f"SOP {area}: NEW, live v{lv}" + (" (promoted from draft)" if area in promote else ""))
        elif old_live[area] != lv or old.get((area, lv), {}).get("steps") != live[0].get("steps"):
            out.append(f"SOP {area}: live v{old_live[area]} -> v{lv} ({len(keep)} versions in history)")
        dropped = [v["version"] for v in vs if v["status"] == "draft" and not (area in promote and v is live[0])]
        if dropped:
            out.append(f"SOP {area}: open draft(s) v{', v'.join(map(str, dropped))} not seeded")

    # ---- settings
    live_st = {d.id: clean(d.to_dict()) for d in db.collection("settings").stream()}
    new_st = []
    for s in seed["settings"]:
        l = live_st.get(s["key"], s)
        if l.get("mode") != s["mode"]:
            out.append(f"Setting {s['key']}: {s['mode']} -> {l['mode']}")
        if l.get("label") != s["label"]:
            out.append(f"Setting {s['key']} label: '{s['label']}' -> '{l['label']}'")
        new_st.append({**s, **{k: l[k] for k in ("mode", "label", "visible", "tool") if k in l}})
    for k, l in live_st.items():
        if k not in {s["key"] for s in seed["settings"]}:
            new_st.append(l)
            out.append(f"Setting {k}: NEW ({l.get('mode')})")

    # ---- limits
    lim = {k: v for k, v in clean(db.collection("config").document("limits").get().to_dict()).items()
           if k not in RUNTIME_LIMIT_KEYS}
    for k in sorted(set(lim) | set(seed["limits"])):
        if lim.get(k) != seed["limits"].get(k):
            out.append(f"Limit {k}: {seed['limits'].get(k)} -> {lim.get(k)}")

    print("\n".join(out) or "No changes")
    if a.dry_run:
        return
    seed["sops"], seed["settings"], seed["limits"] = new_sops, new_st, lim
    SEED.write_text(json.dumps(seed, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {SEED.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
