# Register a workflow pack

Local manifests define T1-style source review tasks without loading arbitrary code. Registration snapshots inputs under `DATA_DIR/packs/ID`; existing IDs cannot be overwritten. Choose a new ID when revising a task.

Put `manifest.json`, source files, a prompt and a rubric together:

```json
{
  "schema_version": 1,
  "id": "billing-review-v1",
  "name": "Billing review",
  "revision": "1",
  "files": ["billing.py", "db.py"],
  "prompt_file": "prompt.md",
  "rubric_file": "rubric.json",
  "scorer_id": "t1_gates",
  "sections": {
    "architecture": "architecture",
    "risks": "risks"
  },
  "anchors": ["billing.py:5", "db.py:12"],
  "max_evidence_bytes": 1000000
}
```

Source paths must remain inside the manifest directory. Only `files` are supplied as candidate source context. Prompts should request the specified headings and exact `file:line` citations. The rubric stays judge-side. Citation coverage measures references to anchors, not semantic understanding of their defects.

A minimal rubric follows the registered structured/Decisions mapping:

```json
{
  "id": "billing-review",
  "revision": "1",
  "items": [
    {
      "id": "grounded",
      "kind": "predicate",
      "weight": 1,
      "instructions": "The review accurately describes the supplied source code."
    },
    {
      "id": "risk_quality",
      "kind": "score",
      "weight": 1,
      "instructions": "Assess the risk analysis against the source evidence.",
      "criteria": ["Unsupported or absent", "Partly supported", "Accurate and prioritized"]
    }
  ]
}
```

Ordered rubric levels map to fractional normalized scores; categorical `choice` items require an explicit `score_map` for a numeric composite. Missing required items make the composite unavailable. Do not mix revisions or judge configurations in comparisons.

```bash
llm-bench --data-dir .bench-data prepare --manifest ./my-pack/manifest.json
llm-bench --data-dir .bench-data run --pack billing-review-v1 --provider mock --repeats 3
```

Registered packs then appear in the browser selector. The `mock` profile is for application validation only; use a configured model for real evidence. This release supports registered T1-style source-review scorers, not arbitrary workflow execution or browser-based benchmark editing.
