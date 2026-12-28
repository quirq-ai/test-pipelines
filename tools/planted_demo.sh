#!/usr/bin/env bash
# V0-TST-03 done-when, end to end with a real test runner: a planted failure that also fails on
# base does not block, while a change that breaks a test (through the test or through the code
# under test) does. Builds throwaway git repos, runs their tests, then lets
# `qqresults sink --rerun ... --fail-on-verdict` decide.
# Then V1-TST-01's quarantine with expiry, V1-TST-02's known flakes and V1-TST-03's new tests. A last case uses Rust's libtest (AUDIT-R5 N1): one
# fixed failure type must not exonerate.
# Usage: tools/planted_demo.sh WORKDIR      (needs git, python3 with pytest, qqresults, and
#        cargo for the Rust case, which is skipped without cargo except when CI=true)
set -euo pipefail
work=$(realpath -m "${1:?usage: planted_demo.sh WORKDIR}")
# `python3 -m pytest` puts $PWD on sys.path, so each side tests the code in its own checkout.
rerun='python3 -m pytest -q -p no:cacheprovider --junitxml="$QQ_JUNIT_DIR/rerun.xml"'

make_repo() {  # make_repo DIR CHANGE_FILE CHANGE_TEXT
  rm -rf "$1"; mkdir -p "$1/tests"; cd "$1"
  git init -q -b main; git config user.email demo@example.com; git config user.name demo
  printf 'def add(a, b):\n    return a + b\n' > calc.py
  # test_planted raises a specific exception class: an AssertionError (a bare `assert`) carries
  # no kind (AUDIT M1), so only a failure that says what failed can be exonerated.
  printf 'import calc\n\ndef test_add():\n    assert calc.add(2, 2) == 4\n\ndef test_planted():\n    raise LookupError("planted: broken on base too")\n' > tests/test_demo.py
  git add -A; git commit -q -m base
  base=$(git rev-parse HEAD)
  printf '%s\n' "$3" >> "$2"
  git commit -q -am change
}

verdict() {  # verdict NAME -> sets $code and $out from the sink deciding the check
  python3 -m pytest -q -p no:cacheprovider --junitxml=results/junit.xml >/dev/null || true
  code=0
  out=$(qqresults sink --backend local --repo demo/"$1" --commit "$(git rev-parse HEAD)" \
    --junit 'results/*.xml' --root . --out "$work/out-$1" --rerun "$rerun" --base "$base" \
    --fail-on-verdict 2>&1) || code=$?
  printf '%s\n' "$out" | grep -E '^(verdict|  [A-Z])' || true
}

make_repo "$work/exonerated" tests/test_demo.py $'\ndef test_new():\n    assert True'
verdict exonerated
if [ "$code" = 0 ] && grep -q "EXONERATED tests.test_demo::test_planted" <<< "$out"; then
  echo "OK: the planted failure that also fails on base did not block"
else echo "FAIL: a failure that also fails on base blocked the change (exit $code)"; exit 1; fi

introduced() {  # introduced NAME FILE TEXT: a change that breaks test_add must block
  make_repo "$work/introduced-$1" "$2" "$3"
  verdict "introduced-$1"
  if [ "$code" = 1 ] && grep -q "UNEXPECTED tests.test_demo::test_add  fails with the change and passes without it" <<< "$out"; then
    echo "OK: a change that broke the $1 blocked"
  else echo "FAIL: a change that broke the $1 did not block as expected (exit $code)"; exit 1; fi
}
introduced test tests/test_demo.py $'\ndef test_add():\n    assert False, "this change broke the test"'
introduced code calc.py $'\ndef add(a, b):\n    return a - b'

# V1-TST-01 done-when: a planted flaky test is quarantined by an agent (`qqresults quarantine add`,
# with an issue and an expiry) and stops blocking; once the date passes, CI fails until the test
# is fixed or the quarantine renewed. The planted test fails on its first run and passes on its
# second, like a timing flake. The sink gets no rerun command here, so nothing retries it: only
# the quarantine can let the change through.
rm -rf "$work/flakes"; mkdir -p "$work/flakes/tests"; cd "$work/flakes"
git init -q -b main; git config user.email demo@example.com; git config user.name demo
cat > tests/test_demo.py <<'PY'
import pathlib


def test_add():
    assert 2 + 2 == 4


def test_planted_flake():
    # Fails the first time it runs in this checkout, passes after: a stand-in for a timing flake.
    mark = pathlib.Path(__file__).with_name(".ran")
    first = not mark.exists()
    mark.write_text("ran")
    if first:
        raise TimeoutError("planted: the worker answered after the deadline")
PY
printf 'tests/.ran\nresults/\n' > .gitignore
git add -A; git commit -q -m base

qsink() {  # qsink NAME TODAY -> $code and $out
  rm -f tests/.ran
  python3 -m pytest -q -p no:cacheprovider --junitxml=results/junit.xml >/dev/null || true
  code=0
  # A post-submit run on main: the list as landed applies (a change would need its base, audit R4).
  out=$(qqresults sink --backend local --repo demo/flakes --commit "$(git rev-parse HEAD)" \
    --kind postsubmit \
    --junit 'results/*.xml' --root . --out "$work/out-flakes-$1" --quarantine infra/quarantine.toml \
    --today "$2" --fail-on-verdict 2>&1) || code=$?
  printf '%s\n' "$out" | grep -E '^(verdict|  [A-Z])' || true
}

qsink before 2026-12-28
if [ "$code" = 1 ] && grep -q "UNEXPECTED tests.test_demo::test_planted_flake" <<< "$out"; then
  echo "OK: the planted flaky test blocks before it is quarantined"
else echo "FAIL: the planted flaky test did not block (exit $code)"; exit 1; fi

qqresults quarantine add --file infra/quarantine.toml --test tests.test_demo::test_planted_flake \
  --issue https://github.com/quirq-ai/test-pipelines/issues/1 --days 7 --today 2026-12-28 \
  --reason "planted demo"
git add -A; git commit -q -m "quarantine the planted flake"

qsink quarantined 2026-12-30
if [ "$code" = 0 ] && grep -q "QUARANTINED tests.test_demo::test_planted_flake  quarantined until 2027-01-04" <<< "$out"; then
  echo "OK: the quarantined test no longer blocks, and is counted"
else echo "FAIL: the quarantined test still blocked (exit $code)"; exit 1; fi

qsink expired 2027-01-05
if [ "$code" = 1 ] && grep -q "quarantine expired on 2027-01-04" <<< "$out"; then
  echo "OK: once the quarantine expires, CI fails"
else echo "FAIL: an expired quarantine did not fail CI (exit $code)"; exit 1; fi
if qqresults quarantine check --file infra/quarantine.toml --today 2027-01-05 2>/dev/null; then
  echo "FAIL: quarantine check passed an expired entry"; exit 1
fi
echo "OK: quarantine check fails on the expired entry"

# V1-TST-02 done-when: a test the store's history calls known flaky stops blocking and is counted
# when it flakes (fails, then passes on a retry); one that fails every run still blocks.
# The history is what the scorecard job writes (qqresults flakes write); here it is planted.
now=$(date -u +%Y-%m-%dT%H:%M:%SZ)
git rm -q infra/quarantine.toml; git commit -q -m "lift the quarantine"
cat > "$work/history.json" <<JSON
{"schema": "qq-flake-history/1", "repo": "demo/flakes", "generated_at": "$now", "window_days": 14,
 "thresholds": {}, "known_tests": ["tests.test_demo::test_add", "tests.test_demo::test_planted_flake"],
 "known_flaky": [{"test": "tests.test_demo::test_planted_flake", "runs": 20, "flaky": 5, "rate_pct": 25.0}]}
JSON
ksink() {  # ksink NAME [ARGS...] -> $code and $out
  local name=$1; shift
  rm -f tests/.ran
  python3 -m pytest -q -p no:cacheprovider --junitxml=results/junit.xml >/dev/null || true
  code=0
  out=$(qqresults sink --backend local --repo demo/flakes --commit "$(git rev-parse HEAD)" \
    --junit 'results/*.xml' --root . --out "$work/out-flakes-$name" --history "$work/history.json" \
    "$@" --fail-on-verdict 2>&1) || code=$?
  printf '%s\n' "$out" | grep -E '^(verdict|  [A-Z])' || true
}
ksink known --rerun "$rerun"
if [ "$code" = 0 ] && grep -q "KNOWN_FLAKY tests.test_demo::test_planted_flake  known flaky: 5 of 20" <<< "$out" \
   && grep -q "'KNOWN_FLAKY': 1" <<< "$out"; then
  echo "OK: a known-flaky test that flaked did not block, and is counted"
else echo "FAIL: a known-flaky test that flaked blocked (exit $code)"; exit 1; fi
ksink known-broken    # no retry: it failed every run there was
if [ "$code" = 1 ] && grep -q "UNEXPECTED tests.test_demo::test_planted_flake" <<< "$out"; then
  echo "OK: a known-flaky test that failed every run still blocked"
else echo "FAIL: a known-flaky test that failed every run did not block (exit $code)"; exit 1; fi

# V1-TST-03 done-when: a planted flaky new test is refused. test_new_flake passes when the change
# first runs it and fails on its second run; the history has never seen it, so it is new and is
# run 5 more times before the change may land.
cat >> tests/test_demo.py <<'PY'


def test_new_flake():
    mark = pathlib.Path(__file__).with_name(".ran-new")
    runs = int(mark.read_text()) + 1 if mark.exists() else 1
    mark.write_text(str(runs))
    if runs == 2:
        raise TimeoutError("planted: the new test lost a race")
PY
printf 'tests/.ran-new\n' >> .gitignore
git commit -q -am "add a flaky new test"
rm -f tests/.ran-new; touch tests/.ran   # the old flake passes this time, so only the new test reruns
python3 -m pytest -q -p no:cacheprovider --junitxml=results/junit.xml >/dev/null || true
code=0
out=$(qqresults sink --backend local --repo demo/flakes --commit "$(git rev-parse HEAD)" \
  --junit 'results/*.xml' --root . --out "$work/out-flakes-new" --history "$work/history.json" \
  --rerun "$rerun" --fail-on-verdict 2>&1) || code=$?
printf '%s\n' "$out" | grep -E '^(verdict|  [A-Z])' || true
if [ "$code" = 1 ] && grep -q "UNEXPECTED tests.test_demo::test_new_flake  new test is flaky: failed 1 of 5" <<< "$out"; then
  echo "OK: a planted flaky new test was refused"
else echo "FAIL: a planted flaky new test was not refused (exit $code)"; exit 1; fi

# AUDIT-R5 N1, with a real Rust test runner: libtest writes <failure type="assert"/> with no
# message for every failing test, an assert_eq! and an unrelated panic alike. test_add reads a
# gitignored, CI-generated file, so on base (a worktree without it) unwrap() panics, while the
# change breaks add() and assert_eq! fails. Same type on both sides, different failures: the
# change must block, not be exonerated. The JUnit report is libtest's own: stable libtest writes
# it with `-Z unstable-options --format junit` when RUSTC_BOOTSTRAP=1 (no nightly toolchain).
if ! command -v cargo >/dev/null; then
  if [ "${CI:-}" = true ]; then echo "FAIL: cargo is missing, and the Rust case must run in CI"; exit 1; fi
  echo "SKIP: cargo not found; the Rust case (AUDIT-R5 N1) did not run"; exit 0
fi
cargo_rerun='RUSTC_BOOTSTRAP=1 cargo test -q --offline --lib -- -Z unstable-options --format junit > "$QQ_JUNIT_DIR/rerun.xml"'
dir="$work/rust-panic-vs-assert"
rm -rf "$dir"; mkdir -p "$dir/src"; cd "$dir"
git init -q -b main; git config user.email demo@example.com; git config user.name demo
printf '[package]\nname = "demo"\nversion = "0.1.0"\nedition = "2021"\n' > Cargo.toml
printf 'target/\ntestdata/\nresults/\nCargo.lock\n' > .gitignore
cat > src/lib.rs <<'RS'
pub fn add(a: i32, b: i32) -> i32 {
    a + b
}

#[cfg(test)]
mod tests {
    #[test]
    fn test_add() {
        let expected: i32 = std::fs::read_to_string("testdata/expected.txt").unwrap().trim().parse().unwrap();
        assert_eq!(super::add(2, 2), expected);
    }
}
RS
git add -A; git commit -q -m base
base=$(git rev-parse HEAD)
sed -i 's/a + b/a - b/' src/lib.rs
git commit -q -am change
mkdir -p testdata results; echo 4 > testdata/expected.txt     # generated by CI, not committed
QQ_JUNIT_DIR=results sh -c "$cargo_rerun" 2>/dev/null || true
grep -Eq '<failure( [^>]*)? type="assert"' results/rerun.xml \
  || { echo "FAIL: libtest did not write the expected JUnit report"; exit 1; }
code=0
out=$(qqresults sink --backend local --repo demo/rust --commit "$(git rev-parse HEAD)" \
  --junit 'results/*.xml' --root . --out "$work/out-rust" --rerun "$cargo_rerun" --base "$base" \
  --fail-on-verdict 2>&1) || code=$?
printf '%s\n' "$out" | grep -E '^(verdict|  [A-Z])' || true
if [ "$code" = 1 ] && grep -q "UNEXPECTED tests::test_add  no signal: no kind to compare" <<< "$out"; then
  echo "OK: a panic on base did not exonerate an assert failure with the change (Rust libtest)"
else echo "FAIL: a panic on base exonerated or mis-decided an unrelated assert failure (exit $code)"; exit 1; fi
