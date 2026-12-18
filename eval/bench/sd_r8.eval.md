# Eval report: 2026-09-15

Scored file: `analysis/bench/sd_r8/calls.csv` under each take (not the offline calls.csv).

Roadmap target: 70% call accuracy.

Labels come only from system-detected events, so missed bounces are not counted. These figures are detection precision and call accuracy only, not recall.

Precision and accuracy count only the events the pipeline keeps; events in calls.csv's rejected column are not announced and appear in the REJECTED row.

## 10-58-29

- mode: singles
- WARNING: only 75 of 238 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 238, labels: 101, matched: 75, unmatched labels: 26, unsure (excluded): 0
- labels revised after reveal: 1
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 41/45 (91%)
- rejected by the pipeline: 73 (real bounces among them: 0/30 (0%))
- real bounces kept: 41/41 (100%)
- call accuracy, all: 41/41 (100%); close: n/a; clear: 41/41 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 38 | 0 | 2 |
| OUT | 0 | 3 | 2 |
| REJECTED | 0 | 0 | 30 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 41/45 (91%) | 41/41 (100%) |
| single_camera | 37/40 (92%) | 37/37 (100%) |
| multi_camera | 4/5 (80%) | 4/4 (100%) |

## Total

- mode: singles
- WARNING: only 75 of 238 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 238, labels: 101, matched: 75, unmatched labels: 26, unsure (excluded): 0
- labels revised after reveal: 1
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 41/45 (91%)
- rejected by the pipeline: 73 (real bounces among them: 0/30 (0%))
- real bounces kept: 41/41 (100%)
- call accuracy, all: 41/41 (100%); close: n/a; clear: 41/41 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 38 | 0 | 2 |
| OUT | 0 | 3 | 2 |
| REJECTED | 0 | 0 | 30 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 41/45 (91%) | 41/41 (100%) |
| single_camera | 37/40 (92%) | 37/37 (100%) |
| multi_camera | 4/5 (80%) | 4/4 (100%) |
- labels not scored (take skipped): 0
