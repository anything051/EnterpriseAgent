# thesis-method-chapter review record

Branch: `sol/thesis-method-chapter` (base: `course-rag/evidence-eval-review`).

## Delivery

- Added [method chapter draft](../../docs/thesis/method-chapter.md): architecture, mixed retrieval, evidence/source tracing, refusal policy, review layer, evaluation protocol, 150-question composition, holdout lock, and archived results with metric denominators.
- Added [handoff and contribution record](../../docs/handoff/thesis-method-chapter.md).
- All major chapter sections identify the corresponding code paths. Real model results are marked TODO; no new experimental claims were generated.
- Holdout question contents were not read or used to select models, parameters, or prompts.

## Evidence and validation

- The archived `course-rag-v0.4.0` offline ablation has 30 development questions, 17 answerable and 13 requiring refusal; it ran eight configurations once each (240 sample rows). The chapter quotes only the archived values and labels the backend as a framework fixture: deterministic embedding, reference BM25, mock reranker, first-candidate generator, and constant unsupported reviewer. These numbers are not real-model effect measurements.
- The v0.4.1 dataset description records 150 questions, split 120 development / 30 locked holdout, with mutually exclusive classes: ordinary answerable 80, no basis 25, expired 20, conflict 15, and cross-document 10. The schema answerable count is 90 because cross-document synthesis is answerable. The dataset materials and labels are AI-generated and lack independent human double annotation.
- A local validation script passed for both new Markdown files: no trailing whitespace, local Markdown links resolve, and referenced `src/*.py` paths exist. `git diff --check` returned no errors for tracked files.
- No pytest or live model run was performed; this change only adds documentation, and the task card specifies no test command.

## Commit status

`git add docs/thesis/method-chapter.md docs/handoff/thesis-method-chapter.md` failed with:

```text
fatal: Unable to create Git worktree index.lock: Operation not permitted
```

The sandbox permits writes in the target worktree but not its Git metadata location. No workaround was attempted. Commit is pending runner collection; nothing was pushed or merged.
