# Evaluation results

This folder holds the output of the evaluation harness. It is empty until the harness is run:

```bash
cd backend
.venv/Scripts/python -m lectrace.eval --sample --runs 5     # macOS/Linux: .venv/bin/python
```

| File | What it holds |
| --- | --- |
| `metrics.csv` | One row per measure and paper: `paper, metric, baseline, lectrace, n, note`. The numbers on the slides come from this file. |
| `results.md` | The same numbers as readable tables. |
| `results.json` | Everything, including every run. |
| `fix_review.csv` | Each flagged question, why, and its rewrite, for a person to mark `y`/`n`. |

After marking `fix_review.csv`, run `python -m lectrace.eval --score-review` to write the reviewer's
numbers (`fixes_accepted_by_reviewer`, `flags_confirmed_by_reviewer`) into `metrics.csv`.

The baseline is the same Gemini model given the same lectures, CLOs and questions in one plain prompt,
with no agents, retrieval or checking. Both are scored against [`data/labels.csv`](../data/labels.csv).
