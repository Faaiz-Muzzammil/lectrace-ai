# Evaluation results

This folder is where the evaluation harness writes its output. The five-run comparison has not been run, so it
holds no numbers yet. See [Results](../README.md#results) for the two single runs we did. To run the harness:

```bash
cd backend
.venv/Scripts/python -m lectrace.eval --sample --runs 5     # macOS/Linux: .venv/bin/python
```

| File | What it holds |
| --- | --- |
| `metrics.csv` | One row per measure and paper: `paper, metric, baseline, lectrace, n, note`. |
| `results.md` | The same numbers as readable tables. |
| `results.json` | Everything, including every run. |
| `fix_review.csv` | Each flagged question, why, and its rewrite, for a person to mark `y`/`n`. |

After marking `fix_review.csv`, run `python -m lectrace.eval --score-review` to write the reviewer's
numbers (`fixes_accepted_by_reviewer`, `flags_confirmed_by_reviewer`) into `metrics.csv`.

The baseline is the same Gemini model given the same lectures, CLOs, assumed prior knowledge and paper in one plain prompt,
with no agents, retrieval or checking. Both are scored against [`data/labels.csv`](../data/labels.csv).
