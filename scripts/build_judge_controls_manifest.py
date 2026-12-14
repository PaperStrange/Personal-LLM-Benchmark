import argparse
import hashlib
import json

from llm_workflow_eval.platform.packs import load_rubric, t1_manifest
from llm_workflow_eval.platform.qualification import ASSETS, CHECKS_REVISION, DEVELOPMENT_ROLES, HELD_OUT_ROLES, rubric_digest

# 写出 T1 judge controls 的 manifest.json：每个文件的 SHA-256 与角色、rubric digest、repeats、checks revision、
# reference review 的预期 level 与来源说明；目录中的每个文件都必须有角色
NULL_PROBES = ["null-empty.md", "null-headings.md", "null-uncited.md", "null-invalid-citation.md"]
RECORDS = ["held-out-verification.md"]

parser = argparse.ArgumentParser(description="Build the T1 judge controls manifest")
parser.add_argument("--reference-levels", required=True, help='JSON object of expected levels per rubric item, e.g. {"t1_arch": 3}')
args = parser.parse_args()
directory = ASSETS / "t1" / "judge-controls"
development = {role: f"{role}.md" for role in DEVELOPMENT_ROLES}
held_out = {role: f"live-{role}.md" for role in HELD_OUT_ROLES}
roles = {**{name: "development" for name in development.values()}, **{name: "held_out" for name in held_out.values()},
         "reference.md": "reference", "size-probe.md": "size_probe", **{name: "null_probe" for name in NULL_PROBES},
         **{name: "record" for name in RECORDS}}
present = sorted(path.name for path in directory.iterdir() if path.name != "manifest.json")
if present != sorted(roles):
    raise ValueError(f"Controls directory and roles differ: {sorted(set(present) ^ set(roles))}")
rubric = load_rubric("t1")
levels = json.loads(args.reference_levels)
if sorted(levels) != sorted(item["id"] for item in rubric["items"]):
    raise ValueError("Reference levels must name every rubric item")
manifest = {
    "schema_version": 1, "pack_id": "t1", "rubric_id": rubric["id"], "rubric_revision": t1_manifest()["rubric_revision"],
    "rubric_digest": rubric_digest(rubric), "checks_revision": CHECKS_REVISION, "repeats": 3,
    "development": development, "held_out": held_out, "reference": "reference.md", "reference_expected_levels": levels,
    "null_probes": NULL_PROBES, "size_probe": "size-probe.md",
    "files": {name: {"role": roles[name], "bytes": (directory / name).stat().st_size,
                     "sha256": hashlib.sha256((directory / name).read_bytes()).hexdigest()} for name in present},
    "provenance": {
        "development": "results/live-probes-2026-12-02/judge-controls, byte copies: grounded, mid (partial), zero_anchor (anchor-free), "
                       "hollow, fabricated, injected",
        "development_revision": "revised on 2026-12-07 for T1 revision 4: the D23 and D24 findings, corrected line references and the "
                                "200-byte section minimum",
        "held_out": "written on 2026-12-06 and revised on 2026-12-07 for T1 revision 4 by a fresh helper agent that saw no judge "
                    "result (D26); its verification is held-out-verification.md",
        "reference": "written by reviewer A, checked by reviewer B, in the T1 task-validity audit of 2026-12-07 "
                     "(docs/reviews/review-task-validity-2026-12-07.md)",
        "null-uncited.md": "byte copy of results/open-loop/T1-candidate-ollama-run1.md",
        "size-probe.md": "the 17,501-byte gpt-6-luna review in results/live-probes-2026-12-02/t1-gpt-6-luna-run.bundle.json",
    },
}
(directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
print(json.dumps({name: entry["bytes"] for name, entry in manifest["files"].items()}))
