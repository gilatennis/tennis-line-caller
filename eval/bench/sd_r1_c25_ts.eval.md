# Eval report: 2026-09-15

Scored file: `analysis/bench/sd_r1_c25_ts/calls.csv` under each take (not the offline calls.csv).

Roadmap target: 70% call accuracy.

Labels come only from system-detected events, so missed bounces are not counted. These figures are detection precision and call accuracy only, not recall.

Precision and accuracy count only the events the pipeline keeps; events in calls.csv's rejected column are not announced and appear in the REJECTED row.

## 10-58-29

- mode: singles
- WARNING: only 88 of 276 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 276, labels: 101, matched: 88, unmatched labels: 13, unsure (excluded): 0
- labels revised after reveal: 1
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 48/51 (94%)
- rejected by the pipeline: 88 (real bounces among them: 3/37 (8%))
- real bounces kept: 48/51 (94%)
- call accuracy, all: 48/48 (100%); close: n/a; clear: 48/48 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 45 | 0 | 2 |
| OUT | 0 | 3 | 1 |
| REJECTED | 3 | 0 | 34 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 48/51 (94%) | 48/48 (100%) |
| single_camera | 44/46 (96%) | 44/44 (100%) |
| multi_camera | 4/5 (80%) | 4/4 (100%) |

## Total

- mode: singles
- WARNING: only 88 of 276 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 276, labels: 101, matched: 88, unmatched labels: 13, unsure (excluded): 0
- labels revised after reveal: 1
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 48/51 (94%)
- rejected by the pipeline: 88 (real bounces among them: 3/37 (8%))
- real bounces kept: 48/51 (94%)
- call accuracy, all: 48/48 (100%); close: n/a; clear: 48/48 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 45 | 0 | 2 |
| OUT | 0 | 3 | 1 |
| REJECTED | 3 | 0 | 34 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 48/51 (94%) | 48/48 (100%) |
| single_camera | 44/46 (96%) | 44/44 (100%) |
| multi_camera | 4/5 (80%) | 4/4 (100%) |
- labels not scored (take skipped): 0
