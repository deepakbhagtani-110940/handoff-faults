# Handoff Fault Dataset

Labeled fault instances from the 3.5-week production study (May 29 – June 21, 2026).

## File: `handoff_faults_labeled.csv`

| Column | Description |
|---|---|
| `phase` | Development phase when fault was discovered (1–4) |
| `fault_type` | Primary taxonomy type: SCF / SSF / SOF / APF / TSF |
| `secondary_type` | Secondary type if compound fault, else empty |
| `description` | Anonymized description of the failure mode |
| `fix_description` | What was done to fix it |
| `act_preventable` | Whether an ACT contract would have prevented it (Y/N) |
| `act_check_type` | Which ACT check would have caught it: schema / semantic / capacity / context |

## Summary Statistics

- Total items: 22
- Classifiable: 21 (95.5%)
- Unclassifiable: 1 (within-agent non-determinism, not a boundary fault)
- Inter-annotator agreement: κ = 0.81

## Fault Type Distribution

| Type | Count | % |
|---|---|---|
| SSF — Semantic Sufficiency | 8 | 38.1% |
| APF — Assumption Propagation | 7 | 33.3% |
| SCF — Schema Contract | 3 | 14.3% |
| SOF — Scope Overflow | 2 | 9.5% |
| TSF — Temporal State | 1 | 4.8% |

## ACT Preventability

| Type | Preventable | Rate |
|---|---|---|
| SCF | 3/3 | 100% |
| SSF | 7/8 | 87.5% |
| SOF | 2/2 | 100% |
| APF | 4/7 | 57.1% |
| TSF | 1/1 | 100% |
| **Total** | **17/21** | **81.0%** |
