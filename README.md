# BrightPath

**Learn Smarter. Track Progress. Achieve More.**

BrightPath is a Flask and SQLite student learning platform built for the INNOVERSE 3.0 hackathon by NEURONIX. It connects an editable academic catalog to topic quizzes, saved results, performance analytics, and focused practice recommendations. The curriculum entries are illustrative prototype content, not official syllabi. Scores and charts use saved quiz attempts; the platform does not claim machine learning predictions.

## Run locally

Use Python 3.10 or later from this folder:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:BRIGHTPATH_SECRET_KEY = "use-a-long-random-development-secret"
python -m flask --app app run --debug
```

Open <http://127.0.0.1:5000>. The default SQLite file is `instance/brightpath.db`; set `BRIGHTPATH_DATABASE` to use another file. Schema changes run as additive migrations and retain existing user and quiz records.

Create the first administrator from the trusted project terminal:

```powershell
python -m flask --app app create-admin
```

Normal registration always creates a student account. It cannot assign an administrator role.

## Password recovery email

Password reset links are sent only when SMTP and the public application URL are configured:

```powershell
$env:BRIGHTPATH_SMTP_HOST = "smtp.example.com"
$env:BRIGHTPATH_SMTP_PORT = "587"
$env:BRIGHTPATH_SMTP_USER = "your-smtp-user"
$env:BRIGHTPATH_SMTP_PASSWORD = "your-smtp-password"
$env:BRIGHTPATH_MAIL_FROM = "BrightPath <noreply@example.com>"
$env:BRIGHTPATH_PUBLIC_BASE_URL = "https://your-app.example"
```

Reset tokens are stored as hashes, expire after 30 minutes, and are single use. Without these settings, the recovery form responds without revealing whether an account exists; no reset link is sent.

## Architecture

- `app.py` contains the Flask factory, routes, access checks, quiz scoring, registration validation, and the `create-admin` CLI command.
- `database.py` creates the base SQLite schema and repeatable seed data.
- `academic_migration.py` adds the original course and branch structure while preserving existing IDs.
- `academic_v2.py` adds departments, specializations, configurable academic years, semester links, and illustrative catalog entries.
- `analytics/performance.py` computes topic accuracy, trends, mistake counts, confidence labels, and recommendations.
- `templates/` contains reusable Jinja pages; `static/` contains responsive CSS and JavaScript.
- `tests/test_app.py` exercises authentication, quiz scoring, course isolation, academic selection, admin pages, and account recovery.

The supported academic path is Department → Course → Specialization / Branch → Academic Year → Semester → Subject → Topic → Quiz. The admin pages can add and deactivate these catalog entries. Existing quiz attempts and answers remain in the database when catalog items are deactivated.

## Test

```powershell
python -m pytest -q
```
