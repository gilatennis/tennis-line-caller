# Eval report: 2026-09-15

Scored file: `analysis/bench/sd_r4/calls.csv` under each take (not the offline calls.csv).

Roadmap target: 70% call accuracy.

Labels come only from system-detected events, so missed bounces are not counted. These figures are detection precision and call accuracy only, not recall.

Precision and accuracy count only the events the pipeline keeps; events in calls.csv's rejected column are not announced and appear in the REJECTED row.

## 10-58-29

- mode: singles
- WARNING: only 80 of 253 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 253, labels: 101, matched: 80, unmatched labels: 21, unsure (excluded): 0
- labels revised after reveal: 1
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 45/49 (92%)
- rejected by the pipeline: 80 (real bounces among them: 1/31 (3%))
- real bounces kept: 45/46 (98%)
- call accuracy, all: 45/45 (100%); close: n/a; clear: 45/45 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 42 | 0 | 2 |
| OUT | 0 | 3 | 2 |
| REJECTED | 1 | 0 | 30 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 45/49 (92%) | 45/45 (100%) |
| single_camera | 42/45 (93%) | 42/42 (100%) |
| multi_camera | 3/4 (75%) | 3/3 (100%) |

## Total

- mode: singles
- WARNING: only 80 of 253 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 253, labels: 101, matched: 80, unmatched labels: 21, unsure (excluded): 0
- labels revised after reveal: 1
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 45/49 (92%)
- rejected by the pipeline: 80 (real bounces among them: 1/31 (3%))
- real bounces kept: 45/46 (98%)
- call accuracy, all: 45/45 (100%); close: n/a; clear: 45/45 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 42 | 0 | 2 |
| OUT | 0 | 3 | 2 |
| REJECTED | 1 | 0 | 30 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 45/49 (92%) | 45/45 (100%) |
| single_camera | 42/45 (93%) | 42/42 (100%) |
| multi_camera | 3/4 (75%) | 3/3 (100%) |
- labels not scored (take skipped): 0
