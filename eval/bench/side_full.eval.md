# Eval report: 2026-09-15

Scored file: `analysis/bench/side_full/calls.csv` under each take (not the offline calls.csv).

Roadmap target: 70% call accuracy.

Labels come only from system-detected events, so missed bounces are not counted. These figures are detection precision and call accuracy only, not recall.

Precision and accuracy count only the events the pipeline keeps; events in calls.csv's rejected column are not announced and appear in the REJECTED row.

## 10-58-29

- mode: singles
- WARNING: only 36 of 147 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 147, labels: 101, matched: 36, unmatched labels: 65, unsure (excluded): 0
- labels revised after reveal: 0
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 17/18 (94%)
- rejected by the pipeline: 44 (real bounces among them: 0/18 (0%))
- real bounces kept: 17/17 (100%)
- call accuracy, all: 17/17 (100%); close: n/a; clear: 17/17 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 15 | 0 | 1 |
| OUT | 0 | 2 | 0 |
| REJECTED | 0 | 0 | 18 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 17/18 (94%) | 17/17 (100%) |
| single_camera | 17/18 (94%) | 17/17 (100%) |
| multi_camera | n/a | n/a |

## Total

- mode: singles
- WARNING: only 36 of 147 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 147, labels: 101, matched: 36, unmatched labels: 65, unsure (excluded): 0
- labels revised after reveal: 0
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 17/18 (94%)
- rejected by the pipeline: 44 (real bounces among them: 0/18 (0%))
- real bounces kept: 17/17 (100%)
- call accuracy, all: 17/17 (100%); close: n/a; clear: 17/17 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 15 | 0 | 1 |
| OUT | 0 | 2 | 0 |
| REJECTED | 0 | 0 | 18 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 17/18 (94%) | 17/17 (100%) |
| single_camera | 17/18 (94%) | 17/17 (100%) |
| multi_camera | n/a | n/a |
- labels not scored (take skipped): 0
