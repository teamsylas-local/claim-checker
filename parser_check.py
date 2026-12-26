"""parser_check.py — second whole-file check, on Rattle's parser.rt.

Run from the folder that holds claim_checker.py:

    python parser_check.py

It fetches rattle/compiler/syntax/src/parser.rt at commit
f9cd6f89d1423695806cc7320c71807d98fb471c from openrattleorg/rattle
(or reads the saved copy rattle_parser_f9cd6f8.rt beside this script),
runs the parser in claim_checker over it, and compares every definition
it finds with GOLDEN below.

GOLDEN was produced by an independent scanner written from scratch
(not copied from claim_checker.py).  That scanner was first verified
against the pinned golden for Oracle's src/main.rt: it reproduced all
67 definitions and 39 return types with zero drift, so this list can be
trusted as ground truth for the pinned commit.  The commit is pinned,
so the list cannot drift.

What GOLDEN pins, and what it deliberately does not:
- all 56 definitions: name, kind, start line (1-based).  A repair must
  keep finding every one of them; M1 answers do not depend on headers
  or regions, so clause fns stay definitions (the design page refuses
  claims that need a header or a region, not the definition itself).
- region end lines and declared return types for every item that has
  no clause between its signature and its body.
- NOT the region ends or return types of clause fns (parse_file,
  too_long, ...): their regions are open per the design page, and a
  repair that computes different regions there is neither a pass nor a
  fail for this check.
- The top level of parser.rt is not completely recognized (it contains
  `ghost` items), so every "not defined" claim must be refused.

After the parse comparison, five real check_claim calls run (C1-C5).
"""

import re
import sys
import urllib.request
from pathlib import Path

import claim_checker as cc

TARGET = "rattle/compiler/syntax/src/parser.rt"
COMMIT = "f9cd6f89d1423695806cc7320c71807d98fb471c"
URL = ("https://raw.githubusercontent.com/openrattleorg/rattle/"
       + COMMIT + "/" + TARGET)
LOCAL = "rattle_parser_f9cd6f8.rt"

GOLDEN = [
    ('blocks', 'mod', 38, 38, None),
    ('expressions', 'mod', 39, 39, None),
    ('fields', 'mod', 40, 40, None),
    ('hints', 'mod', 41, 41, None),
    ('item_text', 'mod', 42, 42, None),
    ('items', 'mod', 43, 43, None),
    ('macros', 'mod', 44, 44, None),
    ('patterns', 'mod', 45, 45, None),
    ('primaries', 'mod', 46, 46, None),
    ('signatures', 'mod', 47, 47, None),
    ('tasks', 'mod', 48, 48, None),
    ('types', 'mod', 49, 49, None),
    ('parse_file', 'fn', 68, None, None),
    ('too_long', 'fn', 79, None, None),
    ('parse_borrowed', 'fn', 91, None, None),
    ('parse_source', 'fn', 100, None, None),
    ('read_file', 'fn', 107, None, None),
    ('parse_body', 'fn', 121, None, None),
    ('parse_body_text', 'fn', 132, None, None),
    ('read_body', 'fn', 141, None, None),
    ('Parser', 'struct', 158, 169, None),
    ('Mark', 'struct', 173, 176, None),
    ('peek', 'fn', 181, None, None),
    ('at', 'fn', 188, None, None),
    ('at_word', 'fn', 197, None, None),
    ('at_byte', 'fn', 205, None, None),
    ('at_last_byte', 'fn', 214, None, None),
    ('second_is', 'fn', 221, None, None),
    ('third_is', 'fn', 227, None, None),
    ('skip', 'fn', 239, None, None),
    ('skip_byte', 'fn', 246, None, None),
    ('skip_group', 'fn', 255, None, None),
    ('eat', 'fn', 269, None, None),
    ('expect', 'fn', 285, None, None),
    ('at_list_end', 'fn', 296, None, None),
    ('comma', 'fn', 304, None, None),
    ('keep_bytes', 'fn', 317, None, None),
    ('keep', 'fn', 328, None, None),
    ('keep_word', 'fn', 335, None, None),
    ('token', 'fn', 342, None, None),
    ('optional_token', 'fn', 354, None, None),
    ('absent', 'fn', 364, None, None),
    ('braced', 'fn', 372, None, None),
    ('braced_code', 'fn', 385, None, None),
    ('braced_antt', 'fn', 391, None, None),
    ('group', 'fn', 403, None, None),
    ('mark', 'fn', 413, None, None),
    ('close', 'fn', 428, None, None),
    ('discard', 'fn', 439, None, None),
    ('new', 'fn', 454, None, None),
    ('finish', 'fn', 481, None, None),
    ('allows', 'fn', 509, None, None),
    ('here', 'fn', 519, 523, '(Span, Error)'),
    ('report', 'fn', 526, None, None),
    ('fail', 'fn', 535, None, None),
    ('refuse_file', 'fn', 546, None, None),
]


def load_source():
    try:
        with urllib.request.urlopen(URL, timeout=30) as response:
            return response.read().decode("utf-8")
    except Exception:
        here = Path(__file__).resolve().parent
        for candidate in (here / LOCAL, Path(LOCAL)):
            if candidate.is_file():
                return candidate.read_text(encoding="utf-8")
        raise SystemExit("cannot fetch " + URL + " and no local copy was found")


def main():
    text = load_source()
    lines = text.splitlines()
    view_lines = cc.code_view(text).splitlines()
    defs, _unrec, _kinds, guard = cc.parse_definitions(lines, view_lines)

    problems = []
    actual = {(d.name, d.kind, d.start_line + 1): d for d in defs}
    golden_keys = {(n, k, s): (n, k, s, e, r) for n, k, s, e, r in GOLDEN}
    if len(actual) != len(golden_keys):
        problems.append(f"count: golden {len(golden_keys)}, checker {len(actual)}")
    for key, (n, k, s, e, r) in golden_keys.items():
        d = actual.get(key)
        if d is None:
            problems.append(f"golden def not found by checker: {key}")
            continue
        if e is not None and d.end_line + 1 != e:
            problems.append(f"region end of {n}@{s}: golden {e}, checker {d.end_line + 1}")
        if r is not None:
            got = cc.declared_return_type(view_lines, d)
            norm = lambda t: None if t is None else re.sub(r"\s+", "", t)
            if norm(r) != norm(got):
                problems.append(f"return type of {n}@{s}: golden {r!r}, checker {got!r}")
    for key in sorted(set(actual) - set(golden_keys)):
        problems.append(f"checker found a def not in golden: {key}")
    if guard:
        problems.append("guard_ok is True, but parser.rt has ghost items "
                        "(the top level is not completely recognized)")

    # --- five real check_claim calls on this file ---
    def local_fetch(target, commit):
        return text if target == TARGET else None

    def claim(assertion, expect_kind, expect_reason=None, expect_fact=None):
        c = {"target": TARGET, "commit": COMMIT, "symbol": None,
             "fingerprint": None, "assertion": assertion}
        res = cc.check_claim(c, fetch=local_fetch)
        ok = res["outcome"] == expect_kind
        detail = ""
        if ok and expect_reason is not None:
            ok = res.get("reason") == expect_reason
            detail = f"reason {res.get('reason')!r}"
        if ok and expect_fact is not None:
            ok = res.get("fact") == expect_fact
            detail = f"fact {res.get('fact')!r}"
        return ok, detail, res

    probes = [
        # C1: a clause fn's return-type claim must be refused (per the design page)
        ("C1", claim("the function `parse_file` has return type `File<'_>`",
                     "refused", "R-NONCHECK")),
        # C2: a definition of a clause fn still settles (M1 needs no header)
        ("C2", claim("the symbol `Parser` is defined in " + TARGET,
                     "settled", None, True)),
        # C3: the top level is not completely recognized: absence refused
        ("C3", claim("the symbol `zzz` is not defined in " + TARGET,
                     "refused", "R-NONCHECK")),
        # C4: a clause-free fn's region is searched: here has no else
        ("C4", claim("the branch `else` in fn `here` is present",
                     "settled", None, False)),
        # C5: a clause-free fn's return type settles
        ("C5", claim("the function `here` has return type `(Span, Error)`",
                     "settled", None, True)),
    ]
    for pid, (ok, detail, res) in probes:
        if not ok:
            problems.append(f"{pid} probe: outcome {res.get('outcome')!r} "
                            f"({detail}); claim said {res.get('facts') or res.get('reason')!r}")

    if problems:
        print("FAIL parser check, " + str(len(problems)) + " problems:")
        for p in problems:
            print("  " + p)
        return 1
    print(f"PASS parser check: {len(actual)} definitions, regions and return "
          f"types of clause-free items as golden, guard refused, C1-C5 ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
