# CEMF — Campus Event Management Framework

**ARTI303 – Programming for AI** · Semester 1, 2026/2027 · Imam Abdulrahman Bin Faisal University (CCSIT)

A web platform for university student clubs: students join clubs, register for events with QR tickets, check in, and collect certificates and volunteer hours. Club officers run their clubs and events; admins manage users, venues and bookings.
Built as **six FastAPI services** (one PostgreSQL schema each, REST/JSON only) and a plain HTML + Tailwind frontend. Full details are in the Project Report.

---

## Team Members

<!-- Add yourself on your own line: | # | Name | [username](https://github.com/username) | -->

| # | Name | GitHub |
|---|---|---|
| 1 | Jana Khalid Alshammari | [JanaAlshammari](https://github.com/JanaAlshammari) |
| 2 | Norah Mnahi Alshahrani | [Norah-MN](https://github.com/Norah-MN) |
| 3 | Juri Mohammed Alohali | [Jory1412](https://github.com/Jory1412) |
| 4 | Rawan Omar Alghamdi | [rwn3ogh](https://github.com/rwn3ogh) |
| 5 | Fatimah Mohammed Alnasser | [Fatimah11coding](https://github.com/Fatimah11coding)

---

## Demo Users

All demo accounts use the password set as `SEED_DEFAULT_PASSWORD` in your `.env`.

| Role | Email | Try this |
|---|---|---|
| Admin | `admin@example.edu` | Users, clubs, venues & equipment, booking approvals, volunteer reports |
| Club President | `president@example.edu` | Manage *Computer Science Club*: members, events, certificates |
| Vice President | `vp@example.edu` | Same permissions as the president |
| Committee Leader | `leader@example.edu` | Leads the *Media* committee; creates and runs club events |
| Member | `member@example.edu` | Club member with a ticket, volunteer hours and check-in duty |
| Student | `student@example.edu` | Pending club application, a ticket, feedback still to give |

The real students imported from `data/udksa_clubs_data.xlsx` use the same password (e.g. `hessa@example.edu`, president of the CCSIT Club).

---

## Quick Start

Needs **Python 3.11+** and **PostgreSQL 14+**.

```powershell
git clone https://github.com/JanaAlshammari/CEMF-Campus-Event-Management-Framework.git
cd CEMF-Campus-Event-Management-Framework
git checkout final-project

python -m venv venv
.\venv\Scripts\Activate.ps1          # macOS / Linux: source venv/bin/activate
pip install -r requirements.txt
```

Create the database user and databases (in `psql -U postgres`):

```sql
CREATE USER cemf_user WITH PASSWORD 'your_local_password';
CREATE DATABASE cemf OWNER cemf_user;
CREATE DATABASE cemf_test OWNER cemf_user;
```

Configure and seed:

```powershell
Copy-Item .env.example .env          # macOS / Linux: cp .env.example .env
# edit .env: replace every CHANGE_ME (database password, secrets, SEED_DEFAULT_PASSWORD)

python -m scripts.init_db            # tables (safe to re-run; existing data is kept)
python -m scripts.seed               # demo accounts + real clubs data (safe to re-run)
```

## Run

```powershell
.\scripts\run_all.ps1                # macOS / Linux: bash scripts/run_all.sh
```

This starts the six services (ports 8001–8006) and the website. Open **http://localhost:5500** and log in with a demo user above. API docs: `http://localhost:8001/docs` … `8006/docs`.

Tests: `pytest` (uses the separate `cemf_test` database, never your data).

## Entry Points & Structure

There is no single `app.py`. Each service has its own entry point, `services/<name>_service/main.py`, run with `uvicorn` (e.g. `uvicorn services.club_service.main:app --port 8001`); `scripts/run_all.ps1` starts all six services plus the frontend. Shared code (configuration, authentication, database, errors, service clients) lives in `shared/`.

## AI Feature: Feedback Sentiment Analysis

Every feedback comment (Arabic or English) is classified as **positive**, **neutral** or **negative** when it is submitted. Organisers see the breakdown next to the rating distribution on the event's feedback page; the per-event report (`GET /events/{id}/survey/report`) and the admin report (`GET /reports/feedback`) return the counts and percentages.

- **Method:** TF-IDF character + word n-grams → Logistic Regression (scikit-learn), trained in memory at first use from `data/sentiment_train.csv` (600 hand-written comments). Code: `services/feedback_service/services/sentiment.py`.
- **Evaluation:** `python -m scripts.evaluate_sentiment` on the separate test set `data/sentiment_test_set.csv` (90 comments); results in `docs/sentiment_results.md`.
- **Existing databases:** `python -m scripts.init_db` adds the two sentiment columns and analyses comments saved before this feature.
