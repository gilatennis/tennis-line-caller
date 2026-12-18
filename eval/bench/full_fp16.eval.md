# Eval report: 2026-09-15

Scored file: `analysis/bench/full_fp16/calls.csv` under each take (not the offline calls.csv).

Roadmap target: 70% call accuracy.

Labels come only from system-detected events, so missed bounces are not counted. These figures are detection precision and call accuracy only, not recall.

Precision and accuracy count only the events the pipeline keeps; events in calls.csv's rejected column are not announced and appear in the REJECTED row.

## 10-58-29

- mode: singles
- WARNING: only 100 of 272 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 272, labels: 101, matched: 100, unmatched labels: 1, unsure (excluded): 0
- labels revised after reveal: 1
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 58/62 (94%)
- rejected by the pipeline: 83 (real bounces among them: 0/38 (0%))
- real bounces kept: 58/58 (100%)
- call accuracy, all: 58/58 (100%); close: n/a; clear: 58/58 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 55 | 0 | 2 |
| OUT | 0 | 3 | 2 |
| REJECTED | 0 | 0 | 38 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 58/62 (94%) | 58/58 (100%) |
| single_camera | 57/61 (93%) | 57/57 (100%) |
| multi_camera | 1/1 (100%) | 1/1 (100%) |

## Total

- mode: singles
- WARNING: only 100 of 272 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 272, labels: 101, matched: 100, unmatched labels: 1, unsure (excluded): 0
- labels revised after reveal: 1
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 58/62 (94%)
- rejected by the pipeline: 83 (real bounces among them: 0/38 (0%))
- real bounces kept: 58/58 (100%)
- call accuracy, all: 58/58 (100%); close: n/a; clear: 58/58 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 55 | 0 | 2 |
| OUT | 0 | 3 | 2 |
| REJECTED | 0 | 0 | 38 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 58/62 (94%) | 58/58 (100%) |
| single_camera | 57/61 (93%) | 57/57 (100%) |
| multi_camera | 1/1 (100%) | 1/1 (100%) |
- labels not scored (take skipped): 0
