# Eval report: 2026-09-15

Scored file: `analysis/bench/full_640/calls.csv` under each take (not the offline calls.csv).

Roadmap target: 70% call accuracy.

Labels come only from system-detected events, so missed bounces are not counted. These figures are detection precision and call accuracy only, not recall.

Precision and accuracy count only the events the pipeline keeps; events in calls.csv's rejected column are not announced and appear in the REJECTED row.

## 10-58-29

- mode: singles
- WARNING: only 61 of 209 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 209, labels: 101, matched: 61, unmatched labels: 40, unsure (excluded): 0
- labels revised after reveal: 0
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 42/46 (91%)
- rejected by the pipeline: 45 (real bounces among them: 2/15 (13%))
- real bounces kept: 42/44 (95%)
- call accuracy, all: 42/42 (100%); close: n/a; clear: 42/42 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 42 | 0 | 2 |
| OUT | 0 | 0 | 2 |
| REJECTED | 1 | 1 | 13 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 42/46 (91%) | 42/42 (100%) |
| single_camera | 40/44 (91%) | 40/40 (100%) |
| multi_camera | 2/2 (100%) | 2/2 (100%) |

## Total

- mode: singles
- WARNING: only 61 of 209 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 209, labels: 101, matched: 61, unmatched labels: 40, unsure (excluded): 0
- labels revised after reveal: 0
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 42/46 (91%)
- rejected by the pipeline: 45 (real bounces among them: 2/15 (13%))
- real bounces kept: 42/44 (95%)
- call accuracy, all: 42/42 (100%); close: n/a; clear: 42/42 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 42 | 0 | 2 |
| OUT | 0 | 0 | 2 |
| REJECTED | 1 | 1 | 13 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 42/46 (91%) | 42/42 (100%) |
| single_camera | 40/44 (91%) | 40/40 (100%) |
| multi_camera | 2/2 (100%) | 2/2 (100%) |
- labels not scored (take skipped): 0
