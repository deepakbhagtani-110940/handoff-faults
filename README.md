# Handoff Faults

**Artifacts for:** *Handoff Faults: A Fault Taxonomy and Contract-Testing Methodology for Composed LLM Agent Pipelines*

Deepak Bhagtani — Independent Researcher

arXiv: *(link added after submission)*

---

## What is a Handoff Fault?

A **Handoff Fault** is a failure at the boundary between two composed agents where:
- The producing agent **completed its assigned task**
- Its output is **structurally well-formed**
- Its output **silently violates the consuming agent's input requirements**

No error is raised. The pipeline continues. The defect escapes.

---

## The Five Fault Types

| Type | Code | Root Cause |
|---|---|---|
| Schema Contract Fault | SCF | Structural schema mismatch between producer and consumer |
| Semantic Sufficiency Fault | SSF | Output valid but lacks content/context consumer needs |
| Scope Overflow Fault | SOF | Output exceeds consumer's processing capacity |
| Assumption Propagation Fault | APF | Output embeds incorrect/invalid assumptions about state |
| Temporal State Fault | TSF | Output references state that has changed before consumer runs |

---

## Repository Contents

```
contracts/          Example ACT contract specifications (YAML)
dataset/            Labeled fault instance dataset (22 items from production study)
src/                Reference Python implementation of ACT validator
```

---

## Quick Start

### Define a contract between two agents

```yaml
# contracts/my_pipeline.yaml
contract:
  producer: "data-collection-agent"
  consumer: "analysis-agent"
  version: "1.0.0"

schema_contract:
  type: object
  required: ["records", "context_logs"]
  properties:
    records:
      type: array
      minItems: 1
    context_logs:
      type: array

semantic_predicates:
  - name: "context_logs_populated"
    check: "len(output['context_logs']) > 0"
    severity: "critical"

capacity_limits:
  max_records: 120

context_assertions:
  - name: "no_duplicate_ids"
    check: "len(set(r['id'] for r in output['records'])) == len(output['records'])"
    severity: "warning"
```

### Validate at runtime

```python
from src.act_validator import ACTValidator

validator = ACTValidator("contracts/my_pipeline.yaml")
result = validator.validate(producer_output)

if not result.passed:
    print(f"Handoff blocked: {result.failures}")
    # Do not invoke consumer agent
```

---

## Dataset

`dataset/handoff_faults_labeled.csv` contains 22 labeled fault instances from a 3.5-week production study. Each row includes:
- Anonymized pipeline context
- Failure description
- Primary fault type (SCF/SSF/SOF/APF/TSF)
- Whether an ACT contract would have prevented it
- Phase of discovery (1–4)

---

## Citation

```bibtex
@article{bhagtani2026handoff,
  title={Handoff Faults: A Fault Taxonomy and Contract-Testing Methodology
         for Composed LLM Agent Pipelines},
  author={Bhagtani, Deepak},
  journal={arXiv preprint},
  year={2026}
}
```

*(Update arXiv ID after submission)*

---

## License

Apache 2.0 — see [LICENSE](LICENSE)
