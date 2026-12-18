# Eval report: 2026-09-15

Scored file: `analysis/bench/full_800/calls.csv` under each take (not the offline calls.csv).

Roadmap target: 70% call accuracy.

Labels come only from system-detected events, so missed bounces are not counted. These figures are detection precision and call accuracy only, not recall.

Precision and accuracy count only the events the pipeline keeps; events in calls.csv's rejected column are not announced and appear in the REJECTED row.

## 10-58-29

- mode: singles
- WARNING: only 75 of 243 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 243, labels: 101, matched: 75, unmatched labels: 26, unsure (excluded): 0
- labels revised after reveal: 1
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 45/49 (92%)
- rejected by the pipeline: 64 (real bounces among them: 1/26 (4%))
- real bounces kept: 45/46 (98%)
- call accuracy, all: 45/45 (100%); close: n/a; clear: 45/45 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 43 | 0 | 2 |
| OUT | 0 | 2 | 2 |
| REJECTED | 1 | 0 | 25 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 45/49 (92%) | 45/45 (100%) |
| single_camera | 41/45 (91%) | 41/41 (100%) |
| multi_camera | 4/4 (100%) | 4/4 (100%) |

## Total

- mode: singles
- WARNING: only 75 of 243 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 243, labels: 101, matched: 75, unmatched labels: 26, unsure (excluded): 0
- labels revised after reveal: 1
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 45/49 (92%)
- rejected by the pipeline: 64 (real bounces among them: 1/26 (4%))
- real bounces kept: 45/46 (98%)
- call accuracy, all: 45/45 (100%); close: n/a; clear: 45/45 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 43 | 0 | 2 |
| OUT | 0 | 2 | 2 |
| REJECTED | 1 | 0 | 25 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 45/49 (92%) | 45/45 (100%) |
| single_camera | 41/45 (91%) | 41/41 (100%) |
| multi_camera | 4/4 (100%) | 4/4 (100%) |
- labels not scored (take skipped): 0
