# test-pipelines

Part of **quirq infra** ("qq"), quirq-ai's CI/CD system for repos in any language. This repo turns
test output into stored results and mechanical verdicts.

**Chromium counterpart:** ResultDB (the results store and its ResultSink) and LUCI Analysis
(verdicts, flake handling and failure clustering).

## What it holds (plan §5.4, §5.10)

- **Result**: one test or action outcome, write-once, normalized. JUnit XML is the input,
  which every test adapter in `quirq-ai/recipes` emits.
- **Run**: one gate or post-submit attempt that produced Results.
- **Verdict**: computed mechanically from Results. Failed tests are retried, then run without the
  change; only failures that pass without the change fail it.
- **Failure**: one record per held canary, canary rollback or auto-revert, mirrored to a labelled
  GitHub issue, linking culprit, operation and fix.
- **Scorecard v0**: a script that computes plan §8's metrics from the store.

v0 has no cloud, so storage sits behind a `backend` interface. Retry policy comes from
infra-config's `flakes.toml`.

Plan and every v0 item: [quirq-ai/infra-config](https://github.com/quirq-ai/infra-config),
`docs/plan.md` and `docs/v0.md`.

## Storing a job's results (V0-TST-01)

Add the sink after the test steps of any builder, pinned by commit:

```yaml
- uses: quirq-ai/test-pipelines/sink@<commit>
  if: always()
  with:
    junit: .qq/out/junit/*.xml     # one glob per line
    name: ${{ strategy.job-index }} # only under a matrix, so each leg's run is distinct
```

A dispatched run that checks out another commit than `GITHUB_SHA` (a backfill) passes
`commit: ${{ inputs.commit || github.sha }}` and `kind: postsubmit`; the commit must be 40 hex.
A run whose commit differs from `GITHUB_SHA` is stored with role `backfill`: queryable, but left
out of the scorecard, since it finished long after its commit landed. One job that backfills
several commits needs a different `name` per commit (results are write-once per run id).

It normalizes every JUnit report into `Result` records, computes the run's `Verdict`, and keeps the
bundle (`run.json`, `results.jsonl`, `verdict.json`, in a directory) as a workflow artifact named
`qq-results-<run id>`. The run kind comes from the event: `merge_group` is `gate`,
`pull_request` is `presubmit`, a push to the default branch is `postsubmit`. A job with no reports
still stores a run, marked as having no results and failing, because a missing signal is not a
pass, and so does a report with no test cases. Failing tests never fail the sink step; a report
that is not JUnit XML does. Within one run a test with any unexpected result is UNEXPECTED: a
repeated id is not a retry, so only V0-TST-03's explicit retries make a test FLAKY.

What the sink publishes is permanent: the artifact is public on a public repo, and `collect`
copies it into the write-once `results` branch, which keeps it after the job log is deleted. So
each `Result` holds only structured fields (test id, status, expected, duration, file, report
path, metrics) and the head of its failure or skip message: the first 20 lines and 200
characters (plus a short truncation marker), with any `<system-out>`/`<system-err>` markup cut out. That is enough for the
assertion and the first frames, which tell failures apart; the full text stays in the job log.
`raw` is empty, and `<system-out>`/`<system-err>` are never stored (audit R3). To also keep each
`<testcase>` element as it was, captured output included and capped at 16,000 characters, pass
`keep-raw-junit: "true"` (`--keep-raw-junit`); only do that when everything the tests print may be
public forever. Bundles written before this change keep their `raw` and still import.

The same thing from a shell:

```sh
qqresults sink --backend local --repo quirq-ai/xo-space --commit HEAD --junit '.qq/out/junit/*.xml' --out .qq/results
qqresults show .qq/results/qq-results-...
```

Records live in `src/qqresults/model.py` (schema `quirq-results/1`): `Change`, `Run`, `Result`
(write-once, normalized; the raw `<testcase>` only with `keep-raw-junit`), `Verdict`, and
`Failure` (plan §5.10). Test ids are `<classname>::<name>`, which keeps pytest, vitest,
jest-junit and gotestsum ids stable across runs. Everything that knows GitHub is in
`backends/github.py`.

## The results store and scorecard v0 (V0-TST-02)

The store is a write-once tree of run bundles (`runs/<bundle>/`), kept on this repo's `results`
branch. The `scorecard` workflow collects every `qq-results-*` artifact from xo-space's,
innernet's and this repo's runs into it (website, onboarded since, is not collected yet), commits only new files, and writes `scorecard.md` and `scorecard.json` next to them
(and to the run's summary). It also collects perf's runs (V0-PRF-01): their Run names the
measured repo with kind `other`, so they are stored and queryable but never counted as that
repo's presubmit, gate or post-submit runs. Importing a run that is already stored is a no-op;
importing different bytes for the same run is an error.

```sh
git fetch origin +refs/heads/results:refs/remotes/origin/results && git worktree add .qq/store refs/remotes/origin/results
qqresults query runs --store .qq/store --repo quirq-ai/xo-space --kind postsubmit --failed
qqresults query results --store .qq/store --run <run id> --unexpected
qqresults query history --store .qq/store --test 'tests.test_greet::test_hello'
qqresults scorecard --store .qq/store --days 7          # --json for machines
qqresults collect --store .qq/store --repo quirq-ai/xo-space   # needs GITHUB_TOKEN
qqresults collect --store .qq/store --repo quirq-ai/xo-space --report r.jsonl \
  && qqresults scorecard --store .qq/store --collect-report r.jsonl   # "Collect incomplete" on skips
```

Scorecard v0 measures, per repo: gate time-to-green p50/p90 (gate runs carry their queue-entry
time once `quirq-ai/gate/timing` exports `QQ_QUEUED_AT`, a strict RFC 3339 time, before the sink, V0-GAT-04; one sample per green gate workflow run, from its first queue entry to the last
finish of the latest attempt of each job, so a re-run counts its whole wait and red runs are
not counted), main-red minutes per week (commits in main's push order, each push's `before` to
its `after`; when the stored runs do not link them into one chain, by job finish time, and the
row says so), flake rate, pass rates of gate,
post-submit and presubmit runs, and runs that stored no results. A run with test results is red
when its verdict failed; one without (a repo whose only check is a typecheck, or a job that
broke before its tests) is red only when the job itself failed, and a cancelled job, such as one
superseded by a newer push, is not counted. The sink records the job's status for this. Every other plan §8 metric is
listed as not measured, with the work item (quirq-infra v0 or v1) that will measure it, or
`TODO(suraj): no item yet`; nothing unmeasured shows as zero. A metric whose runs are stored but
say nothing (cancelled, or no results and no job status) is not measured and says "runs stored,
status unknown" rather than waiting on runs.

### A partial collect says so

A repo's artifact listing is read up to 20 pages (2,000 artifacts, newest first); when it is cut
there, the report names it as a skip, so the card says "Collect incomplete". `collect` skips an artifact it cannot read (an API error such as a rate-limited 403, a bad
archive, a bundle that fails its checks) with a warning, so one bad artifact cannot block the
others, and a repo whose artifacts cannot be listed does not stop the next repo. An artifact
from a run collect does not trust (a fork's pull request, a workflow not allowed, a
`--cross-repo` run off the default branch) is refused by policy at every collect; it is
reported apart as "refused (not trusted)" and is not a skip, so `--strict` ignores it. The card
must not present what is left as complete, so the scorecard workflow joins the two through one
report:

- `collect --report FILE` appends JSON lines to FILE: `{"repo", "finished": false}` for every
  repo before any is read, then, per repo, `{"repo", "finished": true, "listed", "new",
  "stored", "skipped": [reason, ...], "refused": [reason, ...]}`. Several collect calls share
  one FILE, and one repo's passes are merged: it is incomplete if any pass was. It lives in the
  runner's temp directory, never in the store, so no stale report carries over to a later card.
- `scorecard --collect-report FILE` reads it, and the card (and `scorecard.json`'s `collect`)
  then says either "Collect complete" or "Collect incomplete", with each repo that skipped
  artifacts (how many, and the first five reasons), could not be listed, or did not finish.
  Trust refusals are listed apart under either and never make it incomplete.
  A missing or unreadable report, or one that names no repo, is incomplete too; when the
  collect step fails, the workflow appends a `(collect step)` line that did not finish.

Error messages carry no URL query, so a signed storage URL never reaches the card. The runs
collect missed are left out of that card only: a skip from an API error is retried by
the next collect. Without `--collect-report` the card says nothing about collect, as before.

### Across the org

Three rows come from outside the store, each read from a public file another writer publishes,
anonymously, and each "not measured" with the reason while that file is missing or does not
read (never zero):

- **Recurring failure classes**: the classes `qqresults recurrence` finds (below, V1-TST-04) in
  its window; target 0.
- **Revert precision** (V1-GAR-02): the gardener's `ledger` branch `summary/precision.json`
  (`qq-gardener-precision/1`), confirmed reverts over judged ones (confirmed + wrong) for all
  failure types (closed and expired reverts are listed beside it, never counted); not measured
  until one revert is judged. `scorecard --precision FILE`.
- **Rollback time** (V0-REL-02): release's `release-state` branch `rollbacks/*.json`
  (`qq-rollback-time/1`), the newest drill's seconds against the 10-minute budget, with the
  median of every rollback (drill, manual or soak) beside it; not measured until a drill runs.
  `scorecard --rollbacks DIR`.

The workflow reads both files with a shallow, sparse, blob-filtered clone of that one path.

### What collect trusts

Any workflow run in a collected repo can upload an artifact, so `collect` takes who produced one
from GitHub, never from the artifact's contents, and then requires the contents to agree. Each
artifact's workflow run (`GET /repos/{repo}/actions/runs/{id}`, fetched once per run) must:

- have run the repo's own code: its head repository is the repo, so a fork's pull request
  never writes;
- come from an allowed workflow file: `--workflow GLOB`, repeatable, by default
  `.github/workflows/qq-*.yml` (infra-config's generated builders) and
  `.github/workflows/presubmit.yml`. The `scorecard` workflow adds `failure-demo.yml` for this
  repo and `perf-publish.yml` for perf.

A run is on the default branch only when its head branch is the default branch's name and its
head commit is in that branch's history (`GET /repos/{repo}/compare/refs/heads/{default}...{sha}`
is `identical` or `behind`, fetched once per commit), so a tag named like the default branch is not.
Every bundle in it must then name that run and one of its attempts in its id
(`github/<repo>/<run id>/<attempt>/<job>`) and claim the kind its event gives: `merge_group` is
`gate`, `pull_request` is `presubmit`, a push to the default branch is `postsubmit`, a schedule
or dispatch on the default branch is `postsubmit`, `canary` or `other`, and a push, schedule or
dispatch off it only `other`. Its `commit` must be the run's head commit (a dispatched backfill
and V0-TST-03's base run are the exceptions). For a pull request, whose run tests GitHub's merge
commit that the API does not name, `commit` is not checked; instead the change's `head_sha` must
be the run's head commit, and its `number` one of the run's `pull_requests` when GitHub lists any
(it does for a same-repo PR). A gate run's `queued_at` must lie between 24 hours before GitHub
created its workflow run and five minutes after the run's finish (the finish is the runner's
clock), so one bad runner clock cannot dominate p90; without the run's creation time it is refused. A run may name another repo only as kind `other`, from a repo given
with `--cross-repo` (the `scorecard` workflow passes `quirq-ai/perf`). Such a source can name any
repo, so everything from it is held to more: `--workflow` must be given (its default globs never
apply to it, and collecting it without one is an error), and only its push, schedule, dispatch
and workflow_run runs on the default branch are read; every other artifact of it is refused. The
artifacts API does not say which job uploaded an artifact, only which workflow run, so the job is not checked:
a cross-repo source must upload from a workflow file of its own that holds only trusted jobs
(no pull request triggers, no job running code under test). An uploader started by workflow_run
vouches for the run that triggered it, which collect cannot see: it must filter on the default
branch, check that run's event and head repository, and never republish that run's artifacts
unchecked (perf-publish.yml reads perf's validated `perf-data` branch instead). Since such an
uploader's bundles describe the run that triggered it, a bundle it writes about its own repo is
held to the same rules as one naming another repo: kind `other` only, and its commit is not
checked against the uploader's head (the compatibility check's verdict on this repo is one).
A bundle's role is its own claim, so the compatibility roles (`compat`, `compat-qq`) are taken
only from `compat-publish.yml`'s workflow_run runs of a `--cross-repo` source, whose bundles
must each carry one; any other bundle claiming them is refused. Failure records are taken only from
push, schedule or dispatch runs on the default branch; the record must be for the repo, its id
must be the one its kind, repo and subject give (unless the subject is the public
`sha256:<16 hex>` digest of a free-text one, which cannot be checked against the id; the id must
then still be `<kind>-<16 hex>`), its
`run_id` must name the run, and its opening time must lie between 24 hours before GitHub created
that run and 5 minutes after the run's last update or now, whichever is later (without the run's
creation time it is refused). A link bundle (from the `link` action) is held to the same: its
`target.json` must name a record of the repo by a `<kind>-<16 hex>` id and name the run in its
`run_id`. Its links are added only to a record already stored, and every bundle in an artifact
is checked against its record before any is imported. A bundle whose record is not stored yet
is tried again after the rest of the listing (its record may be in a newer artifact); if the
record is still missing, it is retried at the next collect, and refused for good (and not read
again) once it is 7 days old, since a record still missing after 28 scheduled collects was refused or has expired. A
link bundle may carry no mark but `security`; one with any other mark is refused whole. Every
link, in a record's artifact or a link bundle, must be dated between its record's opening and
5 minutes from now (later links win, so a link dated far ahead would outrank every later one); a
link bundle's links may also be dated up to 5 minutes before the opening, for the clock of the
runner that wrote them.
Records are type-checked (strings,
finite non-negative numbers, booleans, RFC 3339 UTC times like `2026-10-04T10:00:00Z`);
artifacts over 20 MB, zipped or not, and bundles over 50,000 results are refused. Artifacts are
read oldest first, so a record reported again keeps the opening time and run of its first report.
A refused artifact is a warning (`--strict` makes it fail the step). A stored
record that does not read is left out of queries and the scorecard, with a warning and a count
in the card, so it cannot break them.

What this still trusts: a run's own code shapes its record. Anyone whose change runs in the merge
queue (`merge_group`, including a fork's PR once it is approved into the queue) or as a same-repo
pull request can make that run's bundle say what they like, within its kind, run and commit. A
failure record's links are additive: a later default-branch run can add links (and so close the
record) to a record an earlier run opened, and a record with a digested subject may carry any id,
so a default-branch run of an allowed workflow can add to any record of its repo.

The `results` branch is only ever added to, by the `scorecard` workflow. Each run, the
workflow runs `qqresults check-store` over the branch's whole history (a blob-less clone, trees
only; a merge is compared with each of its parents), and before it pushes, over the staged
changes: an edit, delete, rename or type change of anything but `scorecard.md`,
`scorecard.json` and `derived/` (files recomputed from the records) is a violation. A staged
violation fails the save step and nothing is pushed. Gate's `qq-state-branches` ruleset (gate
`settings/github.toml`, applied with the repo rulesets at gate `6610664`) blocks force-pushes and
deletion of it, so the stored history cannot be rewritten; a missing branch is started afresh,
which only that ruleset prevents.

### When the check fails

A violation in the history does not stop collecting, since artifacts expire: the run still
collects and saves new records (the staged check still guards that push), then fails at its
last step, so the `scorecard` writer turns red on the monitoring dashboard's Health page, and
every later run stays red until the cause is dealt with. The history cannot be rewritten, so a
person reviews the flagged commit (its id is in the step's output) and, if it was harmless (for
example a mistaken edit that a later commit reverted), adds its full id to
`.github/results-accepted.txt` with `#` and why, in a pull request a person reviews (by
convention: no rule enforces a review of that file). The check skips the commits listed there and
no others; a malformed line fails the check. It names each flagged commit by its full 40-character
id, ready to copy. A commit that reverts a flagged edit edits the record again, so it is flagged
too and needs its own line (a revert that only re-adds a deleted record is an addition).

## Retry, then compare with base (V0-TST-03)

Give the sink a rerun command and let its verdict decide the check:

```yaml
- run: python -m pytest --junitxml=results/junit.xml   # the adapter's own test command
  continue-on-error: true
- uses: quirq-ai/test-pipelines/sink@<commit>
  if: always()
  with:
    junit: results/*.xml
    rerun: python -m pytest --junitxml="$QQ_JUNIT_DIR/rerun.xml"
    setup: python -m pip install -e .     # only if tests import installed code (see below)
    infra-config: .qq/infra-config    # [verdict] from flakes.toml
    fail-on-verdict: "true"
```

Failed tests are rerun with the change (`retry_failed` times, default 1, at most 3); with more
than `max_failures_to_retry` failures (default 20) the change is treated as broken and nothing is
retried. Those that still fail
are rerun at the base commit, in a git worktree, `retry_failed + 1` times. A test that passes on
a retry is FLAKY, one that fails an assertion (FAIL) on every retry and on every base run, with
messages of the same kind, is EXONERATED, and every other failure is UNEXPECTED and fails the
change: one that passes on any base run, one that crashes on any base run (a JUnit error, such
as a fixture that reads a generated file the base worktree lacks; a crash on base is no signal,
even when the change crashes too), one that crashes with the change but fails an assertion on
base, one that fails differently there, one whose failure has no kind (below), and one with no
base result, such as a new test. When every failure on both sides has a JUnit `type` (an
exception class, as Surefire writes it), the types decide: different types fail differently,
however little each says (a `TypeError` with the change is not an `Error` on base), and one
type shared by every failure is the kind if it carries one. Only when a type is missing, or
every failure has the same type and it says nothing (Rust libtest's `assert`), do the messages
decide: the kind is the first word of the message's first line, after removing ANSI escape
codes and a leading pytest `E` marker. Types and message words alike carry a kind only if they
look like an exception class (audit M1: an allowlist, not a list of words to skip): an
identifier or namespaced identifier (`a.b.C`, `a::C`) whose last part is CamelCase and ends in
`Error`, `Exception`, `Failure`, `Fault` or `Panic` after at least one more letter, such as
`FileNotFoundError:` (not `Error`, `Terror`, `parse_error` or node's `testCodeFailure`).
**A failure with no class-like kind never exonerates**: an empty message (libtest writes none), a file path
(`src/lib.rs:5:9:`), a test name, prose (`expected`, MSTest's `Test method X threw
exception:`), a quoted word, `assert`, `thread` (`thread 'x' panicked at`), `Traceback`, jest's
`thrown:` or `Timeout`. So a test body that reads a missing generated file on base (a FAIL in
pytest) does not exonerate a change that makes it raise something else. Generic words carry no
kind even when class-like: `Failed`, `Error`, and root classes such as `Exception` or
`Throwable`, under any namespace. Neither do assertion classes, which runners raise for every
failed check (`AssertionError`, `AssertionFailedError`, `ComparisonFailure`,
`ExpectationFailedException`, `MultipleFailuresError`, and any whose last part contains
`Assert`), as a type or as a message word: a bare `assert` that fails on base for one reason
never exonerates one that fails with the change for another. A type carries no kind when it is
one of those, is not class-like, is a runner
category written for every failure whatever went wrong (audit N1: libtest's `assert` for an
`assert_eq!` and for an unrelated `unwrap()` panic alike, and `timeout`; cargo-nextest's `test
failure`, `test timeout` and `test abort`; `panicked`, `traceback`, `thrown:`, `abort`,
`signal`), or contains whitespace (including joined types such as `A / B`). A `<failure>` that
reports a timeout, an abort or a signal is a CRASH, like an `<error>`, so it never exonerates:
one whose `type` is not an exception class and has the word `timeout`, `abort`, `aborted`,
`signal` or a signal name, split at camelCase humps too (libtest's `timeout`, nextest's `test
timeout`, node's `testTimeoutFailure`), or one with no type, or a type that is not an exception
class, whose message's first line begins with such a report (`Timeout of 2000ms exceeded`,
pytest-timeout's `Failed: Timeout >1.0s`, jest's `thrown: "Exceeded timeout`, `timed out`,
`Aborted`, `killed by signal 9`, `signal: 11, SIGSEGV`, `SIGSEGV`). A failure whose type is an
exception class stays a FAIL whatever its message says (`timeout: expected 3 to equal 5` with
`AssertionError`), as do `assert timeout == 5`, `timeout is None` and `signal 5 != 3`; a
timeout named later in the line or as an exception class (`TimeoutError`) stays a FAIL too, and
its kind is compared as usual. This is a heuristic and
cannot tell two failures of one kind apart. The retry and
base runs are stored too, linked to the run by `parent` and listed in the verdict's `inputs`.
The base side runs in the same job, so the rerun command must test the code in its working
directory. If the tests import installed code (an editable install, a build outside the tree),
pass `setup`: it runs in the base worktree before the base tests and in the change's checkout
afterwards, or the base side would test the change's code and wrongly exonerate it. If the base
cannot be checked out or `setup` fails there, the retries are still stored and nothing is
exonerated; if `setup` fails to restore the change, the step fails. The base is the tested
commit without this change: for a pull request or a merge-queue entry, the tested merge commit's
first parent; for a push, the commit before it. When the target branch's commit (base_sha)
differs, the test must also fail there: a failure is exonerated only if it fails at every base.
That stops a fix queued ahead from exonerating a regression in a merge-commit queue, and a
rebase queue's PR whose earlier commit broke the test while main passes. It does not cover a
rebase queue where an entry ahead fixes the test and the PR's own earlier commit breaks it
again: both bases fail, and the real base (the entries ahead without any of the PR's commits)
is not derivable from the event. So a run whose base is its tested commit's first parent (a
pull request or merge-queue entry, whatever its `kind`) is compared with base only when that
commit is a merge (a pull request's merge ref, or a merge-commit queue) or has one parent that
is base_sha (a squash, or a one-commit rebase, with nothing queued ahead). Any other queue
entry, one parent that is not base_sha, which includes a squash queue with entries ahead, is
not compared, and its still-failing tests stay UNEXPECTED ("rebase-method queue: base not
derivable"). An explicit `base` is one more base the failure must also fail at: it never
replaces the run's own bases or skips this check. It must be a full 40-hex commit id, since a
tag can shadow a branch of the same name: with a branch or tag name, the run's bundle and
retries are still written, but nothing is compared ("not a full 40-hex commit id; not
compared"), so its still-failing tests stay UNEXPECTED and `fail-on-verdict` fails. Without
`rerun`, `base` is not used. TODO(expert): derive the base from the PR's
commits, or read the queue's merge method from the branch rules (ORG-03 settled on squash merge
queues for every repo, so a squash entry with entries ahead is not compared today). The rerun command comes from the builder, so the core never names a runner;
`$QQ_RETRY_TESTS` lists the failed test ids for a command that can select them. CI proves the
done-when with `tools/planted_demo.sh`: the planted failure is exonerated, and changes that break
a test or the code under it still block, including a Rust crate (real `cargo test` JUnit, through
`RUSTC_BOOTSTRAP=1 ... -Z unstable-options --format junit`) whose test panics on base and fails
an `assert_eq!` with the change. No generated builder passes `rerun` yet (infra-config `generated/`), so the retry and base
comparison run in this repo's CI, not yet in any product's gate.

## Quarantine with expiry (V1-TST-01)

A repo lists the tests it quarantines in `infra/quarantine.toml` (infra-config flakes.toml
`[quarantine] file`), next to its manifest:

```toml
[[test]]
id = "tests.test_x::test_y"                                   # as the sink stores it
issue = "https://github.com/quirq-ai/xo-space/issues/12"      # needed (needs_issue)
added = "2026-12-28"                                          # UTC dates
expires = "2027-01-10"                                        # at most max_days (14) after added
reason = "timing-dependent assertion"
```

Pass it to the sink with `quarantine: infra/quarantine.toml` (or `-` for flakes.toml's path). A
listed test that fails is `QUARANTINED`: it does not fail the verdict, and the verdict counts
it. It still runs and is still stored, so its flake rate keeps being measured. Every entry fails
the run once its expiry date has passed, whether or not the test failed, until the test is fixed
and the entry removed, or the quarantine is renewed with a new date (a reviewed change). An
entry without an issue, with a bad date or held longer than `max_days`, a test listed twice, or
a list that does not read fails the run too; no file is no quarantine. On a change (a pull
request or merge-queue run, or with `--base`), only entries its base commit already has apply,
with the base's issue and expiry: a change cannot quarantine the test it breaks, and an entry it
adds or renews applies once it lands. Its own list's problems still fail it. A base commit that
cannot be read applies no entry; it fails the verdict with the reason when the change has a list
and a failing test, and is only noted otherwise. The run's results are still written and stored.
A post-submit run on main uses the list as landed; any other run with no base known applies no
entry, and the verdict says so. The issue link is checked by shape only (not that it exists or
is open), so the repo's CODEOWNERS should own the file (flakes.toml `approval = "owner"`);
xo-space, innernet and website have no CODEOWNERS file yet.

```sh
qqresults quarantine add --test 'tests.test_x::test_y' --issue <issue URL> --days 7   # an agent's quarantine
qqresults quarantine check                                    # fails on an expired or malformed entry
```

CI proves the done-when in `tools/planted_demo.sh`: a planted flaky test blocks, is
quarantined with `quarantine add`, stops blocking, and fails CI once the date passes.

## Known flakes and new tests (V1-TST-02, V1-TST-03)

The `scorecard` workflow writes each repo's flake history into the store, at
`derived/flakes/<owner>/<repo>.json` (`qqresults flakes write`; schema `qq-flake-history/1`). It
reads only the repo's post-submit runs on main in the last `window_days` (infra-config
flakes.toml `[exoneration]`, 14): code that landed, never a pull request's presubmit nor a
merge-queue run whose change may never land. Per test, a run is one job on one commit with all its
attempts, and it is flaky when the test passed on a retry (FLAKY) or failed in one attempt and
passed in another (KNOWN_FLAKY is flaky too; EXONERATED counts as a failure). A test is **known flaky** with
at least `min_runs` (10) runs, `min_flaky_runs` (3) of them flaky and a flake rate of at least
`min_flake_rate_pct` (5%). `qqresults flakes show --store DIR --repo OWNER/NAME` prints the flake
rate per test.

A builder passes that file to the sink as `history` (fetch it from
`https://raw.githubusercontent.com/quirq-ai/test-pipelines/refs/heads/results/derived/flakes/<owner>/<repo>.json`):

- A test the history calls known flaky that flaked with the change (failed, then passed on a
  retry) is `KNOWN_FLAKY`: counted apart from other flakes, and it passes as FLAKY does
  (flakes.toml `exonerate_known_flakes`). One that failed every run with the change still fails
  it, with a note: a change that breaks a flaky test is still a break, and without retries
  nothing is exonerated. A whole step reported as one test (`qq::<step>`, as an adapter without
  per-test results reports it) is never known flaky. Quarantine (above) is the deliberate, dated
  way to stop a test blocking.
- With `rerun`, a test the history has never seen in a post-submit run is **new**, whatever its
  result here, except one that only skipped (it did not run: a platform-only test, say), which is
  neither rerun nor refused. One that failed any run so far, its retries included (so a FLAKY one too), is
  `UNEXPECTED` at once; one that passed runs `new_test_runs` (5) more times before the change may
  land, and one failure or missing result there makes it `UNEXPECTED` ("new test is flaky").
  Over `max_new_tests` (50) new passing tests only the first are rerun, and the verdict says so.
  A test whose id changes every run (a timestamp in a parameter) is always new. The extra runs
  are stored with role `newtest`.
- A missing, unreadable, foreign or stale (over 48 hours old) history exonerates nothing, and
  the verdict says so; a missing one also finds no new tests. A history that knows no test (no
  post-submit run in the window) finds no new tests either: the verdict says the new-test check
  is off, and `flakes write` puts that on the card.

The rerun command often reruns the whole suite, so a new test can run during the retries of
another; those runs do not count towards its check. CI proves both done-whens in
`tools/planted_demo.sh`.

### Reading infra-config

Every `--infra-config` reads infra-config's `config/flakes.toml` and `config/postmortem.toml` as
data (Python's `tomllib`); nothing here imports or runs infra-config's code, since these
commands run in jobs that hold a write token. infra-config's own CI checks the files against
their schemas. In the `scorecard` workflow (collect, flake histories, the card, recurrence) a
file that does not read leaves the built-in values, with a `::warning::` annotation (on stderr,
since the card goes to stdout) and a line under "Warnings" on the card (the commands append it
to `$QQ_CONFIG_WARNINGS`, which `scorecard --config-warnings` reads). While `postmortem.toml
[labels]` does not read, `collect` stores results but holds back failure records: the store is
write-once, so a record filtered with the wrong labels would stay wrong; they are collected once
the labels read, as long as GitHub still keeps their artifacts (90 days by default). The card is
written to a temporary file and moved into place, so a config problem never stops collecting
results or blanks the card. The sink and `quarantine` stay strict: a config that does not read
fails them.

## Failure records (V0-TST-04)

Every held canary, canary rollback and auto-revert opens one write-once `Failure` record (plan
§5.10), mirrored to one GitHub issue labelled `qq-failure` and `qq-failure:<kind>`:

```yaml
- run: ./probe --report > "$RUNNER_TEMP/qq-summary.txt"   # written on the runner, never echoed
- uses: quirq-ai/test-pipelines/failure@<commit>     # needs issues: write
  with:
    kind: canary-held                                 # canary-held | canary-rollback | auto-revert | red-run | fuzz
    subject: ${{ steps.build.outputs.digest }}        # same kind, repo and subject: same record
    summary-file: ${{ runner.temp }}/qq-summary.txt   # one line on what happened; not logged
    stage: probe
    signal: health
```

GitHub prints every input of an action (and its steps' environment) in the run log, and a public
repo's run logs are public. So the `summary` input is published in the run log whatever the
classifier decides, and it exists only for text you would publish anyway. Pass the summary as
`summary-file: <path>`, a file on the runner (the file's contents are not logged), and never put
security detail in any other input on a public repo. Write that file without echoing the text through the log: a step that
runs `echo "${{ ... }}" > summary.txt` has the expression expanded into its script, and the script
is printed in the log, so the text is public anyway. TODO(suraj): where private details live.

The record id is derived from kind, repo and subject, and the issue carries the id in a hidden
marker, so reporting the same event twice (a retried pipeline, a second runner) still gives one
record and one issue. GitHub's issue list can lag behind a create, so two racing runners may
each open one; every report closes each open issue with the marker but the lowest-numbered as a
duplicate. What is learned later is added as link records, never by rewriting, with the
`link` action:

```yaml
- uses: quirq-ai/test-pipelines/link@<commit>        # needs issues: write
  with:
    id: ${{ steps.failure.outputs.id }}               # the failure action's id output
    culprit: quirq-ai/xo-space@<commit>
    fix: https://github.com/quirq-ai/xo-space/pull/12
    covering-test: <commit or URL>
    dir: .qq/store/failures   # only when the record is not the failure action's in this job
```

It adds the links to the record in `dir` (by default the directory the failure action keeps in
this job; otherwise a checkout of the `results` branch's `failures/`), updates the issue (closing
it when complete), and uploads the links this call added as a `qq-failure-*` link bundle:
`target.json` (the record id, its repo and this run) and `links/`, filtered as the failure
artifact is. `collect` adds them to the stored record, so the store closes when the issue does.
On a security record the bundle carries no values: each link goes up as `withheld`, next to the
security mark, so the record can still close. Linking the same value again (the issue, on every
report) adds nothing to the store. From a shell, `--link-copy DIR --run-id RUN` writes the bundle:

```sh
qqresults failure link <id> --dir <store>/failures --culprit <owner/repo@sha> --fix <PR URL> \
  --covering-test <commit or URL> --mirror quirq-ai/xo-space   # updates the issue; closes it when complete
```

The store is the public results branch. Only `collect` and `failure link` write there, and both
write only what may be public (below): `collect` imports each artifact's public bundle, whatever
the artifact holds, and `failure link` stores any other value as `withheld` (it still marks the
record security if the value reads that way). Never run `failure open --dir` on a store path; it
writes the full record. Keep the detail where it belongs (the PR, the postmortem) and link to it.

A record closes only when culprit, fix and covering test are linked (infra-config
`postmortem.toml` `record_needs`), and the scorecard reports the share that are (TODO(suraj):
plan §8 also lists the operation). The scorecard counts held canaries, canary rollbacks,
auto-reverts and fuzz findings opened in the window; red-run records and the one planted record
that `failure-demo` reports (fixed by its id in `scorecard.DEMO_RECORDS`, so no pipeline can
take its own records out) are left out, each noted in the card. A fuzz
finding, like any security record, is stored only as its id and marks, so it is counted by id
and closes on its `withheld` links. A link stored as `withheld` counts as linked, so a record can
close on values nobody can read publicly.
TODO(expert): whether withheld links should count towards closing (audit S4).

Free text is never public without the opt-in. The issue title and body, the failure artifact and
the store carry only:

- kind, id, opening time and schema, which must have exactly the shape this version writes (an
  artifact whose record does not, or whose fields are not strings, is refused), and repo when it
  is a plain `owner/name` (org-chosen, so shown even when it reads like a security word);
- stage, signal and channel only when each is one of a small fixed list of known values
  (`failures.PUBLIC_LABELS`): stage `select`, `build`, `verify`, `fuzz-smoke`, `deploy`, `probe`,
  `soak`, `declare` (the canary pipeline's stages, plan §5.8), `presubmit`, `gate` or
  `postsubmit`; signal `health`, `canary-probe`, `canary-deploy`, `main-red-minutes`,
  `error-rate` or `session-drop` (infra-config `health.toml`); channel `canary`, `dev` or
  `stable`. Any other label shows as `withheld`, however harmless it looks. The list is
  infra-config's `postmortem.toml` `[labels]` when the caller passes an infra-config checkout
  (`--infra-config`, the failure action's `infra-config` input; the scorecard's collect always
  does), whose validator checks every channel and health signal is listed; each value must be a
  short lower-case word that does not read as security, or the call fails. Without a checkout,
  or while that file has no `[labels]`, the copy built into this version (above) stands. A label
  an older list allowed and a newer one drops is withheld when the store collects it;
- the subject, build digest, last good, first bad, run and every link (culprit, fix, covering
  test, operation, failure class, postmortem, issue) only when it is a commit (7 to 40 hex), a
  digest (`sha1:`, `sha256:` or `sha512:` with its full hex length), `owner/repo@<commit>` or
  `owner/repo#<number>`, a `https://github.com/owner/repo/` pull, issue, commit or Actions run
  URL, or the action's run id; references and URLs only when the owner is the record's own and
  the job name, and a repo name other than the record's own, do not read as security.

Those name slots are checked against a list of security words, not an allowlist, so a repo or
job name the list misses still shows. That is the accepted residual: it is a name chosen by the
org, not a description. Labels are not: a label outside the list above is withheld, because
labels such as `wild-pointer` or `timing-attack` slipped past the word list (audit R1).

Anything else, including any other URL, shows as `withheld` (a subject is replaced by its digest
instead). That fails closed on purpose: natural values such as a covering test id
(`tests/test_x.py::test_y`), an operation key or a failure class always show as `withheld`. The
summary stays in the local record unless you pass `public-summary: "true"` to the action (or
`--public-summary` to `qqresults failure open`/`link`). Since the record is write-once, a repeat
report publishes the summary only if it carries the same summary as the report that wrote it;
`failure link --public-summary` publishes whatever the record holds. The artifact is a public
copy written by `--public-copy`, never the record itself.

`--public-summary` (and `public-summary: "true"`) trusts the security classifier below, which is a
word list and can miss: a summary that describes a vulnerability in words the list does not know
is published. So keep it off for any failure that touches input handling (parsing, decoding,
authentication, crypto, file or network input), and turn it on only for summaries you would
publish yourself, such as a probe's status line.

The security classifier errs towards withholding: records flagged `security`, of kind `fuzz`, or
whose free text (summary, subject, labels, link values) matches security terms such as
"buffer overflow", "credential", "use-after-free", "remote code execution" or "without login" are
kept but never mirrored to a public issue, even with the opt-in. Words common in ordinary failures
(crash, panic, heap, leak, certificate, escalated, "not verified", overflow, injection, token,
auth, JWT, sandbox, privileged, access control, CORS) count only in a security phrase ("heap
buffer overflow", "SQL injection", "credential leak", "auth bypass", "missing authorization
check", "sandbox escape", "container breakout", "CORS any origin", "certificate verification
disabled", "JWT signature not verified"). Memory-safety findings (use-after-free, double free,
heap or stack buffer overflow, out-of-bounds read or write, invalid free, wild pointer, sanitizer
and KASAN reports) always count, as do a timing attack or side channel, a padding oracle, a TLS
downgrade, a skipped login, a hardcoded key and a zip bomb; a bare segfault, SIGSEGV, SIGABRT,
SIGBUS, SIGFPE, general protection fault, kernel oops, overflow, null dereference or out-of-bounds
index counts only when the record's free text anywhere (subject, summary, labels, links) also
names untrusted input (malformed, crafted, attacker, untrusted, remote or user input, a large
request, fuzzing) or an attack surface (TLS, a certificate, a decoder or parser, a codec, an image
or compression library, a packet, http2 or grpc, a font, a protocol, malloc, an allocation or
buffer size), so "SIGSEGV in tls handshake" is withheld and "segfault in worker" gets an issue.
"Remote exec" alone is not a security term (build systems run remote execution). Names the
org chose (the repo, the run id and job, the issue URL, and the record's own `owner/name` wherever
it appears, as in a run-id subject or a pull request link) are not classified, nor are digests
and hex runs. Text is matched after NFKC normalisation, removing zero-width and other format
characters, splitting camelCase and turning `_`, `-`, `.`, `/`, `:`, `#` and `@` into spaces,
so `test_jwt_not_checked` and `open-redirect` count. A security record's artifact holds only its id,
kind, subject digest (`sha256:<16 hex>`, even for a commit), run and a `security` mark, so the store learns the mark and
`failure link --mirror` on the store record never republishes it. The digest hides a prose
subject, not a commit: anyone can hash the repo's public commits and find which one it is. Reporting an existing record
again with `security: "true"` or security-looking text marks it security too. If a record only
looks that way after its issue was opened, the issue's text is hidden and it is closed, and the
step fails asking a repo admin to delete it: editing an issue does not remove the old text from
its history or from emails already sent. A withdrawn issue counts as a security mark itself: a
later report (a re-run on a fresh runner) never patches or reopens it, and its record turns
security. The record's earlier public copy may already be in an artifact by then; this job's
artifact is replaced by the marks-only one. TODO(suraj): where security records go instead.

Limits: a withdrawn issue is the only mark the action can see, so it holds only until a repo
admin deletes that issue; after that a fresh report that does not look security-related opens a
public issue again. Likewise, when the first report is security-related, no issue is opened, so
nothing on GitHub remembers it, and a later such report from a fresh runner (without
`security: "true"`) opens a public issue. The store learns the mark only once `collect` has run,
and the action does not read the store. TODO(expert): a durable mark the action can check before
opening an issue. The `failure-demo` workflow proves the done-when against the real API
with a planted held canary, then links and closes it with the `link` action.

## Failure classes and recurrence (V1-TST-04)

Every failure record has a class: `<kind>/<stage>/<signal>` from its public labels, with `-` for
an empty one, so two held canaries that fired the same probe signal share a class. A
`failure_class` link (`qqresults failure link <id> --failure-class NAME`) names the class instead,
but the public store keeps a link value only when it is a commit, digest or URL of the org, so a
class name is stored as `withheld` and the derived class stands. TODO(suraj): whether class names
from a fixed list may be public, like the stage and signal labels.

After every collect, the `scorecard` workflow's `recurrence` job (`qqresults recurrence`) looks
for a class seen `same_class_count` times (2) within `window_days` (14), from infra-config
postmortem.toml `[recurrence]`. Each opens one "close the class" work item: an issue labelled
`qq-close-the-class` in this repo, found again by the marker its body starts with, listing the
records and what closes it (`closed_by`: a new test, fuzz target or corpus entry, gate or health
signal that lands and runs). A later occurrence updates the issue, and reopens it when it was
closed before that record opened. Only the record kinds a postmortem trigger covers count (the
`records` lists of the triggers whose postmortem is not just `track`, so not post-submit-red's
red runs, two of which share a class whatever test failed; until infra-config has them, held
canaries, rollbacks, auto-reverts and fuzz findings), never the planted demo record or a security
record (never mirrored to a public issue). The issue carries
record ids, kinds, repos and the class, all public already. The job has `issues: write` and
`contents: read` only.

The store holds only the records `collect` reads: today the repos the scorecard workflow lists,
so failure records the release pipeline opens in its own repo are not in it yet, and their
classes are not counted.

## The compatibility check

Every public repo of the org should work with qq without being onboarded (no gate, rulesets,
merge queue, lkgr, canary or rollers), and a standing check keeps measuring how far qq gets. A
repo is **compatible** when, on its default branch:

1. it has `infra/repo.toml`, and `qqsync validate --kind <every kind in infra-config main's
   config/kinds.toml>` passes;
2. `qq sync` succeeds;
3. each target kind's interim commands, the ones qq's generated CI runs, pass on the org's
   toolchain pins.

Apart from that, the check runs qq's own path, `qq build` then `qq test` through recipes. It
never decides compatibility: a repo whose kind has no recipes adapter yet fails there, and that
is a gap in qq, not in the repo, so the card shows it in a column of its own. It runs after the
kind commands, on a reset checkout that keeps only what `qq sync` made, whether or not they
passed, and each half has a five-minute limit, so a qq that hangs reads as "timed out" in qq's
column, never as the repo failing.

- `.github/workflows/compat.yml` runs daily at 05:47 UTC and on demand. Its `plan` job lists
  the org's public repos, leaves out archived ones and those in `.github/compat-skip.toml` (one
  line each with the reason; CODEOWNERS covers it), and resolves the qq and infra-config main
  commits every job uses. Then one job per repo, named `compat (<repo>)`, checks the repo out at
  the head the plan resolved, installs qq the way a contributor does (`bin/qq` from that qq
  commit, with the qqsync and qqrecipes it pins), and runs the steps above. Kind names and
  commands come from infra-config through `qqcfg get kinds`; the workflow names none
  (`qqresults compat commands` runs them). qq runs the qq a repo's manifest pins (`[qq]` in
  `infra/repo.toml`) when that is not the launcher's own version, as it does for a contributor;
  the bundles name the launcher's commit as `executor`. Before qq's path the checkout is reset,
  keeping only what `qq sync` made (`.qq/toolchains`, `.qq/deps`, `.qq/sync.json`); qq's path
  runs only when that reset succeeded.
- Those jobs run other repos' code, so they hold only `contents: read`, no secret, no persisted
  credentials and no cache, and at most four run at once (the org's concurrent jobs are shared).
  Nothing they upload is trusted. `.github/workflows/compat-publish.yml` runs no repo code: after
  a compat run on main it reads each job's conclusion and its steps' conclusions through the
  Actions API, and the plan from the plan job's artifact only if that is the one artifact of its
  name and was created before the plan job finished (any job can upload into the run, and
  upload-artifact can replace an artifact). It writes one bundle per repo (kind `other`, role
  `compat`; commit, infra-config commit as `config_revision`, qq commit as `executor`) and one for
  qq's path where it ran (role `compat-qq`), into one `qq-compat-*` artifact. A missing job, a
  job that never finished, or a setup step that failed is a `CRASH` result that says so, never a
  pass.
- `scorecard.yml` collects those in a pass of its own (`--cross-repo quirq-ai/test-pipelines
  --workflow .github/workflows/compat-publish.yml --artifact-prefix qq-compat-`), so the other
  passes never list them and this pass lists nothing else. They never count toward a repo's
  metrics: the card shows the latest check's verdicts in a Compatibility table, with when it
  finished, the steps that failed and qq's path, and names the repos left out and why. A repo
  with an older verdict that the latest check did not check is listed apart and not counted.
- monitoring leaves exactly the runs named `compat (<repo>)` out of this repo's "CI on main"
  rollup (its `config/checks.ts`); `tests/test_workflows.py` keeps every other job from being
  named like that.
- It never blocks a merge, is never a required check and opens no issues.
- Only presubmit's capabilities run (`fetch`, `build`, `test`; `compat.CHECKED_CAPABILITIES`): a
  kind's interim `run`, `deploy` or `bench` command never runs in the check. A cancelled compat run
  publishes nothing when its plan job did not succeed (its concurrency group gave way before the
  plan ran); one whose plan ran is published, a cancelled repo job as that repo's crash. The plan
  artifact is kept 14 days, so a full re-run of an older compat run still publishes; re-running
  only its failed jobs may not, since publish looks for that attempt's plan
  (`compat-plan-<attempt>`), which only a full re-run uploads.
- Known limits (test-pipelines #36): the card names the skip file's repos, not the archived ones
  the plan leaves out; the workflow names its toolchains (setup-python, setup-node), so a new
  toolchain such as Go needs a workflow edit; a repo `x`'s qq bundle and a repo named `x_qq` would
  share a bundle name (no such pair exists); a qq that ignores TERM for its 30 s grace, or is
  killed for memory, reads "build failed" or "test failed", not "timed out", and never green; and
  the kind commands run before qq's path on the same runner, so their global side effects (a
  global pnpm, `pip install` into setup-python's interpreter) reach qq's column for a repo that
  pins no toolchain.

```sh
qqresults compat commands --kinds kinds.json --manifest manifest.json   # what a repo's job runs
qqresults scorecard --store .qq/store --compat-skip .github/compat-skip.toml
```

## v0 status

| Item | What | PR | State |
|---|---|---|---|
| V0-TST-01 | Result schema and JUnit sink | #2 | merged |
| V0-TST-02 | Results store v0 and scorecard v0 | #3 | merged |
| V0-TST-03 | Verdict: retry, then compare with base | #4 | merged |
| V0-TST-04 | Failure records with issue mirror | #6 | merged |
| V1-TST-01 | Quarantine with expiry | | in review |
| V1-TST-02 | Exoneration of known flakes | | in review |
| V1-TST-03 | New-test flakiness check | | in review |
| V1-TST-04 | Failure classes and recurrence | | in review |

## Working here

See [AGENTS.md](AGENTS.md). Run the checks with `python -m pytest`.
