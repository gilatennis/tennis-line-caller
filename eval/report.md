# Eval report: 2026-09-15

Roadmap target: 70% call accuracy.

Labels come only from system-detected events, so missed bounces are not counted. These figures are detection precision and call accuracy only, not recall.

Precision and accuracy count only the events the pipeline keeps; events in calls.csv's rejected column are not announced and appear in the REJECTED row.

## 09-30-14

- mode: singles
- calls: 0, labels: 0, matched: 0, unmatched labels: 0, unsure (excluded): 0
- labels revised after reveal: 0
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: n/a
- rejected by the pipeline: 0 (real bounces among them: n/a)
- real bounces kept: n/a
- call accuracy, all: n/a; close: n/a; clear: n/a

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 0 | 0 | 0 |
| OUT | 0 | 0 | 0 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | n/a | n/a |
| single_camera | n/a | n/a |
| multi_camera | n/a | n/a |

## 10-58-29

- mode: singles
- WARNING: only 101 of 272 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 272, labels: 101, matched: 101, unmatched labels: 0, unsure (excluded): 0
- labels revised after reveal: 1
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 58/62 (94%)
- rejected by the pipeline: 82 (real bounces among them: 0/39 (0%))
- real bounces kept: 58/58 (100%)
- call accuracy, all: 58/58 (100%); close: n/a; clear: 58/58 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 55 | 0 | 2 |
| OUT | 0 | 3 | 2 |
| REJECTED | 0 | 0 | 39 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 58/62 (94%) | 58/58 (100%) |
| single_camera | 58/62 (94%) | 58/58 (100%) |
| multi_camera | n/a | n/a |

## 11-05-57

- mode: singles
- calls: 340, labels: 339, matched: 339, unmatched labels: 0, unsure (excluded): 6
- labels revised after reveal: 10
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 230/242 (95%)
- rejected by the pipeline: 96 (real bounces among them: 10/91 (11%))
- real bounces kept: 230/240 (96%)
- call accuracy, all: 228/230 (99%); close: 1/2 (50%); clear: 227/228 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 206 | 0 | 8 |
| OUT | 2 | 22 | 4 |
| REJECTED | 5 | 5 | 81 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 230/242 (95%) | 228/230 (99%) |
| single_camera | 47/57 (82%) | 46/47 (98%) |
| multi_camera | 183/185 (99%) | 182/183 (99%) |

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
- WARNING: only 631 of 803 calls labelled; the figures cover the labelled subset, which may not be representative
- calls: 803, labels: 634, matched: 631, unmatched labels: 3, unsure (excluded): 8
- labels revised after reveal: 18
- labels made with call visible: 0
- provenance unknown: 0
- detection precision: 424/445 (95%)
- rejected by the pipeline: 227 (real bounces among them: 14/178 (8%))
- real bounces kept: 424/438 (97%)
- call accuracy, all: 421/424 (99%); close: 6/7 (86%); clear: 415/417 (100%)

| system call \ label | IN | OUT | NOT_BOUNCE |
|---|---|---|---|
| IN | 376 | 0 | 14 |
| OUT | 3 | 45 | 7 |
| REJECTED | 6 | 8 | 164 |

| subset | precision | accuracy |
|---|---|---|
| suspect_hit | n/a | n/a |
| not_suspect | 424/445 (95%) | 421/424 (99%) |
| single_camera | 127/145 (88%) | 125/127 (98%) |
| multi_camera | 297/300 (99%) | 296/297 (100%) |
- labels not scored (take skipped): 0
