# quirq infra scorecard v0

Window 2026-12-25T07:14:54Z to 2027-01-01T07:14:54Z, generated 2027-01-01T07:14:54Z from the results store.

## Collect incomplete

The collect before this card did not read everything, so the runs it missed are not counted below and this card is partial. A skip from an API error, such as a rate limit, is retried by the next collect.

- quirq-ai/test-pipelines: 57 artifact(s) skipped: `quirq-ai/test-pipelines artifact qq-failure-canary-held-aefebec4c11f668b-37206450387-1: failure records are taken only from push, schedule, workflow_dispatch runs of a commit on the default branch, not a pull_request run of '1cbbf5ea9efe329b135b7d00940e1460e03e3585' on 'fix-b1-origin'`; `quirq-ai/test-pipelines artifact qq-failure-canary-held-aefebec4c11f668b-37206496558-1: failure records are taken only from push, schedule, workflow_dispatch runs of a commit on the default branch, not a pull_request run of '24bd915e336de0b960ba5458d029b0246899cf7e' on 'fix-b1-origin'`; `quirq-ai/test-pipelines artifact qq-failure-canary-held-aefebec4c11f668b-37206870507-1: failure records are taken only from push, schedule, workflow_dispatch runs of a commit on the default branch, not a pull_request run of '05124c14695406fdd07afa1736a1a23ab2192305' on 'fix-b1-origin'`; `quirq-ai/test-pipelines artifact qq-failure-canary-held-aefebec4c11f668b-37206915339-1: failure records are taken only from push, schedule, workflow_dispatch runs of a commit on the default branch, not a pull_request run of 'e5fd7c22ed6691913c78a5391bff54acc6392d86' on 'fix-b1-origin'`; `quirq-ai/test-pipelines artifact qq-failure-canary-held-aefebec4c11f668b-37206957041-1-ff7c9462: failure records are taken only from push, schedule, workflow_dispatch runs of a commit on the default branch, not a pull_request run of '24710656d757dacb0075a6e0c5999e278f6f1d95' on 'fix-b2-security'`; and 52 more

## quirq-ai/innernet

| Metric | Value | Target | Detail |
|---|---|---|---|
| Gate time-to-green | 0.7 min | P1: p50 under 15 min, p90 under 30 min | p50 0.7 / p90 0.7 over 1 green gate run |
| Main-red time | 0 min/week | under 60 min/week | 1 post-submit commits |
| Flake rate | 0 % | under 1% | 0 of 4 runs passed only on retry |
| Gate runs passed | 100 % | measured | 1 of 1 gate runs passed |
| Post-submit runs passed | 100 % | measured | 1 of 1 postsubmit runs passed |
| Presubmit runs passed | 100 % | measured | 2 of 2 presubmit runs passed |
| Runs with no test results | 0 runs | 0 | of 4 presubmit, gate and post-submit runs; a repo with no test reports (only a typecheck, say) shows up here, not as red |
| Failures fully recorded | not measured | 100% | waiting on held canary, rollback, auto-revert or fuzz records in the window (none opened) |

## quirq-ai/test-pipelines

| Metric | Value | Target | Detail |
|---|---|---|---|
| Gate time-to-green | not measured | P1: p50 under 15 min, p90 under 30 min | 3 green run(s) without a queue time; waiting on V0-GAT-04 records queue-entry time on gate runs |
| Main-red time | 0 min/week | under 60 min/week | 3 post-submit commits |
| Flake rate | 0 % | under 1% | 0 of 14 runs passed only on retry |
| Gate runs passed | 100 % | measured | 3 of 3 gate runs passed |
| Post-submit runs passed | 100 % | measured | 3 of 3 postsubmit runs passed |
| Presubmit runs passed | 100 % | measured | 8 of 8 presubmit runs passed |
| Runs with no test results | 0 runs | 0 | of 14 presubmit, gate and post-submit runs; a repo with no test reports (only a typecheck, say) shows up here, not as red |
| Failures fully recorded | not measured | 100% | waiting on held canary, rollback, auto-revert or fuzz records in the window (none opened) |

## quirq-ai/xo-space

| Metric | Value | Target | Detail |
|---|---|---|---|
| Gate time-to-green | 12.8 min | P1: p50 under 15 min, p90 under 30 min | p50 12.8 / p90 14.1 over 5 green gate runs; 1 green run(s) without a queue time |
| Main-red time | 3270.6 min/week | under 60 min/week | 4 post-submit commits |
| Flake rate | 5.56 % | under 1% | 1 of 18 runs passed only on retry |
| Gate runs passed | 100 % | measured | 6 of 6 gate runs passed |
| Post-submit runs passed | 75 % | measured | 3 of 4 postsubmit runs passed |
| Presubmit runs passed | 88.9 % | measured | 8 of 9 presubmit runs passed (1 cancelled or unknown not counted) |
| Runs with no test results | 0 runs | 0 | of 20 presubmit, gate and post-submit runs; a repo with no test reports (only a typecheck, say) shows up here, not as red |
| Failures fully recorded | not measured | 100% | waiting on held canary, rollback, auto-revert or fuzz records in the window (none opened) |

## Across the org

| Metric | Value | Target | Detail |
|---|---|---|---|
| Recurring failure classes | 0 | 0 | 2+ records in 14 days; none |
| Revert precision | not measured | at least 90% | no summary/precision.json on the gardener's ledger branch yet; waiting on V1-GAR-02 revert precision (gardener ledger summary/precision.json) |
| Rollback time | not measured | under 10 min (drill) | no rollback recorded yet; waiting on V0-REL-02 channel rollback drill (release rollbacks/ records) |

## Compatibility (qq without onboarding)

Each public repo's default branch, from the daily compat check (compat.yml). Compatible: its manifest validates against infra-config's kinds, `qq sync` works and its kinds' commands pass. qq build and test is qq's own path through recipes: a failure there is a gap in qq, not in the repo.

The latest check finished 2026-12-31T13:56:02Z. 17 of 59 repos compatible; 4 pass qq build and test.

| Repo | Commit | Compatible | Failed at | qq build and test | Checked |
|---|---|---|---|---|---|
| quirq-ai/agent-skills | 4e2b006 | no | manifest present | not reached | 2026-12-31T13:29:28Z |
| quirq-ai/book | 87b87d5 | no | manifest present | not reached | 2026-12-31T13:29:30Z |
| quirq-ai/chat | f571c66 | no | manifest present | not reached | 2026-12-31T13:29:29Z |
| quirq-ai/claude-code | 2b7fda8 | no | manifest present | not reached | 2026-12-31T13:29:26Z |
| quirq-ai/cli-console | ea700a6 | no | manifest present | not reached | 2026-12-31T13:29:55Z |
| quirq-ai/control | dcc15fc | no | manifest present | not reached | 2026-12-31T13:29:54Z |
| quirq-ai/docs | 78a1ac0 | yes |  | passes | 2026-12-31T13:31:20Z |
| quirq-ai/environment | 094ed6e | no | manifest present | not reached | 2026-12-31T13:29:53Z |
| quirq-ai/euler | 30e24dc | no | manifest valid | not reached | 2026-12-31T13:30:10Z |
| quirq-ai/experiments | bdf665c | no | manifest present | not reached | 2026-12-31T13:30:24Z |
| quirq-ai/fabric-chat | f73414b | no | manifest present | not reached | 2026-12-31T13:30:17Z |
| quirq-ai/fabric-chat-node | bde14c3 | no | manifest present | not reached | 2026-12-31T13:30:33Z |
| quirq-ai/galileo | 10b5507 | no | manifest present | not reached | 2026-12-31T13:30:50Z |
| quirq-ai/gardener | 43241fe | no | manifest present | not reached | 2026-12-31T13:30:47Z |
| quirq-ai/gate | 320e38b | no | manifest present | not reached | 2026-12-31T13:30:52Z |
| quirq-ai/github-activity | d4a8271 | no | manifest present | not reached | 2026-12-31T13:31:11Z |
| quirq-ai/heartwood | a99be46 | no | manifest present | not reached | 2026-12-31T13:31:07Z |
| quirq-ai/hub | 37485d1 | no | manifest present | not reached | 2026-12-31T13:31:16Z |
| quirq-ai/infra-config | 753f677 | no | manifest present | not reached | 2026-12-31T13:31:34Z |
| quirq-ai/innernet | 95ff9d3 | yes |  | passes | 2026-12-31T13:32:22Z |
| quirq-ai/installer | d7087aa | yes |  | build fails | 2026-12-31T13:31:49Z |
| quirq-ai/instants | 6900082 | no | manifest present | not reached | 2026-12-31T13:31:42Z |
| quirq-ai/lan | a11929c | no | manifest present | not reached | 2026-12-31T13:31:59Z |
| quirq-ai/launchpad | cfbb2f1 | no | manifest present | not reached | 2026-12-31T13:32:08Z |
| quirq-ai/library | 4e0cce2 | yes |  | build fails | 2026-12-31T13:32:14Z |
| quirq-ai/liftoff | 4f2c068 | no | manifest present | not reached | 2026-12-31T13:32:34Z |
| quirq-ai/llm-benchmark-dashboard | e425ba2 | no | manifest present | not reached | 2026-12-31T13:32:25Z |
| quirq-ai/marketing | 189a217 | no | manifest present | not reached | 2026-12-31T13:32:38Z |
| quirq-ai/minutes | 06be6ec | no | manifest present | not reached | 2026-12-31T13:32:45Z |
| quirq-ai/monitoring | 8f14f4a | yes |  | passes | 2026-12-31T13:33:58Z |
| quirq-ai/perf | 25204c7 | yes |  | build fails | 2026-12-31T13:33:20Z |
| quirq-ai/project-films | 1e16521 | no | manifest present | not reached | 2026-12-31T13:34:23Z |
| quirq-ai/qq | 73baea3 | yes |  | build fails | 2026-12-31T13:34:48Z |
| quirq-ai/quirq | 876b598 | no | manifest present | not reached | 2026-12-31T13:33:52Z |
| quirq-ai/quirq-orbit | 5f4464c | no | manifest present | not reached | 2026-12-31T13:34:15Z |
| quirq-ai/quirq_ai | 13c26af | no | manifest present | not reached | 2026-12-31T13:34:17Z |
| quirq-ai/quirqy | 4aa401f | no | manifest present | not reached | 2026-12-31T13:34:41Z |
| quirq-ai/quitter | f4ac9ca | no | manifest present | not reached | 2026-12-31T13:34:40Z |
| quirq-ai/recipes | 772456d | yes |  | build fails | 2026-12-31T13:36:30Z |
| quirq-ai/release | 94c9d9b | no | manifest present | not reached | 2026-12-31T13:35:02Z |
| quirq-ai/remote-build | cfb38ac | yes |  | build fails | 2026-12-31T13:35:23Z |
| quirq-ai/research | f7991fc | no | manifest present | not reached | 2026-12-31T13:35:22Z |
| quirq-ai/rollers | 53482fb | yes |  | build fails | 2026-12-31T13:35:48Z |
| quirq-ai/setup | ef23f28 | no | manifest present | not reached | 2026-12-31T13:35:41Z |
| quirq-ai/space-hub | 5466b4a | no | manifest present | not reached | 2026-12-31T13:35:45Z |
| quirq-ai/sync | c896926 | yes |  | build fails | 2026-12-31T13:36:32Z |
| quirq-ai/test-pipelines | e1ec337 | yes |  | build fails | 2026-12-31T13:36:39Z |
| quirq-ai/toolchains | 5176a8b | yes |  | passes | 2026-12-31T13:36:47Z |
| quirq-ai/ui | 2834d85 | no | manifest present | not reached | 2026-12-31T13:36:49Z |
| quirq-ai/vangogh | ee7e4fb | no | manifest present | not reached | 2026-12-31T13:36:59Z |
| quirq-ai/vercel-activity | 89336e0 | no | manifest present | not reached | 2026-12-31T13:37:07Z |
| quirq-ai/website | cd8a147 | yes |  | build fails | 2026-12-31T13:40:08Z |
| quirq-ai/wiki | fca898d | yes |  | build fails | 2026-12-31T13:37:22Z |
| quirq-ai/xo | 5e57b2c | yes |  | build fails | 2026-12-31T13:39:22Z |
| quirq-ai/xo-claude-plugin | 1264272 | no | manifest present | not reached | 2026-12-31T13:37:27Z |
| quirq-ai/xo-cowork-api | 70d288d | no | manifest present | not reached | 2026-12-31T13:37:42Z |
| quirq-ai/xo-landing | bbaedc4 | no | manifest present | not reached | 2026-12-31T13:37:49Z |
| quirq-ai/xo-plugins | 16fff07 | no | manifest present | not reached | 2026-12-31T13:38:00Z |
| quirq-ai/xo-space | 1f4be05 | yes |  | test timed out | 2026-12-31T13:56:02Z |

Not checked: .github (the org profile and community files; changed only through an audited script suraj runs); argus-code (a fork of an outside project; suraj's call whether to check it).

## Not measured yet

| Metric | Target | Waiting on |
|---|---|---|
| Repos behind the gate | 100% by end of P1 | V0-ORG-03 merge queue and V0-ONB-01/02 manifests |
| Landed on a green merge result | 100% (enforced) | V0-ORG-03 merge queue: gate runs on merge-group SHAs |
| Time to revert a culprit | mean under 30 min | V0-GAR-03 auto-revert |
| Expired quarantines | 0 | V1-TST-01 flake quarantine with expiry |
| Cache hit rate | at least 90% (P3+) | V0-RBE-02 action cache with hit counters (V1-RBE-01 shared cache) |
| Reproducibility | 100% of deterministic targets | V1-TCH-01 reproducibility check |
| Pinned and mirrored deps | 100% | V0-SYN-03 pin check and V1-SYN-01 mirroring policy |
| Release cadence | canary daily | V0-REL-03 daily canary |
| Unattended canary days | 14 in a row by P5 | V0-REL-03 daily canary |
| Canary hold or rollback time | under 15 min | V0-REL-03 daily canary and V1-REL-01 soak with health signals |
| Postmortem action items closed | at least 90% | TODO(suraj): no item yet |
| Fuzz finding turnaround | under 24 h | V1-REC-03 and V1-REC-04 fuzzing |
| Intervention rate | falling every month | TODO(suraj): no item yet |
| CI cost per landed change | measured against the V0-ORG-04 ceiling | V0-ORG-04 compute ceiling and billing data |
