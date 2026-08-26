<div align="center">

# 🗂️ HRIS Import Preview

**A lightweight Django web app that parses, validates, and previews HRIS employee CSV exports — entirely in-memory, with zero database dependencies.**

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![Django](https://img.shields.io/badge/Django-4.2--5.x-092E20?style=flat-square&logo=django&logoColor=white)](https://djangoproject.com)
[![pytest](https://img.shields.io/badge/pytest-7.4%2B-0A9EDC?style=flat-square&logo=pytest&logoColor=white)](https://pytest.org)
[![License](https://img.shields.io/badge/License-MIT-green?style=flat-square)](LICENSE)

</div>

---

## ✨ Features

- 📤 **Upload any HRIS CSV** — drag & drop or file picker
- ✅ **Identity validation** — detects missing fields, duplicates, malformed emails/IDs
- 🌳 **Hierarchy analysis** — resolves manager chains via both `manager_id` and `manager_email`
- 🔄 **Cycle detection** — finds and visualises reporting loops (e.g. A → B → C → A)
- 📊 **Instant summary** — totals, accepted vs. invalid counts, root employees, manager report counts
- 🚫 **No database, no migrations** — all processing is 100% in-memory
- 🧪 **Fully tested** — pure-function test suite runnable without a browser or test client

---

## 🏗️ Architecture

The four layers are intentionally separated so business logic can be unit-tested without Django's request/response cycle:

```
CSV File
   │
   ▼
parser.py       ← Decode, parse, normalise CSV (pure Python, no Django)
   │
   ▼
validator.py    ← Employee identity rules, duplicate detection (pure Python)
   │
   ▼
hierarchy.py    ← Manager resolution, O(n) cycle detection (pure Python)
   │
   ▼
views.py        ← Thin Django view: receives upload, calls pipeline, renders template
```

| Module | Responsibility | Django imports? |
|--------|---------------|----------------|
| `parser.py` | Decode, parse, normalise CSV | ❌ None |
| `validator.py` | Employee identity validation & duplicate detection | ❌ None |
| `hierarchy.py` | Manager resolution + O(n) cycle detection | ❌ None |
| `views.py` | HTTP upload → pipeline → render template | ✅ Only here |

---

## 📁 Project Structure

```
hris-import-preview/
├── manage.py
├── requirements.txt
├── pytest.ini
├── README.md
│
├── hris_project/              ← Django project config
│   ├── settings.py
│   ├── urls.py
│   └── wsgi.py
│
├── preview/                   ← Core application
│   ├── parser.py              ← CSV decode, normalise, row-numbering
│   ├── validator.py           ← Identity validation, duplicate detection
│   ├── hierarchy.py           ← Manager resolution, cycle detection
│   ├── views.py               ← Thin Django view (upload → results)
│   ├── urls.py
│   └── templates/
│       └── preview/
│           ├── upload.html
│           └── results.html
│
├── tests/
│   └── test_core.py           ← Full test suite (pure-function, no test client)
│
└── data/
    └── employees.csv          ← Sample HRIS export (25 rows, various edge cases)
```

---

## 🚀 Quick Start

### Prerequisites

- Python **3.11+**
- pip

### Installation

```bash
# 1. Clone the repository
git clone https://github.com/ashishSoni1234/hris-import-preview.git
cd hris-import-preview

# 2. Create and activate a virtual environment
python -m venv venv

# Windows (PowerShell)
.\venv\Scripts\Activate.ps1

# macOS / Linux
source venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Start the development server
python manage.py runserver
```

> 💡 **No `migrate` step needed** — the app has no database.

Open **http://127.0.0.1:8000/** in your browser.
Upload any HRIS CSV (try `data/employees.csv`) and the results page renders instantly.

---

## 🧪 Running Tests

```bash
# From the project root (with venv activated)
pytest tests/ -v
```

All tests call `parser.py`, `validator.py`, and `hierarchy.py` directly as plain Python functions — no Django test client or URL routing is involved.

**What's tested:**
- ✅ Valid CSV parsing and normalisation
- ✅ Missing required fields detection
- ✅ Duplicate employee ID / email detection
- ✅ Manager conflict resolution
- ✅ Non-existent manager detection
- ✅ Cycle detection (3-employee loops)
- ✅ Edge cases: BOM encoding, whitespace trimming, uppercase emails

---

## 📋 CSV Format

The tool expects a CSV with these **six required columns** (order doesn't matter):

| Column | Description |
|--------|-------------|
| `employee_id` | Unique identifier (e.g. `DIV-1001`) |
| `employee_name` | Full name |
| `email` | Employee email address |
| `department` | Department name |
| `manager_id` | Manager's employee ID (optional) |
| `manager_email` | Manager's email address (optional) |

> Extra columns are silently ignored. Column order is flexible (`csv.DictReader` handles it automatically).

---

## 🔍 Sample Data Highlights

Notable rows in `data/employees.csv` that exercise various code paths:

| Employee | Row | Behaviour |
|----------|-----|-----------|
| Hana Patel (`DIV-1113`) | 23 | Leading/trailing spaces — trimmed by parser |
| Casey Bell (`DIV-1600`) | 9 | `manager_id = DIV-9999` (non-existent) → manager not found error |
| Riley Cooper (`DIV-1601`) | 20 | Both manager fields point to different people → conflict error |
| Jordan Kim (`DIV-1300`) | 16 | Both manager fields → same person → valid resolved edge |
| Renée Alvarez (`DIV-1412`) | 22 | Name contains comma + uppercase `manager_email` |
| Morgan Ellis / Alex Romero / Taylor Brooks | 21/6/12 | 3-employee reporting cycle |
| Avery Morgan (`DIV-1001`) | 3 | Root employee (both manager fields blank) |

---

## ⚙️ Implementation Notes

<details>
<summary><strong>Row Numbering</strong></summary>

Row 1 = the first data row after the header. The header itself is not counted in "total source rows", matching the spec: *"row 1 = first data row after the header"*.
</details>

<details>
<summary><strong>Cycle Detection — O(n) Algorithm</strong></summary>

The functional-graph walk in `hierarchy.py` is **O(n)** across the entire employee set. Each node receives a permanent classification (`non_cyclic` or `cyclic`) after being visited at most twice. For a file with 100,000 rows, the algorithm traverses at most 200,000 node-visits total.
</details>

<details>
<summary><strong>Manager Resolution (Three-State Model)</strong></summary>

An employee with any manager resolution error (not found, conflict, self-management) is counted in "accepted employees" but occupies a distinct third state — **not root, not resolved**. This prevents manager-error employees from producing hierarchy edges.
</details>

<details>
<summary><strong>Email Case Sensitivity</strong></summary>

`manager_email` is normalised to lowercase in `parser.py`. Manager lookup works regardless of the original casing in the CSV (e.g., `DEMO.SOFIA.CHEN@diversio.com` resolves correctly).
</details>

<details>
<summary><strong>File Size Limit</strong></summary>

Django's `FILE_UPLOAD_MAX_MEMORY_SIZE` is set to 10 MB. Files larger than this are written to a temporary file on disk by Django's upload handler before being passed to the view. The analysis itself still happens in-memory.
</details>

---

## 🤝 AI Assistance Disclosure

**[Claude Code](https://claude.ai/code)** (Anthropic) was used as a coding assistant during development.

| Decision | Detail |
|----------|--------|
| ✅ **Accepted** | Using `utf-8-sig` codec to handle BOM-prefixed CSVs — verified against Python docs. |
| ✏️ **Modified** | AI initially placed all logic in `views.py`. Restructured into three separate pure-Python modules for independent unit-testability. |
| ❌ **Rejected** | AI suggested Django Forms (`FileField`) for upload — rejected in favour of simpler direct file handling in the view. |

All code was read, understood, and validated before submission.

---

## 📄 License

This project is licensed under the [MIT License](LICENSE).

---

<div align="center">
  Made with ❤️ &nbsp;·&nbsp; <a href="https://github.com/ashishSoni1234/hris-import-preview">View on GitHub</a>
</div>
