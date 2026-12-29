"""qqresults: test results, verdicts and failure records for quirq infra (qq).

    qqresults sink --junit GLOB [--junit GLOB ...] --out DIR [--backend github|local] [--kind K]
                   [--rerun CMD [--base SHA] [--infra-config PATH]] [--fail-on-verdict]
                   [--keep-raw-junit]
        Normalize this job's JUnit reports into one write-once run bundle under DIR; with
        --rerun, retry failed tests and compare them with base first (V0-TST-03). Results keep
        structured fields and the head of each message; --keep-raw-junit also keeps each
        <testcase> element, captured output included, which publishes it for good.
    qqresults show BUNDLE_DIR [--json]
        Print a bundle's verdict.
    qqresults import --store DIR BUNDLE_DIR...
        Add sink bundles to the results store (write-once).
    qqresults collect --store DIR --repo OWNER/NAME... [--workflow GLOB...] [--cross-repo OWNER/NAME...]
                      [--report FILE]
        Add every bundle the repos' own runs of trusted workflows kept (token from GITHUB_TOKEN).
        --report appends what each repo collected and skipped, and why.
    qqresults query runs|results|history --store DIR [filters] [--json]
        Read the store.
    qqresults scorecard --store DIR [--days N] [--json] [--collect-report FILE] [--compat-skip FILE]
        Plan §8's metrics from the store; with --collect-report, says whether collect was complete.
        The compatibility check's latest verdicts form a table of their own.
    qqresults flakes show|write --store DIR --repo OWNER/NAME [--infra-config DIR] [--all]
        Flake rate per test in the repo's gate and post-submit runs (V1-TST-01); write puts the
        history the sink's --history reads at derived/flakes/<owner>/<repo>.json (V1-TST-02/03).
    qqresults recurrence --store DIR [--infra-config DIR] [--file-issues OWNER/NAME]
        Failure classes seen same_class_count times in window_days (postmortem.toml
        [recurrence]); --file-issues opens or updates one close-the-class issue each (V1-TST-04).
    qqresults quarantine check|add [--file infra/quarantine.toml] [--test ID --issue URL --days N]
        The repo's quarantine list (V1-TST-01): check fails on an expired or malformed entry;
        add appends one, expiring in --days (at most flakes.toml max_days).
    qqresults check-store --store DIR [--against REF] [--staged] [--accept FILE]
        The store's git history (or the staged changes against REF) only adds records: anything
        but scorecard.md, scorecard.json and derived/ that is edited or deleted fails.
    qqresults compat plan --org ORG --skip FILE --out FILE
    qqresults compat commands --kinds FILE --manifest FILE [--run DIR]
    qqresults compat publish --repo OWNER/NAME --run-id N --out DIR
        The compatibility check (compat.yml, compat-publish.yml; README): the repos and commits
        to check, a repo's kind commands (from `qqcfg get kinds` and `qqsync show`), and the
        verdicts as results bundles, read from the finished run through the Actions API.
    qqresults failure open --dir DIR --kind K --repo R --subject S [--summary ...] [--mirror REPO]
    qqresults failure link --dir DIR ID --culprit C --fix F --covering-test T [--mirror REPO]
                           [--run-id RUN --link-copy OUT]
    qqresults failure list --dir DIR
        Failure records (V0-TST-04): one per held canary, rollback or auto-revert, mirrored
        to one labelled GitHub issue (token from GITHUB_TOKEN). DIR is a store's failures/
        directory or a scratch directory that the backend keeps. The issue and --public-copy
        carry structured fields only; the summary needs --public-summary. --link-copy writes
        the links just added as a link bundle, for the backend to keep (link/action.yml).
"""
from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

from qqresults import __version__, backends, bundle, compat, failures, flakes, policy, quarantine, recurrence, scorecard, sink, store
from qqresults.errors import Error
from qqresults.model import FailureKind, Run, RunKind


def _run(args):
    backend = backends.load(args.backend)
    if args.backend == "github":
        run = backend.run_from_env(os.environ, kind=args.kind or "", name=args.name)
        if not args.commit or args.commit == run.commit:
            return run
        if not re.fullmatch(r"[0-9a-f]{40}", args.commit):
            raise SystemExit("qqresults sink: --commit must be a full 40-hex lowercase commit, "
                             f"not {args.commit!r}")
        # A dispatched backfill tests another commit than GITHUB_SHA: the event's base and
        # change describe GITHUB_SHA, so they are dropped rather than recorded wrongly, and the
        # run is marked as a backfill, which the scorecard leaves out (it finished long after the
        # commit landed, so it would misplace main-red time). It stays queryable.
        return Run.from_dict({**run.to_dict(), "commit": args.commit, "base_commit": "",
                              "change": None, "role": "backfill"})
    if not (args.repo and args.commit):
        raise SystemExit("qqresults sink: --backend local needs --repo and --commit")
    return backend.run_from_args(args.repo, args.commit, kind=args.kind or RunKind.LOCAL.value,
                                 name=args.name)


def cmd_sink(args) -> int:
    run = _run(args)
    pol = policy.from_infra_config(Path(args.infra_config)) if args.infra_config else policy.Policy()
    if args.retries is not None:
        pol = dataclasses.replace(pol, retry_failed=args.retries)
    if args.no_base:
        pol = dataclasses.replace(pol, compare_with_base=False)
    path, b = sink.sink(run, args.junit, Path(args.root).resolve(), Path(args.out),
                        rerun_cmd=args.rerun or "", policy=pol, base_commit=args.base or "",
                        setup=args.setup or "", keep_raw=args.keep_raw_junit,
                        quarantine_file=(pol.quarantine_file if args.quarantine == "-"
                                         else args.quarantine or ""),
                        today=args.today,
                        history=flakes.read(Path(args.history), run.repo, dt.datetime.now(dt.UTC))
                        if args.history else None)
    v = b.verdict
    print(f"run {run.id} ({run.kind}): {len(b.results)} result(s) -> {path}")
    print(f"verdict: {'PASS' if v.passed else 'FAIL'} {v.counts} {v.reason}".rstrip())
    for t in v.tests:
        print(f"  {t.status:<10} {t.test_id}  {t.reason}".rstrip())
    if args.github_output:
        with open(args.github_output, "a", encoding="utf-8") as f:
            f.write(f"bundle={path}\nname={path.name}\npassed={str(v.passed).lower()}\n")
    return 1 if args.fail_on_verdict and not v.passed else 0


def cmd_show(args) -> int:
    b = bundle.read(Path(args.bundle))
    if args.json:
        print(b.verdict.to_json())
        return 0
    v = b.verdict
    print(f"run {b.run.id} ({b.run.kind}) at {b.run.commit}: {'PASS' if v.passed else 'FAIL'}")
    for t in v.tests:
        print(f"  {t.status:<10} {t.test_id}")
    return 0


def cmd_import(args) -> int:
    st = store.open_store(args.store)
    for path in args.bundles:
        new = st.import_dir(Path(path))
        print(f"{'stored' if new else 'already stored'}: {Path(path).name}")
    return 0


def cmd_collect(args) -> int:
    gh = backends.load("github")
    st = store.open_store(args.store)
    token = os.environ.get("GITHUB_TOKEN", "")
    trust = gh.Trust(workflows=tuple(args.workflow or ()),
                     cross_repo=frozenset(args.cross_repo or ()))
    failed = False
    # Every repo is logged as started first, so a crash leaves the scorecard a repo that did
    # not finish rather than a report that looks complete.
    for repo in args.repo:
        _log_collect(args.report, {"repo": repo, "finished": False})
    for repo in args.repo:
        listed, refused = True, []
        kw = {"prefixes": tuple(args.artifact_prefix)} if args.artifact_prefix else {}
        if getattr(args, "hold_failures", False):
            kw["prefixes"] = tuple(p for p in kw.get("prefixes", (gh.ARTIFACT_PREFIX, gh.FAILURE_PREFIX))
                                   if p != gh.FAILURE_PREFIX)
        try:
            new, old, errors = gh.collect(repo, st, token, trust=trust, refused=refused, **kw)
        except Error as e:   # one repo failing to list must not hide the others
            new, old, errors, listed = 0, 0, [f"{repo}: {e}"], False
        print(f"{repo}: {new} new, {old} already stored, {len(errors)} skipped, "
              f"{len(refused)} refused (not trusted)")
        for e in errors:
            print(f"qqresults: warning: {e}", file=sys.stderr)
        for e in refused:
            print(f"qqresults: refused (not trusted): {e}", file=sys.stderr)
        _log_collect(args.report, {"repo": repo, "finished": True, "listed": listed, "new": new,
                                   "stored": old, "skipped": errors, "refused": refused})
        failed |= bool(errors)
    # A bad artifact is skipped with a warning so it cannot block every later collection.
    return 1 if failed and args.strict else 0


def _log_collect(path: str | None, entry: dict) -> None:
    """Append one line to collect's report, which `scorecard --collect-report` reads."""
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, sort_keys=True) + "\n")


def _utc(text: str) -> str:
    try:
        return scorecard.fmt_time(scorecard.parse_time(text))
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an RFC 3339 time: {text!r}") from None


def _filter(args) -> store.RunFilter:
    return store.RunFilter(repo=args.repo or "", kind=args.kind or "", commit=args.commit or "",
                           branch=args.branch or "", change=args.change, since=args.since or "",
                           failed=True if args.failed else None)


def cmd_query(args) -> int:
    st = store.open_store(args.store)
    if args.what == "runs":
        for r, v in st.runs(_filter(args)):
            if args.json:
                print(json.dumps({"run": r.to_dict(), "verdict": v.to_dict()}, sort_keys=True))
            else:
                print(f"{r.finished_at}  {'PASS' if v.passed else 'FAIL'}  {r.kind:<10} {r.repo} "
                      f"{r.commit[:12]}  {r.id}")
    elif args.what == "results":
        if not args.run:
            raise SystemExit("qqresults query results: --run is required")
        for r in st.results(args.run):
            if args.unexpected and r.expected:
                continue
            print(r.to_json() if args.json else f"{r.status:<6} {r.test_id}")
    else:
        if not args.test:
            raise SystemExit("qqresults query history: --test is required")
        for run, r in st.history(args.test, _filter(args)):
            print(json.dumps({"run": run.to_dict(), "result": r.to_dict()}, sort_keys=True)
                  if args.json
                  else f"{run.finished_at}  {r.status:<6} {run.kind:<10} {run.commit[:12]}  {run.id}")
    for message in st.skipped.values():
        print(f"qqresults: warning: {message}", file=sys.stderr)
    return 0


def cmd_scorecard(args) -> int:
    until = dt.datetime.now(dt.UTC)
    st = store.open_store(args.store)
    since = until - dt.timedelta(days=args.days)
    card = scorecard.compute(st, since, until, repos=args.repo)
    card.compat = compat.table(st, scorecard.fmt_time(since), scorecard.fmt_time(until),
                               compat.read_skip(Path(args.compat_skip)) if args.compat_skip else None)
    if args.collect_report:
        card.collect = scorecard.collect_status(Path(args.collect_report))
    rule = (_or_default(lambda: recurrence.rule_from_infra_config(Path(args.infra_config)), None,
                        "postmortem.toml") if args.infra_config else None)
    card.org = scorecard.org_metrics(st, until, Path(args.precision) if args.precision else None,
                                     Path(args.rollbacks) if args.rollbacks else None, rule)
    if args.config_warnings:   # after the rule, so its own fallback is listed too
        try:
            card.config_warnings = list(dict.fromkeys(l for l in Path(args.config_warnings).read_text(
                encoding="utf-8").splitlines() if l.strip()))
        except FileNotFoundError:
            pass
    for message in st.skipped.values():
        print(f"qqresults: warning: {message}", file=sys.stderr)
    if args.json:
        print(json.dumps(card.to_dict(), indent=2, sort_keys=True))
    else:
        print(scorecard.to_markdown(card), end="")
    return 0


def _date(text: str) -> dt.date:
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a date like 2026-12-28: {text!r}") from None


def _or_default(load, default, what: str):
    """For the scorecard job's commands: an infra-config file that does not read leaves the
    built-in values in place with a warning, so one bad config file never stops collecting or
    blanks the card. The sink and quarantine commands stay strict."""
    try:
        return load()
    except Error as e:
        message = f"{what}: {e}; using the built-in values"
        print(f"qqresults: warning: {message}", file=sys.stderr)
        _config_warning(message)
        return default


def _config_warning(message: str) -> None:
    """A ::warning:: annotation on the run (on stderr), and a line in $QQ_CONFIG_WARNINGS (when set), which
    the card lists (scorecard --config-warnings), so a fallback is never silent."""
    line = " ".join(message.split())[:300]
    print(f"::warning::{line}", file=sys.stderr)   # never stdout: the card is written there
    path = os.environ.get("QQ_CONFIG_WARNINGS")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def cmd_flakes(args) -> int:
    pol = (_or_default(lambda: policy.from_infra_config(Path(args.infra_config)), policy.Policy(),
                       "flakes.toml") if args.infra_config else policy.Policy())
    st = store.open_store(args.store)
    now = dt.datetime.now(dt.UTC)
    for repo in args.repo:
        h = flakes.history(st, repo, now, pol.thresholds)
        if args.action == "write":
            path = flakes.history_path(Path(args.store), repo)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(h, indent=1, sort_keys=True) + "\n", encoding="utf-8")
            print(f"{repo}: {len(h['known_tests'])} tests, {len(h['known_flaky'])} known flaky -> {path}")
            if not h["known_tests"]:
                _config_warning(f"{repo}: no post-submit run in {pol.thresholds.window_days} days, "
                                "so its flake history knows no test and the new-test check is off")
            continue
        since = (now - dt.timedelta(days=pol.thresholds.window_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        stats = flakes.per_test(st, repo, since, now.strftime("%Y-%m-%dT%H:%M:%SZ"))
        known = {f["test"] for f in h["known_flaky"]}
        rows = sorted(stats.items(), key=lambda kv: (-kv[1].rate_pct, kv[0]))
        print(f"{repo}: {len(stats)} tests in {pol.thresholds.window_days} days of post-submit "
              f"runs; {len(known)} known flaky")
        for t, x in rows:
            if args.all or x.flaky or x.failed:
                print(f"  {x.rate_pct:6.2f}%  {x.flaky:3}/{x.runs:<3} flaky  {x.failed:3} failed  "
                      f"{t}{'  (known flaky)' if t in known else ''}")
    for message in st.skipped.values():
        print(f"qqresults: warning: {message}", file=sys.stderr)
    return 0


def cmd_recurrence(args) -> int:
    rule = (_or_default(lambda: recurrence.rule_from_infra_config(Path(args.infra_config)),
                        recurrence.Rule(), "postmortem.toml") if args.infra_config
            else recurrence.Rule())
    st = store.open_store(args.store)
    found = recurrence.find(st.failures(), dt.datetime.now(dt.UTC), rule)
    for rc in found:
        print(f"{rc.cls}: {len(rc.records)} records in {rule.window_days} days: "
              + ", ".join(s.record.id for s in rc.records))
    if not found:
        print(f"no failure class recurred ({rule.same_class_count} or more in {rule.window_days} days)")
    if args.file_issues and found:
        gh = backends.load("github")
        for line in recurrence.file_items(found, args.file_issues, os.environ.get("GITHUB_TOKEN", ""),
                                          rule, gh.api):
            print(line)
    for message in st.skipped.values():
        print(f"qqresults: warning: {message}", file=sys.stderr)
    return 0


def cmd_quarantine(args) -> int:
    pol = policy.from_infra_config(Path(args.infra_config)) if args.infra_config else policy.Policy()
    today = args.today or dt.datetime.now(dt.UTC).date()
    if args.action == "add":
        if not (args.test and args.issue):
            raise quarantine.QuarantineError("quarantine add needs --test and --issue")
        e = quarantine.add(Path(args.file), args.test, args.issue, today,
                           args.days or pol.quarantine_max_days, pol.quarantine_max_days, args.reason)
        print(f"quarantined {e.id} until {e.expires} ({e.issue}) in {args.file}")
        return 0
    q = quarantine.load(Path(args.file), today, pol.quarantine_max_days, pol.quarantine_needs_issue)
    for t, e in sorted(q.entries.items()):
        print(f"{e.expires}  {t}  {e.issue}")
    for p in q.problems:
        print(f"qqresults: quarantine: {p}", file=sys.stderr)
    return 1 if q.problems else 0


def cmd_check_store(args) -> int:
    accepted = store.read_accepted(Path(args.accept)) if args.accept else frozenset()
    bad = store.check_append_only(Path(args.store), args.against, args.staged, accepted)
    for line in bad[:50]:
        print(f"qqresults: not write-once: {line}", file=sys.stderr)
    if bad:
        print(f"qqresults: {len(bad)} change(s) edit or delete a stored record; the store is only "
              "ever added to (README, \"The results store\")", file=sys.stderr)
        return 1
    print("the store only adds records" + (" (staged)" if args.staged else ""))
    return 0


def cmd_compat(args) -> int:
    gh = backends.load("github")
    token = os.environ.get("GITHUB_TOKEN", "")
    if args.action == "plan":
        data = compat.make_plan(gh.API, "https://github.com", args.org, Path(args.skip), token,
                                gh.http_get)
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)   # compat.yml names a folder in $RUNNER_TEMP
        out.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        for r in data["repos"]:
            print(f"check {r['repo']} at {r['branch']} {r['sha'] or '(no commits)'}")
        for r in data["skipped"]:
            print(f"skip  {r['repo']}: {r['reason']}")
        if args.github_output:
            matrix = {"include": [{"repo": r["repo"], "branch": r["branch"], "sha": r["sha"]}
                                  for r in data["repos"]]}
            with open(args.github_output, "a", encoding="utf-8") as f:
                f.write(f"matrix={json.dumps(matrix, sort_keys=True)}\nqq={data['qq']}\n"
                        f"infra_config={data['infra_config']}\n")
        return 0
    if args.action == "commands":
        try:
            kinds = json.loads(Path(args.kinds).read_text(encoding="utf-8"))
            manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise compat.CompatError(f"cannot read the kinds or the manifest: {e}") from None
        steps = compat.kind_commands(manifest, kinds)
        if args.run:
            return compat.run_kind_commands(steps, Path(args.run))
        for cap, kind, command in steps:
            print(f"{cap} ({kind}): {command}")
        return 0
    run_id, attempt = os.environ.get("GITHUB_RUN_ID", ""), os.environ.get("GITHUB_RUN_ATTEMPT", "")
    if not (args.run_id.isdigit() and run_id.isdigit() and attempt.isdigit()):
        raise compat.CompatError("compat publish runs in a workflow: --run-id, GITHUB_RUN_ID and "
                                 "GITHUB_RUN_ATTEMPT must be numbers")
    origin = {"repo": os.environ.get("GITHUB_REPOSITORY", args.repo), "run_id": int(run_id),
              "attempt": int(attempt), "at": scorecard.fmt_time(dt.datetime.now(dt.UTC))}
    path = compat.publish(gh.API, args.repo, int(args.run_id), origin, token, Path(args.out),
                          gh.http_get, gh._unzip, cancelled=args.cancelled)
    if path is None:
        print(f"compat run {args.run_id} was cancelled before its plan job finished: nothing to "
              "publish")
        return 0
    for d in sorted(path.iterdir()):
        b = bundle.read(d)
        print(f"{b.run.repo} ({b.run.role}) at {b.run.commit or '(no commit)'}: "
              f"{'PASS' if b.verdict.passed else 'FAIL'}")
    if args.github_output:
        with open(args.github_output, "a", encoding="utf-8") as f:
            f.write(f"bundle={path}\nname={path.name}\n")
    return 0


def _mirror(state: failures.State, repo: str) -> failures.State:
    gh = backends.load("github")
    try:
        url, created = gh.mirror_issue(state, repo, os.environ.get("GITHUB_TOKEN", ""))
    except gh.NeedsDeletion:
        # The issue was (or already had been) withdrawn: the record is security from now on,
        # even when this report alone did not look that way, so only its mark is uploaded.
        failures.mark(state.path, "security")
        raise
    if not url and state.security:
        print(f"issue: withheld, the record looks security-related (never mirrored publicly)")
        return state
    print(f"issue: {url} ({'opened' if created else 'up to date'})")
    if state.links.get("issue") != url:
        failures.add_link(state.path, "issue", url)
    return failures.read(state.path)


def _report(state: failures.State, created: bool | None, args,
            before: set[str] | None = None) -> None:
    state = failures.read(state.path)   # with any mark the mirror added
    f = state.current
    upload = ""
    if args.public_copy:
        # A security record is uploaded only as its id and security mark (replacing any public
        # copy made before it looked that way), so the store learns the mark and never mirrors it.
        upload = str(failures.public_copy(state, Path(args.public_copy)))
    if before is not None and args.link_copy:
        # Only the links this call added (and any the mirror added), filtered like the public
        # copy; a security record's links carry no values.
        upload = str(failures.link_copy(state, before, args.run_id, Path(args.link_copy)))
    verb = "" if created is None else ("opened " if created else "already open: ")
    print(f"{verb}{f.id} ({f.kind}, {f.repo}) at {state.path}")
    print("closed" if state.closed else "open; missing " + ", ".join(state.missing))
    if args.github_output:
        with open(args.github_output, "a", encoding="utf-8") as out:
            out.write(f"id={f.id}\nname={state.path.name}\n"
                      f"issue={state.links.get('issue', '')}\ncreated={str(bool(created)).lower()}\n"
                      f"security={str(state.security).lower()}\nupload={upload}\n")


FAILURE_FIELDS = ("channel", "build_digest", "last_good", "first_bad", "stage", "signal",
                  "run_id", "operation", "summary")


def cmd_failure(args) -> int:
    parent = Path(args.dir)
    if args.action == "open":
        fields = {k: getattr(args, k) for k in FAILURE_FIELDS if getattr(args, k)}
        f = failures.new(args.kind, args.repo, args.subject, security=args.security, **fields)
        state, created = failures.open_record(f, parent)
        if args.public_summary:
            # The record is write-once: on a repeat report, publish its summary only if this call
            # would have written the same one (the call that wrote it may not have opted in).
            if created or state.record.summary == (args.summary or ""):
                failures.mark(state.path, "public_summary")
                state = failures.read(state.path)
            else:
                print("summary: kept private; the record's summary was written by another report "
                      "(use failure link --public-summary to publish it)")
        try:
            if args.mirror:
                state = _mirror(state, args.mirror)
        finally:   # report (and write the upload) even when withdrawing an issue fails the step
            _report(state, created, args)
    elif args.action == "link":
        path = parent / failures.dirname(args.id)
        repo = failures.read(path).record.repo  # fails clearly if the record is not here
        links_dir = path / failures.LINKS
        before = {p.name for p in links_dir.glob("*.json")} if links_dir.is_dir() else set()
        for field in failures.VALUE_LINKS:
            value = getattr(args, field, None)
            if not value:
                continue
            # --dir is usually a store's failures/, which is public: only what the public filter
            # allows is written there. Security-looking text still marks the record security.
            if failures.free_text_reads_as_security(value, repo):
                failures.mark(path, "security")
            shown = failures.public_value(value, repo, field)
            if shown != value:
                print(f"{field}: stored as {shown!r} (only commits, digests, own-org references "
                      "and GitHub URLs are stored; keep other detail elsewhere)")
            failures.add_link(path, field, shown)
        for name in failures.MARKS:
            if getattr(args, name):
                failures.mark(path, name)
        state = failures.read(path)
        try:
            if args.mirror:
                state = _mirror(state, args.mirror)
        finally:
            _report(state, None, args, before)
    else:
        for d in sorted(parent.iterdir()) if parent.is_dir() else []:
            if (d / failures.RECORD).is_file():
                st = failures.read(d)
                print(f"{st.record.opened_at}  {'closed' if st.closed else 'open  '}  "
                      f"{st.record.kind:<16} {st.record.repo}  {st.record.id}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="qqresults", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"qqresults {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("sink", help="store this job's JUnit reports as a run bundle")
    s.add_argument("--junit", action="append", required=True, metavar="GLOB",
                   help="report files, relative to --root; repeat for more")
    s.add_argument("--out", required=True, help="directory the bundle is written under")
    s.add_argument("--root", default=".", help="where the globs are resolved (default: .)")
    s.add_argument("--backend", default="github", choices=backends.KNOWN)
    s.add_argument("--kind", choices=[k.value for k in RunKind],
                   help="override the run kind (default: from the backend)")
    s.add_argument("--name", default="", help="tells apart several sinks in one job")
    s.add_argument("--repo", help="local backend: owner/name")
    s.add_argument("--commit", help="the commit tested (local backend: required; github: "
                   "overrides GITHUB_SHA, 40 hex)")
    s.add_argument("--rerun", metavar="CMD",
                   help="retry failed tests with this shell command, then compare with base "
                        "(it writes JUnit to $QQ_JUNIT_DIR; $QQ_RETRY_TESTS lists the failed ids)")
    s.add_argument("--base", help="one more base commit for --rerun, as a full 40-hex commit id "
                                  "(otherwise the comparison is refused and the failures stay "
                                  "unexpected); a failure must also fail at the run's own bases")
    s.add_argument("--setup", metavar="CMD",
                   help="prepares a checkout for --rerun: runs in the base worktree before its "
                        "tests and in the change's checkout after ($QQ_SIDE says which)")
    s.add_argument("--infra-config", metavar="PATH",
                   help="read retry policy from this infra-config checkout's flakes.toml")
    s.add_argument("--retries", type=int, help="override flakes.toml retry_failed")
    s.add_argument("--no-base", action="store_true", help="do not compare with base")
    s.add_argument("--fail-on-verdict", action="store_true",
                   help="exit 1 when the verdict fails (use when the sink decides the check)")
    s.add_argument("--keep-raw-junit", action="store_true",
                   help="also keep each <testcase> element, <system-out>/<system-err> included "
                        "(up to 16,000 characters), in the bundle: it is published permanently "
                        "in the artifact and the write-once results store")
    s.add_argument("--quarantine", metavar="FILE",
                   help="the repo's quarantine list, relative to --root (`-`: flakes.toml's "
                        "[quarantine] file, by default infra/quarantine.toml); no file, no quarantine")
    s.add_argument("--history", metavar="FILE",
                   help="the repo's flake history (the store's derived/flakes/<owner>/<repo>.json): "
                        "known-flaky failures are KNOWN_FLAKY, and with --rerun new tests are rerun")
    s.add_argument("--today", type=_date, help=argparse.SUPPRESS)
    s.add_argument("--github-output", default=os.environ.get("GITHUB_OUTPUT"),
                   help=argparse.SUPPRESS)
    s.set_defaults(func=cmd_sink)

    fl = sub.add_parser("flakes", help="flake rate per test, and the history the sink reads")
    fl.add_argument("action", choices=["show", "write"])
    fl.add_argument("--store", required=True)
    fl.add_argument("--repo", action="append", required=True, metavar="OWNER/NAME")
    fl.add_argument("--infra-config", metavar="PATH", help="[exoneration] thresholds from flakes.toml")
    fl.add_argument("--all", action="store_true", help="show: every test, not only the flaky ones")
    fl.set_defaults(func=cmd_flakes)

    rc = sub.add_parser("recurrence", help="failure classes seen twice: close-the-class items")
    rc.add_argument("--store", required=True)
    rc.add_argument("--infra-config", metavar="PATH", help="[recurrence] and triggers from postmortem.toml")
    rc.add_argument("--file-issues", metavar="OWNER/NAME",
                    help="open or update one qq-close-the-class issue per class there (GITHUB_TOKEN)")
    rc.set_defaults(func=cmd_recurrence)

    qa = sub.add_parser("quarantine", help="the repo's quarantine list (V1-TST-01)")
    qa.add_argument("action", choices=["check", "add"])
    qa.add_argument("--file", default="infra/quarantine.toml")
    qa.add_argument("--infra-config", metavar="PATH", help="max_days and needs_issue from flakes.toml")
    qa.add_argument("--test", help="add: the test id, as the sink stores it")
    qa.add_argument("--issue", help="add: the GitHub issue that tracks the flake")
    qa.add_argument("--days", type=int, help="add: days until it expires (default: max_days)")
    qa.add_argument("--reason", default="", help="add: one line on why")
    qa.add_argument("--today", type=_date, help=argparse.SUPPRESS)
    qa.set_defaults(func=cmd_quarantine)

    sh = sub.add_parser("show", help="print a bundle's verdict")
    sh.add_argument("bundle")
    sh.add_argument("--json", action="store_true")
    sh.set_defaults(func=cmd_show)

    im = sub.add_parser("import", help="add sink bundles to the results store")
    im.add_argument("--store", required=True)
    im.add_argument("bundles", nargs="+")
    im.set_defaults(func=cmd_import)

    co = sub.add_parser("collect", help="add the bundles GitHub kept as workflow artifacts")
    co.add_argument("--store", required=True)
    co.add_argument("--repo", action="append", required=True, metavar="OWNER/NAME")
    co.add_argument("--workflow", action="append", metavar="GLOB",
                    help="only runs of workflow files matching this glob may write; repeat for "
                         "more (default: .github/workflows/qq-*.yml and "
                         ".github/workflows/presubmit.yml; none for a --cross-repo repo)")
    co.add_argument("--cross-repo", action="append", metavar="OWNER/NAME",
                    help="this collected repo's runs may store kind 'other' runs naming "
                         "another repo (perf); needs --workflow, and only its push, schedule "
                         "and dispatch runs on the default branch are stored")
    co.add_argument("--artifact-prefix", action="append", metavar="PREFIX",
                    help="read only artifacts named with this prefix; repeat for more (default: "
                         "qq-results- and qq-failure-; the compat pass reads qq-compat-)")
    co.add_argument("--strict", action="store_true", help="exit 1 if any artifact was skipped")
    co.add_argument("--report", metavar="FILE",
                    help="append what was collected and skipped, per repo, as JSON lines, for "
                         "scorecard --collect-report")
    co.add_argument("--infra-config", metavar="PATH",
                    help="the public stage, signal and channel labels from this infra-config "
                         "checkout's postmortem.toml [labels] (default: the built-in list)")
    co.set_defaults(func=cmd_collect)

    q = sub.add_parser("query", help="read the results store")
    q.add_argument("what", choices=["runs", "results", "history"])
    q.add_argument("--store", required=True)
    q.add_argument("--repo")
    q.add_argument("--kind", choices=[k.value for k in RunKind])
    q.add_argument("--commit", help="a commit or its prefix")
    q.add_argument("--branch")
    q.add_argument("--change", type=int, help="a PR number")
    q.add_argument("--since", type=_utc, help="RFC 3339 time, e.g. 2026-10-01T00:00:00Z")
    q.add_argument("--failed", action="store_true", help="runs: only failed ones")
    q.add_argument("--run", help="results: the run id")
    q.add_argument("--unexpected", action="store_true", help="results: only unexpected ones")
    q.add_argument("--test", help="history: the test id")
    q.add_argument("--json", action="store_true")
    q.set_defaults(func=cmd_query)

    ck = sub.add_parser("check-store", help="check the store's git history only adds records")
    ck.add_argument("--store", required=True, help="a git checkout of the store (results branch)")
    ck.add_argument("--against", default="", metavar="REF",
                    help="check only REF..HEAD, or with --staged the staged changes against REF")
    ck.add_argument("--staged", action="store_true", help="check the staged changes (before a commit)")
    ck.add_argument("--accept", metavar="FILE",
                    help="a reviewed list of commits whose changes to records are accepted (one "
                         "full commit id per line, then # and why)")
    ck.set_defaults(func=cmd_check_store)

    sc = sub.add_parser("scorecard", help="plan §8's metrics from the store")
    sc.add_argument("--store", required=True)
    sc.add_argument("--days", type=int, default=7)
    sc.add_argument("--repo", action="append", help="also list a repo with no runs yet")
    sc.add_argument("--json", action="store_true")
    sc.add_argument("--collect-report", metavar="FILE",
                    help="collect --report's file: the card says whether that collect was "
                         "complete, and what it skipped and why")
    sc.add_argument("--compat-skip", metavar="FILE",
                    help="the compatibility check's skip list (.github/compat-skip.toml): the "
                         "Compatibility table names the repos it leaves out, and why")
    sc.add_argument("--config-warnings", metavar="FILE",
                    help="lines the run's commands wrote when an infra-config file did not read "
                         "($QQ_CONFIG_WARNINGS); the card lists them")
    sc.add_argument("--precision", metavar="FILE",
                    help="the gardener ledger's summary/precision.json (missing: not measured)")
    sc.add_argument("--rollbacks", metavar="DIR",
                    help="release-state's rollbacks/ folder (missing or empty: not measured)")
    sc.add_argument("--infra-config", metavar="PATH",
                    help="[recurrence] and triggers from postmortem.toml")
    sc.set_defaults(func=cmd_scorecard)

    cp = sub.add_parser("compat", help="the compatibility check (compat.yml)")
    cp.add_argument("action", choices=["plan", "commands", "publish"])
    cp.add_argument("--org", help="plan: the org whose public repos are checked")
    cp.add_argument("--skip", help="plan: the skip list (.github/compat-skip.toml)")
    cp.add_argument("--out", help="plan: the plan file to write; publish: where the bundles go")
    cp.add_argument("--kinds", help="commands: `qqcfg get kinds` output")
    cp.add_argument("--manifest", help="commands: `qqsync show` output")
    cp.add_argument("--run", metavar="DIR", help="commands: run them in DIR, stopping at the first "
                    "that fails")
    cp.add_argument("--repo", help="publish: OWNER/NAME of the repo the compat run is in")
    cp.add_argument("--run-id", help="publish: the compat run")
    cp.add_argument("--cancelled", action="store_true",
                    help="publish: the compat run was cancelled; publish nothing unless its plan "
                         "job succeeded")
    cp.add_argument("--github-output", default=os.environ.get("GITHUB_OUTPUT"),
                    help=argparse.SUPPRESS)
    cp.set_defaults(func=cmd_compat)

    fa = sub.add_parser("failure", help="failure records with an issue mirror")
    fa.add_argument("action", choices=["open", "link", "list"])
    fa.add_argument("id", nargs="?", help="link: the record id")
    fa.add_argument("--dir", required=True, help="where records live (a store's failures/)")
    fa.add_argument("--kind", choices=[k.value for k in FailureKind])
    fa.add_argument("--repo", help="open: owner/name of the repo that failed")
    fa.add_argument("--subject", help="open: what failed (build digest, commit or run id)")
    for name in FAILURE_FIELDS:
        fa.add_argument("--" + name.replace("_", "-"), dest=name)
    fa.add_argument("--security", action="store_true",
                    help="security-looking; kept but never mirrored to a public issue")
    fa.add_argument("--public-summary", action="store_true",
                    help="show the summary in the public issue and upload (default: withheld)")
    fa.add_argument("--public-copy", metavar="DIR",
                    help="write the record's public view under DIR, for upload")
    fa.add_argument("--link-copy", metavar="DIR",
                    help="link: write the links this call added as a link bundle under DIR, for "
                         "upload (needs --run-id, the run that linked)")
    for name in failures.VALUE_LINKS:
        if name != "operation":
            fa.add_argument("--" + name.replace("_", "-"), dest=name, help="link")
    fa.add_argument("--infra-config", metavar="PATH",
                    help="the public stage, signal and channel labels from this infra-config "
                         "checkout's postmortem.toml [labels] (default: the built-in list)")
    fa.add_argument("--mirror", metavar="OWNER/NAME",
                    help="mirror to one labelled issue in this repo (GITHUB_TOKEN, issues: write)")
    fa.add_argument("--github-output", default=os.environ.get("GITHUB_OUTPUT"),
                    help=argparse.SUPPRESS)
    fa.set_defaults(func=cmd_failure)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "failure":
        need = {"open": ("kind", "repo", "subject"), "link": ("id",)}.get(args.action, ())
        if args.action == "link" and args.link_copy:
            need += ("run_id",)
        missing = [n for n in need if not getattr(args, n)]
        if missing:
            parser.error(f"failure {args.action} needs " + ", ".join(
                "--" + m.replace("_", "-") for m in missing))
        if args.link_copy and args.action != "link":
            parser.error("--link-copy is only for failure link")
    if args.command == "compat":
        need = {"plan": ("org", "skip", "out"), "commands": ("kinds", "manifest"),
                "publish": ("repo", "run_id", "out")}[args.action]
        missing = [n for n in need if not getattr(args, n)]
        if missing:
            parser.error(f"compat {args.action} needs " + ", ".join(
                "--" + m.replace("_", "-") for m in missing))
    try:
        if args.command == "failure" and args.infra_config:
            failures.use_labels(failures.labels_from_infra_config(Path(args.infra_config)))
        elif args.command == "collect" and args.infra_config:
            try:
                failures.use_labels(failures.labels_from_infra_config(Path(args.infra_config)))
            except Error as e:
                # The store is write-once: a record stored with the wrong labels stays wrong. Hold
                # back failure records (not results) until the labels read; the artifacts wait.
                failures.use_labels(None)
                args.hold_failures = True
                print(f"qqresults: warning: postmortem.toml [labels]: {e}; using the built-in "
                      "values and holding back failure records", file=sys.stderr)
                _config_warning(f"postmortem.toml [labels]: {e}; failure records are not "
                                "collected until it reads")
        return args.func(args)
    except Error as e:
        print(f"qqresults: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
