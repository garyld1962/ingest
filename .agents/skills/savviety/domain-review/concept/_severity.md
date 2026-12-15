---
id: concept/_severity
type: shared
title: Severity scale (shared)
---

# Severity scale (shared)

Single source of truth for finding severity across all concept lenses.
Individual concept files reference this file rather than duplicating
the scale inline — keeps the rubric drift-free as the vocabulary
evolves.

- **critical** — will cause incident, data loss, or security breach in
  production. Blocks.
- **high** — meaningful degradation under load, real maintenance
  burden, or latent bug. Revise before merge.
- **medium** — worth fixing but not blocking. Leave a note.
- **low** — style or taste. Mention once, don't belabor.

Use these rules to classify plan findings. Assign one of the four severities above.

- **plan-ambiguity** — see `/execute-plan` preflight gate 4
  (pre-execution clarification). Requires terminal disposition.
- **plan-deviation** — see `/execute-plan`'s plan-alignment check
  in the step script. Requires terminal disposition.

Full disposition vocabulary and status lifecycle live in
the validate-plan references `run-receipt.md` and `decisions.md`.
