"""
validator.py — Pure Python, no Django imports.

Takes a list of normalised row dicts (from parser.py) and applies the
Employee Identity Rules to produce:

  - accepted: list[dict]  — rows that passed all identity checks.
                            These become the input to hierarchy.py.
  - errors:   list[dict]  — one dict per invalid row, each with:
                              'row_num' (int)   — 1-indexed source row number
                              'message' (str)   — human-readable description.
                                                  The 'row N:' prefix is
                                                  intentionally omitted here
                                                  because row_num is already
                                                  a separate key and is
                                                  rendered independently in
                                                  the template.

Employee Identity Rules:
  1. 'employee_id' must be non-empty after trimming.
  2. 'email' must be non-empty after trimming.
  3. 'employee_id' must be unique across the file (case-sensitive comparison).
  4. 'email' must be unique across the file (already lowercased by parser).
  5. If a value is duplicated, EVERY row sharing that value is invalid
     (not just the second occurrence).

Invalid rows do not participate in manager lookups or hierarchy analysis.
"""

from typing import List, Tuple
from collections import defaultdict


def validate_rows(rows: List[dict]) -> Tuple[List[dict], List[dict]]:
    """
    Apply Employee Identity Rules to normalised rows.

    Args:
        rows: Normalised row dicts from parse_upload(), each with '_row_num'.

    Returns:
        A tuple (accepted, errors) where:
          - accepted: rows that passed all identity checks.
          - errors:   list of {'row_num': int, 'message': str} dicts.
    """
    errors: List[dict] = []
    invalid_row_nums: set = set()  # row_nums definitely excluded

    # --- Pass 1: detect missing required fields ----------------------------
    for row in rows:
        row_num = row['_row_num']
        if not row.get('employee_id'):
            errors.append({
                'row_num': row_num,
                'message': "missing required field 'employee_id'",
            })
            invalid_row_nums.add(row_num)
        if not row.get('email'):
            errors.append({
                'row_num': row_num,
                'message': "missing required field 'email'",
            })
            invalid_row_nums.add(row_num)

    # --- Pass 2: detect duplicate employee_id --------------------------------
    # Include all rows (even already-invalid ones) so duplicates among them
    # are still caught and reported.
    id_to_all_rows: dict = defaultdict(list)
    for row in rows:
        eid = row.get('employee_id')
        if eid:  # non-empty
            id_to_all_rows[eid].append(row)

    for eid, group in id_to_all_rows.items():
        if len(group) > 1:
            for row in group:
                row_num = row['_row_num']
                if row_num not in invalid_row_nums:
                    errors.append({
                        'row_num': row_num,
                        'message': (
                            f"duplicate employee_id '{eid}' "
                            f"(shared with row(s) "
                            f"{', '.join(str(r['_row_num']) for r in group if r['_row_num'] != row_num)})"
                        ),
                    })
                    invalid_row_nums.add(row_num)

    # --- Pass 3: detect duplicate email ---------------------------------------
    email_to_all_rows: dict = defaultdict(list)
    for row in rows:
        eml = row.get('email')
        if eml:  # non-empty
            email_to_all_rows[eml].append(row)

    for eml, group in email_to_all_rows.items():
        if len(group) > 1:
            for row in group:
                row_num = row['_row_num']
                if row_num not in invalid_row_nums:
                    errors.append({
                        'row_num': row_num,
                        'message': (
                            f"duplicate email '{eml}' "
                            f"(shared with row(s) "
                            f"{', '.join(str(r['_row_num']) for r in group if r['_row_num'] != row_num)})"
                        ),
                    })
                    invalid_row_nums.add(row_num)

    # --- Build accepted list -------------------------------------------------
    accepted = [row for row in rows if row['_row_num'] not in invalid_row_nums]

    # Sort errors by row_num for consistent, readable output.
    errors.sort(key=lambda e: e['row_num'])

    return accepted, errors
