# Eval report: 2026-09-15

Scored file: `analysis/bench/sd_r4_st/calls.csv` under each take (not the offline calls.csv).

Roadmap target: 70% call accuracy.

Labels come only from system-detected events, so missed bounces are not counted. These figures are detection precision and call accuracy only, not recall.

Precision and accuracy count only the events the pipeline keeps; events in calls.csv's rejected column are not announced and appear in the REJECTED row.

## 10-58-29

- mode: singles
- WARNING: only 89 of 264 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 264, labels: 101, matched: 89, unmatched labels: 12, unsure (excluded): 0
- labels revised after reveal: 1
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 52/56 (93%)
- rejected by the pipeline: 80 (real bounces among them: 0/33 (0%))
- real bounces kept: 52/52 (100%)
- call accuracy, all: 52/52 (100%); close: n/a; clear: 52/52 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 49 | 0 | 2 |
| OUT | 0 | 3 | 2 |
| REJECTED | 0 | 0 | 33 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 52/56 (93%) | 52/52 (100%) |
| single_camera | 48/51 (94%) | 48/48 (100%) |
| multi_camera | 4/5 (80%) | 4/4 (100%) |

## Total

- mode: singles
- WARNING: only 89 of 264 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 264, labels: 101, matched: 89, unmatched labels: 12, unsure (excluded): 0
- labels revised after reveal: 1
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 52/56 (93%)
- rejected by the pipeline: 80 (real bounces among them: 0/33 (0%))
- real bounces kept: 52/52 (100%)
- call accuracy, all: 52/52 (100%); close: n/a; clear: 52/52 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 49 | 0 | 2 |
| OUT | 0 | 3 | 2 |
| REJECTED | 0 | 0 | 33 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 52/56 (93%) | 52/52 (100%) |
| single_camera | 48/51 (94%) | 48/48 (100%) |
| multi_camera | 4/5 (80%) | 4/4 (100%) |
- labels not scored (take skipped): 0
