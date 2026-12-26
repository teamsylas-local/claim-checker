"""Front-end tests for the claim-checker v1 ask interface.

These start the program the way a user does (one subprocess per case)
and look at what is really printed, the exit code, and the --json
output. The 114 claims in claims.jsonl keep running with --test.

Run:  python frontend_tests.py [filter]
  no filter      - everything
  _net           - two of the tests that need the network

What the tests pin, because the design page (CLAIM-CHECKER.md) pins it:
  - a block starts with "<id> <outcome>" (or the line number, no id)
  - a settled block has "scope: <target> @ <commit>", "fact: yes|no",
    "facts:" and "citations:" sections
  - a refused block has exactly one reason line; the code prefix is
    "R-CODE:"; R-NONCHECK is the bare line "R-NONCHECK" followed by
    the line "cannot check, a human has to run this."
  - a malformed block has a detail line starting with "malformed:"
  - exit codes: 0 for every answer, 2 for a wrong call, an unreadable
    file or a non-JSON line, 1 for failed tests
  - the tool knows exactly one repository: a commit that leaves it
    ('..' segments) is R-SCOPE, never settled, never against another
    repository's file
  - a target that does not exist or cannot be fetched - or that
    carries a character outside the page's allowlist (letters, digits,
    '-', '.', '_' and '/' as the separator), a '.' or an empty
    component, a '?' or '#', whitespace, a control character or '%'
    - is R-SCOPE, and never crashes the run or leaves the claims
    after it unanswered
  - a commit that contains '/' is R-SCOPE; 'main' and 'ab82138' keep
    working, 'refs/heads/main' does not
  - a target must be the exact relative path, and a name must match
    the file exactly, upper and lower case included, on every file
    system - including case-insensitive ones
  - different malformed rules give different "malformed:" texts
    (the words stay open)
  - a claims file saved with a UTF-8 BOM is readable
  - R-SCOPE comes before R-NONCHECK (the page's precedence), even for
    an assertion that matches no template

What the tests leave open, because the page leaves it open:
  - the words after "malformed:" and the refusal descriptions
  - indentation, blank lines between blocks, any summary line
    (only PASS/FAIL lines are forbidden in answer mode)
  - whether the printed scope names the repository (open question 1)

Nothing these tests leave on disk: claim files are written to temporary
dirs and deleted.
"""

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE / "claim_checker.py"
CLAIMS = HERE / "claims.jsonl"

sys.path.insert(0, str(HERE))
import claim_checker  # internal results, for the --json equality tests

TIMEOUT = 300
SENTENCE = "cannot check, a human has to run this."

CASE_KINDS = "fixtures/case_kinds.rt"
BRACKETS = "fixtures/brackets.rt"
DUP_TOP = "fixtures/dup_top.rt"
CLAUSE_FN = "fixtures/clause_fn.rt"

# ---------------------------------------------------------------- helpers

def run(args, cwd=None):
    return subprocess.run([sys.executable, str(TOOL), *args],
                          capture_output=True, text=True,
                          cwd=cwd, timeout=TIMEOUT)


def write_claims(path, claims):
    path.write_text("".join(json.dumps(c) + "\n" for c in claims),
                     encoding="utf-8")


HEADER = re.compile(r"^(\S+) (settled|refused|malformed)$")
REASON = re.compile(r"^R-(SCOPE|BARELINE|ABSENCE|AMBIGUOUS|NONCHECK)(?::|$)")
HEX64 = re.compile(r"\b[0-9a-f]{64}\b")


def blocks(out):
    """Split human-readable output into blocks: header line + detail lines."""
    result, current = [], None
    for line in out.splitlines():
        m = HEADER.match(line)
        if m:
            current = {"header": line, "id": m.group(1),
                       "outcome": m.group(2), "lines": []}
            result.append(current)
        elif current is not None:
            current["lines"].append(line)
    return result


def body(b):
    return "\n".join(b["lines"])


def stripped(b):
    return [l.strip() for l in b["lines"]]


def reasons(b):
    return [l for l in stripped(b) if REASON.match(l)]


def malformed_detail(b):
    """All text after 'malformed:' in one block, joined; words open."""
    return " ".join(l for l in stripped(b) if l.startswith("malformed:"))


def rule_strings(obj):
    """String values of an internal result that are not the outcome
    word or the id - where a rule name would live in --json mode."""
    return sorted(str(v) for k, v in obj.items()
                  if k != "id" and isinstance(v, str) and v and v != "malformed")


def presence(target, sym, commit="ab82138", cid=None, **extra):
    c = {"target": target, "commit": commit,
         "assertion": f"the symbol `{sym}` is defined in {target}"}
    if cid is not None:
        c = {"id": cid, **c}
    c.update(extra)
    return c


def internal(claim):
    return claim_checker.check_claim(dict(claim))


def expect(cond, msg):
    assert cond, msg


# ---------------------------------------------------------------- tests

def t_usage_no_args_exit2():
    p = run([])
    expect(p.returncode == 2, f"exit {p.returncode}, want 2")
    expect(p.stderr.strip() != "", "no usage text on stderr")


def t_missing_file_exit2():
    p = run(["definitely_missing.jsonl"])
    expect(p.returncode == 2, f"exit {p.returncode}, want 2 for unreadable file")


def t_bad_json_line_exit2():
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "bad.jsonl"
        f.write_text('{"id": "A"\n', encoding="utf-8")
        p = run([str(f)])
        expect(p.returncode == 2, f"exit {p.returncode}, want 2 for non-JSON line")


def t_unknown_flag_exit2():
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "one.jsonl"
        write_claims(f, [presence(CASE_KINDS, "LIMIT")])
        p = run([str(f), "--bogus"])
        expect(p.returncode == 2, f"exit {p.returncode}, want 2 for unknown flag")


def t_test_flag_without_file_exit2():
    p = run(["--test"])
    expect(p.returncode == 2, f"exit {p.returncode}, want 2")


def t_json_flag_without_file_exit2():
    p = run(["--json"])
    expect(p.returncode == 2, f"exit {p.returncode}, want 2")


def mixed_claims():
    return [
        presence(CASE_KINDS, "LIMIT", cid="P1"),
        presence(CASE_KINDS, "workbench", cid="F1"),
        {"id": "R1", "target": CASE_KINDS, "commit": "ab82138",
         "assertion": "the symbol `zzz` does not exist"},
        {"id": "R2", "target": CASE_KINDS, "commit": "ab82138",
         "assertion": "the function `LIMIT` has return type `u64`"},
        {"id": "M1", "target": CASE_KINDS, "commit": "ab82138",
         "assertion": "the symbol"},
    ]


def t_human_blocks_mixed_and_rendering():
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "mix.jsonl"
        claims = mixed_claims()
        write_claims(f, claims)
        p = run([str(f)])
        expect(p.returncode == 0, f"exit {p.returncode}, want 0 for settled+refused+malformed")
        bs = blocks(p.stdout)
        expect([b["header"] for b in bs] ==
               ["P1 settled", "F1 settled", "R1 refused", "R2 refused", "M1 malformed"],
               f"block headers: {[b['header'] for b in bs]}")
        for line in p.stdout.splitlines():
            expect(not line.startswith("PASS ") and not line.startswith("FAIL "),
                   f"harness wording in answer mode: {line!r}")

        p1, f1, r1, r2, m1 = bs
        # P1: settled true, with scope, fact word, facts and citations
        expect("scope: fixtures/case_kinds.rt @ ab82138" in stripped(p1),
               f"P1 scope line: {stripped(p1)}")
        expect("fact: yes" in stripped(p1), f"P1 fact line: {stripped(p1)}")
        expect("facts:" in stripped(p1) and "citations:" in stripped(p1),
               f"P1 sections: {stripped(p1)}")
        r = internal(claims[0])
        expect(r["facts"][0] in body(p1), f"P1 fact sentence missing: {r['facts']}")
        expect(HEX64.search(body(p1)), "P1 has no 64-hex fingerprint")

        # F1: settled false (claim said defined, it is not)
        r = internal(claims[1])
        expect("fact: no" in stripped(f1), f"F1 fact line: {stripped(f1)}")
        expect(r["facts"][0] in body(f1), f"F1 fact sentence missing: {r['facts']}")
        expect("not defined there" in body(f1), "F1 absence citation missing")

        # R1: refused R-ABSENCE, one reason line, description left open
        rr = reasons(r1)
        expect(len(rr) == 1 and rr[0].startswith("R-ABSENCE:"),
               f"R1 reason lines: {rr}")

        # R2: refused R-NONCHECK, bare code line plus the fixed sentence
        rr = reasons(r2)
        expect(len(rr) == 1 and rr[0] == "R-NONCHECK", f"R2 reason lines: {rr}")
        expect(SENTENCE in stripped(r2), f"R2 missing sentence: {stripped(r2)}")

        # M1: malformed, says which rule fired (words left open)
        expect(any(l.startswith("malformed:") for l in stripped(m1)),
               f"M1 no 'malformed:' detail: {stripped(m1)}")


def t_line_number_fallback():
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "noid.jsonl"
        write_claims(f, [
            presence(CASE_KINDS, "LIMIT"),
            {"target": CASE_KINDS, "commit": "ab82138",
             "assertion": "the symbol `zzz` does not exist"},
        ])
        p = run([str(f)])
        bs = blocks(p.stdout)
        expect([b["id"] for b in bs] == ["1", "2"],
               f"line-number ids: {[b['id'] for b in bs]}")


def t_blank_lines_and_order():
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "order.jsonl"
        a = presence(CASE_KINDS, "LIMIT", cid="A1")
        b = presence(CASE_KINDS, "LIMIT", cid="B2")
        f.write_text(json.dumps(a) + "\n\n" + json.dumps(b) + "\n", encoding="utf-8")
        p = run([str(f)])
        expect(p.returncode == 0, f"exit {p.returncode}")
        bs = blocks(p.stdout)
        expect([x["id"] for x in bs] == ["A1", "B2"],
               f"order after blank line: {[x['id'] for x in bs]}")


def t_json_mode_equals_internal():
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "mix.jsonl"
        claims = mixed_claims()
        write_claims(f, claims)
        p = run([str(f), "--json"])
        expect(p.returncode == 0, f"exit {p.returncode}")
        lines = [l for l in p.stdout.splitlines() if l.strip()]
        expect(len(lines) == len(claims), f"{len(lines)} JSON lines, want {len(claims)}")
        for line, claim in zip(lines, claims):
            parsed = json.loads(line)
            want = {**internal(claim), "id": claim["id"]}
            expect(parsed == want, f"{claim['id']}: {parsed} != {want}")


def t_json_line_number_fallback():
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "noid.jsonl"
        write_claims(f, [presence(CASE_KINDS, "LIMIT")])
        p = run([str(f), "--json"])
        expect(p.returncode == 0, f"exit {p.returncode}")
        parsed = json.loads(p.stdout.strip())
        expect("id" in parsed and str(parsed["id"]) == "1",
               f"id for line-number fallback: {parsed.get('id')!r}")


def t_fixtures_from_tool_dir():
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "here.jsonl"
        write_claims(f, [presence(CASE_KINDS, "LIMIT", cid="H1")])
        p = run([str(f)], cwd=td)
        expect(p.returncode == 0, f"exit {p.returncode}")
        bs = blocks(p.stdout)
        expect(len(bs) == 1 and bs[0]["outcome"] == "settled",
               f"fixtures not read from the tool's dir: {bs}")


def t_clause_fn_no_fingerprint():
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "clause.jsonl"
        write_claims(f, [presence(CLAUSE_FN, "clamp", cid="W5")])
        p = run([str(f)])
        bs = blocks(p.stdout)
        expect(len(bs) == 1 and bs[0]["outcome"] == "settled", f"clause fn: {bs}")
        expect("clamp" in body(bs[0]), "clause fn block does not name clamp")
        expect(not HEX64.search(body(bs[0])),
               "clause fn printed a fingerprint; this version gives none")


def t_refusal_codes_and_precedence():
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "refuse.jsonl"
        write_claims(f, [
            {"id": "X1", "target": DUP_TOP, "commit": "ab82138",
             "assertion": "the symbol `emit` is defined in fixtures/dup_top.rt"},
            {"id": "X2", "target": CASE_KINDS, "commit": "ab82138",
             "assertion": "the symbol at line 171 is defined"},
            {"id": "X3", "target": CASE_KINDS, "commit": None,
             "assertion": "the symbol `LIMIT` is defined in fixtures/case_kinds.rt"},
            {"id": "X4", "target": CASE_KINDS, "commit": None,
             "assertion": "the symbol at line 171 is defined"},
        ])
        p = run([str(f)])
        expect(p.returncode == 0, f"exit {p.returncode}")
        want = {"X1": "R-AMBIGUOUS", "X2": "R-BARELINE",
                "X3": "R-SCOPE", "X4": "R-SCOPE"}  # X4: R-SCOPE before R-BARELINE
        bs = blocks(p.stdout)
        expect(len(bs) == 4, f"{len(bs)} blocks")
        for b in bs:
            rr = reasons(b)
            expect(len(rr) == 1, f"{b['id']}: {len(rr)} reason lines: {rr}")
            expect(rr[0].startswith(want[b["id"]] + ":"),
                   f"{b['id']}: want {want[b['id']]}, got {rr[0]}")


def t_malformed_rules():
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "malformed.jsonl"
        write_claims(f, [
            {"id": "B1", "target": "fixtures\\case_kinds.rt", "commit": "ab82138",
             "assertion": "the symbol `LIMIT` is defined in fixtures\\case_kinds.rt"},
            {"id": "B2", "target": "/fixtures/case_kinds.rt", "commit": "ab82138",
             "assertion": "the symbol `LIMIT` is defined in /fixtures/case_kinds.rt"},
            {"id": "B3", "target": "fixtures/../case_kinds.rt", "commit": "ab82138",
             "assertion": "the symbol `LIMIT` is defined in fixtures/../case_kinds.rt"},
            {"id": "B4", "target": CASE_KINDS, "commit": "ab82138",
             "assertion": "the symbol `LIMIT` is defined in fixtures/else_cases.rt"},
            {"id": "B5", "target": CASE_KINDS, "commit": "ab82138", "symbol": "emit",
             "assertion": "the symbol `LIMIT` is defined in fixtures/case_kinds.rt"},
            {"id": "B6", "target": CASE_KINDS, "commit": "ab82138",
             "assertion": "the symbol"},
        ])
        p = run([str(f)])
        expect(p.returncode == 0, f"exit {p.returncode}")
        bs = blocks(p.stdout)
        expect([b["id"] for b in bs] == ["B1", "B2", "B3", "B4", "B5", "B6"],
               f"ids: {[b['id'] for b in bs]}")
        for b in bs:
            expect(b["outcome"] == "malformed", f"{b['id']}: {b['outcome']}")
            expect(any(l.startswith("malformed:") for l in stripped(b)),
                   f"{b['id']}: no 'malformed:' detail: {stripped(b)}")


def t_symbol_field_existence_form():
    """The page's rule: a differing `symbol` field is malformed for
    existence-form claims too. S1 is the control, S2 is the rule in
    question.
    """
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "sym.jsonl"
        write_claims(f, [
            {"id": "S1", "target": BRACKETS, "commit": "ab82138", "symbol": "classify",
             "assertion": "the symbol `classify` does not exist"},
            {"id": "S2", "target": BRACKETS, "commit": "ab82138", "symbol": "emit",
             "assertion": "the symbol `classify` does not exist"},
        ])
        p = run([str(f)])
        expect(p.returncode == 0, f"exit {p.returncode}")
        bs = blocks(p.stdout)
        expect([b["outcome"] for b in bs] == ["refused", "malformed"],
               f"S1/S2 outcomes: {[b['outcome'] for b in bs]}")
        expect(reasons(bs[0]) and reasons(bs[0])[0].startswith("R-ABSENCE:"),
               f"S1 reason: {reasons(bs[0])}")
        expect(any(l.startswith("malformed:") for l in stripped(bs[1])),
               f"S2 detail: {stripped(bs[1])}")


def t_repo_field():
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "repo.jsonl"
        write_claims(f, [
            presence(CASE_KINDS, "LIMIT", cid="RP1", repo="oracle"),
            presence(CASE_KINDS, "LIMIT", cid="RP2", repo="nobody/nothing"),
        ])
        p = run([str(f)])
        expect(p.returncode == 0, f"exit {p.returncode}")
        bs = blocks(p.stdout)
        expect(bs[0]["outcome"] == "settled" and "fact: yes" in stripped(bs[0]),
               f"RP1 repo=oracle: {bs[0]}")
        expect(bs[1]["outcome"] == "refused"
               and reasons(bs[1]) and reasons(bs[1])[0].startswith("R-SCOPE:"),
               f"RP2 unknown repo: {bs[1]}")


def t_scope_line_net():
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "net.jsonl"
        write_claims(f, [{
            "id": "NET1", "target": "src/main.rt", "commit": "ab82138",
            "assertion": "the symbol `parse_u64` is defined in src/main.rt",
        }])
        p = run([str(f)])
        expect(p.returncode == 0, f"exit {p.returncode}")
        bs = blocks(p.stdout)
        expect(len(bs) == 1 and bs[0]["outcome"] == "settled", f"NET1: {bs}")
        expect("scope: src/main.rt @ ab82138" in stripped(bs[0]),
               f"NET1 scope: {stripped(bs[0])}")
        expect("fact: yes" in stripped(bs[0]), f"NET1 fact: {stripped(bs[0])}")
        expect("00e862ca3d387c5cee0de2a161db94edff7b7d8d4276bc8b59aa150aec29f966"
               in body(bs[0]), "NET1 fingerprint (page example) missing")


def t_test_harness_net():
    p = run(["--test", str(CLAIMS)])
    expect(p.returncode == 0, f"exit {p.returncode}")
    expect("114/114" in p.stdout, f"harness output: {p.stdout[-200:]}")


def t_test_harness_failure():
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "fail.jsonl"
        bad = presence(CASE_KINDS, "LIMIT", cid="Z1")
        bad["expect"] = {"kind": "settled", "fact": False}  # wrong on purpose
        write_claims(f, [bad])
        p = run(["--test", str(f)])
        expect(p.returncode == 1, f"exit {p.returncode}, want 1 for failed tests")
        expect("FAIL" in p.stdout, f"no FAIL line: {p.stdout!r}")


# ---------------------------------------------------------------
# Problems found by using the tool as a person, each pinned as a test
# ---------------------------------------------------------------

ESCAPE_COMMIT = "../../openrattleorg/rattle/f9cd6f89d1423695806cc7320c71807d98fb471c"


def t_commit_escape_refused():
    """A commit containing '..' must not leave the repository and settle
    against another repository's file, printing its fingerprint.
    The page: the tool knows exactly one repository, and `commit` is a
    revision id or ref; '..' can be neither, so the scope is
    unavailable: R-SCOPE. Never settled, never a fingerprint, and the
    block must not name the other repository."""
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "esc.jsonl"
        write_claims(f, [
            {"id": "E1", "target": "rattle/compiler/syntax/src/parser.rt",
             "commit": ESCAPE_COMMIT,
             "assertion": "the symbol `Parser` is defined in rattle/compiler/syntax/src/parser.rt"},
            {"id": "E2", "target": "src/main.rt", "commit": "ab82138/../x",
             "assertion": "the symbol `run` is defined in src/main.rt"},
        ])
        p = run([str(f)])
        expect(p.returncode == 0, f"exit {p.returncode}, want 0")
        bs = blocks(p.stdout)
        expect([b["id"] for b in bs] == ["E1", "E2"], f"ids: {[b['id'] for b in bs]}")
        for b in bs:
            expect(b["outcome"] == "refused", f"{b['id']}: {b['outcome']}, want refused")
            rr = reasons(b)
            expect(len(rr) == 1 and rr[0].startswith("R-SCOPE:"), f"{b['id']}: reason lines {rr}")
            expect(not HEX64.search(body(b)), f"{b['id']} printed a fingerprint: {body(b)}")
            expect("openrattleorg" not in body(b), f"{b['id']} named another repository: {body(b)}")


def t_commit_bad_forms_no_crash():
    """Commit side of the crash class: a space or a control character in
    `commit` must not crash the whole run (it used to raise
    http.client.InvalidURL, exit code 1, and leave every claim after it
    unanswered). A commit with a space is not a revision id or ref
    either, so: R-SCOPE, never a crash, and the claims after it still
    get answers. C1 extends the same rule: a fixture target must not
    settle on a commit naming another repository, because every settled
    block prints that commit as part of its scope and of its fact
    sentence."""
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "badcommit.jsonl"
        write_claims(f, [
            {"id": "C1", "target": "fixtures/case_kinds.rt", "commit": ESCAPE_COMMIT,
             "assertion": "the symbol `LIMIT` is defined in fixtures/case_kinds.rt"},
            {"id": "C2", "target": "src/main.rt", "commit": "ab 82",
             "assertion": "the symbol `run` is defined in src/main.rt"},
            {"id": "C3", "target": "src/main.rt", "commit": "ab\x0182",
             "assertion": "the symbol `run` is defined in src/main.rt"},
            {"id": "C4", "target": "fixtures/case_kinds.rt", "commit": "ab82138",
             "assertion": "the symbol `LIMIT` is defined in fixtures/case_kinds.rt"},
        ])
        p = run([str(f)])
        expect(p.returncode == 0, f"exit {p.returncode}, want 0 (a bad commit must not kill the run)")
        expect("Traceback" not in p.stderr, f"traceback on stderr: {p.stderr[-200:]}")
        bs = blocks(p.stdout)
        expect([b["id"] for b in bs] == ["C1", "C2", "C3", "C4"], f"ids: {[b['id'] for b in bs]}")
        for b in bs[:3]:
            expect(b["outcome"] == "refused", f"{b['id']}: {b['outcome']}, want refused")
            rr = reasons(b)
            expect(len(rr) == 1 and rr[0].startswith("R-SCOPE:"), f"{b['id']}: reason lines {rr}")
        expect(bs[3]["outcome"] == "settled" and "fact: yes" in stripped(bs[3]),
               f"C4, a valid commit, still settles: {bs[3]}")


def t_target_query_fragment_refused():
    """'?' and '#' in a target start a query or a fragment in the URL, so
    the tool must not silently fetch the file without them and settle.
    The page: the tool knows exactly one repository, and a well-formed
    target that does not exist or cannot be fetched is R-SCOPE. No file
    in the repository is named 'src/main.rt?x', so refuse with R-SCOPE;
    never settled, never a fingerprint."""
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "qf.jsonl"
        write_claims(f, [
            {"id": "Q1", "target": "src/main.rt?x", "commit": "ab82138",
             "assertion": "the symbol `run` is defined in src/main.rt?x"},
            {"id": "Q2", "target": "src/main.rt#x", "commit": "ab82138",
             "assertion": "the symbol `run` is defined in src/main.rt#x"},
            {"id": "Q3", "target": "fixtures/case_kinds.rt?x", "commit": "ab82138",
             "assertion": "the symbol `LIMIT` is defined in fixtures/case_kinds.rt?x"},
        ])
        p = run([str(f)])
        expect(p.returncode == 0, f"exit {p.returncode}, want 0")
        bs = blocks(p.stdout)
        expect([b["id"] for b in bs] == ["Q1", "Q2", "Q3"], f"ids: {[b['id'] for b in bs]}")
        for b in bs:
            expect(b["outcome"] == "refused", f"{b['id']}: {b['outcome']}, want refused")
            rr = reasons(b)
            expect(len(rr) == 1 and rr[0].startswith("R-SCOPE:"), f"{b['id']}: reason lines {rr}")
            expect(not HEX64.search(body(b)), f"{b['id']} printed a fingerprint: {body(b)}")


def t_target_space_no_crash():
    """Whitespace in a target used to crash the program
    (http.client.InvalidURL, exit code 1) and every claim after it went
    unanswered; control characters (\x01, a tab) crash the same way.
    The page: a target that cannot be fetched is R-SCOPE, and R-SCOPE
    comes before R-NONCHECK. The run must finish with exit code 0, every
    claim gets a block, the odd targets refuse with R-SCOPE, the valid
    ones still settle, and no traceback is printed."""
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "sp.jsonl"
        write_claims(f, [
            presence(CASE_KINDS, "LIMIT", cid="S1"),
            {"id": "S2", "target": "src/with space.rt", "commit": "ab82138",
             "assertion": "the symbol `run` is defined in src/with space.rt"},
            presence(CASE_KINDS, "LIMIT", cid="S3"),
            {"id": "S4", "target": "src\x01main.rt", "commit": "ab82138",
             "assertion": "the symbol `run` is defined in src\x01main.rt"},
            presence(CASE_KINDS, "LIMIT", cid="S5"),
        ])
        p = run([str(f)])
        expect(p.returncode == 0, f"exit {p.returncode}, want 0")
        expect("Traceback" not in p.stderr, f"traceback on stderr: {p.stderr[-200:]}")
        bs = blocks(p.stdout)
        expect([b["id"] for b in bs] == ["S1", "S2", "S3", "S4", "S5"],
               f"ids: {[b['id'] for b in bs]}")
        for idx in (1, 3):
            expect(bs[idx]["outcome"] == "refused",
                   f"S{idx + 1}: {bs[idx]['outcome']}, want refused")
            rr = reasons(bs[idx])
            expect(len(rr) == 1 and rr[0].startswith("R-SCOPE:"), f"S{idx + 1}: reason lines {rr}")
        for idx in (0, 2, 4):
            expect(bs[idx]["outcome"] == "settled" and "fact: yes" in stripped(bs[idx]),
                   f"S{idx + 1}: {bs[idx]}")


def t_malformed_rules_differ():
    """Every broken rule must print which rule fired, so that 'a target
    with a backslash' and 'a wrong symbol field' do not look the same.
    The page: 'malformed: <which rule fired>', and the page decides the
    format. Different rules must give different text; the words stay
    open. The page lists absolute, '..' and backslash targets under one
    rule, so those two may share a text; the file-in-assertion rule, the
    symbol-field rule and the empty-assertion rule are separate rules
    and each needs its own text."""
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "diff.jsonl"
        write_claims(f, [
            {"id": "D1", "target": "fixtures\\case_kinds.rt", "commit": "ab82138",
             "assertion": "the symbol `LIMIT` is defined in fixtures\\case_kinds.rt"},
            {"id": "D2", "target": CASE_KINDS, "commit": "ab82138",
             "assertion": "the symbol `LIMIT` is defined in fixtures/else_cases.rt"},
            {"id": "D3", "target": CASE_KINDS, "commit": "ab82138", "symbol": "emit",
             "assertion": "the symbol `LIMIT` is defined in fixtures/case_kinds.rt"},
            {"id": "D4", "target": CASE_KINDS, "commit": "ab82138",
             "assertion": ""},
            {"id": "D5", "target": "/fixtures/case_kinds.rt", "commit": "ab82138",
             "assertion": "the symbol `LIMIT` is defined in /fixtures/case_kinds.rt"},
        ])
        p = run([str(f)])
        expect(p.returncode == 0, f"exit {p.returncode}, want 0")
        bs = blocks(p.stdout)
        expect([b["id"] for b in bs] == ["D1", "D2", "D3", "D4", "D5"],
               f"ids: {[b['id'] for b in bs]}")
        for b in bs:
            expect(b["outcome"] == "malformed", f"{b['id']}: {b['outcome']}, want malformed")
            expect(any(l.startswith("malformed:") for l in stripped(b)),
                   f"{b['id']}: no 'malformed:' detail line: {stripped(b)}")
        texts = {b["id"]: malformed_detail(b) for b in bs}
        expect(len({texts["D2"], texts["D3"], texts["D4"]}) == 3,
               f"the three separate rules share a text: {texts}")
        for other in ("D1", "D5"):
            for rule in ("D2", "D3", "D4"):
                expect(texts[other] != texts[rule],
                       f"path-form text equals the rule-{rule} text: {texts}")


def t_malformed_json_carries_rule():
    """The JSON half of the same question: '--json' prints the internal
    result plus the id, so a person reading JSON must be able to see
    which rule fired too, and two different rules must be told apart.
    The page leaves the key name open; pinned is only that the object
    carries a string naming the rule, and that it differs between two
    different rules."""
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "jm.jsonl"
        write_claims(f, [
            {"id": "J1", "target": "fixtures\\case_kinds.rt", "commit": "ab82138",
             "assertion": "the symbol `LIMIT` is defined in fixtures\\case_kinds.rt"},
            {"id": "J2", "target": CASE_KINDS, "commit": "ab82138", "symbol": "emit",
             "assertion": "the symbol `LIMIT` is defined in fixtures/case_kinds.rt"},
        ])
        p = run([str(f), "--json"])
        expect(p.returncode == 0, f"exit {p.returncode}, want 0")
        lines = [l for l in p.stdout.splitlines() if l.strip()]
        expect(len(lines) == 2, f"{len(lines)} JSON lines, want 2")
        objs = [json.loads(l) for l in lines]
        expect(all(o["outcome"] == "malformed" for o in objs),
               f"outcomes: {[o.get('outcome') for o in objs]}")
        r1, r2 = rule_strings(objs[0]), rule_strings(objs[1])
        expect(r1 and r2, f"no rule string in the JSON objects: {objs}")
        expect(r1 != r2, f"both rules printed the same string: {r1!r} vs {r2!r}")


def t_bom_file_readable():
    """'Out-File -Encoding utf8' on Windows puts a BOM at the start of
    the file, and a claims file that starts with a BOM must not be
    refused as 'not JSON'. The page says a claims file may start with a
    UTF-8 BOM, so this pins that a BOM at the start of the claims file
    is not an error: the claims are read and answered, in human mode and
    in --json mode."""
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "bom.jsonl"
        claims = [
            {"id": "BO1", "target": CASE_KINDS, "commit": "ab82138",
             "assertion": "the symbol `LIMIT` is defined in fixtures/case_kinds.rt"},
            {"id": "BO2", "target": CASE_KINDS, "commit": "ab82138",
             "assertion": "the symbol `zzz` does not exist"},
        ]
        f.write_text("".join(json.dumps(c) + "\n" for c in claims), encoding="utf-8-sig")
        p = run([str(f)])
        expect(p.returncode == 0, f"exit {p.returncode}, want 0 for a BOM file")
        bs = blocks(p.stdout)
        expect([b["id"] for b in bs] == ["BO1", "BO2"], f"ids: {[b['id'] for b in bs]}")
        expect(bs[0]["outcome"] == "settled" and "fact: yes" in stripped(bs[0]), f"BO1: {bs[0]}")
        expect(bs[1]["outcome"] == "refused" and reasons(bs[1])[0].startswith("R-ABSENCE:"),
               f"BO2: {bs[1]}")
        p = run([str(f), "--json"])
        expect(p.returncode == 0, f"json exit {p.returncode}, want 0")
        lines = [l for l in p.stdout.splitlines() if l.strip()]
        expect(len(lines) == 2, f"{len(lines)} JSON lines, want 2")
        objs = [json.loads(l) for l in lines]
        expect(objs[0]["outcome"] == "settled" and objs[0]["fact"] is True, f"BO1 json: {objs[0]}")
        expect(objs[1]["outcome"] == "refused", f"BO2 json: {objs[1]}")


# ---------------------------------------------------------------
# Guards: behaviour that is already correct, pinned so that a later
# change does not break it
# ---------------------------------------------------------------


def t_windows_line_endings_and_odd_lines():
    """Already correct, pinned: a CRLF file works; an empty file and a
    blank-only file exit 0 with no output; JSON lines that are not
    objects (an array, null, a number) each get a malformed block and
    the run continues, because a stray line must not kill the answers
    after it."""
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "crlf.jsonl"
        a = presence(CASE_KINDS, "LIMIT", cid="W1")
        b = presence(CASE_KINDS, "LIMIT", cid="W2")
        f.write_text(json.dumps(a) + "\r\n" + json.dumps(b) + "\r\n", encoding="utf-8")
        p = run([str(f)])
        expect(p.returncode == 0, f"crlf exit {p.returncode}")
        bs = blocks(p.stdout)
        expect([x["id"] for x in bs] == ["W1", "W2"], f"crlf ids: {[x['id'] for x in bs]}")
        expect(all(x["outcome"] == "settled" for x in bs), f"crlf outcomes: {[x['outcome'] for x in bs]}")

        g = Path(td) / "empty.jsonl"
        g.write_text("", encoding="utf-8")
        p = run([str(g)])
        expect(p.returncode == 0 and p.stdout == "", f"empty: exit {p.returncode}, out {p.stdout!r}")
        h = Path(td) / "blank.jsonl"
        h.write_text("\n\n  \n", encoding="utf-8")
        p = run([str(h)])
        expect(p.returncode == 0 and p.stdout == "", f"blank: exit {p.returncode}, out {p.stdout!r}")

        k = Path(td) / "odd.jsonl"
        k.write_text("[1, 2]\nnull\n42\n"
                     + json.dumps(presence(CASE_KINDS, "LIMIT", cid="OD1")) + "\n",
                     encoding="utf-8")
        p = run([str(k)])
        expect(p.returncode == 0, f"odd exit {p.returncode}")
        bs = blocks(p.stdout)
        expect([b["id"] for b in bs] == ["1", "2", "3", "OD1"], f"odd ids: {[b['id'] for b in bs]}")
        for b in bs[:3]:
            expect(b["outcome"] == "malformed"
                   and any(l.startswith("malformed:") for l in stripped(b)),
                   f"odd line {b['id']}: {b}")
        expect(bs[3]["outcome"] == "settled" and "fact: yes" in stripped(bs[3]), f"OD1: {bs[3]}")


def t_non_string_fields_and_bad_encoding():
    """More guards: a non-string commit is R-SCOPE (a number is not a
    revision id or ref), a non-string target is malformed, and a UTF-16
    file is cleanly refused with exit code 2 (an unreadable file) with no
    traceback. A trailing space in the assertion stays R-NONCHECK, per
    the closed template set - no test needed, no fuzzy matching."""
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "types.jsonl"
        write_claims(f, [
            {"id": "N1", "target": CASE_KINDS, "commit": 12345,
             "assertion": "the symbol `LIMIT` is defined in fixtures/case_kinds.rt"},
            {"id": "N2", "target": 9, "commit": "ab82138",
             "assertion": "the symbol `LIMIT` is defined in fixtures/case_kinds.rt"},
        ])
        p = run([str(f)])
        expect(p.returncode == 0, f"exit {p.returncode}")
        bs = blocks(p.stdout)
        expect(bs[0]["outcome"] == "refused"
               and reasons(bs[0])[0].startswith("R-SCOPE:"), f"N1: {bs[0]}")
        expect(bs[1]["outcome"] == "malformed"
               and any(l.startswith("malformed:") for l in stripped(bs[1])), f"N2: {bs[1]}")

        g = Path(td) / "u16.jsonl"
        g.write_text(json.dumps(presence(CASE_KINDS, "LIMIT", cid="U1")) + "\n", encoding="utf-16")
        p = run([str(g)])
        expect(p.returncode == 2, f"utf-16 exit {p.returncode}, want 2")
        expect("Traceback" not in p.stderr, f"utf-16 traceback: {p.stderr[-200:]}")


# ---------------------------------------------------------------
# Disguised names and commits, found by using the tool as a person;
# each test was written before the repair it checks.
# ---------------------------------------------------------------

def t_target_percent_refused():
    """'%' in a target: 'src/main%2Ert' names no file, but the web
    address decodes '%2E' to a dot, so the tool fetches 'src/main.rt'
    and settles it, printing a fingerprint and the scope of a file that
    does not exist. The page: a target that does not exist or cannot be
    fetched is R-SCOPE, and a name must never be silently reinterpreted.
    '%2F' is the same trick with an encoded slash. P3 is a guard: a
    commit containing '%' is refused, because the commit character set
    excludes it - pinned so a target-side rule does not loosen the
    commit side. P4 is the control: a plain fetch must keep settling."""
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "pct.jsonl"
        write_claims(f, [
            {"id": "P1", "target": "src/main%2Ert", "commit": "ab82138",
             "assertion": "the symbol `run` is defined in src/main%2Ert"},
            {"id": "P2", "target": "src%2Fmain.rt", "commit": "ab82138",
             "assertion": "the symbol `run` is defined in src%2Fmain.rt"},
            {"id": "P3", "target": "src/main.rt", "commit": "ab8%32138",
             "assertion": "the symbol `run` is defined in src/main.rt"},
            presence("src/main.rt", "run", cid="P4"),
        ])
        p = run([str(f)])
        expect(p.returncode == 0, f"exit {p.returncode}, want 0")
        expect("Traceback" not in p.stderr, f"traceback on stderr: {p.stderr[-200:]}")
        bs = blocks(p.stdout)
        expect([b["id"] for b in bs] == ["P1", "P2", "P3", "P4"], f"ids: {[b['id'] for b in bs]}")
        for b in bs[:3]:
            expect(b["outcome"] == "refused", f"{b['id']}: {b['outcome']}, want refused")
            rr = reasons(b)
            expect(len(rr) == 1 and rr[0].startswith("R-SCOPE:"), f"{b['id']}: reason lines {rr}")
            expect(not HEX64.search(body(b)), f"{b['id']} printed a fingerprint: {body(b)}")
        expect(bs[3]["outcome"] == "settled" and "fact: yes" in stripped(bs[3]),
               f"P4, a plain fetch, still settles: {bs[3]}")


def t_commit_with_slash_refused():
    """The tool joins commit and target with a '/', so a commit that
    contains a '/' swallows part of the path. Commit 'ab82138/src' with
    target 'main.rt' fetched 'src/main.rt' - there is no 'main.rt' at
    the root - and settled under a scope that never existed. The page:
    a commit containing '/' is R-SCOPE; whoever means such a branch
    gives the commit id. 'refs/heads/main' would settle, because GitHub
    accepts the full ref syntax; it must refuse too. The last two lines
    pin that 'main' and 'ab82138' keep working."""
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "slash.jsonl"
        write_claims(f, [
            {"id": "K1", "target": "main.rt", "commit": "ab82138/src",
             "assertion": "the symbol `run` is defined in main.rt"},
            {"id": "K2", "target": "src/main.rt", "commit": "refs/heads/main",
             "assertion": "the symbol `run` is defined in src/main.rt"},
            presence("src/main.rt", "run", commit="main", cid="K3"),
            presence("src/main.rt", "run", cid="K4"),
        ])
        p = run([str(f)])
        expect(p.returncode == 0, f"exit {p.returncode}, want 0")
        expect("Traceback" not in p.stderr, f"traceback on stderr: {p.stderr[-200:]}")
        bs = blocks(p.stdout)
        expect([b["id"] for b in bs] == ["K1", "K2", "K3", "K4"], f"ids: {[b['id'] for b in bs]}")
        for b in bs[:2]:
            expect(b["outcome"] == "refused", f"{b['id']}: {b['outcome']}, want refused")
            rr = reasons(b)
            expect(len(rr) == 1 and rr[0].startswith("R-SCOPE:"), f"{b['id']}: reason lines {rr}")
            expect(not HEX64.search(body(b)), f"{b['id']} printed a fingerprint: {body(b)}")
        for idx in (2, 3):
            expect(bs[idx]["outcome"] == "settled" and "fact: yes" in stripped(bs[idx]),
                   f"K{idx + 1}, a plain name keeps working: {bs[idx]}")


def t_target_dot_components_refused():
    """'src/./main.rt' is 'src/main.rt' written differently; the web
    address drops the '.' segment, so the tool used to settle it. The
    page's rule: the target must be the exact relative path, with no
    '.' components - so R-SCOPE, not malformed: the page's malformed
    rule for targets covers absolute paths, '..' and backslashes only,
    and a '.' component is neither. A leading './' is the same rule.
    D3 is a guard: a trailing '/' is refused (an empty component), and
    must stay refused - 'exact as named' covers it too. D4 is the
    control."""
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "dots.jsonl"
        write_claims(f, [
            {"id": "D1", "target": "src/./main.rt", "commit": "ab82138",
             "assertion": "the symbol `run` is defined in src/./main.rt"},
            {"id": "D2", "target": "./src/main.rt", "commit": "ab82138",
             "assertion": "the symbol `run` is defined in ./src/main.rt"},
            {"id": "D3", "target": "src/main.rt/", "commit": "ab82138",
             "assertion": "the symbol `run` is defined in src/main.rt/"},
            presence("src/main.rt", "run", cid="D4"),
        ])
        p = run([str(f)])
        expect(p.returncode == 0, f"exit {p.returncode}, want 0")
        expect("Traceback" not in p.stderr, f"traceback on stderr: {p.stderr[-200:]}")
        bs = blocks(p.stdout)
        expect([b["id"] for b in bs] == ["D1", "D2", "D3", "D4"], f"ids: {[b['id'] for b in bs]}")
        for b in bs[:3]:
            expect(b["outcome"] == "refused", f"{b['id']}: {b['outcome']}, want refused")
            rr = reasons(b)
            expect(len(rr) == 1 and rr[0].startswith("R-SCOPE:"), f"{b['id']}: reason lines {rr}")
            expect(not HEX64.search(body(b)), f"{b['id']} printed a fingerprint: {body(b)}")
        expect(bs[3]["outcome"] == "settled" and "fact: yes" in stripped(bs[3]),
               f"D4, the exact path, still settles: {bs[3]}")


def t_target_case_exact():
    """The repository file is 'case_kinds.rt'; a claim named
    'fixtures/CASE_KINDS.rt' used to settle on a case-insensitive file
    system, so the same claim got different answers on different
    machines. The page's rule: the name must match exactly, upper and
    lower case included, on every system - a name that differs in case
    names no file, so R-SCOPE. This bites on the local fixtures read;
    the network side is already case-sensitive, and X3 pins that a
    target-side rule must not change it. X1 is testable on any file
    system, case-insensitive or not. X2 pins the exact name."""
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "case.jsonl"
        write_claims(f, [
            {"id": "X1", "target": "fixtures/CASE_KINDS.rt", "commit": "ab82138",
             "assertion": "the symbol `LIMIT` is defined in fixtures/CASE_KINDS.rt"},
            presence(CASE_KINDS, "LIMIT", cid="X2"),
            {"id": "X3", "target": "SRC/MAIN.RT", "commit": "ab82138",
             "assertion": "the symbol `run` is defined in SRC/MAIN.RT"},
        ])
        p = run([str(f)])
        expect(p.returncode == 0, f"exit {p.returncode}, want 0")
        expect("Traceback" not in p.stderr, f"traceback on stderr: {p.stderr[-200:]}")
        bs = blocks(p.stdout)
        expect([b["id"] for b in bs] == ["X1", "X2", "X3"], f"ids: {[b['id'] for b in bs]}")
        for idx in (0, 2):
            expect(bs[idx]["outcome"] == "refused",
                   f"X{idx + 1}: {bs[idx]['outcome']}, want refused")
            rr = reasons(bs[idx])
            expect(len(rr) == 1 and rr[0].startswith("R-SCOPE:"), f"X{idx + 1}: reason lines {rr}")
            expect(not HEX64.search(body(bs[idx])), f"X{idx + 1} printed a fingerprint: {body(bs[idx])}")
        expect(bs[1]["outcome"] == "settled" and "fact: yes" in stripped(bs[1]),
               f"X2, the exact name, still settles: {bs[1]}")


TESTS = [
    ("usage_no_args_exit2", t_usage_no_args_exit2),
    ("missing_file_exit2", t_missing_file_exit2),
    ("bad_json_line_exit2", t_bad_json_line_exit2),
    ("unknown_flag_exit2", t_unknown_flag_exit2),
    ("test_flag_without_file_exit2", t_test_flag_without_file_exit2),
    ("json_flag_without_file_exit2", t_json_flag_without_file_exit2),
    ("human_blocks_mixed_and_rendering", t_human_blocks_mixed_and_rendering),
    ("line_number_fallback", t_line_number_fallback),
    ("blank_lines_and_order", t_blank_lines_and_order),
    ("json_mode_equals_internal", t_json_mode_equals_internal),
    ("json_line_number_fallback", t_json_line_number_fallback),
    ("fixtures_from_tool_dir", t_fixtures_from_tool_dir),
    ("clause_fn_no_fingerprint", t_clause_fn_no_fingerprint),
    ("refusal_codes_and_precedence", t_refusal_codes_and_precedence),
    ("malformed_rules", t_malformed_rules),
    ("symbol_field_existence_form", t_symbol_field_existence_form),
    ("repo_field", t_repo_field),
    ("scope_line_net", t_scope_line_net),
    ("test_harness_net", t_test_harness_net),
    ("test_harness_failure", t_test_harness_failure),
    # problems found by using the tool as a person
    ("commit_escape_refused", t_commit_escape_refused),
    ("commit_bad_forms_no_crash", t_commit_bad_forms_no_crash),
    ("target_query_fragment_refused", t_target_query_fragment_refused),
    ("target_space_no_crash", t_target_space_no_crash),
    ("malformed_rules_differ", t_malformed_rules_differ),
    ("malformed_json_carries_rule", t_malformed_json_carries_rule),
    ("bom_file_readable", t_bom_file_readable),
    # disguised names and commits, each pinned before its repair
    ("target_percent_refused", t_target_percent_refused),
    ("commit_with_slash_refused", t_commit_with_slash_refused),
    ("target_dot_components_refused", t_target_dot_components_refused),
    ("target_case_exact", t_target_case_exact),
    # guards: already correct, must stay correct
    ("windows_line_endings_and_odd_lines", t_windows_line_endings_and_odd_lines),
    ("non_string_fields_and_bad_encoding", t_non_string_fields_and_bad_encoding),
]


def main():
    filt = sys.argv[1] if len(sys.argv) > 1 else ""
    passed = failed = 0
    for name, fn in TESTS:
        if filt and filt not in name:
            continue
        try:
            fn()
            print(f"PASS {name}")
            passed += 1
        except Exception as exc:
            print(f"FAIL {name}: {type(exc).__name__}: {exc}")
            failed += 1
    total = passed + failed
    print(f"{passed}/{total} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
