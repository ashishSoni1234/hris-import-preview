"""
tests/test_core.py

Unit tests for parser.py, validator.py, and hierarchy.py.

ALL tests use small, synthetic in-memory CSV strings — no external files.
All tests call the pure-Python functions directly (no Django test client,
no URL routing, no request/response objects).

Test coverage (required minimum):
  1. Duplicate employee_id    → ALL rows sharing it are invalid and excluded.
  2. Duplicate email          → ALL rows sharing it are invalid and excluded.
  3. Manager conflict         → manager_id and manager_email resolve to different people.
  4. Manager not found        → dangling manager_id or manager_email.
  5. Self-management          → manager reference resolves to the employee themselves.
  6. Root detection           → both manager fields blank → root.
  7. Reporting cycle ≥3       → cycle members identified; downstream reporter NOT marked.

Additional tests covering other specification requirements are also included.
"""

import io
import textwrap
import pytest

from preview.parser import parse_upload, ParseError
from preview.validator import validate_rows
from preview.hierarchy import build_hierarchy


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_file(csv_text: str) -> io.BytesIO:
    """
    Wrap a CSV string as a binary BytesIO (simulates an uploaded file).
    Strips leading blank lines from the triple-quoted string so indentation
    doesn't create spurious blank header rows.
    """
    cleaned = textwrap.dedent(csv_text).strip()
    return io.BytesIO(cleaned.encode('utf-8'))


HEADER = "employee_id,employee_name,email,manager_id,manager_email,department"


def _pipeline(csv_text: str):
    """
    Run the full parse → validate → hierarchy pipeline on a CSV string.

    Returns:
        (rows, accepted, identity_errors, hierarchy_result)
    """
    f = _make_file(csv_text)
    rows = parse_upload(f)
    accepted, identity_errors = validate_rows(rows)
    h = build_hierarchy(accepted)
    return rows, accepted, identity_errors, h


# ---------------------------------------------------------------------------
# Test 1: Duplicate employee_id — ALL sharing rows are invalid
# ---------------------------------------------------------------------------

class TestDuplicateEmployeeId:
    def test_all_rows_sharing_duplicate_id_are_invalid(self):
        csv_text = f"""\
{HEADER}
DIV-001,Alice,alice@example.com,,,Engineering
DIV-001,Bob,bob@example.com,,,Engineering
DIV-002,Carol,carol@example.com,,,Engineering
"""
        rows, accepted, errors, _ = _pipeline(csv_text)

        accepted_ids = {r['employee_id'] for r in accepted}

        # DIV-001 appears twice → both Alice and Bob must be excluded.
        assert 'DIV-001' not in accepted_ids, \
            "DIV-001 (duplicate) should be excluded from accepted"
        assert 'DIV-002' in accepted_ids, \
            "DIV-002 (unique) should remain accepted"
        assert len(accepted) == 1

        # There must be at least 2 errors, one per duplicate row.
        dup_errors = [e for e in errors if 'duplicate employee_id' in e['message']]
        assert len(dup_errors) >= 2, \
            "Expected one error per row sharing the duplicate employee_id"

    def test_three_rows_sharing_same_id_all_invalid(self):
        csv_text = f"""\
{HEADER}
DIV-X,Alice,a@x.com,,,Eng
DIV-X,Bob,b@x.com,,,Eng
DIV-X,Carol,c@x.com,,,Eng
DIV-Y,Dave,d@x.com,,,Eng
"""
        rows, accepted, errors, _ = _pipeline(csv_text)
        accepted_ids = {r['employee_id'] for r in accepted}
        assert 'DIV-X' not in accepted_ids
        assert 'DIV-Y' in accepted_ids
        assert len(accepted) == 1
        dup_errors = [e for e in errors if 'duplicate employee_id' in e['message']]
        assert len(dup_errors) == 3


# ---------------------------------------------------------------------------
# Test 2: Duplicate email — ALL sharing rows are invalid
# ---------------------------------------------------------------------------

class TestDuplicateEmail:
    def test_all_rows_sharing_duplicate_email_are_invalid(self):
        csv_text = f"""\
{HEADER}
DIV-001,Alice,shared@example.com,,,Engineering
DIV-002,Bob,shared@example.com,,,Engineering
DIV-003,Carol,carol@example.com,,,Engineering
"""
        rows, accepted, errors, _ = _pipeline(csv_text)

        accepted_ids = {r['employee_id'] for r in accepted}
        assert 'DIV-001' not in accepted_ids, "Alice (dup email) should be excluded"
        assert 'DIV-002' not in accepted_ids, "Bob (dup email) should be excluded"
        assert 'DIV-003' in accepted_ids, "Carol (unique email) should be accepted"

        dup_errors = [e for e in errors if 'duplicate email' in e['message']]
        assert len(dup_errors) >= 2

    def test_email_duplicate_comparison_is_case_insensitive(self):
        """
        Parser lowercases emails, so ALICE@X.COM and alice@x.com are the same.
        """
        csv_text = f"""\
{HEADER}
DIV-001,Alice,ALICE@X.COM,,,Eng
DIV-002,Bob,alice@x.com,,,Eng
"""
        rows, accepted, errors, _ = _pipeline(csv_text)
        # Both should be excluded because after lowercasing they share an email.
        assert len(accepted) == 0
        dup_errors = [e for e in errors if 'duplicate email' in e['message']]
        assert len(dup_errors) == 2


# ---------------------------------------------------------------------------
# Test 3: Manager conflict — manager_id and manager_email resolve to different people
# ---------------------------------------------------------------------------

class TestManagerConflict:
    def test_conflict_produces_manager_error(self):
        csv_text = f"""\
{HEADER}
DIV-MGR1,Manager One,mgr1@example.com,,,Eng
DIV-MGR2,Manager Two,mgr2@example.com,,,Eng
DIV-EMP,Employee,emp@example.com,DIV-MGR1,mgr2@example.com,Eng
"""
        rows, accepted, identity_errors, h = _pipeline(csv_text)

        # All 3 rows should be accepted (manager conflict doesn't invalidate identity).
        assert len(accepted) == 3

        # The conflict must produce a manager error on the employee's row.
        conflict_errors = [
            e for e in h.manager_errors
            if 'conflict' in e['message'].lower()
        ]
        assert len(conflict_errors) == 1, \
            "Expected exactly one conflict error"
        assert conflict_errors[0]['employee_id'] == 'DIV-EMP'

    def test_conflict_employee_is_not_a_root_and_has_no_hierarchy_edge(self):
        csv_text = f"""\
{HEADER}
DIV-MGR1,Manager One,mgr1@example.com,,,Eng
DIV-MGR2,Manager Two,mgr2@example.com,,,Eng
DIV-EMP,Employee,emp@example.com,DIV-MGR1,mgr2@example.com,Eng
"""
        _, accepted, _, h = _pipeline(csv_text)

        # Employee is NOT a root.
        root_ids = {e['employee_id'] for e in h.roots}
        assert 'DIV-EMP' not in root_ids, \
            "Conflict employee should NOT be a root"

        # Employee's row does NOT contribute a reporting edge.
        assert h.manager_report_counts.get('DIV-MGR1', 0) == 0
        assert h.manager_report_counts.get('DIV-MGR2', 0) == 0


# ---------------------------------------------------------------------------
# Test 4: Manager not found — dangling manager_id or manager_email
# ---------------------------------------------------------------------------

class TestManagerNotFound:
    def test_dangling_manager_id(self):
        csv_text = f"""\
{HEADER}
DIV-001,Alice,alice@example.com,,,Eng
DIV-002,Bob,bob@example.com,DIV-999,,Eng
"""
        _, accepted, identity_errors, h = _pipeline(csv_text)

        # Both rows accepted at identity level.
        assert len(accepted) == 2

        # Bob has a manager error.
        not_found = [e for e in h.manager_errors if 'not found' in e['message'].lower()
                     or 'does not match' in e['message'].lower()]
        assert any(e['employee_id'] == 'DIV-002' for e in not_found), \
            "Bob should have a manager-not-found error"

    def test_dangling_manager_email(self):
        csv_text = f"""\
{HEADER}
DIV-001,Alice,alice@example.com,,,Eng
DIV-002,Bob,bob@example.com,,nobody@example.com,Eng
"""
        _, accepted, _, h = _pipeline(csv_text)
        assert len(accepted) == 2

        not_found = [e for e in h.manager_errors if 'DIV-002' == e['employee_id']]
        assert len(not_found) == 1

    def test_not_found_employee_is_not_a_root(self):
        """
        An employee with a dangling manager reference must not be classified as
        a root — they occupy the 'manager_error' state.
        """
        csv_text = f"""\
{HEADER}
DIV-001,Alice,alice@example.com,DIV-999,,Eng
"""
        _, _, _, h = _pipeline(csv_text)
        root_ids = {e['employee_id'] for e in h.roots}
        assert 'DIV-001' not in root_ids, \
            "Employee with manager_error must NOT be counted as a root"


# ---------------------------------------------------------------------------
# Test 5: Self-management
# ---------------------------------------------------------------------------

class TestSelfManagement:
    def test_self_management_via_manager_id(self):
        csv_text = f"""\
{HEADER}
DIV-001,Alice,alice@example.com,DIV-001,,Eng
"""
        _, accepted, _, h = _pipeline(csv_text)
        assert len(accepted) == 1  # still accepted at identity level

        self_mgmt_errors = [
            e for e in h.manager_errors
            if 'self' in e['message'].lower()
        ]
        assert len(self_mgmt_errors) == 1
        assert self_mgmt_errors[0]['employee_id'] == 'DIV-001'

    def test_self_management_via_manager_email(self):
        csv_text = f"""\
{HEADER}
DIV-001,Alice,alice@example.com,,alice@example.com,Eng
"""
        _, accepted, _, h = _pipeline(csv_text)
        assert len(accepted) == 1

        self_mgmt_errors = [
            e for e in h.manager_errors
            if 'self' in e['message'].lower()
        ]
        assert len(self_mgmt_errors) == 1

    def test_self_management_not_a_root(self):
        csv_text = f"""\
{HEADER}
DIV-001,Alice,alice@example.com,DIV-001,,Eng
"""
        _, _, _, h = _pipeline(csv_text)
        root_ids = {e['employee_id'] for e in h.roots}
        assert 'DIV-001' not in root_ids

    def test_self_management_no_hierarchy_edge(self):
        csv_text = f"""\
{HEADER}
DIV-001,Alice,alice@example.com,DIV-001,,Eng
"""
        _, _, _, h = _pipeline(csv_text)
        # Alice should not appear as a manager of anyone (including herself).
        assert h.manager_report_counts.get('DIV-001', 0) == 0


# ---------------------------------------------------------------------------
# Test 6: Root detection
# ---------------------------------------------------------------------------

class TestRootDetection:
    def test_both_fields_blank_is_root(self):
        csv_text = f"""\
{HEADER}
DIV-001,Alice,alice@example.com,,,Eng
"""
        _, accepted, _, h = _pipeline(csv_text)
        root_ids = {e['employee_id'] for e in h.roots}
        assert 'DIV-001' in root_ids

    def test_multiple_roots(self):
        csv_text = f"""\
{HEADER}
DIV-001,Alice,alice@example.com,,,Eng
DIV-002,Bob,bob@example.com,,,Eng
DIV-003,Carol,carol@example.com,DIV-001,,Eng
"""
        _, accepted, _, h = _pipeline(csv_text)
        root_ids = {e['employee_id'] for e in h.roots}
        assert 'DIV-001' in root_ids
        assert 'DIV-002' in root_ids
        assert 'DIV-003' not in root_ids

    def test_root_not_counted_as_manager_error(self):
        csv_text = f"""\
{HEADER}
DIV-001,Alice,alice@example.com,,,Eng
"""
        _, _, _, h = _pipeline(csv_text)
        assert len(h.manager_errors) == 0

    def test_root_has_no_direct_report_count_entry_unless_it_has_reports(self):
        csv_text = f"""\
{HEADER}
DIV-001,Alice,alice@example.com,,,Eng
"""
        _, _, _, h = _pipeline(csv_text)
        # Alice is a root with no reports; she should not appear in the map.
        assert 'DIV-001' not in h.manager_report_counts


# ---------------------------------------------------------------------------
# Test 7: Reporting cycle ≥3 employees; downstream reporter is NOT cyclic
# ---------------------------------------------------------------------------

class TestReportingCycle:
    """
    Cycle: A → B → C → A  (3-employee loop)
    Downstream reporter: D → A  (reports INTO the cycle but is NOT part of it)
    """

    def _cycle_setup(self):
        csv_text = f"""\
{HEADER}
DIV-A,Alpha,alpha@example.com,DIV-C,,Eng
DIV-B,Beta,beta@example.com,DIV-A,,Eng
DIV-C,Gamma,gamma@example.com,DIV-B,,Eng
DIV-D,Delta,delta@example.com,DIV-A,,Eng
"""
        # A's manager = C, B's manager = A, C's manager = B → cycle A-B-C
        # D's manager = A → D reports INTO the cycle but is not in it.
        return _pipeline(csv_text)

    def test_all_four_accepted(self):
        _, accepted, errors, _ = self._cycle_setup()
        assert len(accepted) == 4
        assert errors == []

    def test_cycle_members_are_identified(self):
        _, _, _, h = self._cycle_setup()
        cycle = h.cycle_members
        assert 'DIV-A' in cycle, "Alpha should be a cycle member"
        assert 'DIV-B' in cycle, "Beta should be a cycle member"
        assert 'DIV-C' in cycle, "Gamma should be a cycle member"

    def test_downstream_reporter_is_not_cyclic(self):
        _, _, _, h = self._cycle_setup()
        assert 'DIV-D' not in h.cycle_members, \
            "Delta reports INTO the cycle but is NOT a cycle member"

    def test_cycle_members_are_not_roots(self):
        _, _, _, h = self._cycle_setup()
        root_ids = {e['employee_id'] for e in h.roots}
        for eid in ('DIV-A', 'DIV-B', 'DIV-C'):
            assert eid not in root_ids

    def test_cycle_members_are_not_manager_errors(self):
        _, _, _, h = self._cycle_setup()
        error_ids = {e['employee_id'] for e in h.manager_errors}
        for eid in ('DIV-A', 'DIV-B', 'DIV-C'):
            assert eid not in error_ids


# ---------------------------------------------------------------------------
# Additional tests — normalization, missing fields, parser errors
# ---------------------------------------------------------------------------

class TestNormalization:
    def test_leading_trailing_whitespace_trimmed_from_employee_id(self):
        csv_text = f"""\
{HEADER}
 DIV-001 ,Alice,alice@example.com,,,Eng
"""
        rows = parse_upload(_make_file(csv_text))
        assert rows[0]['employee_id'] == 'DIV-001'

    def test_email_lowercased(self):
        csv_text = f"""\
{HEADER}
DIV-001,Alice,ALICE@EXAMPLE.COM,,,Eng
"""
        rows = parse_upload(_make_file(csv_text))
        assert rows[0]['email'] == 'alice@example.com'

    def test_manager_email_lowercased(self):
        csv_text = f"""\
{HEADER}
DIV-001,Alice,alice@example.com,,,Eng
DIV-002,Bob,bob@example.com,,ALICE@EXAMPLE.COM,Eng
"""
        rows = parse_upload(_make_file(csv_text))
        bob = next(r for r in rows if r['employee_id'] == 'DIV-002')
        assert bob['manager_email'] == 'alice@example.com'

    def test_employee_id_case_preserved(self):
        csv_text = f"""\
{HEADER}
DiV-MixED,Alice,alice@example.com,,,Eng
"""
        rows = parse_upload(_make_file(csv_text))
        assert rows[0]['employee_id'] == 'DiV-MixED'

    def test_row_numbers_are_1_indexed_data_rows(self):
        csv_text = f"""\
{HEADER}
DIV-001,Alice,alice@example.com,,,Eng
DIV-002,Bob,bob@example.com,,,Eng
"""
        rows = parse_upload(_make_file(csv_text))
        assert rows[0]['_row_num'] == 1
        assert rows[1]['_row_num'] == 2


class TestMissingRequiredFields:
    def test_missing_employee_id_produces_error(self):
        csv_text = f"""\
{HEADER}
,Alice,alice@example.com,,,Eng
DIV-002,Bob,bob@example.com,,,Eng
"""
        _, accepted, errors, _ = _pipeline(csv_text)
        assert len(accepted) == 1
        assert any("missing required field 'employee_id'" in e['message'] for e in errors)

    def test_missing_email_produces_error(self):
        csv_text = f"""\
{HEADER}
DIV-001,Alice,,,,Eng
DIV-002,Bob,bob@example.com,,,Eng
"""
        _, accepted, errors, _ = _pipeline(csv_text)
        assert len(accepted) == 1
        assert any("missing required field 'email'" in e['message'] for e in errors)


class TestParserErrors:
    def test_missing_required_header_raises_parse_error(self):
        # 'email' column is missing.
        bad_csv = "employee_id,employee_name,manager_id,manager_email,department\nDIV-001,Alice,,,Eng\n"
        with pytest.raises(ParseError) as exc_info:
            parse_upload(_make_file(bad_csv))
        assert 'email' in str(exc_info.value).lower()

    def test_empty_file_raises_parse_error(self):
        with pytest.raises(ParseError):
            parse_upload(io.BytesIO(b''))

    def test_bom_stripped_correctly(self):
        """Files saved with UTF-8 BOM should parse without error."""
        csv_text = f"{HEADER}\nDIV-001,Alice,alice@example.com,,,Eng\n"
        bom_bytes = b'\xef\xbb\xbf' + csv_text.encode('utf-8')
        rows = parse_upload(io.BytesIO(bom_bytes))
        assert rows[0]['employee_id'] == 'DIV-001'


class TestManagerResolutionByEmail:
    """Manager lookup via manager_email uses lowercased comparison."""

    def test_manager_email_uppercase_resolves_correctly(self):
        csv_text = f"""\
{HEADER}
DIV-MGR,Manager,mgr@example.com,,,Eng
DIV-EMP,Employee,emp@example.com,,MGR@EXAMPLE.COM,Eng
"""
        _, accepted, _, h = _pipeline(csv_text)
        assert len(accepted) == 2
        assert len(h.manager_errors) == 0
        # DIV-MGR should have 1 direct report.
        assert h.manager_report_counts.get('DIV-MGR') == 1


class TestBothManagerFieldsResolveToSamePerson:
    """
    When both manager_id and manager_email are supplied and they resolve to
    the SAME accepted employee, that is a successful resolution (not an error).
    """

    def test_both_fields_same_person_is_resolved(self):
        csv_text = f"""\
{HEADER}
DIV-MGR,Manager,mgr@example.com,,,Eng
DIV-EMP,Employee,emp@example.com,DIV-MGR,mgr@example.com,Eng
"""
        _, accepted, _, h = _pipeline(csv_text)
        assert len(accepted) == 2
        assert len(h.manager_errors) == 0
        assert h.manager_report_counts.get('DIV-MGR') == 1


class TestManagerErrorStateIsDistinctFromRoot:
    """
    Validate the three-state model: root | resolved | manager_error.
    Employees with a manager error must not appear in roots.
    """

    def test_all_three_states_can_coexist(self):
        csv_text = f"""\
{HEADER}
DIV-ROOT,Root,root@example.com,,,Eng
DIV-RESOLVED,Resolved,resolved@example.com,DIV-ROOT,,Eng
DIV-ERR,HasError,err@example.com,DIV-NOBODY,,Eng
"""
        _, accepted, _, h = _pipeline(csv_text)
        assert len(accepted) == 3

        root_ids = {e['employee_id'] for e in h.roots}
        assert 'DIV-ROOT' in root_ids
        assert 'DIV-RESOLVED' not in root_ids
        assert 'DIV-ERR' not in root_ids

        error_ids = {e['employee_id'] for e in h.manager_errors}
        assert 'DIV-ERR' in error_ids
        assert 'DIV-ROOT' not in error_ids
        assert 'DIV-RESOLVED' not in error_ids

        # DIV-ROOT has 1 direct report (DIV-RESOLVED).
        assert h.manager_report_counts.get('DIV-ROOT') == 1
        # DIV-ERR contributes no edge.
        assert h.manager_report_counts.get('DIV-NOBODY', 0) == 0
