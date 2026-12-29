# quirq infra scorecard v0

Window 2026-12-22T20:09:45Z to 2026-12-29T20:09:45Z, generated 2026-12-29T20:09:45Z from the results store.

## Collect incomplete

The collect before this card did not read everything, so the runs it missed are not counted below and this card is partial. A skip from an API error, such as a rate limit, is retried by the next collect.

- quirq-ai/test-pipelines: 57 artifact(s) skipped: `quirq-ai/test-pipelines artifact qq-failure-canary-held-aefebec4c11f668b-37206450387-1: failure records are taken only from push, schedule, workflow_dispatch runs of a commit on the default branch, not a pull_request run of '1cbbf5ea9efe329b135b7d00940e1460e03e3585' on 'fix-b1-origin'`; `quirq-ai/test-pipelines artifact qq-failure-canary-held-aefebec4c11f668b-37206496558-1: failure records are taken only from push, schedule, workflow_dispatch runs of a commit on the default branch, not a pull_request run of '24bd915e336de0b960ba5458d029b0246899cf7e' on 'fix-b1-origin'`; `quirq-ai/test-pipelines artifact qq-failure-canary-held-aefebec4c11f668b-37206870507-1: failure records are taken only from push, schedule, workflow_dispatch runs of a commit on the default branch, not a pull_request run of '05124c14695406fdd07afa1736a1a23ab2192305' on 'fix-b1-origin'`; `quirq-ai/test-pipelines artifact qq-failure-canary-held-aefebec4c11f668b-37206915339-1: failure records are taken only from push, schedule, workflow_dispatch runs of a commit on the default branch, not a pull_request run of 'e5fd7c22ed6691913c78a5391bff54acc6392d86' on 'fix-b1-origin'`; `quirq-ai/test-pipelines artifact qq-failure-canary-held-aefebec4c11f668b-37206957041-1-ff7c9462: failure records are taken only from push, schedule, workflow_dispatch runs of a commit on the default branch, not a pull_request run of '24710656d757dacb0075a6e0c5999e278f6f1d95' on 'fix-b2-security'`; and 52 more

**Warnings:**

- quirq-ai/innernet: no post-submit run in 14 days, so its flake history knows no test and the new-test check is off

## quirq-ai/innernet

| Metric | Value | Target | Detail |
|---|---|---|---|
| Gate time-to-green | not measured | P1: p50 under 15 min, p90 under 30 min | waiting on V0-GAT-04 records queue-entry time on gate runs |
| Main-red time | not measured | under 60 min/week | waiting on post-submit runs that store results (the sink on each repo's main) |
| Flake rate | not measured | under 1% | waiting on presubmit, gate or post-submit runs in the store |
| Gate runs passed | not measured | measured | waiting on gate runs in the store |
| Post-submit runs passed | not measured | measured | waiting on postsubmit runs in the store |
| Presubmit runs passed | not measured | measured | waiting on presubmit runs in the store |
| Runs with no test results | not measured | 0 | waiting on presubmit, gate or post-submit runs in the store |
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
| Gate time-to-green | 12.1 min | P1: p50 under 15 min, p90 under 30 min | p50 12.1 / p90 14.0 over 3 green gate runs |
| Main-red time | 1910.7 min/week | under 60 min/week | 3 post-submit commits; main is red now |
| Flake rate | 6.25 % | under 1% | 1 of 16 runs passed only on retry |
| Gate runs passed | 100 % | measured | 3 of 3 gate runs passed |
| Post-submit runs passed | 66.7 % | measured | 2 of 3 postsubmit runs passed |
| Presubmit runs passed | 90.9 % | measured | 10 of 11 presubmit runs passed (1 cancelled or unknown not counted) |
| Runs with no test results | 0 runs | 0 | of 18 presubmit, gate and post-submit runs; a repo with no test reports (only a typecheck, say) shows up here, not as red |
| Failures fully recorded | not measured | 100% | waiting on held canary, rollback, auto-revert or fuzz records in the window (none opened) |

## Across the org

| Metric | Value | Target | Detail |
|---|---|---|---|
| Recurring failure classes | 0 | 0 | 2+ records in 14 days; none |
| Revert precision | not measured | at least 90% | no summary/precision.json on the gardener's ledger branch yet; waiting on V1-GAR-02 revert precision (gardener ledger summary/precision.json) |
| Rollback time | not measured | under 10 min (drill) | no rollback recorded yet; waiting on V0-REL-02 channel rollback drill (release rollbacks/ records) |

## Compatibility (qq without onboarding)

Each public repo's default branch, from the daily compat check (compat.yml). Compatible: its manifest validates against infra-config's kinds, `qq sync` works and its kinds' commands pass. qq build and test is qq's own path through recipes: a failure there is a gap in qq, not in the repo.

The latest check finished 2026-12-29T14:26:57Z. 14 of 59 repos compatible; 4 pass qq build and test.

| Repo | Commit | Compatible | Failed at | qq build and test | Checked |
|---|---|---|---|---|---|
| quirq-ai/agent-skills | 4e2b006 | no | manifest present | not reached | 2026-12-29T13:58:41Z |
| quirq-ai/book | 87b87d5 | no | manifest present | not reached | 2026-12-29T13:58:44Z |
| quirq-ai/chat | 38663a0 | no | manifest present | not reached | 2026-12-29T13:58:39Z |
| quirq-ai/claude-code | 2b7fda8 | no | manifest present | not reached | 2026-12-29T13:58:34Z |
| quirq-ai/cli-console | ea700a6 | no | manifest present | not reached | 2026-12-29T13:58:58Z |
| quirq-ai/control | dcc15fc | no | manifest present | not reached | 2026-12-29T13:59:02Z |
| quirq-ai/docs | 78a1ac0 | yes |  | passes | 2026-12-29T14:00:27Z |
| quirq-ai/environment | 094ed6e | no | manifest present | not reached | 2026-12-29T13:59:08Z |
| quirq-ai/euler | 30e24dc | no | manifest valid | not reached | 2026-12-29T13:59:30Z |
| quirq-ai/experiments | bdf665c | no | manifest present | not reached | 2026-12-29T13:59:21Z |
| quirq-ai/fabric-chat | f73414b | no | manifest present | not reached | 2026-12-29T13:59:37Z |
| quirq-ai/fabric-chat-node | bde14c3 | no | manifest present | not reached | 2026-12-29T13:59:39Z |
| quirq-ai/galileo | 10b5507 | no | manifest present | not reached | 2026-12-29T13:59:52Z |
| quirq-ai/gardener | 8681a05 | no | manifest present | not reached | 2026-12-29T13:59:56Z |
| quirq-ai/gate | 766b94b | no | manifest present | not reached | 2026-12-29T14:00:03Z |
| quirq-ai/github-activity | d4a8271 | no | manifest present | not reached | 2026-12-29T14:00:11Z |
| quirq-ai/heartwood | a99be46 | no | manifest present | not reached | 2026-12-29T14:00:24Z |
| quirq-ai/hub | 37485d1 | no | manifest present | not reached | 2026-12-29T14:00:32Z |
| quirq-ai/infra-config | 36fdd2b | no | manifest present | not reached | 2026-12-29T14:00:32Z |
| quirq-ai/innernet | 7afd503 | yes |  | passes | 2026-12-29T14:01:47Z |
| quirq-ai/installer | d7087aa | yes |  | build fails | 2026-12-29T14:01:13Z |
| quirq-ai/instants | 6900082 | no | manifest present | not reached | 2026-12-29T14:01:03Z |
| quirq-ai/lan | a11929c | no | manifest present | not reached | 2026-12-29T14:00:54Z |
| quirq-ai/launchpad | cfbb2f1 | no | manifest present | not reached | 2026-12-29T14:01:27Z |
| quirq-ai/library | 4e0cce2 | yes |  | build fails | 2026-12-29T14:01:25Z |
| quirq-ai/liftoff | 4f2c068 | no | manifest present | not reached | 2026-12-29T14:01:39Z |
| quirq-ai/llm-benchmark-dashboard | e425ba2 | no | manifest present | not reached | 2026-12-29T14:01:56Z |
| quirq-ai/marketing | 189a217 | no | manifest present | not reached | 2026-12-29T14:01:49Z |
| quirq-ai/minutes | 06be6ec | no | manifest present | not reached | 2026-12-29T14:02:02Z |
| quirq-ai/monitoring | 8f14f4a | yes |  | passes | 2026-12-29T14:03:38Z |
| quirq-ai/perf | 4224c0e | no | kind commands | build fails | 2026-12-29T14:02:28Z |
| quirq-ai/project-films | 1e16521 | no | manifest present | not reached | 2026-12-29T14:03:38Z |
| quirq-ai/qq | af16f39 | yes |  | build fails | 2026-12-29T14:03:44Z |
| quirq-ai/quirq | 876b598 | no | manifest present | not reached | 2026-12-29T14:02:50Z |
| quirq-ai/quirq-orbit | 5f4464c | no | manifest present | not reached | 2026-12-29T14:03:17Z |
| quirq-ai/quirq_ai | 13c26af | no | manifest present | not reached | 2026-12-29T14:03:43Z |
| quirq-ai/quirqy | 4aa401f | no | manifest present | not reached | 2026-12-29T14:04:00Z |
| quirq-ai/quitter | f4ac9ca | no | manifest present | not reached | 2026-12-29T14:04:08Z |
| quirq-ai/recipes | 91c68f4 | yes |  | build fails | 2026-12-29T14:05:56Z |
| quirq-ai/release | 94c9d9b | no | manifest present | not reached | 2026-12-29T14:04:06Z |
| quirq-ai/remote-build | ded132b | no | kind commands | build fails | 2026-12-29T14:04:40Z |
| quirq-ai/research | f7991fc | no | manifest present | not reached | 2026-12-29T14:04:29Z |
| quirq-ai/rollers | 53482fb | yes |  | build fails | 2026-12-29T14:04:45Z |
| quirq-ai/setup | ef23f28 | no | manifest present | not reached | 2026-12-29T14:04:52Z |
| quirq-ai/space-hub | f6405e1 | no | manifest present | not reached | 2026-12-29T14:05:03Z |
| quirq-ai/sync | 61121b5 | yes |  | build fails | 2026-12-29T14:05:32Z |
| quirq-ai/test-pipelines | e1ec337 | yes |  | build fails | 2026-12-29T14:05:47Z |
| quirq-ai/toolchains | c401fb1 | yes |  | passes | 2026-12-29T14:05:49Z |
| quirq-ai/ui | 2834d85 | no | manifest present | not reached | 2026-12-29T14:05:51Z |
| quirq-ai/vangogh | ee7e4fb | no | manifest present | not reached | 2026-12-29T14:06:06Z |
| quirq-ai/vercel-activity | 89336e0 | no | manifest present | not reached | 2026-12-29T14:06:19Z |
| quirq-ai/website | d2f2306 | yes |  | build fails | 2026-12-29T14:08:57Z |
| quirq-ai/wiki | 6974121 | no | manifest present | not reached | 2026-12-29T14:06:26Z |
| quirq-ai/xo | 4a63553 | yes |  | build fails | 2026-12-29T14:08:43Z |
| quirq-ai/xo-claude-plugin | 1264272 | no | manifest present | not reached | 2026-12-29T14:06:40Z |
| quirq-ai/xo-cowork-api | 70d288d | no | manifest present | not reached | 2026-12-29T14:06:44Z |
| quirq-ai/xo-landing | bbaedc4 | no | manifest present | not reached | 2026-12-29T14:07:02Z |
| quirq-ai/xo-plugins | 16fff07 | no | manifest present | not reached | 2026-12-29T14:07:11Z |
| quirq-ai/xo-space | 57f16ca | yes |  | test timed out | 2026-12-29T14:26:57Z |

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
