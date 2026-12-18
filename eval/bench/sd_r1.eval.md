# Eval report: 2026-09-15

Scored file: `analysis/bench/sd_r1/calls.csv` under each take (not the offline calls.csv).

Roadmap target: 70% call accuracy.

Labels come only from system-detected events, so missed bounces are not counted. These figures are detection precision and call accuracy only, not recall.

Precision and accuracy count only the events the pipeline keeps; events in calls.csv's rejected column are not announced and appear in the REJECTED row.

## 10-58-29

- mode: singles
- WARNING: only 88 of 270 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 270, labels: 101, matched: 88, unmatched labels: 13, unsure (excluded): 0
- labels revised after reveal: 1
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 49/53 (92%)
- rejected by the pipeline: 83 (real bounces among them: 2/35 (6%))
- real bounces kept: 49/51 (96%)
- call accuracy, all: 49/49 (100%); close: n/a; clear: 49/49 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 46 | 0 | 2 |
| OUT | 0 | 3 | 2 |
| REJECTED | 2 | 0 | 33 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 49/53 (92%) | 49/49 (100%) |
| single_camera | 44/47 (94%) | 44/44 (100%) |
| multi_camera | 5/6 (83%) | 5/5 (100%) |

## Total

- mode: singles
- WARNING: only 88 of 270 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 270, labels: 101, matched: 88, unmatched labels: 13, unsure (excluded): 0
- labels revised after reveal: 1
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 49/53 (92%)
- rejected by the pipeline: 83 (real bounces among them: 2/35 (6%))
- real bounces kept: 49/51 (96%)
- call accuracy, all: 49/49 (100%); close: n/a; clear: 49/49 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 46 | 0 | 2 |
| OUT | 0 | 3 | 2 |
| REJECTED | 2 | 0 | 33 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 49/53 (92%) | 49/49 (100%) |
| single_camera | 44/47 (94%) | 44/44 (100%) |
| multi_camera | 5/6 (83%) | 5/5 (100%) |
- labels not scored (take skipped): 0
