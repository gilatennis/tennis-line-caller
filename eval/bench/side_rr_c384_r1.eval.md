# Eval report: 2026-09-15

Scored file: `analysis/bench/side_rr_c384_r1/calls.csv` under each take (not the offline calls.csv).

Roadmap target: 70% call accuracy.

Labels come only from system-detected events, so missed bounces are not counted. These figures are detection precision and call accuracy only, not recall.

Precision and accuracy count only the events the pipeline keeps; events in calls.csv's rejected column are not announced and appear in the REJECTED row.

## 10-58-29

- mode: singles
- WARNING: only 35 of 153 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 153, labels: 101, matched: 35, unmatched labels: 66, unsure (excluded): 0
- labels revised after reveal: 0
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 16/18 (89%)
- rejected by the pipeline: 50 (real bounces among them: 0/17 (0%))
- real bounces kept: 16/16 (100%)
- call accuracy, all: 16/16 (100%); close: n/a; clear: 16/16 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 14 | 0 | 2 |
| OUT | 0 | 2 | 0 |
| REJECTED | 0 | 0 | 17 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 16/18 (89%) | 16/16 (100%) |
| single_camera | 12/14 (86%) | 12/12 (100%) |
| multi_camera | 4/4 (100%) | 4/4 (100%) |

## Total

- mode: singles
- WARNING: only 35 of 153 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 153, labels: 101, matched: 35, unmatched labels: 66, unsure (excluded): 0
- labels revised after reveal: 0
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 16/18 (89%)
- rejected by the pipeline: 50 (real bounces among them: 0/17 (0%))
- real bounces kept: 16/16 (100%)
- call accuracy, all: 16/16 (100%); close: n/a; clear: 16/16 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 14 | 0 | 2 |
| OUT | 0 | 2 | 0 |
| REJECTED | 0 | 0 | 17 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 16/18 (89%) | 16/16 (100%) |
| single_camera | 12/14 (86%) | 12/12 (100%) |
| multi_camera | 4/4 (100%) | 4/4 (100%) |
- labels not scored (take skipped): 0
