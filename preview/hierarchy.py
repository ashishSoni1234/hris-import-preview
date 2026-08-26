"""
hierarchy.py — Pure Python, no Django imports.

Takes a list of accepted employee records (from validator.py) and:

  1. Resolves each employee's manager via the four Manager Cases.
  2. Assigns each employee one of three distinct statuses:
       'root'          — both manager fields blank; no manager.
       'resolved'      — manager successfully identified and confirmed unique.
       'manager_error' — manager fields present but resolution failed.
  3. Computes:
       - roots:                list[dict]  — employees with status 'root'.
       - manager_report_counts: dict[str, int]  — employee_id → direct-report count
                                 (only 'resolved' edges contribute).
       - cycle_members:        set[str]    — employee_ids that are part of a
                                 reporting cycle (NOT merely downstream of one).
       - cycle_chains:         list[list[str]] — each inner list is an ordered
                                 sequence of employee_ids forming one cycle loop
                                 (e.g. ['A','B','C'] represents A→B→C→A).
       - manager_errors:       list[dict]  — per-employee manager error details.

Manager Cases (per employee, based on manager_id / manager_email fields):
  1. Both blank                → root.
  2. Only manager_id supplied  → lookup accepted employees by exact (case-sensitive)
                                 employee_id match.
  3. Only manager_email        → lookup accepted employees by normalised (lowercase)
                                 email match.
  4. Both supplied             → must resolve to the same accepted employee.
                                 If they resolve to two different employees, that
                                 is a conflict error.

Manager Error Conditions:
  - Manager not found (dangling reference).
  - manager_id and manager_email resolve to two different employees (conflict).
  - An employee's manager reference resolves to themselves (self-management).

Critical rule: employees with a manager error are still 'accepted' employees.
They do NOT produce a hierarchy edge, are NOT roots, and are NOT in the cycle set.
They occupy the third 'manager_error' state exclusively.

Cycle Detection (O(n)):
  Walk each unvisited node up its manager chain, tracking the *current path*.
  - If we reach a node already on the current path → cycle found.
    Every node from that node onward in the current path is a cycle member.
  - If we reach a previously classified node → stop, no new cycle.
  - If we reach a root or manager_error node → stop, no cycle on this path.
  Nodes that report *into* a cycle but are not themselves in the loop are
  classified 'non_cyclic' (not marked as cycle members).
  Time complexity: O(n) total — each node is assigned a permanent classification
  after at most two visits (once during discovery, once via back-reference).
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class HierarchyResult:
    """All computed hierarchy information returned to the view."""

    # Employees with status 'root' (both manager fields blank).
    roots: List[dict] = field(default_factory=list)

    # employee_id → count of accepted employees whose manager resolved to them.
    manager_report_counts: Dict[str, int] = field(default_factory=dict)

    # employee_ids that are members of a reporting cycle (loop participants only).
    cycle_members: Set[str] = field(default_factory=set)

    # Each inner list is an ordered sequence of employee_ids forming one cycle.
    # e.g. ['DIV-A', 'DIV-B', 'DIV-C'] represents the loop A→B→C→A.
    cycle_chains: List[List[str]] = field(default_factory=list)

    # Per-employee manager resolution errors.
    # Each entry: {'row_num': int, 'employee_id': str, 'employee_name': str, 'message': str}
    manager_errors: List[dict] = field(default_factory=list)


# Internal status constants for the three-state model.
_ROOT = 'root'
_RESOLVED = 'resolved'
_MANAGER_ERROR = 'manager_error'


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def build_hierarchy(accepted: List[dict]) -> HierarchyResult:
    """
    Resolve managers and build the reporting hierarchy for accepted employees.

    Args:
        accepted: Rows that passed identity validation (from validator.py).
                  Each dict has at minimum: employee_id, email, manager_id,
                  manager_email, employee_name, _row_num.

    Returns:
        HierarchyResult populated with roots, manager_report_counts,
        cycle_members, cycle_chains, and manager_errors.
    """
    result = HierarchyResult()

    if not accepted:
        return result

    # Build lookup indexes.
    by_id: Dict[str, dict] = {emp['employee_id']: emp for emp in accepted}
    by_email: Dict[str, dict] = {emp['email']: emp for emp in accepted}

    # Per-employee resolution outcomes.
    # status[eid]     → _ROOT | _RESOLVED | _MANAGER_ERROR
    # manager_of[eid] → resolved manager employee_id (only when _RESOLVED)
    status: Dict[str, str] = {}
    manager_of: Dict[str, Optional[str]] = {}

    # --- Step 1: Resolve managers for all accepted employees ----------------
    for emp in accepted:
        eid = emp['employee_id']
        mid = emp.get('manager_id', '')
        memail = emp.get('manager_email', '')

        # Case 1: both blank → root.
        if not mid and not memail:
            status[eid] = _ROOT
            manager_of[eid] = None
            result.roots.append(emp)
            continue

        # Perform lookups for whichever fields are present.
        resolved_by_id: Optional[dict] = by_id.get(mid) if mid else None
        resolved_by_email: Optional[dict] = by_email.get(memail) if memail else None

        if mid and not memail:
            # Case 2: only manager_id supplied.
            if resolved_by_id is None:
                _record_manager_error(
                    result, emp,
                    f"manager_id '{mid}' does not match any accepted employee's "
                    "employee_id (manager not found)"
                )
                status[eid] = _MANAGER_ERROR
                manager_of[eid] = None
                continue
            if resolved_by_id['employee_id'] == eid:
                _record_manager_error(
                    result, emp,
                    f"self-management — manager_id '{mid}' resolves to the employee themselves"
                )
                status[eid] = _MANAGER_ERROR
                manager_of[eid] = None
                continue
            status[eid] = _RESOLVED
            manager_of[eid] = resolved_by_id['employee_id']
            continue

        if memail and not mid:
            # Case 3: only manager_email supplied.
            if resolved_by_email is None:
                _record_manager_error(
                    result, emp,
                    f"manager_email '{memail}' does not match any accepted employee's "
                    "email (manager not found)"
                )
                status[eid] = _MANAGER_ERROR
                manager_of[eid] = None
                continue
            if resolved_by_email['employee_id'] == eid:
                _record_manager_error(
                    result, emp,
                    f"self-management — manager_email '{memail}' resolves to the employee themselves"
                )
                status[eid] = _MANAGER_ERROR
                manager_of[eid] = None
                continue
            status[eid] = _RESOLVED
            manager_of[eid] = resolved_by_email['employee_id']
            continue

        # Case 4: both supplied.
        id_resolved_ok = resolved_by_id is not None
        email_resolved_ok = resolved_by_email is not None

        if not id_resolved_ok and not email_resolved_ok:
            _record_manager_error(
                result, emp,
                f"neither manager_id '{mid}' nor manager_email '{memail}' resolves "
                "to an accepted employee (manager not found)"
            )
            status[eid] = _MANAGER_ERROR
            manager_of[eid] = None
            continue

        if id_resolved_ok and not email_resolved_ok:
            # manager_id resolved but manager_email didn't → treat as not found.
            _record_manager_error(
                result, emp,
                f"manager_email '{memail}' does not match any accepted employee's "
                "email (manager not found)"
            )
            status[eid] = _MANAGER_ERROR
            manager_of[eid] = None
            continue

        if email_resolved_ok and not id_resolved_ok:
            # manager_email resolved but manager_id didn't → treat as not found.
            _record_manager_error(
                result, emp,
                f"manager_id '{mid}' does not match any accepted employee's "
                "employee_id (manager not found)"
            )
            status[eid] = _MANAGER_ERROR
            manager_of[eid] = None
            continue

        # Both resolved — check they agree.
        if resolved_by_id['employee_id'] != resolved_by_email['employee_id']:
            _record_manager_error(
                result, emp,
                f"conflicting manager references — manager_id '{mid}' resolves to "
                f"'{resolved_by_id['employee_id']}' ({resolved_by_id['employee_name']}), "
                f"but manager_email '{memail}' resolves to "
                f"'{resolved_by_email['employee_id']}' ({resolved_by_email['employee_name']})"
            )
            status[eid] = _MANAGER_ERROR
            manager_of[eid] = None
            continue

        # Both resolve to the same employee — check self-management.
        resolved_mgr = resolved_by_id
        if resolved_mgr['employee_id'] == eid:
            _record_manager_error(
                result, emp,
                "self-management — manager references resolve to the employee themselves"
            )
            status[eid] = _MANAGER_ERROR
            manager_of[eid] = None
            continue

        status[eid] = _RESOLVED
        manager_of[eid] = resolved_mgr['employee_id']

    # --- Step 2: Build manager_report_counts --------------------------------
    # Only 'resolved' edges count.
    for eid, mgr_eid in manager_of.items():
        if mgr_eid is not None and status.get(eid) == _RESOLVED:
            result.manager_report_counts[mgr_eid] = (
                result.manager_report_counts.get(mgr_eid, 0) + 1
            )

    # --- Step 3: Cycle detection (O(n) functional-graph walk) ----------------
    result.cycle_members, result.cycle_chains = _detect_cycles(
        accepted, status, manager_of
    )

    # Sort manager_errors by row_num for consistent output.
    result.manager_errors.sort(key=lambda e: e['row_num'])

    return result


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _record_manager_error(result: HierarchyResult, emp: dict, message: str) -> None:
    """Append a manager error entry to result.manager_errors."""
    result.manager_errors.append({
        'row_num': emp['_row_num'],
        'employee_id': emp['employee_id'],
        'employee_name': emp.get('employee_name', ''),
        'message': message,
    })


def _detect_cycles(
    accepted: List[dict],
    status: Dict[str, str],
    manager_of: Dict[str, Optional[str]],
) -> Tuple[Set[str], List[List[str]]]:
    """
    Detect employees that are members of a reporting cycle.

    Algorithm — O(n) functional-graph walk:
      For each unvisited node, walk up its manager chain, tracking the sequence
      of nodes visited during this particular walk in 'path' (list) and
      'path_set' (set for O(1) membership test).

      Termination conditions:
        a) Reached a node with status 'root' or 'manager_error' → no cycle on
           this path; classify all path nodes as non-cyclic.
        b) Reached a node already permanently classified (from a prior walk) →
           all path nodes are also non-cyclic (they lead *into* a known-safe or
           known-cycle node but are not themselves in the loop).
        c) Reached a node already on the CURRENT path → cycle found.
           Every node from that node up to the current tail is in the cycle loop.
           Nodes before that point in the current path lead *into* the cycle but
           are not cycle members.

      Permanent states tracked in 'visited':
        'non_cyclic'  — classified; definitely not in a cycle loop.
        'cyclic'      — classified; confirmed cycle member.

    Returns:
        A tuple (cycle_members, cycle_chains) where:
          - cycle_members: Set of employee_ids that are cycle members (loop only).
          - cycle_chains:  List of detected cycles; each cycle is an ordered list
                           of employee_ids [A, B, C] representing the loop A→B→C→A.
    """
    visited: Dict[str, str] = {}   # eid → 'non_cyclic' | 'cyclic'
    cycle_members: Set[str] = set()
    cycle_chains: List[List[str]] = []

    def walk(start_eid: str) -> None:
        path: List[str] = []         # ordered walk sequence for this invocation
        path_set: Set[str] = set()   # fast membership check for current path

        current = start_eid

        while True:
            # Already permanently classified from a previous walk.
            if current in visited:
                # All nodes in the current path lead *into* this node.
                # They are non-cyclic (they are not part of the loop itself).
                for node in path:
                    visited[node] = 'non_cyclic'
                return

            # Root or manager_error → no cycle; close out the current path.
            if status.get(current) in (_ROOT, _MANAGER_ERROR):
                for node in path:
                    visited[node] = 'non_cyclic'
                return

            # Revisiting a node already on the CURRENT path → cycle found.
            if current in path_set:
                # Find the index in 'path' where the cycle begins.
                cycle_start_idx = path.index(current)
                chain = path[cycle_start_idx:]
                # Record this cycle's ordered member list.
                cycle_chains.append(chain)
                # Nodes from cycle_start_idx onward are cycle members.
                for node in chain:
                    visited[node] = 'cyclic'
                    cycle_members.add(node)
                # Nodes before cycle_start_idx lead *into* the cycle but are
                # NOT part of it — they are non-cyclic.
                for node in path[:cycle_start_idx]:
                    visited[node] = 'non_cyclic'
                return

            # Advance along the manager chain.
            path.append(current)
            path_set.add(current)
            next_mgr = manager_of.get(current)

            if next_mgr is None:
                # No manager pointer (root or manager_error already handled above,
                # but guard here for safety).
                for node in path:
                    visited[node] = 'non_cyclic'
                return

            current = next_mgr

    # Walk every accepted employee that hasn't been permanently classified yet.
    for emp in accepted:
        eid = emp['employee_id']
        if eid not in visited:
            walk(eid)

    return cycle_members, cycle_chains
