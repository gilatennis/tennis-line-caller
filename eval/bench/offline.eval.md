# Eval report: 2026-09-15

Scored file: `analysis/bench/offline/calls.csv` under each take (not the offline calls.csv).

Roadmap target: 70% call accuracy.

Labels come only from system-detected events, so missed bounces are not counted. These figures are detection precision and call accuracy only, not recall.

Precision and accuracy count only the events the pipeline keeps; events in calls.csv's rejected column are not announced and appear in the REJECTED row.

## 11-18-43

- mode: singles
- calls: 191, labels: 194, matched: 191, unmatched labels: 3, unsure (excluded): 2
- labels revised after reveal: 7
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 136/141 (96%)
- rejected by the pipeline: 49 (real bounces among them: 4/48 (8%))
- real bounces kept: 136/140 (97%)
- call accuracy, all: 135/136 (99%); close: 5/5 (100%); clear: 130/131 (99%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 115 | 0 | 4 |
| OUT | 1 | 20 | 1 |
| REJECTED | 1 | 3 | 44 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 136/141 (96%) | 135/136 (99%) |
| single_camera | 22/26 (85%) | 21/22 (95%) |
| multi_camera | 114/115 (99%) | 114/114 (100%) |

## Total

- mode: singles
- calls: 191, labels: 194, matched: 191, unmatched labels: 3, unsure (excluded): 2
- labels revised after reveal: 7
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 136/141 (96%)
- rejected by the pipeline: 49 (real bounces among them: 4/48 (8%))
- real bounces kept: 136/140 (97%)
- call accuracy, all: 135/136 (99%); close: 5/5 (100%); clear: 130/131 (99%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 115 | 0 | 4 |
| OUT | 1 | 20 | 1 |
| REJECTED | 1 | 3 | 44 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 136/141 (96%) | 135/136 (99%) |
| single_camera | 22/26 (85%) | 21/22 (95%) |
| multi_camera | 114/115 (99%) | 114/114 (100%) |
- labels not scored (take skipped): 0
