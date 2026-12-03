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
  "max_evidence_bytes": 73728,
  "require_citations": true,
  "citation_prefixes": [],
  "min_max_tokens": 16384,
  "min_timeout_seconds": 1800
}
```

Source paths must remain inside the manifest directory. Only `files` are supplied as candidate source context, each under a `--- SOURCE path ---` header with numbered lines. Prompts should request the specified headings and `path:line` citations using the path in each source header. The rubric stays judge-side; put the answer key's descriptions in the rubric's `reference_evidence`. Citation coverage measures references to anchors, not semantic understanding of their defects.

Citation rules applied by the gate:

- A `name:line` reference counts as a citation only when its extension is the extension of a manifest file.
- A citation resolves to a manifest file by its full path, by a path suffix that matches exactly one manifest file (`db.py:12` for `src/db.py`), or by one of `citation_prefixes` followed by a manifest path (for a prompt that names a source root). A suffix that matches several files, an unknown file or a line outside the file is an invalid citation and fails the gate.
- `require_citations: false` lets an answer with no citation pass the gate, for tasks where a correct answer can report no finding; citations that are present are still validated.

`min_max_tokens` and `min_timeout_seconds` are enforced at preflight, and runs that omit `max_tokens` or `timeout_seconds` take these values. Reasoning models spend part of their output budget before writing; an answer that stops at `max_tokens` is recorded as a candidate failure.

A minimal rubric follows the registered structured/Decisions mapping. A judged run also requires `subject`, the thing the candidate reviewed, which the judge's grading instructions name ("You grade a candidate review of the billing service codebase"), and `reference_evidence`, the answer key. A pack registered without them can still run with deterministic gates; judging it needs a new pack ID with a complete rubric.

```json
{
  "id": "billing-review",
  "revision": "1",
  "subject": "the billing service codebase",
  "reference_evidence": "# Answer key\n...",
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
llm-bench --data-dir .bench-data run --pack billing-review-v1 --provider PROFILE --repeats 3
```

Registered packs then appear in the browser selector. The `mock` profile is for application validation only; use a configured model for real evidence. This release supports registered T1-style source-review scorers, not arbitrary workflow execution or browser-based benchmark editing.
