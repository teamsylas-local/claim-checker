"""Claim-checker, version 1 (Python).

Implements the design page, CLAIM-CHECKER.md: a closed answer set
(settled / refused / malformed), a fixed refusal list with a fixed
precedence, three mechanical checks (M1 defined, M2 else-present,
M3 return-type), citations as symbol plus SHA-256 fingerprint of the
region, never a bare line number.

Usage:
    python claim_checker.py claims.jsonl [--json]
    python claim_checker.py --test claims.jsonl

The first form answers one claim per line, in input order: human-
readable blocks by default, one JSON object per line with --json.
The second form runs the legacy test harness and compares each claim
with its expectation.  Files under fixtures/ are read locally; other
targets are fetched from the public Oracle repository at the commit
named in the claim.  Exit codes: 0 for every answer, 2 for a wrong
call, an unreadable file or a line that is not JSON, 1 for failed
tests.
"""

import hashlib
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

# ------------------------------------------------------------------
# Fetching
# ------------------------------------------------------------------

_fetch_cache = {}


def _has_url_unsafe(text):
    """True for whitespace, control characters, or URL delimiters.

    Such a character cannot appear in a revision id or a repo-relative
    path as named: in a URL it would start a query/fragment, change the
    meaning, or crash the HTTP client.  The scope is then unavailable
    (R-SCOPE), never silently reinterpreted.
    """
    return any(ord(c) < 0x20 or ord(c) == 0x7F or c.isspace()
               or c in "?#\\" for c in text)


def _commit_is_fetchable(commit):
    """True only for a plain revision id or a branch/tag name without
    '/': no '..', no leading dot, no whitespace, control characters, or
    URL delimiters.  A '/' would let the commit swallow part of the
    target when the two are joined with '/', and a commit containing
    '..' would walk out of the one repository this tool knows.  Whoever
    means a branch whose name contains '/' gives the commit id."""
    if not isinstance(commit, str) or not commit:
        return False
    if _has_url_unsafe(commit):
        return False
    if "/" in commit or ".." in commit or commit.startswith("."):
        return False
    return all(c.isalnum() or c in "-._@" for c in commit)


def _target_is_fetchable(target):
    """True only for a path that can be fetched exactly as named.

    The target is an allowlist, not a denylist: only letters, digits,
    '-', '.', '_' and '/' as the separator.  Anything else -- '?',
    '#', '%', whitespace, control characters, a backslash, or any
    other odd character -- would be decoded, stripped or reinterpreted
    by the web address, or crash the HTTP client, so the target does
    not exist as named and is R-SCOPE.  A '.' or '..' component, an
    empty component, or a leading/trailing '/' likewise names no file
    exactly as written: refuse, never normalize.
    """
    if not isinstance(target, str) or not target:
        return False
    if not all(c.isalnum() or c in "-._/" for c in target):
        return False
    if target.startswith("/") or target.endswith("/"):
        return False
    if any(part in ("", ".", "..") for part in target.split("/")):
        return False
    return True


def _exact_local_file(base, target):
    """Return the local file for a fixtures/ target, name by name.

    Each component is matched against the actual directory listing
    with exact, case-sensitive string equality, so a case-insensitive
    file system cannot turn 'fixtures/CASE_KINDS.rt' into
    'fixtures/case_kinds.rt'.  Returns None if any component is
    absent exactly as named, or if the final entry is not a file.
    """
    current = Path(base)
    for part in target.split("/"):
        try:
            entries = list(current.iterdir())
        except OSError:
            return None
        match = next((entry for entry in entries if entry.name == part),
                     None)
        if match is None:
            return None
        current = match
    return current if current.is_file() else None


def fetch_file(target, commit):
    """Return the file text, or None if it cannot be fetched."""
    if not _target_is_fetchable(target) or not _commit_is_fetchable(commit):
        return None
    key = (target, commit)
    if key in _fetch_cache:
        return _fetch_cache[key]
    result = None
    if target.startswith("fixtures/"):
        for base in (Path(__file__).resolve().parent, Path.cwd()):
            candidate = _exact_local_file(base, target)
            if candidate is not None:
                try:
                    result = candidate.read_text(encoding="utf-8")
                except OSError:
                    result = None
                break
    else:
        url = (
            "https://raw.githubusercontent.com/teamsylas-local/oracle/"
            + str(commit)
            + "/"
            + target
        )
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                result = response.read().decode("utf-8")
        except Exception:
            # Any transport/URL error (including InvalidURL for a bad
            # name) means the scope cannot be fetched: R-SCOPE, and
            # the run must not crash on it.
            result = None
    _fetch_cache[key] = result
    return result


# ------------------------------------------------------------------
# Code view: comments and string/char literals blanked, positions kept
# ------------------------------------------------------------------

def _is_char_literal(text, i):
    """Decide char literal vs. lifetime at a single quote.

    A char literal closes immediately: 'x', escaped forms, ...
    A lifetime ('static, 'a) has no closing quote right after the
    first character.
    """
    n = len(text)
    if i + 1 >= n:
        return False
    if text[i + 1] == "\\":
        # escape: closing quote within a few characters, no newline
        j = i + 2
        while j < n and j < i + 9 and text[j] not in "\n\r":
            if text[j] == "'":
                return True
            j += 1
        return False
    if i + 2 < n and text[i + 2] == "'":
        return True
    return False


def _try_raw_string(text, out, i):
    """Blank a raw string starting at i, if there is one.

    Returns the index just past the raw string, or None if the text
    at i is not a raw string (r"...", r#"..."#, br#"..."#, ...).
    Newlines inside the literal are kept, so line numbers do not move.
    """
    n = len(text)
    if i > 0 and (text[i - 1].isalnum() or text[i - 1] == "_"):
        return None
    if text[i] == "b" and i + 1 < n and text[i + 1] == "r":
        offset = 2
    elif text[i] == "r":
        offset = 1
    else:
        return None
    j = i + offset
    hashes = 0
    while j < n and text[j] == "#":
        hashes += 1
        j += 1
    if j >= n or text[j] != '"':
        return None
    k = j + 1
    while k < n:
        if text[k] == '"' and text[k + 1:k + 1 + hashes] == "#" * hashes:
            end = k + hashes
            for p in range(i, end + 1):
                if text[p] != "\n":
                    out[p] = " "
            return end + 1
        k += 1
    # Unterminated: blank to the end rather than guessing a closing quote.
    for p in range(i, n):
        if text[p] != "\n":
            out[p] = " "
    return n


def code_view(text):
    """Blank // and /* */ comments and string/char literals with spaces.

    Newlines and column positions are preserved, so line numbers in
    the result are the same as in the original.  Lifetimes such as
    'static are left alone, and raw strings are blanked as strings.
    """
    out = list(text)
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == "r" or (c == "b" and i + 1 < n and text[i + 1] == "r"):
            nxt = _try_raw_string(text, out, i)
            if nxt is not None:
                i = nxt
                continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                out[i] = " "
                i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            depth = 1
            out[i] = " "
            out[i + 1] = " "
            i += 2
            while i < n and depth:
                if text[i] == "/" and i + 1 < n and text[i + 1] == "*":
                    depth += 1
                    out[i] = " "
                    out[i + 1] = " "
                    i += 2
                elif text[i] == "*" and i + 1 < n and text[i + 1] == "/":
                    depth -= 1
                    out[i] = " "
                    out[i + 1] = " "
                    i += 2
                else:
                    if text[i] != "\n":
                        out[i] = " "
                    i += 1
            continue
        if c == '"':
            # Ordinary strings may span lines: blank to the closing
            # quote, keeping newlines as newlines.
            out[i] = " "
            i += 1
            while i < n:
                if text[i] == "\\" and i + 1 < n and text[i + 1] != "\n":
                    out[i] = " "
                    out[i + 1] = " "
                    i += 2
                    continue
                if text[i] == '"':
                    out[i] = " "
                    i += 1
                    break
                if text[i] == "\n":
                    i += 1
                    continue
                out[i] = " "
                i += 1
            continue
        if c == "'" and _is_char_literal(text, i):
            # blank the whole literal, escapes included
            out[i] = " "
            i += 1
            while i < n and text[i] != "\n":
                if text[i] == "\\" and i + 1 < n and text[i + 1] != "\n":
                    out[i] = " "
                    out[i + 1] = " "
                    i += 2
                    continue
                ch = text[i]
                out[i] = " "
                i += 1
                if ch == "'":
                    break
            continue
        i += 1
    return "".join(out)


# ------------------------------------------------------------------
# Tokenising the code view
# ------------------------------------------------------------------

class Token:
    __slots__ = ("text", "line")

    def __init__(self, text, line):
        self.text = text
        self.line = line  # 0-based

    def __repr__(self):
        return f"Token({self.text!r}@{self.line + 1})"


def tokenize(view):
    tokens = []
    i = 0
    line = 0
    n = len(view)
    while i < n:
        c = view[i]
        if c == "\n":
            line += 1
            i += 1
            continue
        if c.isspace():
            i += 1
            continue
        if c.isalpha() or c == "_":
            j = i + 1
            while j < n and (view[j].isalnum() or view[j] == "_"):
                j += 1
            tokens.append(Token(view[i:j], line))
            i = j
            continue
        if c.isdigit():
            j = i + 1
            while j < n and (view[j].isalnum() or view[j] in "_."):
                j += 1
            tokens.append(Token(view[i:j], line))
            i = j
            continue
        if view.startswith("->", i) or view.startswith("=>", i) or view.startswith("::", i):
            tokens.append(Token(view[i:i + 2], line))
            i += 2
            continue
        tokens.append(Token(c, line))
        i += 1
    return tokens


# ------------------------------------------------------------------
# Parsing definitions
# ------------------------------------------------------------------

DECL_KINDS = {
    "fn", "const", "static", "struct", "enum", "type", "trait",
    "mod", "impl", "extern", "ghost", "macro", "union", "macro_rules",
}
LISTED_TOP = {
    "fn", "const", "static", "struct", "enum", "type", "trait", "mod",
}


class Definition:
    __slots__ = ("name", "kind", "start_line", "end_line", "opening_brace_line", "has_between")

    def __init__(self, name, kind, start_line):
        self.name = name
        self.kind = kind
        self.start_line = start_line  # 0-based
        self.end_line = None
        self.opening_brace_line = None
        # True for an fn with anything (a where, a clause, or other
        # material) between its return type and its body.  M1 still
        # settles, without a fingerprint; M2 and M3 refuse.
        self.has_between = False


def _skip_parens(tokens, i):
    """tokens[i] == '('; return index just past the matching ')'.  """
    depth = 0
    while i < len(tokens):
        if tokens[i].text == "(":
            depth += 1
        elif tokens[i].text == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return i


def _skip_attribute(tokens, i):
    """tokens[i] == '#'; return index just past the closing ']'."""
    i += 1
    if i < len(tokens) and tokens[i].text == "!":
        i += 1
    if i < len(tokens) and tokens[i].text == "[":
        depth = 0
        while i < len(tokens):
            if tokens[i].text == "[":
                depth += 1
            elif tokens[i].text == "]":
                depth -= 1
                if depth == 0:
                    return i + 1
            i += 1
    return i


CLAUSE_WORDS = {"requires", "ensures", "total_if", "panics_only_if"}


def _skip_balanced(tokens, i, opening, closing):
    """tokens[i] == opening; return index just past the matching closing."""
    depth = 0
    while i < len(tokens):
        if tokens[i].text == opening:
            depth += 1
        elif tokens[i].text == closing:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return i


def _is_ident_token(tok):
    return bool(tok.text) and (tok.text[0].isalpha() or tok.text[0] == "_")


def _parse_type(tokens, idx):
    """Parse one type starting at tokens[idx]; return index just past it, or None."""
    if idx >= len(tokens):
        return None
    t = tokens[idx].text
    if t == "&":
        idx += 1
        if idx < len(tokens) and tokens[idx].text == "mut":
            idx += 1
        if idx < len(tokens) and tokens[idx].text == "'":
            idx += 1
            if idx < len(tokens) and _is_ident_token(tokens[idx]):
                idx += 1
        return _parse_type(tokens, idx)
    if t == "*":
        idx += 1
        if idx < len(tokens) and tokens[idx].text in ("mut", "const"):
            idx += 1
        return _parse_type(tokens, idx)
    if t == "fn":
        idx += 1
        if idx < len(tokens) and tokens[idx].text == "(":
            idx = _skip_balanced(tokens, idx, "(", ")")
        if idx < len(tokens) and tokens[idx].text == "->":
            return _parse_type(tokens, idx + 1)
        return idx
    if t == "(":
        return _skip_balanced(tokens, idx, "(", ")")
    if t == "[":
        return _skip_balanced(tokens, idx, "[", "]")
    if t in ("_", "!"):
        return idx + 1
    if t in ("dyn", "impl"):
        return _parse_type(tokens, idx + 1)
    if _is_ident_token(tokens[idx]):
        idx += 1
        while idx + 1 < len(tokens) and tokens[idx].text == "::" and _is_ident_token(tokens[idx + 1]):
            idx += 2
        if idx < len(tokens) and tokens[idx].text == "<":
            idx = _skip_balanced(tokens, idx, "<", ">")
        return idx
    return None


def _find_terminator(tokens, start):
    """First '{' or ';' at paren/bracket depth zero from start, or None."""
    depth_paren = 0
    depth_bracket = 0
    k = start
    while k < len(tokens):
        t = tokens[k].text
        if t == "(":
            depth_paren += 1
        elif t == ")":
            if depth_paren > 0:
                depth_paren -= 1
        elif t == "[":
            depth_bracket += 1
        elif t == "]":
            if depth_bracket > 0:
                depth_bracket -= 1
        elif depth_paren == 0 and depth_bracket == 0 and t in ("{", ";"):
            return k, t
        k += 1
    return None


def _clause_trailing_is_header(leftover):
    """True if leftover ends with a clause keyword plus only a name and/or '*'."""
    last = None
    for pos, tok in enumerate(leftover):
        if tok.text in CLAUSE_WORDS:
            last = pos
    if last is None:
        return False
    rest = leftover[last + 1:]
    seen_name = False
    for tok in rest:
        if tok.text == "*" and not seen_name:
            continue
        if _is_ident_token(tok) and not seen_name:
            seen_name = True
            continue
        return False
    return True


def _analyse_segment(segment, first):
    """Return (has_between, is_clause_brace) for tokens before a '{' or ';'."""
    if first:
        if segment and segment[0].text == "->":
            parsed = _parse_type(segment, 1)
            if parsed is None:
                return True, False
            leftover = segment[parsed:]
            if not leftover:
                return False, False
            return True, _clause_trailing_is_header(leftover)
        if not segment:
            return False, False
        # No return type: anything here (where, a clause, ...) is between.
        return True, _clause_trailing_is_header(segment)
    if not segment:
        return False, False
    # After a clause, a pure clause header introduces the next clause;
    # anything else is the body that follows.
    if segment[0].text in CLAUSE_WORDS and _clause_trailing_is_header(segment):
        return True, True
    return True, False


def _scan_fn(tokens, name_idx):
    """Scan an fn header from its name.

    Returns ('{', body_brace_idx, has_between), (';', semi_idx, has_between)
    or ('eof', None, has_between).  Clause braces are skipped whole, so a
    closing brace belonging to a clause does not open an item-start and
    the body brace that follows is the one reported.
    """
    # Find the parameter list: first '(' after the name.
    k = name_idx + 1
    while k < len(tokens) and tokens[k].text not in ("(", "{", ";"):
        k += 1
    if k >= len(tokens) or tokens[k].text != "(":
        term = _find_terminator(tokens, name_idx + 1)
        if term is None:
            return "eof", None, False
        idx, text = term
        return text, idx, any(t.text in CLAUSE_WORDS or t.text == "where" for t in tokens[name_idx + 1:idx])
    close = _skip_balanced(tokens, k, "(", ")") - 1  # index of ')'
    if close < 0 or close >= len(tokens):
        return "eof", None, False
    pos = close + 1
    has_between = False
    first = True
    while True:
        term = _find_terminator(tokens, pos)
        if term is None:
            return "eof", None, has_between
        idx, text = term
        segment = tokens[pos:idx]
        seg_between, is_clause = _analyse_segment(segment, first)
        has_between = has_between or seg_between
        if text == ";":
            return ";", idx, has_between
        if not is_clause:
            return "{", idx, has_between
        # Skip the whole clause block.
        end = _skip_balanced(tokens, idx, "{", "}")
        if end <= idx:
            return "eof", None, has_between
        pos = end
        first = False


def parse_definitions(raw_lines, view_lines):
    """Scan a file.

    Returns (definitions, unrecognized_names, top_level_kinds, guard_ok).
    A definition is a top-level item of a listed kind, or an fn directly
    inside an impl block.  A declaration in any other position (fn in a
    trait, mod block, function body, extern block, ...), and any
    const/unsafe/async/extern fn, is recorded in unrecognized_names
    instead, so M1 refuses rather than settling.

    Declaration keywords are recognised only at an item-start
    position (start of file, or just after '{', '}', ';' or an
    attribute's ']'), so a keyword used as a type name or lifetime
    -- &'static str in a field -- is not mistaken for a declaration.
    The extent of an item is found with parenthesis and bracket
    depth, so a ';' inside [u64; 4] or inside parentheses does not
    end the header early.
    """
    tokens = tokenize("\n".join(view_lines))
    definitions = []
    unrecognized = set()
    top_level_kinds = []
    top_level_unrecognized = False
    # stack frames: [kind, definition-or-None]
    stack = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.text == "#":
            i = _skip_attribute(tokens, i)
            continue
        if tok.text == "}":
            if stack:
                _kind, definition = stack.pop()
                if definition is not None:
                    definition.end_line = tok.line
            i += 1
            continue
        if tok.text == "{":
            stack.append(("block", None))
            i += 1
            continue
        if i > 0 and tokens[i - 1].text not in ("{", "}", ";", "]"):
            i += 1
            continue
        # Item-start: parse an optional pub and fn modifiers.
        j = i
        if j < len(tokens) and tokens[j].text == "pub":
            j += 1
            if j < len(tokens) and tokens[j].text == "(":
                j = _skip_parens(tokens, j)
        # `unsafe trait` is a recognised beginning, as a trait definition.
        if j < len(tokens) and tokens[j].text == "unsafe" and j + 1 < len(tokens) and tokens[j + 1].text == "trait":
            modifiers = []
            kind = "trait"
            kind_idx = j + 1
        else:
            # A run of const/unsafe/async/extern counts as modifiers only
            # if the run ends at an fn (unsafe extern fn, const unsafe fn,
            # ...).  Otherwise the first word is a base kind itself
            # (const NAME, extern "C" { ... }) and is not consumed.
            run_end = j
            while run_end < len(tokens) and tokens[run_end].text in ("const", "unsafe", "async", "extern"):
                run_end += 1
            if run_end > j and run_end < len(tokens) and tokens[run_end].text == "fn":
                modifiers = [tokens[k].text for k in range(j, run_end)]
                j = run_end
            else:
                modifiers = []
            if j >= len(tokens) or (tokens[j].text not in DECL_KINDS and tokens[j].text != "use"):
                # An unknown word in front of `fn NAME` (final fn, safe fn,
                # zzz fn, ...): the name is behind a declaring keyword in a
                # position this version does not count, whatever the word is.
                # Record it as unrecognized and skip its whole extent, so
                # the `fn` is not lost by the item-start gate and the
                # following item is still seen.
                scan = j
                while (scan < len(tokens) and _is_ident_token(tokens[scan])
                       and tokens[scan].text != "fn"):
                    scan += 1
                if (scan < len(tokens) and tokens[scan].text == "fn"
                        and scan + 1 < len(tokens)
                        and _is_ident_token(tokens[scan + 1])
                        and scan + 2 < len(tokens)
                        and tokens[scan + 2].text in ("(", "<")):
                    unrecognized.add(tokens[scan + 1].text)
                    if not stack:
                        top_level_unrecognized = True
                    term, term_idx, _has_between = _scan_fn(tokens, scan + 1)
                    if term == "{":
                        stack.append(("fn", None))
                        i = term_idx + 1
                    elif term == ";":
                        i = term_idx + 1
                    else:
                        i = len(tokens)
                    continue
                if not stack and _is_ident_token(tok):
                    top_level_unrecognized = True
                i += 1
                continue
            kind = tokens[j].text
            kind_idx = j
        if kind == "use":
            if not stack:
                top_level_kinds.append("use")
            k = kind_idx + 1
            while k < len(tokens) and tokens[k].text != ";":
                k += 1
            i = k + 1 if k < len(tokens) else k
            continue
        name = None
        after_kind = kind_idx + 1
        if kind in ("fn", "const", "static", "struct", "enum", "type",
                    "trait", "mod", "union", "ghost", "macro", "macro_rules"):
            if after_kind < len(tokens) and (tokens[after_kind].text[0].isalpha() or tokens[after_kind].text[0] == "_"):
                name = tokens[after_kind].text
        is_top = not stack
        is_special_fn = bool(modifiers) and kind == "fn"
        if is_top:
            top_level_kinds.append("special_fn" if is_special_fn else kind)
        is_impl_method = bool(stack) and stack[-1][0] == "impl" and kind == "fn" and not modifiers
        counted = (is_top and kind in LISTED_TOP and not is_special_fn) or is_impl_method
        definition = None
        if counted:
            definition = Definition(name, kind, tokens[i].line)
            definitions.append(definition)
        elif name is not None and kind not in ("impl", "extern"):
            unrecognized.add(name)
        if kind == "fn" and name is not None:
            # Clause-aware extent: skip clause braces whole, so the
            # body brace (not a clause brace) opens the frame.
            name_idx = after_kind
            term, term_idx, has_between = _scan_fn(tokens, name_idx)
            if definition is not None:
                definition.has_between = has_between
            if term == "{":
                if definition is not None:
                    definition.opening_brace_line = tokens[term_idx].line
                stack.append(("fn" if is_special_fn else kind, definition))
                i = term_idx + 1
            elif term == ";":
                if definition is not None:
                    definition.end_line = tokens[term_idx].line
                i = term_idx + 1
            else:
                break
            continue
        # Extent: first '{' or ';' at parenthesis/bracket depth zero.
        k = after_kind + (1 if name is not None else 0)
        depth_paren = 0
        depth_bracket = 0
        found = None
        while k < len(tokens):
            t = tokens[k].text
            if t == "(":
                depth_paren += 1
            elif t == ")":
                if depth_paren > 0:
                    depth_paren -= 1
            elif t == "[":
                depth_bracket += 1
            elif t == "]":
                if depth_bracket > 0:
                    depth_bracket -= 1
            elif t == "{" and depth_paren == 0 and depth_bracket == 0:
                found = "{"
                break
            elif t == ";" and depth_paren == 0 and depth_bracket == 0:
                found = ";"
                break
            k += 1
        if found == "{":
            if definition is not None:
                definition.opening_brace_line = tokens[k].line
            stack.append(("fn" if is_special_fn else kind, definition))
            i = k + 1
        elif found == ";":
            if definition is not None:
                definition.end_line = tokens[k].line
            i = k + 1
        else:
            break
    for definition in definitions:
        if definition.end_line is None:
            definition.end_line = definition.start_line
    guard_ok = (not top_level_unrecognized
                and all(k in LISTED_TOP or k in ("impl", "use") for k in top_level_kinds))
    return definitions, unrecognized, top_level_kinds, guard_ok


def fingerprint_of(raw_lines, definition):
    end = definition.end_line
    while end > definition.start_line and not raw_lines[end].strip():
        end -= 1
    region = "\n".join(raw_lines[definition.start_line:end + 1])
    return hashlib.sha256(region.encode("utf-8")).hexdigest()


def _header_upto_brace(view_lines, definition):
    if definition.opening_brace_line is None:
        return ""
    header = "\n".join(view_lines[definition.start_line:definition.opening_brace_line + 1])
    brace = header.find("{")
    if brace != -1:
        header = header[:brace]
    return header


def _header_arrow_count(view_lines, definition):
    return _header_upto_brace(view_lines, definition).count("->")


def declared_return_type(view_lines, definition):
    """Return the declared return type text, or None if the header has no '->'."""
    if definition.opening_brace_line is None:
        return None
    header = "\n".join(view_lines[definition.start_line:definition.opening_brace_line + 1])
    pos = header.find("->")
    if pos == -1:
        return None
    rest = header[pos + 2:]
    brace = rest.find("{")
    if brace != -1:
        rest = rest[:brace]
    return rest.strip()


def _normalise_type(text):
    return re.sub(r"\s+", "", text)


# ------------------------------------------------------------------
# Assertion templates
# ------------------------------------------------------------------

_TEMPLATES = [
    (re.compile(r"^the symbol `([^`]+)` is defined in (\S+)$"), "M1", "presence"),
    (re.compile(r"^the symbol `([^`]+)` is not defined in (\S+)$"), "M1", "absence"),
    (re.compile(r"^the function `([^`]+)` has return type `([^`]+)`$"), "M3", None),
    (re.compile(r"^the branch `else` in fn `([^`]+)` is present$"), "M2", "presence"),
    (re.compile(r"^the branch `else` in fn `([^`]+)` is not present$"), "M2", "absence"),
]


def match_template(assertion):
    """Return (check, polarity, symbol, extra) or None.

    extra is the file for M1, the claimed type for M3, else None.
    """
    for pattern, check, polarity in _TEMPLATES:
        m = pattern.match(assertion)
        if m:
            if check == "M1":
                return (check, polarity, m.group(1), m.group(2))
            if check == "M3":
                return (check, polarity, m.group(1), m.group(2))
            return (check, polarity, m.group(1), None)
    return None


def _is_existence_form(assertion):
    if not re.match(r"^the symbol `[^`]+` ", assertion):
        return False
    return bool(re.search(
        r"\bdoes not exist\b|\bexists\b|\bexist\b|\bnowhere\b|"
        r"\banywhere\b|\bin the repository\b|\bin this repository\b",
        assertion,
    ))


# ------------------------------------------------------------------
# Result helpers
# ------------------------------------------------------------------

def _refused(reason):
    return {"outcome": "refused", "reason": reason, "scope": None,
            "fact": None, "facts": [], "citations": [],
            "fingerprint_mismatch": None, "current_fingerprint": None}


_MALFORMED_DETAILS = {
    "not-an-object": "the claim is not a JSON object",
    "target-missing": "target is missing or is not a string",
    "target-not-repo-relative": (
        "target is not repo-root-relative "
        "(absolute, contains '..', or uses backslashes)"),
    "assertion-missing": "assertion is missing or empty",
    "assertion-incomplete": "assertion is incomplete",
    "assertion-file-mismatch": (
        "the file named in the assertion does not match target"),
    "symbol-field-mismatch": (
        "the symbol field does not match the symbol in the assertion"),
}


def _malformed(rule=None):
    return {"outcome": "malformed", "reason": None, "scope": None,
            "fact": None, "facts": [], "citations": [],
            "fingerprint_mismatch": None, "current_fingerprint": None,
            "malformed_rule": rule}


def _finish_settled(target, commit, fact, facts, citations, fingerprint, claim):
    """Attach the fingerprint-mismatch note (G10) where a region exists."""
    result = {
        "outcome": "settled",
        "reason": None,
        "scope": {"target": target, "commit": commit},
        "fact": fact,
        "facts": list(facts),
        "citations": citations,
        "fingerprint_mismatch": None,
        "current_fingerprint": fingerprint,
    }
    supplied = claim.get("fingerprint") if isinstance(claim, dict) else None
    if supplied and fingerprint:
        if supplied != fingerprint:
            result["fingerprint_mismatch"] = True
            result["facts"] = list(facts) + [
                "supplied fingerprint does not match; current fingerprint is "
                + fingerprint + "."
            ]
        else:
            result["fingerprint_mismatch"] = False
    return result


# ------------------------------------------------------------------
# The check
# ------------------------------------------------------------------

def check_claim(claim, fetch=fetch_file):
    if not isinstance(claim, dict):
        return _malformed("not-an-object")
    target = claim.get("target")
    commit = claim.get("commit")
    symbol_field = claim.get("symbol")
    assertion = claim.get("assertion")

    # --- malformed (first in precedence) ---
    if not isinstance(target, str) or not target:
        return _malformed("target-missing")
    if (target.startswith("/") or target.startswith("\\")
            or re.match(r"^[A-Za-z]:", target) or "\\" in target
            or any(part == ".." for part in target.split("/"))):
        return _malformed("target-not-repo-relative")
    if not isinstance(assertion, str) or not assertion.strip():
        return _malformed("assertion-missing")
    if re.match(r"^(the symbol|the function|the branch)\s*$", assertion.strip()):
        return _malformed("assertion-incomplete")
    template = match_template(assertion)
    if template is not None:
        check, _polarity, template_symbol, extra = template
        if check == "M1" and extra != target:
            return _malformed("assertion-file-mismatch")
        if symbol_field is not None and symbol_field != template_symbol:
            return _malformed("symbol-field-mismatch")
    else:
        # Existence-form claims ("the symbol `S` does not exist", ...)
        # name their symbol in the assertion too; a differing separate
        # `symbol` field is malformed for them as well.
        m_sym = re.match(r"^the symbol `([^`]+)`", assertion.strip())
        if (m_sym and symbol_field is not None
                and symbol_field != m_sym.group(1)):
            return _malformed("symbol-field-mismatch")

    # --- R-SCOPE ---
    if claim.get("repo", "oracle") != "oracle":
        return _refused("R-SCOPE")
    if not isinstance(commit, str) or not commit:
        return _refused("R-SCOPE")
    if not _commit_is_fetchable(commit) or not _target_is_fetchable(target):
        # A commit that leaves the one repository ('..', whitespace,
        # control characters, URL delimiters) or a target that cannot
        # be fetched exactly as named ('?', '#', whitespace, control
        # characters) is an unavailable scope, for fixtures too.
        return _refused("R-SCOPE")
    text = fetch(target, commit)
    if text is None:
        return _refused("R-SCOPE")

    # --- R-BARELINE ---
    if re.search(r"\bline\s+\d+\b", assertion, re.IGNORECASE):
        return _refused("R-BARELINE")

    # --- R-ABSENCE (by wording, before template matching) ---
    if template is None and _is_existence_form(assertion):
        return _refused("R-ABSENCE")

    # --- no template: refused, not guessed ---
    if template is None:
        return _refused("R-NONCHECK")

    check, polarity, symbol, extra = template
    raw_lines = text.splitlines()
    view = code_view(text)
    view_lines = view.splitlines()
    definitions, unrecognized, _kinds, guard_ok = parse_definitions(raw_lines, view_lines)

    if check == "M1":
        found = [d for d in definitions if d.name == symbol]
        if len(found) > 1:
            return _refused("R-AMBIGUOUS")
        if symbol in unrecognized:
            return _refused("R-NONCHECK")
        if found:
            fact = polarity == "presence"
            facts = [f"`{symbol}` is defined in {target} at {commit}."]
            if found[0].has_between:
                # A clause fn is still a definition, but this version
                # gives no fingerprint for it.
                return _finish_settled(
                    target, commit, fact, facts,
                    [{"symbol": symbol, "fingerprint": None,
                      "note": "no fingerprint in this version"}], None, claim)
            fp = fingerprint_of(raw_lines, found[0])
            return _finish_settled(
                target, commit, fact, facts,
                [{"symbol": symbol, "fingerprint": fp}], fp, claim)
        if not guard_ok:
            return _refused("R-NONCHECK")
        fact = polarity == "absence"
        facts = [f"`{symbol}` is not defined in {target} at {commit}."]
        return _finish_settled(
            target, commit, fact, facts,
            [{"scope": f"{target}@{commit}", "note": "not defined there"}],
            None, claim)

    if check == "M2":
        found = [d for d in definitions if d.name == symbol]
        if len(found) > 1:
            return _refused("R-AMBIGUOUS")
        if len(found) != 1 or found[0].kind != "fn":
            return _refused("R-NONCHECK")
        if found[0].has_between:
            return _refused("R-NONCHECK")
        region_view = "\n".join(view_lines[found[0].start_line:found[0].end_line + 1])
        present = bool(re.search(r"(?<![A-Za-z0-9_])else(?![A-Za-z0-9_])", region_view))
        fact = present if polarity == "presence" else not present
        if present:
            facts = [f"`else` is present in fn `{symbol}`."]
        else:
            facts = [f"`else` is not present in fn `{symbol}`."]
        fp = fingerprint_of(raw_lines, found[0])
        return _finish_settled(
            target, commit, fact, facts,
            [{"symbol": symbol, "fingerprint": fp}], fp, claim)

    if check == "M3":
        found = [d for d in definitions if d.name == symbol]
        if len(found) > 1:
            return _refused("R-AMBIGUOUS")
        if len(found) != 1 or found[0].kind != "fn":
            return _refused("R-NONCHECK")
        if found[0].has_between:
            return _refused("R-NONCHECK")
        if _header_arrow_count(view_lines, found[0]) > 1:
            return _refused("R-NONCHECK")
        declared = declared_return_type(view_lines, found[0])
        claimed = extra
        fact = bool(declared is not None
                    and _normalise_type(declared) == _normalise_type(claimed))
        if declared is None:
            facts = [f"no return type declared for `{symbol}`."]
        else:
            facts = [f"declared return type of `{symbol}` is `{declared}`."]
        fp = fingerprint_of(raw_lines, found[0])
        return _finish_settled(
            target, commit, fact, facts,
            [{"symbol": symbol, "fingerprint": fp}], fp, claim)

    return _refused("R-NONCHECK")


# ------------------------------------------------------------------
# Harness: run claims.jsonl and compare with expectations
# ------------------------------------------------------------------

def _evaluate(claim, result):
    expect = claim.get("expect", {})
    if result["outcome"] != expect.get("kind"):
        return f"outcome {result['outcome']!r}, expected {expect.get('kind')!r}"
    if expect.get("kind") == "refused" and result.get("reason") != expect.get("reason"):
        return f"reason {result.get('reason')!r}, expected {expect.get('reason')!r}"
    if expect.get("kind") == "settled":
        if result.get("fact") != expect.get("fact"):
            return f"fact {result.get('fact')!r}, expected {expect.get('fact')!r}"
        if result.get("scope") != {"target": claim.get("target"), "commit": claim.get("commit")}:
            return f"scope {result.get('scope')!r} does not match claim"
        if "expect_note" in expect:
            if result.get("fingerprint_mismatch") != expect["expect_note"]:
                return (f"fingerprint_mismatch {result.get('fingerprint_mismatch')!r}, "
                        f"expected {expect['expect_note']!r}")
        states = expect.get("states")
        if states:
            joined = " ".join(result.get("facts", []))
            for frag in states:
                if frag not in joined:
                    return f"facts do not state {frag!r}: {result.get('facts')!r}"
    return None


# ------------------------------------------------------------------
# Front end: ask mode (human blocks / --json) and --test harness
# ------------------------------------------------------------------

_NONCHECK_SENTENCE = "cannot check, a human has to run this."

_REFUSAL_DESCRIPTIONS = {
    "R-SCOPE": ("the scope (target file + commit) is missing or "
                "cannot be fetched"),
    "R-BARELINE": "the claim cites a bare line number",
    "R-ABSENCE": "the claim asks about existence without a scope",
    "R-AMBIGUOUS": "the symbol matches more than one definition",
}


def _usage():
    print("usage: python claim_checker.py claims.jsonl [--json]",
          file=sys.stderr)
    print("       python claim_checker.py --test claims.jsonl",
          file=sys.stderr)


def _load_claims(path):
    """Return [(line_number, claim), ...], or None on a bad call.

    Blank lines are skipped.  A None return means an unreadable file
    or a line that is not JSON: the caller exits with code 2 and no
    answers are printed.
    """
    try:
        # utf-8-sig: a UTF-8 BOM (e.g. PowerShell Out-File -Encoding
        # utf8) is stripped, not an error; a file without one reads
        # exactly as before.  Other encodings still fail cleanly.
        text = Path(path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        print(f"cannot read {path}: {exc}", file=sys.stderr)
        return None
    loaded = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            loaded.append((line_no, json.loads(line)))
        except json.JSONDecodeError as exc:
            print(f"{path}:{line_no}: not JSON: {exc}", file=sys.stderr)
            return None
    return loaded


def _format_citation(citation):
    if isinstance(citation, dict):
        if citation.get("fingerprint"):
            return f"{citation.get('symbol')} #{citation['fingerprint']}"
        if "symbol" in citation:
            return f"{citation['symbol']} (no fingerprint in this version)"
        if "scope" in citation and "note" in citation:
            return f"{citation['scope']}: {citation['note']}"
        return " ".join(str(v) for v in citation.values())
    return str(citation)


def _render_human(cid, result):
    outcome = result.get("outcome")
    lines = [f"{cid} {outcome}"]
    if outcome == "settled":
        scope = result.get("scope") or {}
        if scope:
            lines.append(f"    scope: {scope.get('target')} @ {scope.get('commit')}")
        lines.append(f"    fact: {'yes' if result.get('fact') else 'no'}")
        lines.append("    facts:")
        for fact in result.get("facts", []):
            lines.append(f"        {fact}")
        lines.append("    citations:")
        for citation in result.get("citations", []):
            lines.append(f"        {_format_citation(citation)}")
    elif outcome == "refused":
        reason = result.get("reason")
        if reason == "R-NONCHECK":
            lines.append("    R-NONCHECK")
            lines.append(f"    {_NONCHECK_SENTENCE}")
        elif reason in _REFUSAL_DESCRIPTIONS:
            lines.append(f"    {reason}: {_REFUSAL_DESCRIPTIONS[reason]}")
        elif reason:
            lines.append(f"    {reason}")
    elif outcome == "malformed":
        detail = _MALFORMED_DETAILS.get(
            result.get("malformed_rule"),
            "the claim does not match the required form")
        lines.append(f"    malformed: {detail}")
    return "\n".join(lines)


def _run_test(path):
    loaded = _load_claims(path)
    if loaded is None:
        return 2
    failures = 0
    for line_no, claim in loaded:
        if not isinstance(claim, dict):
            failures += 1
            print(f"FAIL {line_no}: claim is not a JSON object")
            continue
        try:
            result = check_claim(claim)
        except Exception as exc:  # show, do not hide, a crash
            failures += 1
            print(f"FAIL {claim.get('id')}: raised {type(exc).__name__}: {exc}")
            continue
        problem = _evaluate(claim, result)
        if problem:
            failures += 1
            print(f"FAIL {claim.get('id')}: {problem} (why: {claim.get('why', '')})")
        else:
            print(f"PASS {claim.get('id')}")
    total = len(loaded)
    print(f"{total - failures}/{total} passed")
    return 1 if failures else 0


def main(argv):
    args = list(argv[1:])
    if not args:
        _usage()
        return 2
    if args[0] == "--test":
        if len(args) != 2:
            _usage()
            return 2
        return _run_test(args[1])
    json_flag = False
    positional = []
    for arg in args:
        if arg == "--json":
            json_flag = True
        elif arg.startswith("-"):
            _usage()
            return 2
        else:
            positional.append(arg)
    if len(positional) != 1:
        _usage()
        return 2
    loaded = _load_claims(positional[0])
    if loaded is None:
        return 2
    for line_no, claim in loaded:
        cid = (claim.get("id") if isinstance(claim, dict)
               and claim.get("id") is not None else line_no)
        result = check_claim(claim)
        if json_flag:
            print(json.dumps({**result, "id": cid}))
        else:
            print(_render_human(cid, result))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
