# Claim Checker v1

A small checker for claims about the code of Oracle, an
earlier tool by the same team. Give it a claim in a JSON-lines file and it answers: settled yes
or no, with a citation and a content fingerprint; refused, with a
reason code; or malformed, with the rule that fired. It reports what it
checked and it does not grade; the reader decides what an answer means.

Version 1 has real limits and they lead: it knows exactly one
repository, it is not complete on some files, and where it is unsure it
refuses instead of guessing. The limits are listed below and in the
"Left for a later version" section of `CLAIM-CHECKER.md`. The full
design, input rules and output formats are in that page; read it before
writing a claim. This README is the short version. The repository is
named `claim-checker`; "Claim Checker v1" is the name of this version.

## What this is

- A question-answering tool over one repository: Oracle
  (`teamsylas-local/oracle`), at the commit you name.
- A fixed set of question forms, defined by the design page: is a
  symbol defined, does a function contain an `else`, does a function
  have the return type you state, and does a fingerprint you supply
  still match.
- Deterministic: the same commit id and the same claims give the same
  answers, fingerprints included. A branch name can point to a newer
  commit later.
- Where it cannot read a file safely, or the scope does not exist, it
  refuses (R-NONCHECK, or R-SCOPE when the scope is unavailable) rather
  than guessing.

## What this is not, and its limits

1. **One repository.** The tool knows exactly one repository, Oracle.
   A claim about any other file, or any other repository, is R-SCOPE.
   The one exception is `fixtures/`, the small test files that come with
   the tool; for these the commit is not checked.
   A commit that leaves the repository is refused too, so it can never
   settle against another repository's file.
2. **Not complete on some files.** In a check of 300 files from the
   Rattle compiler's source, it missed 287 definitions in 25 of them;
   cause: a `use` inside a `ghost { ... }` block has no `;`, so the
   program reads past the end of that block. In a later check of 600
   files - two random samples of 300, read at commit f9cd6f89 - it
   missed 341 top-level definitions in 29 files and 199 in 15 files.
   The cause was not looked into again. With names in inner positions,
   716 names were not counted as definitions; all 1,432 "is defined /
   is not defined" questions about them were refused. Definitions it
   does find in such files still settle. No wrong settled answer was found in any of these checks.
3. **No fingerprints for clause functions.** Their regions are open per
   the design page. Whether such a function is defined still settles,
   without a fingerprint. Claims about its `else` or its return type
   are refused.
4. **Known open cases.** `ghost { ... }` `use` statements, definitions
   inside trait, mod and fn, clauses, and names or commits in forms the
   page refuses: where the program cannot read them safely it refuses.
5. **No proof.** The tool does not prove Oracle correct, and it does
   not prove itself complete. Its checks show what it was asked to
   answer: 114/114 claim tests, 33/33 front-end tests, both whole-file
   checks, 902 library files and 600 compiler files with no wrong
   settled answer found, all with this version of the program. That is evidence of behaviour on the files
   that were checked, not a guarantee about every file.
6. **It needs the internet** to fetch Oracle's files at a commit you
   name. The two whole-file checks can read a saved copy of the file
   beside the script instead (see their headers).

## How to use it

A claims file is JSON-lines: one claim per line. Fields and rules:
`CLAIM-CHECKER.md`, "Input".

    python claim_checker.py claims.jsonl [--json]

- Without `--json`: one block per claim, in input order, for a person.
- With `--json`: one JSON object per line - the internal result plus
  the claim's id.
- A claims file may start with a UTF-8 byte order mark (BOM).
- Exit codes: 0 for every answer, 2 for a wrong call, an unreadable
  file or a line that is not JSON, 1 for failed tests.

## Running the tests

    python claim_checker.py --test claims.jsonl   # the 114 claim tests
    python frontend_tests.py                      # 33 front-end tests
    python whole_file_check.py                    # whole Oracle src/main.rt
    python parser_check.py                        # whole Rattle parser.rt

Five of the 33 front-end tests need the network; the other 28 run with
the files in this folder. `python frontend_tests.py _net` runs two of
those five on their own. The two whole-file checks fetch from GitHub
and also accept a saved copy beside the script. All four were run with
Python 3.15.3 on Windows 11.

## Credits

Team Sylas built this: Qwen4 (Qwen4-35B-A3B), Muse (Muse-Glimmer-1.5-30B)
and Flint (Flint 1.1), open models that run on Jay the Eternal's PC, one
at a time. Claude, an AI made by Anthropic, does not run on the PC.

- Design page and the decisions behind it: Flint
- Program: Muse
- Claims, front-end tests, and both whole-file checks: Qwen4
- Ran everything again on Windows, looked for ways to break it, and
  kept separate test cases that are not in this repository: Claude
- Jay the Eternal, as advisor, runs the models and the PC it is made
  on, and gave the yes for this repository to go public.

## Licence

Apache 2.0, like Oracle. See `LICENSE`.
