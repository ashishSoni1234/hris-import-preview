"""
views.py — Thin Django view layer.

Responsibilities:
  - Handle GET: render the upload form.
  - Handle POST: receive the uploaded file, call parser → validator → hierarchy,
    catch ParseError and render a user-facing error, pass all results to the
    results template.

No business logic lives here — all analysis is delegated to:
  parser.py / validator.py / hierarchy.py
"""

from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from .parser import parse_upload, ParseError
from .validator import validate_rows
from .hierarchy import build_hierarchy


@require_http_methods(["GET", "POST"])
def upload_view(request):
    """
    GET  → render upload form.
    POST → parse/validate/analyse the uploaded CSV, render results (or error).
    """
    if request.method == 'GET':
        return render(request, 'preview/upload.html', {})

    # --- POST: process uploaded file ----------------------------------------
    uploaded_file = request.FILES.get('csv_file')

    if not uploaded_file:
        return render(request, 'preview/upload.html', {
            'error': "No file was uploaded. Please choose a CSV file and try again.",
        })

    # Server-side file-type check.
    # The HTML accept=".csv" attribute is a browser hint only and can be bypassed.
    if not uploaded_file.name.lower().endswith('.csv'):
        return render(request, 'preview/upload.html', {
            'error': (
                f"Expected a .csv file but received '{uploaded_file.name}'. "
                "Please upload a CSV file."
            ),
        })

    # --- Parse ---------------------------------------------------------------
    try:
        rows = parse_upload(uploaded_file)
    except ParseError as exc:
        return render(request, 'preview/upload.html', {
            'error': str(exc),
        })
    except Exception as exc:
        # Unexpected error — surface it clearly rather than showing a 500.
        return render(request, 'preview/upload.html', {
            'error': f"An unexpected error occurred while reading the file: {exc}",
        })

    total_rows = len(rows)

    # --- Validate ------------------------------------------------------------
    accepted, identity_errors = validate_rows(rows)

    # --- Build hierarchy -----------------------------------------------------
    hierarchy = build_hierarchy(accepted)

    # Combine identity validation errors and manager errors for display.
    all_errors = identity_errors + [
        {'row_num': e['row_num'], 'message': e['message']}
        for e in hierarchy.manager_errors
    ]
    all_errors.sort(key=lambda e: e['row_num'])

    # Build manager report-count table.
    # Sorted descending by direct_report_count so Client Success sees the
    # managers with the most reports at the top.
    by_id = {emp['employee_id']: emp for emp in accepted}
    manager_table = []
    for mgr_id, count in hierarchy.manager_report_counts.items():
        mgr = by_id.get(mgr_id, {})
        manager_table.append({
            'employee_id': mgr_id,
            'employee_name': mgr.get('employee_name', mgr_id),
            'department': mgr.get('department', ''),
            'direct_report_count': count,
        })
    manager_table.sort(key=lambda r: r['direct_report_count'], reverse=True)

    # Build cycle members list with names (sorted by employee_id).
    cycle_list = []
    for eid in sorted(hierarchy.cycle_members):
        emp = by_id.get(eid, {})
        cycle_list.append({
            'employee_id': eid,
            'employee_name': emp.get('employee_name', eid),
            'department': emp.get('department', ''),
        })

    # Build human-readable cycle path strings.
    # Each chain is a list of employee_ids; we map them to names and format as
    # "Name A → Name B → Name C → Name A" to make the loop visually explicit.
    cycle_chains_display = []
    for chain in hierarchy.cycle_chains:
        names = [by_id.get(eid, {}).get('employee_name', eid) for eid in chain]
        # Append the first name again to show the loop closing.
        cycle_chains_display.append(' → '.join(names) + f' → {names[0]}')

    # Build roots list (sorted by employee_id).
    roots_sorted = sorted(hierarchy.roots, key=lambda e: e['employee_id'])

    context = {
        'filename': uploaded_file.name,
        'total_rows': total_rows,
        'accepted_count': len(accepted),
        'invalid_count': total_rows - len(accepted),
        'all_errors': all_errors,
        'roots': roots_sorted,
        'manager_table': manager_table,
        'cycle_list': cycle_list,
        'cycle_chains_display': cycle_chains_display,
        'has_errors': bool(all_errors),
    }

    return render(request, 'preview/results.html', context)
