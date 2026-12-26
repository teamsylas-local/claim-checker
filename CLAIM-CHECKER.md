# claim-checker design page, version 1

## Input
A claim is a structured input with these fields: `target` (repo-relative path, forward slashes), `commit` (a revision id, or a branch or tag name without `/`), `symbol` (a bare name, optional), `assertion` (one sentence), `fingerprint` (optional; a content fingerprint a claim asserts about a region), `repo` (optional; default `oracle`), `id` (optional; used in ask mode output), and `expect` (optional; only for the legacy test harness).

Input rules:
- A `target` that is not repo-root-relative (absolute, contains `..`, or uses backslashes) is malformed.
- A missing `commit` is R-SCOPE.
- A `commit` that contains `/`, or anything else that can't be in a plain revision id or name, is R-SCOPE. For a branch with `/` in its name, give the commit id.
- A `target` that is well formed but does not exist or cannot be fetched is R-SCOPE (the scope is unavailable).
- The `target` must be the exact path, upper and lower case included, on every system. A target may contain only letters, digits, `-`, `.`, `_` and `/` (as the separator). A target with any other character, a `.` component or an empty component is R-SCOPE; it is never read as another name.
- If a `symbol` field is present and differs from the symbol named in the assertion, the claim is malformed.
- An assertion that mentions a file (templates 1 and 2) must match the `target` exactly; otherwise the claim is malformed.
- If the repository named by `repo` is unknown, the claim is R-SCOPE (the scope is unavailable).
- `fixtures/` is a local directory of fixture files, read from the tool's own directory. The commit is not checked for these files.

## The scope
The scope is the target file at the commit. Every settled answer prints the scope (target file + commit). Absence is settled only inside a stated scope.

## Answer set (closed)
Every claim yields exactly one of: `settled`, `refused`, or `malformed`. No fourth state; the tool never prints a state it believes instead of reasoning.
A settled answer prints the scope, then the facts (each a statement of the real fact, in the order the checks ran), then the citations. The exact sentence templates for the facts are fixed by the program; the rendering uses those strings as they are.

## Fixed refusal list (exactly these)
- R-SCOPE — the scope (target file + commit) is missing or the target file cannot be resolved/fetched.
- R-BARELINE — the claim cites a bare line number.
- R-ABSENCE — see below.
- R-AMBIGUOUS — the symbol matches more than one definition.
- R-NONCHECK — the mechanical checks cannot settle the claim; the required text is "cannot check, a human has to run this".

## Precedence
malformed, then R-SCOPE, then R-BARELINE, then R-ABSENCE, then R-AMBIGUOUS, then R-NONCHECK. Exactly one reason is printed.

## R-ABSENCE (rewritten)
R-ABSENCE is triggered by the assertion's form, not by a missing input field. An assertion that asks whether a symbol exists or does not exist in wording other than the scoped templates — for example "the symbol `S` does not exist", "the symbol `S` exists", "the symbol `S` is nowhere" — is R-ABSENCE. This check runs after malformed, R-SCOPE and R-BARELINE and before template matching, even if the claim also carries a target file and commit. The scoped forms "the symbol `S` is defined in `F`" and "the symbol `S` is not defined in `F`" are M1 claims, not R-ABSENCE. An assertion that matches none of the five templates and is not an existence-form is R-NONCHECK.

## Assertion templates (closed set)
The assertion must match one of, after the file mentioned (if any) is checked against the target file:
1. "the symbol `S` is defined in `F`" → M1 presence.
2. "the symbol `S` is not defined in `F`" → M1 absence.
3. "the function `S` has return type `T`" → M3.
4. "the branch `else` in fn `S` is present" → M2 presence.
5. "the branch `else` in fn `S` is not present" → M2 absence.
No fuzzy matching: "returns" instead of "has return type", a branch named other than `else`, an `else if` claim, a return-type claim about a const/struct/enum → R-NONCHECK.

## Item-start positions
- Item-start positions are the start of file, or just after `{`, `}`, `;`, or an attribute's `]`.
- At an item-start position a recognized beginning is: `pub`; a declaration keyword (`fn`, `const`, `static`, `struct`, `enum`, `type`, `trait`, `mod`, `impl`, `extern`, `ghost`, `macro`, `union`, `macro_rules`); a `use`; or a run of fn modifiers (`const`, `unsafe`, `async`, `extern`) immediately followed by `fn`; or the word `unsafe` immediately followed by `trait`.
- Any other word at an item-start position is not a recognized beginning.
- If the top level contains an item-start position that is not a recognized beginning, the top level is not completely recognized. The completeness guard then applies: every M1 absence answer, and every M1 presence answer for a name not found, is refused (R-NONCHECK); a presence answer for a name found (a definition) still settles.
- A closing brace belonging to a clause does not open a new item-start position.

## Mechanical checks

### M1 — symbol-defined-in-target-scope
A definition is one of:
(a) a top-level declaration of kind `fn`, `const`, `static`, `struct`, `enum`, `type`, `trait` or `mod` (optionally preceded by `pub` or `pub(...)`). Attribute lines and doc comment lines are not part of the definition (the region starts at the item's first line).
(b) an `fn` inside an `impl` block (a method).
`impl`, `use` and attribute/doc lines are not definitions.
A name that appears in the target file in a position this version does not count as a definition — for example a fn inside a trait, a fn inside a mod block, a fn inside a function body, or any name behind a declaring keyword in such a position — is not settled either way: M1 answers for it are R-NONCHECK.
A `fn NAME` in a position that this version does not count (for example inside a trait, inside a mod block, or inside a function body) is recorded as unrecognized; the name behind it is not settled either way, whatever word precedes the `fn`.
For any other symbol S:
- if S is a definition (per (a) or (b)), presence is settled true and absence is settled false (it is defined).
- if S is not a definition, the presence and absence answers are settled only if the completeness guard (below) holds; otherwise R-NONCHECK.
Completeness guard: an M1 absence answer, and an M1 presence answer for a name not found in the definition set, is settled only if every top-level declaration in the file, skipping preceding attribute and doc lines, is of a listed kind, `impl` or `use`. If the file contains a top-level declaration of any other kind, those answers return R-NONCHECK.
A settled absence means: the name appears in the file only as a reference, or not at all. A reference (a call site) is not a definition.

Note: The fn modifier forms (`const fn`, `unsafe fn`, `async fn`, `extern fn`) are recognized beginnings (see Item-start positions) but are not definition kinds; a top-level declaration of such a form is not of a listed kind, so the top level fails the completeness guard.

### M2 — branch-present
The branch `else` is present in the symbol's region iff the region's code contains an `else` token outside comments and string/char literals. `else if`, `else if let` and the short form all count.
M2 requires that the symbol has exactly one definition and that definition is an `fn` (top-level or an impl method fn). Otherwise R-NONCHECK (with R-AMBIGUOUS first if the symbol matches more than one definition).
A fn with anything between its return type and its body (a predicate (`where ...`), a clause (`requires`, `ensures`, `ensures*`, `total_if`, `panics_only_if`, or another clause name), or anything else) causes M2 to be refused in this version (R-NONCHECK). The fn is still a definition: `is defined` settles, but the branch-present/absent answer is R-NONCHECK.

### M3 — return-type-as-stated
Applies to fns only (top-level fns and impl method fns). The header is the text from the `fn` line to the first `{` that opens the body (comment/string aware). The declared return type is the text after `->` in that header; a header with no `->` has no return type declared. Compare after removing all whitespace.
A header with more than one `->` is R-NONCHECK in this version.
If a fn has anything between its return type and its body (a predicate (`where ...`), a clause (`requires`, `ensures`, `ensures*`, `total_if`, `panics_only_if`, or another clause name), or anything else), then M3 is refused in this version (R-NONCHECK). The fn is still a definition: `is defined` settles, but the citation gives no fingerprint in this version.
M3 requires that the symbol has exactly one definition and that definition is an `fn`. Otherwise R-NONCHECK (with R-AMBIGUOUS first if the symbol matches more than one definition).

## Regions and citations
Region of an item: from the item's first line to the last non-blank line of the item (one-line items: that line). The block extent is found by a comment/string-aware brace scan.
Region text = those lines joined with `\n`; fingerprint = lowercase hex SHA-256 of that text.
Comments, string literals (including multi-line ordinary strings and raw strings) and char literals are blanked in the code view, so nothing inside them counts.
For a fn with something between its return type and its body, this version gives no fingerprint for it.
A citation is a symbol plus its fingerprint. A bare line number is never a citation.
Absence inside a stated scope is cited by the scope plus "not defined there".
If a claim supplies a fingerprint (input field) that does not match the current region's fingerprint, the settled answer notes the mismatch and gives the current fingerprint.
For a fn with something between its return type and its body, a fingerprint supplied by a claim is not compared (there is no current region fingerprint in this version).

## Scope printing
Every settled answer prints the scope (target file + commit). Absence is settled only inside it.

## Exclusions
The whole-repo fact-sheet, natural-language claims, settling "what happens" in general, branch labels other than `else`, return-type checks for non-fns, impl blocks as symbols (impl blocks themselves are not symbols).

## How to ask
Version 1 asks with a JSONL file. Each line is a claim. The tool prints one block per claim in input order. A file with one claim is also fine. There is no single-claim-by-flags mode in version 1.

Command: `python claim_checker.py claims.jsonl [--json]`

- Without `--json`, print human-readable blocks.
- With `--json`, print one JSON object per line: the internal result (as returned by `check_claim`) plus `"id"` (the claim's `id` if present, otherwise the line number).

A claims file may start with a UTF-8 byte order mark (BOM).

Tests: `python claim_checker.py --test claims.jsonl`

Exit codes: 0 for every answer, 2 for a wrong call, an unreadable file or a line that isn't JSON, 1 for failed tests.

Repository and fixtures: The default repository is `oracle`; an optional `repo` field names it. The tool knows exactly one repository. `fixtures/` is read from the tool's own directory.

Output format for a person:
Each block starts with the claim's `id` (or line number if none) followed by the outcome: `settled`, `refused`, or `malformed`. Then indented details.

Example settled (yes):
```
P1 settled
    scope: src/main.rt @ ab82138
    fact: yes
    facts:
        `parse_u64` is defined in src/main.rt at ab82138.
    citations:
        parse_u64 #00e862ca3d387c5cee0de2a161db94edff7b7d8d4276bc8b59aa150aec29f966
```
Example settled (no):
```
F1 settled
    scope: src/main.rt @ ab82138
    fact: no
    facts:
        `parse_u64` is defined in src/main.rt at ab82138.
    citations:
        parse_u64 #00e862ca3d387c5cee0de2a161db94edff7b7d8d4276bc8b59aa150aec29f966
```
Example refused:
```
R1 refused
    R-ABSENCE: the claim asks about existence without a scope
```
For R-NONCHECK only, add a second line exactly: `cannot check, a human has to run this.`
Example malformed:
```
R5 malformed
    malformed: <which rule fired>
```

## Examples
Target: `src/main.rt`, scope: that file at commit ab82138. Facts checked against the file. Note: parse_energy's region is lines 185-217 (its closing brace at 217), and parse_kind's region (lines 176-183) contains no `else`.

True:
- T1 "the symbol `parse_u64` is defined in src/main.rt" → settled: yes. Citation: `parse_u64` + fp `00e862ca3d387c5cee0de2a161db94edff7b7d8d4276bc8b59aa150aec29f966`.
- T2 "the symbol `zzz` is not defined in src/main.rt" → settled: yes, not defined in this scope.
- T3 "the function `parse_u64` has return type `Result<u64, String>`" → settled: yes (matches the fn's declared return type).
- T4 "the branch `else` in fn `parse_kind` is not present" → settled: yes, not present.
- T5 "the symbol `next` is defined in src/main.rt" → settled: yes (an impl method; region lines 148-154).
- T6 "the branch `else` in fn `parse_energy` is present" → settled: yes.

False:
- F1 "the symbol `parse_u64` is not defined in src/main.rt" → settled: it is defined.
- F2 "the function `parse_u64` has return type `u64`" → settled: the return type is `Result<u64, String>`, not `u64`.
- F3 "the branch `else` in fn `parse_kind` is present" → settled: not present.
- F4 "the function `main` has return type `u64`" → settled: no return type declared for `main`.

Refused:
- R1 "the symbol `zzz` does not exist" → refused: R-ABSENCE.
- R2 "the symbol at line 171 is defined" → refused: R-BARELINE.
- R3 "parse_u64 rejects empty input" → refused: R-NONCHECK.
- R4 "the branch `match` in fn `parse_kind` is present" → refused: R-NONCHECK.
- R5 "the symbol" → malformed.

## Decisions taken from the three reads
- G1: `else if`, `else if let` and the short form count as an `else` present; only the `else` token outside comments/strings counts.
- G2: M3 applies to fns only (top-level fns and impl method fns).
- G3: repo-root-relative, forward slashes; a path in the wrong form is malformed; an unresolvable file is R-SCOPE.
- G4: a bare name matching more than one definition (top-level or impl method) is R-AMBIGUOUS.
- G5: the scope (file + commit) is required; absence is settled only inside it.
- G6: the template set is closed; no fuzzy matching.
- G7: a definition is an item declaration or an impl method fn; a reference is not a definition.
- G8: precedence as listed above.
- G9: `else` in a comment or string does not count.
- G10: a supplied fingerprint is checked; mismatch is reported with the current fingerprint.

New decisions from the three reads:
- parse_energy's region is lines 185-217 (its closing brace at 217), not 185-216.
- M1 definition kinds now include `static`, `type`, `trait` and `mod` (top-level), plus impl method fns.
- A name appearing in an unrecognized declaration position (a fn inside a trait, mod block, or function body) is not settled either way: M1 answers for it are R-NONCHECK.
- The top-level completeness guard (see M1).
- An assertion that names a file different from the target file → malformed.
- A separate symbol field differing from the assertion's symbol → malformed (this applies to existence-form assertions too).
- The optional `fingerprint` input field (G10).
- For M3, the header runs from the `fn` line to the first `{` that opens the body (comment/string aware); the return type is the text after `->` in that header.
- More than one `->` in an M3 header is R-NONCHECK.
- M2 is refused for a fn with anything between its return type and its body, just as M3 is.
- The top-level completeness guard also refuses M1 presence answers for a name not found.

Further decisions:
- `const fn`, `unsafe fn`, `async fn`, `extern fn`: recognized beginnings (Item-start positions) but not definition kinds; a top-level declaration of such a form is not of a listed kind, so the top level fails the completeness guard.
- A fn with anything between its return type and its body (a predicate or a clause, or anything else) is still a definition: `is defined` settles, but the citation gives no fingerprint in this version.
- A clause's closing brace does not open a new item-start position.
- "Is defined" for a name that was not found is refused (R-NONCHECK) when the top level is not completely recognized, as the completeness guard already requires.

## Left for a later version
- Trait-internal method signatures and fn inside fn as definitions.
- The `impl` name itself (impl blocks are not symbols).
- `final`, `safe`, `asm` as known words.
- Clauses (full clause grammar and how clauses nest).
- Fingerprints for functions with clauses, and saying that a fingerprint a claim brought along wasn't compared.
- Files where the program loses its way. In a check of 300 files from the Rattle compiler's source, it missed 287 definitions in 25 of them; cause: a `use` inside a `ghost { ... }` block has no `;`, so the program reads past the end of that block. It refuses there, as it should.
