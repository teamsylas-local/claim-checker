"""whole_file_check.py — standing whole-file comparison for the claim checker.

Run from the folder that holds claim_checker.py:

    python whole_file_check.py

It fetches Oracle's src/main.rt at commit ab82138 (or reads the saved copy
oracle_main_rt_ab82138.rt beside this script or in the current folder),
runs the parser in claim_checker over it, and compares every definition it
finds with GOLDEN below: (name, kind, first line, last line), 1-based, in
file order, plus the declared return type of every fn.

The golden list is pinned to that commit, so it cannot drift; it would only
change if the pinned file itself changed, which it cannot. This is the
check that found the first run's region-end bugs (a ';' inside brackets
ended three headers early); run it after every repair, before trusting any
new fixture that touches parsing.  It also catches anything that makes the
parser find a definition it should not, or miss one it should.
"""

import re
import sys
import urllib.request
from pathlib import Path

import claim_checker as cc

TARGET = "src/main.rt"
COMMIT = "ab82138"
URL = ("https://raw.githubusercontent.com/teamsylas-local/oracle/"
       + COMMIT + "/" + TARGET)

GOLDEN_DEFS = [
    ('UNIT', 'const', 6, 6),
    ('START_FOOD0', 'const', 7, 7),
    ('LIVING_COST', 'const', 8, 8),
    ('DEATH_CHECK_UNITS', 'const', 13, 13),
    ('SPLIT_THRESHOLD', 'const', 14, 14),
    ('WASTE_NUM', 'const', 15, 15),
    ('WASTE_DEN', 'const', 16, 16),
    ('SPREAD_DEN', 'const', 17, 17),
    ('DECAY_DEN', 'const', 18, 18),
    ('MOVE_DRAWS', 'const', 19, 19),
    ('PAUSE_STEPS', 'const', 20, 20),
    ('SETTLED_LAG', 'const', 21, 21),
    ('MAX_TOTAL', 'const', 28, 28),
    ('GRID_MAX', 'const', 30, 30),
    ('STEPS_MAX', 'const', 31, 31),
    ('LIMIT_MAX', 'const', 32, 32),
    ('SUN_MAX', 'const', 33, 33),
    ('PCT_MAX', 'const', 34, 34),
    ('KINDS', 'const', 36, 36),
    ('Creature', 'struct', 39, 44),
    ('Grade', 'enum', 47, 50),
    ('Expect', 'struct', 53, 60),
    ('Scene', 'struct', 63, 91),
    ('Sun', 'struct', 94, 98),
    ('SimResult', 'struct', 101, 137),
    ('Random', 'struct', 139, 141),
    ('new', 'fn', 144, 146),
    ('next', 'fn', 148, 154),
    ('below', 'fn', 157, 162),
    ('at', 'fn', 167, 169),
    ('parse_u64', 'fn', 171, 174),
    ('parse_kind', 'fn', 176, 183),
    ('parse_energy', 'fn', 185, 217),
    ('parse_start', 'fn', 219, 245),
    ('parse_add', 'fn', 247, 278),
    ('parse_start_food', 'fn', 280, 318),
    ('parse_start_food_map', 'fn', 323, 372),
    ('exact_unit', 'fn', 377, 418),
    ('is_known_expect', 'fn', 422, 433),
    ('expect_unit', 'fn', 435, 450),
    ('parse_expect', 'fn', 452, 529),
    ('load_sun', 'fn', 533, 633),
    ('load_scene', 'fn', 635, 864),
    ('neighbour_square', 'fn', 868, 878),
    ('energy_sum', 'fn', 880, 882),
    ('food_sum', 'fn', 884, 886),
    ('food_by_kind', 'fn', 888, 896),
    ('check_totals', 'fn', 903, 968),
    ('creature_scale', 'fn', 975, 979),
    ('commas', 'fn', 984, 994),
    ('biggest_change', 'fn', 997, 1020),
    ('run', 'fn', 1022, 1413),
    ('Verdict', 'enum', 1418, 1423),
    ('ExpectCheck', 'struct', 1426, 1435),
    ('range_text', 'fn', 1437, 1444),
    ('grade_text', 'fn', 1446, 1452),
    ('u64_in_range', 'fn', 1454, 1456),
    ('f64_in_range', 'fn', 1458, 1460),
    ('check_exact', 'fn', 1466, 1564),
    ('check_one', 'fn', 1566, 1903),
    ('window_around', 'fn', 1906, 1921),
    ('window_around_food_k3', 'fn', 1924, 1947),
    ('first_step_over_high', 'fn', 1950, 1957),
    ('first_step_under_low', 'fn', 1960, 1967),
    ('join_names', 'fn', 1969, 1974),
    ('render', 'fn', 1976, 2363),
    ('main', 'fn', 2367, 2446),
]

GOLDEN_RETURNS = {
    'new': 'Random',
    'next': 'u64',
    'below': 'u64',
    'at': 'String',
    'parse_u64': 'Result<u64, String>',
    'parse_kind': 'Result<u64, String>',
    'parse_energy': 'Result<u64, String>',
    'parse_start': 'Result<Vec<(u64, u64)>, String>',
    'parse_add': 'Result<(u64, u64, u64), String>',
    'parse_start_food': 'Result<[u64; 4], String>',
    'parse_start_food_map': 'Result<Vec<u64>, String>',
    'exact_unit': "Option<&'static str>",
    'is_known_expect': 'bool',
    'expect_unit': "Option<&'static str>",
    'parse_expect': 'Result<Expect, String>',
    'load_sun': 'Result<Sun, String>',
    'load_scene': 'Result<Scene, String>',
    'neighbour_square': 'u64',
    'energy_sum': 'u64',
    'food_sum': 'u64',
    'food_by_kind': '[u64; 4]',
    'check_totals': 'Result<(), String>',
    'creature_scale': "(u64, &'static str)",
    'commas': 'String',
    'biggest_change': 'Option<(f64, u64)>',
    'run': 'SimResult',
    'range_text': 'String',
    'grade_text': 'String',
    'u64_in_range': 'bool',
    'f64_in_range': 'bool',
    'check_exact': 'ExpectCheck',
    'check_one': 'ExpectCheck',
    'window_around': 'String',
    'window_around_food_k3': 'String',
    'first_step_over_high': 'Option<u64>',
    'first_step_under_low': 'Option<u64>',
    'join_names': 'String',
    'render': 'String',
    'main': None,
}


def load_source():
    try:
        with urllib.request.urlopen(URL, timeout=30) as response:
            return response.read().decode("utf-8")
    except Exception:
        here = Path(__file__).resolve().parent
        for candidate in (here / "oracle_main_rt_ab82138.rt", Path("oracle_main_rt_ab82138.rt")):
            if candidate.is_file():
                return candidate.read_text(encoding="utf-8")
        raise SystemExit("cannot fetch " + URL + " and no local copy was found")


def main():
    text = load_source()
    lines = text.splitlines()
    view_lines = cc.code_view(text).splitlines()
    defs, _unrec, _kinds, _guard = cc.parse_definitions(lines, view_lines)

    problems = []
    actual = [(d.name, d.kind, d.start_line + 1, d.end_line + 1) for d in defs]
    golden = set(tuple(g) for g in GOLDEN_DEFS)
    seen = set(actual)
    if len(actual) != len(golden):
        problems.append(f"count: golden {len(golden)}, checker {len(actual)}")
    for g in sorted(golden):
        if g not in seen:
            problems.append("golden def not found by checker: " + str(g))
    for a in sorted(seen):
        if a not in golden:
            problems.append("checker found a def not in golden: " + str(a))

    by_name = {}
    for d in defs:
        by_name.setdefault(d.name, []).append(d)
    for name, want in GOLDEN_RETURNS.items():
        found = by_name.get(name, [])
        if len(found) != 1:
            problems.append(f"return type check for {name}: {len(found)} defs, expected 1")
            continue
        got = cc.declared_return_type(view_lines, found[0])
        norm = lambda t: None if t is None else re.sub(r"\s+", "", t)
        if norm(want) != norm(got):
            problems.append(f"return type of {name}: golden {want!r}, checker {got!r}")

    if problems:
        print("FAIL whole-file check, " + str(len(problems)) + " problems:")
        for p in problems:
            print("  " + p)
        return 1
    print(f"PASS whole-file check: {len(actual)} definitions, {len(GOLDEN_RETURNS)} return types, all as golden")
    return 0


if __name__ == "__main__":
    sys.exit(main())
