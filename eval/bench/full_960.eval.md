# Eval report: 2026-09-15

Scored file: `analysis/bench/full_960/calls.csv` under each take (not the offline calls.csv).

Roadmap target: 70% call accuracy.

Labels come only from system-detected events, so missed bounces are not counted. These figures are detection precision and call accuracy only, not recall.

Precision and accuracy count only the events the pipeline keeps; events in calls.csv's rejected column are not announced and appear in the REJECTED row.

## 10-58-29

- mode: singles
- WARNING: only 88 of 261 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 261, labels: 101, matched: 88, unmatched labels: 13, unsure (excluded): 0
- labels revised after reveal: 1
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 54/57 (95%)
- rejected by the pipeline: 74 (real bounces among them: 0/31 (0%))
- real bounces kept: 54/54 (100%)
- call accuracy, all: 54/54 (100%); close: n/a; clear: 54/54 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 52 | 0 | 1 |
| OUT | 0 | 2 | 2 |
| REJECTED | 0 | 0 | 31 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 54/57 (95%) | 54/54 (100%) |
| single_camera | 50/53 (94%) | 50/50 (100%) |
| multi_camera | 4/4 (100%) | 4/4 (100%) |

## Total

- mode: singles
- WARNING: only 88 of 261 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 261, labels: 101, matched: 88, unmatched labels: 13, unsure (excluded): 0
- labels revised after reveal: 1
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 54/57 (95%)
- rejected by the pipeline: 74 (real bounces among them: 0/31 (0%))
- real bounces kept: 54/54 (100%)
- call accuracy, all: 54/54 (100%); close: n/a; clear: 54/54 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 52 | 0 | 1 |
| OUT | 0 | 2 | 2 |
| REJECTED | 0 | 0 | 31 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 54/57 (95%) | 54/54 (100%) |
| single_camera | 50/53 (94%) | 50/50 (100%) |
| multi_camera | 4/4 (100%) | 4/4 (100%) |
- labels not scored (take skipped): 0
