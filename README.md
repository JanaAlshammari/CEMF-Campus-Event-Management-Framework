# CEMF — Campus Event Management Framework

**Course:** CSC 305 — Semester 1, 2026/2027
**Institution:** Imam Abdulrahman Bin Faisal University — College of Computer Science & Information Technology

CEMF is a responsive, browser-based web platform for managing university student clubs and their events: club membership, event publishing, seat registration with QR tickets, check-in and PDF certificates, post-event feedback, and booking of campus resources.

The backend uses a **Service-Oriented Architecture (SOA)** made of **six independent FastAPI services**. They communicate **only through REST/JSON APIs** under `/api/v1/...`.

> [!IMPORTANT]
> **Already copied `.env` before Sprint 2? Update your service URLs.**
> Change every `*_SERVICE_URL` line in your `.env` from `localhost` to `127.0.0.1`:
>
> ```env
> CLUB_SERVICE_URL=http://127.0.0.1:8001
> EVENT_SERVICE_URL=http://127.0.0.1:8002
> REGISTRATION_SERVICE_URL=http://127.0.0.1:8003
> ATTENDANCE_SERVICE_URL=http://127.0.0.1:8004
> FEEDBACK_SERVICE_URL=http://127.0.0.1:8005
> RESOURCE_SERVICE_URL=http://127.0.0.1:8006
> ```
>
> **Why:** on Windows, `localhost` resolves to IPv6 (`::1`) first. The services listen on IPv4 only, so every call between services waits about 2 seconds before falling back. A booking took ~5 s instead of ~0.4 s. Restart the services after editing `.env`. Details: [section 4.3](#43-configure-the-env-file).

---

## Table of Contents

1. [Project Overview & Scope](#1-project-overview--scope)
2. [Project Directory Structure](#2-project-directory-structure)
3. [Prerequisites & Installing Dependencies](#3-prerequisites--installing-dependencies)
4. [PostgreSQL Database Setup & Configuration](#4-postgresql-database-setup--configuration)
5. [Running the System & Testing](#5-running-the-system--testing)
6. [GitHub Workflow (Push, Pull & Collaboration)](#6-github-workflow-push-pull--collaboration)
7. [Coding Standards](#7-coding-standards)
8. [API Reference](#8-api-reference)
9. [Implementation Status](#9-implementation-status)

---

## 1. Project Overview & Scope

### 1.1 Purpose

CEMF puts the whole lifecycle of a club event in one place:

> club profile → membership → event creation → resource booking → registration & QR ticket → check-in → PDF certificate → feedback & reports

### 1.2 User Roles

| Role | Scope | Main permissions |
|---|---|---|
| **Student** | Global | Register an account; browse and search clubs and published events; apply to clubs (max **1 pending** application per club); register for events (max **1 seat** per event, capacity enforced); cancel a registration; view/download QR tickets; download **only their own** certificates; submit feedback **once**, **after** the event ends, and **only if they attended**. |
| **Club Committee Leader** | Per club | Event organizer for their club: create/edit/publish/cancel club events; book/modify/cancel resources; open check-in, scan QR codes or enter ticket codes manually, see the live check-in count; create surveys; view registration, attendance and feedback reports for the club's events. |
| **Club President** | Per club | Everything a Committee Leader can do for their club, **plus**: edit the club profile (name, description, activities, logo); accept/reject membership applications; view the member list; assign/remove the Committee Leader role for club members. |
| **System Administrator** | Global | Create/update/deactivate users and assign roles; create/update/deactivate clubs; add/edit/remove bookable resources; view/cancel any event; view all resource bookings and system-wide event/feedback reports. |

> **Note:** *Student* and *Admin* are account-level roles. *Club President* and *Club Committee Leader* are **club-scoped** roles stored on the student's membership in a specific club. One student can be a President of one club and an ordinary member of another.

### 1.3 The Six Services

| # | Service | Folder | Port | API base URL | Swagger UI | Owns entities |
|---|---|---|---|---|---|---|
| 1 | Club & Membership Management (Auth & RBAC) | `services/club_service` | **8001** | `http://localhost:8001/api/v1` | http://localhost:8001/docs | `User`, `Club`, `Membership` |
| 2 | Event Management | `services/event_service` | **8002** | `http://localhost:8002/api/v1` | http://localhost:8002/docs | `Event` |
| 3 | Registration & Ticketing | `services/registration_service` | **8003** | `http://localhost:8003/api/v1` | http://localhost:8003/docs | `Registration`, `Ticket` |
| 4 | Attendance Tracking & Certification | `services/attendance_service` | **8004** | `http://localhost:8004/api/v1` | http://localhost:8004/docs | `Attendance`, `Certificate` |
| 5 | Feedback & Evaluation | `services/feedback_service` | **8005** | `http://localhost:8005/api/v1` | http://localhost:8005/docs | `Survey`, `SurveyResponse` |
| 6 | Resource & Equipment Management | `services/resource_service` | **8006** | `http://localhost:8006/api/v1` | http://localhost:8006/docs | `Resource`, `ResourceBooking` |
| — | Frontend (Tailwind CSS) | `frontend/` | **5500** | `http://localhost:5500` | — | — |

**Shared capabilities spread across the services:**

- **Search:** clubs are searched in the Club service; published events are searched in the Event service.
- **File storage:** role-checked uploads with file type and size validation (club logos in the Club service, certificate PDFs in the Attendance service). Files are saved on disk under `storage/`; PostgreSQL stores only their paths (`logo_path`, `file_path`). Certificates can be downloaded only by their owner.

### 1.4 Architecture Rules

- Each service has **its own PostgreSQL schema** and never reads or writes another service's tables.
- Links between entities owned by different services (for example `Registration.event_id` → `Event`) are **logical references**. They are validated with REST calls, not with database foreign keys.
- Every protected endpoint checks the JWT (`Authorization: Bearer <token>`, 8-hour expiry) and the caller's role, club and ownership.
- The browser never connects to PostgreSQL directly. Only the backend services do.

**How roles are checked (RBAC):**

| Level | Roles | Where it lives | How a service checks it |
|---|---|---|---|
| Global | `student`, `admin` | `User.role` (Club service), copied into the JWT | Any service reads it from the verified token (`require_roles(...)` in `shared/auth.py`) |
| Club-scoped | `member`, `committee_leader`, `president` | `Membership.club_role` for **accepted** members of one club | Resolved live by the Club service. Other services call `GET /api/v1/clubs/{club_id}/access`, forwarding the user's token |

Club roles are deliberately **not** stored in the JWT. A token lives for 8 hours, and a president can promote or demote a committee leader at any moment, so club roles are always looked up live. The `/access` response returns both levels together:

```json
{ "club_id": 1, "user_id": 3, "global_role": "student",
  "membership_status": "accepted", "club_role": "committee_leader",
  "can_manage_events": true, "can_manage_club": false }
```

| Permission (for one club) | Admin | President | Committee Leader | Member |
|---|---|---|---|---|
| `can_manage_events`: create/edit events, bookings, check-in, surveys, reports | ✅ | ✅ | ✅ | ❌ |
| `can_manage_club`: edit profile, review applications, members, leaders | ✅ | ✅ | ❌ | ❌ |

**Internal (service-to-service) endpoints** live under `/api/v1/internal/...`. They require the `X-Service-Key` header to match `INTERNAL_SERVICE_KEY`; a user's JWT is **not** accepted there. They are read-only or narrowly scoped, compared in constant time, and automatically **locked (403)** while the key is still the `CHANGE_ME` placeholder. Use them only for background work where no user token exists, such as generating a certificate. Never call them from the browser.

**Required inter-service calls:**

```
Event Management        ──► Club & Membership       verify the user is President / Committee Leader of the club
Event Management        ──► Resource & Equipment    book / release resources for an event
Registration & Ticketing ──► Event Management       read event details, capacity and status
Attendance & Certification ──► Registration & Ticketing   validate ticket (valid, not cancelled, right event, not checked in)
Feedback & Evaluation   ──► Attendance & Certification   verify that the student attended the event
```

Additional calls the implementation makes (same REST-only rules):

```
Event Management         ──► Registration & Ticketing   cancel an event's registrations; check a lower capacity
Registration & Ticketing ──► Club & Membership          organiser check for attendee lists; attendee names (batch)
Attendance & Certification ──► Event Management        event details, status and times for check-in rules
Attendance & Certification ──► Club & Membership       organiser check; student and club names for the scanner and certificates
Feedback & Evaluation   ──► Event Management           event status and end time; visibility of drafts
Feedback & Evaluation   ──► Club & Membership          organiser check and club name for surveys and reports
```

**Key business rules (invariants):**

| Rule | Enforcement |
|---|---|
| Max 1 pending membership application per student per club | `409 Conflict` |
| Event capacity and max 1 registration per student per event | `400` when full, `409` on duplicate. Each registration runs in one transaction holding a per-event PostgreSQL **advisory lock**: the event's capacity/status is read from the Event service *inside* the lock, seats are counted, then the registration is saved, so simultaneous students can never overfill an event. A partial unique index also guarantees one confirmed registration per student per event. Registration closes when the event starts |
| Cancelling a registration or an event | Registration/booking → `Cancelled`, ticket `is_valid = false`, seat/resource released. Students can cancel their own registration until the event starts, and may register again later |
| Lowering event capacity | Not allowed below the number of students already registered (`409`; the old capacity is kept). The new value is saved first, then the Registration service confirms it under the same per-event lock, which closes any race with registrations in progress |
| QR tickets | Every registration gets a random, human-friendly code (e.g. `K7QX-9MPA-3TRZ`, no look-alike characters). The QR code encodes **only** this code; only the ticket's owner can open it |
| Max 1 check-in per ticket (`QR` or `manual`) | Organisers **open check-in** (from `CHECKIN_OPENS_MINUTES_BEFORE` before the start until the event ends). The Registration service validates the ticket and marks it used in **one atomic UPDATE** (`WHERE checked_in_at IS NULL`), so simultaneous scans of the same ticket can't both succeed; the Attendance table's unique constraints are a second guard. Rejections return `404`/`409` with `{"detail": "...", "reason": "..."}`: `not_found`, `wrong_event`, `cancelled`, `already_checked_in`, `check_in_closed`, `event_cancelled` |
| Certificate | **Attendance threshold:** the student checked in no later than `CERTIFICATE_MAX_LATE_MINUTES` (default 30) after the event's start. Then a certificate with a unique id (e.g. `CEMF-2026-7KQ2-M9XA`) is created with the check-in, and its PDF (ReportLab) is rendered in a **background task after the scanner already got its response**, so check-ins are never delayed. If rendering fails, the PDF is produced on the owner's next download. **Only the owner** can list or download it (`404` for everyone else, including organisers) |
| Feedback | One survey per event, created by the club's organisers: a required overall rating (1–5), an optional comment and up to 10 extra `rating`/`text` questions. A student can submit **only after the event ends** (`400 event_not_ended`), **only if they checked in**, verified live with the Attendance service (`403 not_attended`), and **only once** (`409 already_submitted`, also a unique constraint so simultaneous double-submits can't both be saved). Questions are locked after the first response; the survey can still be closed/reopened. Reports show **average rating, response count and 1–5 distribution** (counts and %), response rate vs. attendees, per-question results, and **anonymous** comments. Admins get a system-wide report |
| Resource booking | Overlap check and save happen atomically in PostgreSQL: the resource row is locked (`SELECT … FOR UPDATE`) while checking and saving, and an **exclusion constraint** (`btree_gist`) rejects any overlapping confirmed booking at the database level. Simultaneous requests can never double-book. Overlap → `409 Conflict`. Back-to-back slots (10:00–12:00 then 12:00–14:00) are allowed |
| Event visibility | Students see **published** events only; drafts are visible only to the club's President / Committee Leaders and admins |
| Event dates | All fields required, start must be in the future, `end_time > start_time`; times are sent with a timezone (ISO 8601) and stored in UTC |
| Event time change | All of the event's resource bookings move with it, all or nothing (`409` if any resource is busy at the new time; the event stays unchanged) |
| Event cancellation | 1) releases all resource bookings, 2) cancels all registrations (`cancel_reason = event_cancelled`, tickets invalid), 3) marks the event `cancelled`. Steps 1–2 are idempotent: if a service is unreachable, the event is not marked cancelled (`503`) and the request can simply be retried |

### 1.5 Performance Targets

| Action | Target | Measured locally* |
|---|---|---|
| Normal page/API action | < 2.0 s | 20–60 ms (create event, cancel event across 3 services) |
| Event registration | < 1.0 s | ~22 ms; slowest of 6 simultaneous: ~210 ms |
| QR check-in | < 500 ms | first scan ~50–115 ms, then ~30 ms median (4 services involved) |
| Ticket generation | < 1.5 s | ~35 ms (QR PNG) |
| PDF certificate (non-blocking) | < 3.0 s | ready a few ms after the check-in response |
| Failure response | < 3.0 s | downstream timeout 2.5 s → `503` |
| Capacity | ≥ 100 concurrent users, up to 50 GB storage | (load testing planned for Sprint 6) |

\* Windows laptop, all services and PostgreSQL on one machine, measured by the live smoke tests at the end of each sprint. Two fixes were needed to get here: service URLs use `127.0.0.1` (not `localhost`), and all HTTP clients share one TLS context (creating an `httpx` client otherwise loads the CA bundle each time, ~0.4 s on Windows).

### 1.6 Out of Scope

The following are **explicitly not part of CEMF** and must not be built:

- Native iOS or Android apps. CEMF is a **responsive web app** only.
- University financial gateways or tuition/payment systems.
- Physical biometric devices or dedicated barcode/QR hardware scanners. Check-in uses the **browser camera** to scan QR codes, with a **manual ticket-code** fallback.

---

## 2. Project Directory Structure

```
cemf-soa/
├── README.md                     ← you are here
├── requirements.txt              ← Python dependencies (all services)
├── .env.example                  ← configuration template (copy to .env)
├── .gitignore
├── pyproject.toml                ← Black + pytest configuration
├── .flake8                       ← Flake8 configuration
│
├── shared/                       ← small common library used by every service
│   ├── config.py                 ← settings loaded from .env
│   ├── database.py               ← SQLAlchemy engine/session per schema
│   ├── security.py               ← JWT creation/verification, bcrypt hashing
│   ├── deps.py                   ← FastAPI dependencies (current user, role checks)
│   ├── errors.py                 ← standard JSON error responses
│   ├── service_client.py         ← httpx client for inter-service REST calls
│   ├── storage.py                ← file upload validation and disk storage
│   └── tests/
│
├── services/
│   ├── club_service/             ← 1. Club & Membership + Auth/RBAC   (port 8001)
│   │   ├── main.py               ← FastAPI app entry point
│   │   ├── models/               ← SQLAlchemy models (User, Club, Membership)
│   │   ├── schemas/              ← Pydantic request/response schemas
│   │   ├── services/             ← business logic
│   │   ├── routes/               ← FastAPI routers (/api/v1/...)
│   │   └── tests/                ← pytest tests for this service
│   ├── event_service/            ← 2. Event Management                (port 8002)
│   │   └── models/ schemas/ services/ routes/ tests/ main.py
│   ├── registration_service/     ← 3. Registration & Ticketing        (port 8003)
│   │   └── models/ schemas/ services/ routes/ tests/ main.py
│   ├── attendance_service/       ← 4. Attendance & Certification      (port 8004)
│   │   └── models/ schemas/ services/ routes/ tests/ main.py
│   ├── feedback_service/         ← 5. Feedback & Evaluation           (port 8005)
│   │   └── models/ schemas/ services/ routes/ tests/ main.py
│   └── resource_service/         ← 6. Resource & Equipment            (port 8006)
│       └── models/ schemas/ services/ routes/ tests/ main.py
│
├── frontend/                     ← responsive Tailwind CSS web UI     (port 5500)
│   ├── index.html
│   ├── pages/                    ← clubs, events, tickets, check-in, dashboards...
│   ├── js/                       ← API client, auth handling, QR scanner
│   ├── css/
│   └── assets/
│
├── scripts/
│   ├── init_db.py                ← creates the 6 schemas and all tables
│   ├── seed.py                   ← creates demo accounts, a club and sample data
│   ├── run_all.ps1               ← starts all services (Windows)
│   └── run_all.sh                ← starts all services (macOS / Linux)
│
├── postman/                      ← Postman collection + environment
├── docs/                         ← SRS, SPMP, diagrams and other project documents
└── storage/                      ← uploaded files & generated certificates (git-ignored)
    ├── uploads/
    └── certificates/
```

---

## 3. Prerequisites & Installing Dependencies

### 3.1 Required Software

| Software | Version | Download |
|---|---|---|
| Python | **3.11 or newer** | https://www.python.org/downloads/ (Windows: tick **"Add Python to PATH"** during install) |
| PostgreSQL | 14 or newer (includes `psql` and pgAdmin) | https://www.postgresql.org/download/ |
| Git | any recent version | https://git-scm.com/downloads |
| VS Code (recommended) | latest | https://code.visualstudio.com/ (extensions: *Python*, *Pylance*, *Black Formatter*, *Flake8*) |
| Postman (optional) | latest | https://www.postman.com/downloads/ |

Check your installation:

```bash
python --version      # macOS/Linux may need: python3 --version
git --version
psql --version
```

### 3.2 Clone the Repository

```bash
git clone https://github.com/<your-org>/cemf-soa.git
cd cemf-soa
```

### 3.3 Create and Activate a Virtual Environment

A virtual environment keeps this project's packages separate from the rest of your computer.

**Windows (PowerShell):**

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

> If PowerShell says *"running scripts is disabled"*, run this once and try again:
> `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned`

**Windows (Command Prompt):**

```cmd
python -m venv venv
venv\Scripts\activate.bat
```

**macOS / Linux:**

```bash
python3 -m venv venv
source venv/bin/activate
```

When the environment is active, your prompt starts with `(venv)`. **Activate it every time you open a new terminal** for this project.

### 3.4 Install the Packages

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

This installs everything the project needs:

| Package | Used for |
|---|---|
| `fastapi`, `uvicorn` | Web framework and server (automatic Swagger docs at `/docs`) |
| `pydantic`, `pydantic-settings`, `email-validator` | Request validation and `.env` settings |
| `sqlalchemy`, `psycopg2-binary` | ORM and PostgreSQL driver |
| `PyJWT` | JWT access tokens |
| `passlib[bcrypt]`, `bcrypt` | Password hashing |
| `httpx` | REST calls between services |
| `qrcode[pil]` | Ticket QR codes |
| `reportlab` | PDF certificates |
| `python-multipart` | File uploads |
| `pytest` | Automated tests |
| `black`, `flake8` | Code formatting and linting |

---

## 4. PostgreSQL Database Setup & Configuration

### 4.1 Create the Database User and Databases

Open a terminal and connect as the PostgreSQL superuser (you set its password when installing PostgreSQL):

```bash
psql -U postgres
```

> **Windows:** if `psql` is not found, use **SQL Shell (psql)** from the Start menu, or add `C:\Program Files\PostgreSQL\<version>\bin` to your PATH.

Then run these SQL commands. Pick your **own** password instead of `your_local_password`:

```sql
CREATE USER cemf_user WITH PASSWORD 'your_local_password';
CREATE DATABASE cemf OWNER cemf_user;
CREATE DATABASE cemf_test OWNER cemf_user;   -- used only by pytest
\q
```

- `cemf` is the main database. Each service gets its own schema inside it.
- `cemf_test` is a throwaway database for automated tests.

You can also do this in **pgAdmin**: right-click *Login/Group Roles* → *Create*, then *Databases* → *Create*.

### 4.2 Service Schemas

Each service owns exactly one schema:

| Service | Schema |
|---|---|
| Club & Membership | `club_svc` |
| Event Management | `event_svc` |
| Registration & Ticketing | `registration_svc` |
| Attendance & Certification | `attendance_svc` |
| Feedback & Evaluation | `feedback_svc` |
| Resource & Equipment | `resource_svc` |

The `init_db` script in step 4.4 creates them for you. To create them manually instead:

```sql
\c cemf
CREATE SCHEMA IF NOT EXISTS club_svc         AUTHORIZATION cemf_user;
CREATE SCHEMA IF NOT EXISTS event_svc        AUTHORIZATION cemf_user;
CREATE SCHEMA IF NOT EXISTS registration_svc AUTHORIZATION cemf_user;
CREATE SCHEMA IF NOT EXISTS attendance_svc   AUTHORIZATION cemf_user;
CREATE SCHEMA IF NOT EXISTS feedback_svc     AUTHORIZATION cemf_user;
CREATE SCHEMA IF NOT EXISTS resource_svc     AUTHORIZATION cemf_user;
```

### 4.3 Configure the `.env` File

Copy the template:

```powershell
# Windows (PowerShell)
Copy-Item .env.example .env
```

```bash
# macOS / Linux
cp .env.example .env
```

Open `.env` and replace every `CHANGE_ME` value:

| Variable | What to put |
|---|---|
| `DATABASE_URL` | `postgresql+psycopg2://cemf_user:your_local_password@localhost:5432/cemf` |
| `TEST_DATABASE_URL` | Same, but ending in `/cemf_test` |
| `JWT_SECRET_KEY` | A long random string (see the command below) |
| `JWT_EXPIRE_MINUTES` | `480` (8 hours, as required by the SRS) |
| `INTERNAL_SERVICE_KEY` | Another long random string. Services send it in the `X-Service-Key` header when calling `/api/v1/internal/...` endpoints. While it is a `CHANGE_ME` placeholder, internal endpoints refuse every request. **Every team member's services must use the same value.** |
| `*_SERVICE_URL` | Keep the defaults (`http://127.0.0.1:8001` … `8006`). Use `127.0.0.1`, not `localhost`: on Windows `localhost` tries IPv6 first and every call between services waits about 2 seconds |
| `CORS_ORIGINS` | Keep the default (`http://localhost:5500,...`) unless you serve the frontend elsewhere |
| `SEED_DEFAULT_PASSWORD` | The password the demo accounts will use |
| `BCRYPT_ROUNDS` *(optional)* | Password-hashing cost, default `12`. Tests use `4` automatically |
| `CHECKIN_OPENS_MINUTES_BEFORE` | How early organisers may open check-in (default `60` minutes before the start) |
| `CERTIFICATE_MAX_LATE_MINUTES` | Attendance threshold for certificates (default `30` minutes after the start) |

Generate random secrets:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

> ⚠️ **Never commit `.env`.** It is already in `.gitignore`. Only `.env.example`, which contains placeholders, belongs in Git.

> ⚠️ **Updating an older `.env`?** `.env` is never overwritten by `git pull`, so new or changed settings in `.env.example` don't reach you automatically. After pulling, compare the two files:
>
> ```powershell
> # Windows (PowerShell)
> Compare-Object (Get-Content .env.example) (Get-Content .env)
> ```
>
> ```bash
> # macOS / Linux
> diff .env.example .env
> ```
>
> In particular, every `*_SERVICE_URL` must use `127.0.0.1`, **not** `localhost` (see the note at the top of this README).

### 4.4 Create the Tables and Seed Test Accounts

With the virtual environment active, from the project root:

```bash
python -m scripts.init_db     # creates the 6 schemas, all tables and the btree_gist extension (safe to re-run)
python -m scripts.seed        # creates demo accounts and sample data
```

Seeded demo accounts. All of them use the password set in `SEED_DEFAULT_PASSWORD`:

| Role | Email | Demo data |
|---|---|---|
| System Administrator | `admin@example.edu` | Global admin |
| Club President | `president@example.edu` | President of *Computer Science Club* |
| Club Committee Leader | `leader@example.edu` | Committee Leader of *Computer Science Club* |
| Student | `student@example.edu` | Has a **pending** application to *Computer Science Club* |
| Student (member) | `member@example.edu` | Ordinary member of *Computer Science Club* (can be promoted) |

Also created:

- **Clubs:** *Computer Science Club*, *Photography Club*, *Debate Club*
- **Resources:** Main Auditorium (hall, 400), Seminar Room 101 (room, 40), Computer Lab 3 (lab, 30), Portable Projector, Sound System
- **Events (Computer Science Club):** *Intro to Python Workshop* (published, 10 days ahead, Seminar Room 101 booked) and *Hackathon Planning Meeting* (draft, 14 days ahead)
- **Registrations:** `student@example.edu` and `member@example.edu` are registered for the workshop, each with a QR ticket
- **A finished event:** *Data Science Bootcamp* (3 days ago). Both students attended and have a certificate (the PDF is created on first download). It has a survey: `member` already answered, and **`student` can still give feedback**, so the feedback form, the event report and the admin **Reports** page can be demoed straight away. This event is written directly by the seed; through the API, events can't be created in the past

> **`btree_gist`:** the Resource service needs this PostgreSQL extension for its no-double-booking constraint. `init_db` creates it automatically. It is a *trusted* extension, so this works as long as `cemf_user` **owns** the database, as in step 4.1. If you see `permission denied to create extension`, run as the `postgres` user: `psql -U postgres -d cemf -c "CREATE EXTENSION IF NOT EXISTS btree_gist;"`

To start over with an empty database:

```bash
python -m scripts.init_db --reset   # drops and recreates all service schemas (local only!)
python -m scripts.seed
```

---

## 5. Running the System & Testing

### 5.1 Start the Six Services

Each service is a separate FastAPI application. Run each command **from the project root**, with the virtual environment active, **in its own terminal**. In VS Code, use the **+** button in the terminal panel to open more terminals.

```bash
uvicorn services.club_service.main:app         --reload --port 8001
uvicorn services.event_service.main:app        --reload --port 8002
uvicorn services.registration_service.main:app --reload --port 8003
uvicorn services.attendance_service.main:app   --reload --port 8004
uvicorn services.feedback_service.main:app     --reload --port 8005
uvicorn services.resource_service.main:app     --reload --port 8006
```

**Or start all six at once** with the helper scripts:

```powershell
# Windows (PowerShell): opens one window per service
.\scripts\run_all.ps1
```

```bash
# macOS / Linux: runs all services in the background; Ctrl+C stops them all
bash scripts/run_all.sh
```

> **Dependencies:** the Event service calls the Club, Resource and Registration services; the Registration service calls the Event and Club services. Keep all of them running while you use events and registrations. `run_all` starts everything.

Quick health check:

```bash
curl http://127.0.0.1:8001/health
curl http://127.0.0.1:8002/health
curl http://127.0.0.1:8006/health
```

### 5.2 Serve the Frontend

The frontend is plain HTML/JavaScript styled with Tailwind CSS, so no Node.js build step is needed. In a new terminal:

```bash
python -m http.server 5500 --directory frontend
```

Open **http://localhost:5500** in Chrome, Edge, Firefox or Safari.

> **QR check-in camera:** browsers only allow camera access on `localhost` or HTTPS. Use `http://localhost:5500` (not your IP address) when testing the scanner. A phone on the same Wi-Fi opening `http://<your-ip>:5500` will **not** get camera access over plain HTTP; use manual ticket-code entry there, or serve the frontend over HTTPS. The scanner uses the browser's built-in `BarcodeDetector` when available (Chrome/Edge on Android) and otherwise the `jsQR` library; only the decoded ticket code is sent to the Attendance service.
>
> **Trying check-in with the demo data:** check-in opens at most 60 minutes before an event starts, so create an event that starts in a few minutes (Manage events), publish it, register a student, then use **Run check-in** on the event page.

### 5.3 API Documentation (Swagger UI)

| Service | Swagger UI | ReDoc |
|---|---|---|
| Club & Membership | http://localhost:8001/docs | http://localhost:8001/redoc |
| Event Management | http://localhost:8002/docs | http://localhost:8002/redoc |
| Registration & Ticketing | http://localhost:8003/docs | http://localhost:8003/redoc |
| Attendance & Certification | http://localhost:8004/docs | http://localhost:8004/redoc |
| Feedback & Evaluation | http://localhost:8005/docs | http://localhost:8005/redoc |
| Resource & Equipment | http://localhost:8006/docs | http://localhost:8006/redoc |

To call protected endpoints in Swagger:

1. Call `POST /api/v1/auth/login` on the Club service (port 8001) and copy the `access_token`.
2. Click **Authorize** (🔒) on any service's `/docs` page and paste the token.

The same token works on all six services.

### 5.4 Automated Tests (pytest)

Tests use the separate `cemf_test` database (`TEST_DATABASE_URL`). Each service's tests create their schema at the start and drop it at the end, so your development data in `cemf` is never touched. Calls to other services are mocked, so you don't need the other services running.

```bash
pytest                                   # all tests
pytest services/club_service             # one service
pytest -k membership -v                  # tests whose name matches "membership", verbose
```

### 5.5 Postman

1. Open Postman → **Import** → select `postman/CEMF.postman_collection.json` and `postman/CEMF.local.postman_environment.json`.
2. Choose the **CEMF Local** environment (top-right).
3. Run **Auth → Login** first. It saves the token into the `{{token}}` variable automatically.
4. Run any other request, or run the whole collection with the **Collection Runner**.

### 5.6 Code Formatting & Linting

Run these before every commit:

```bash
black .            # auto-format the code
flake8 .           # report style problems (should print nothing)
pytest             # make sure all tests pass
```

Check-only mode, which doesn't change any files:

```bash
black --check .
```

---

## 6. GitHub Workflow (Push, Pull & Collaboration)

### 6.1 Branch Strategy

| Branch | Purpose | Who pushes |
|---|---|---|
| `main` | Stable, demo-ready code only | Merged from `development` at sprint end / before demos |
| `development` | Integration branch for the current sprint | **Only via reviewed Pull Requests (squash merge)** |
| `feature/<task-name>` | One branch per task (e.g. `feature/club-membership-api`) | The team member working on the task |

**Never commit directly to `main` or `development`.**

### 6.2 First-Time Setup (each team member, once)

```bash
git config --global user.name  "Your Name"
git config --global user.email "your-github-email@example.com"

git clone https://github.com/<your-org>/cemf-soa.git
cd cemf-soa
git checkout development
```

Then follow sections 3 and 4 to set up your environment, `.env` and database.

### 6.3 Daily Workflow for Each Task

**Step 1: get the latest code**

```bash
git checkout development
git pull origin development
```

**Step 2: create a feature branch for your task**

```bash
git checkout -b feature/<task-name>
# example: git checkout -b feature/event-crud
```

**Step 3: write code, then format, lint and test**

```bash
black .
flake8 .
pytest
```

**Step 4: commit your changes**

```bash
git status                       # review which files changed
git add <file1> <file2>          # or: git add .   (double-check that .env is NOT listed)
git commit -m "Add event creation endpoint with date validation"
```

Commit message tips: use the imperative mood ("Add…", "Fix…", "Update…"), keep the first line under about 72 characters, and make one logical change per commit.

**Step 5: push your branch to GitHub**

```bash
git push -u origin feature/<task-name>
```

After the first push, a plain `git push` is enough on that branch.

**Step 6: open a Pull Request (PR)**

1. On GitHub, click **Compare & pull request**.
2. Set **base:** `development` ← **compare:** `feature/<task-name>`.
3. Describe what changed, how to test it, and link the related task or issue.
4. Request **at least one teammate** as reviewer.

**Step 7: review and merge**

- The reviewer checks the code, pulls the branch locally if needed, and leaves comments or approves.
- Fix review comments by committing to the same branch and pushing again. The PR updates automatically.
- Once approved, merge with **"Squash and merge"**, so each task becomes one clean commit on `development`.
- Delete the feature branch on GitHub after merging.

**Step 8: clean up locally**

```bash
git checkout development
git pull origin development
git branch -d feature/<task-name>
```

### 6.4 Keeping Your Branch Up to Date

If `development` changed while you were working:

```bash
git checkout development
git pull origin development
git checkout feature/<task-name>
git merge development
# resolve any conflicts in VS Code, then:
git add <resolved-files>
git commit
git push
```

### 6.5 Releasing to `main` (Demo / Sprint End)

The team lead opens a PR from `development` → `main` once all tests pass and the system has been checked end to end. After it is merged, tag the release:

```bash
git checkout main
git pull origin main
git tag -a v0.1-sprint1 -m "Sprint 1 demo"
git push origin v0.1-sprint1
```

---

## 7. Coding Standards

- **API:** versioned routes (`/api/v1/...`), JSON request/response bodies, standard HTTP status codes:
  `200` OK · `201` Created · `400` Bad Request · `401` Unauthorized · `403` Forbidden · `404` Not Found · `409` Conflict · `500` Server Error
- **Errors:** always JSON, e.g. `{"detail": "Event is full"}`.
- **Security:** bcrypt password hashing (never plaintext); login failures return one generic message (`"Invalid email or password"`) that never reveals which field was wrong; RBAC checked on every protected endpoint.
- **Python style:** PEP 8, formatted with **Black** (line length 100), linted with **Flake8**.
- **Type hints** on all functions and **docstrings** on all public functions and endpoints.
- **Layers:** routes stay thin (HTTP only), business rules live in `services/`, persistence in `models/`, validation in `schemas/`.
- **SOA boundary:** a service may import from `shared/`, but **never** from another service's package and never query another service's schema.

---

## 8. API Reference

The full, interactive reference for each service is its Swagger UI (`/docs`). Summary of implemented endpoints:

### 8.1 Club & Membership Service — `http://localhost:8001/api/v1`

| Method & path | Who | Purpose |
|---|---|---|
| `POST /auth/register` | Public | Register a **Student** account |
| `POST /auth/login` | Public | Log in → JWT (8 h). Failures always return `401 Invalid email or password` |
| `GET /auth/me` | Logged in | Current user + all memberships and club roles |
| `GET /users` | Admin | Search/list users (`q`, `role`, `is_active`, `limit`, `offset`) |
| `POST /users` | Admin | Create a user with any global role |
| `GET /users/{id}` | Admin / self | View a user |
| `PATCH /users/{id}` | Admin | Update, change role, reset password, deactivate (`is_active: false`) |
| `GET /clubs` | Logged in | Browse/search active clubs (`q`, `limit`, `offset`; admins: `include_inactive`) |
| `POST /clubs` | Admin | Create a club (optional `president_user_id`) |
| `GET /clubs/{id}` | Logged in | Club profile (inactive clubs: admins only) |
| `PATCH /clubs/{id}` | President / Admin | Edit name, description, activities (`is_active`: admin only) |
| `PUT /clubs/{id}/logo` | President / Admin | Upload logo (multipart `file`, PNG/JPEG, max 2 MB) |
| `GET /clubs/{id}/logo` | Public | Logo image (public so `<img>` tags can load it) |
| `PUT /clubs/{id}/president` | Admin | Assign president (previous president becomes a member) |
| `GET /clubs/{id}/access` | Logged in | Caller's global + club role and permissions for this club |
| `POST /clubs/{id}/applications` | Student | Apply to join (max 1 pending per club, otherwise `409`) |
| `GET /memberships/me` | Logged in | Own applications: Pending / Accepted / Rejected |
| `GET /clubs/{id}/applications` | President / Admin | List applications (`status_filter`, default `pending`) |
| `PATCH /clubs/{id}/applications/{application_id}` | President / Admin | `{"decision": "accepted"}` or `{"decision": "rejected"}` |
| `GET /clubs/{id}/members` | President / Admin | Member list with club roles |
| `PUT /clubs/{id}/members/{user_id}/role` | President / Admin | `{"club_role": "committee_leader"}` or `{"club_role": "member"}` |
| `GET /internal/users/{id}` | Services (`X-Service-Key`) | Basic user info |
| `GET /internal/clubs/{id}/access/{user_id}` | Services (`X-Service-Key`) | A user's club access (background jobs) |

### 8.2 Event Management Service — `http://localhost:8002/api/v1`

Times are ISO 8601 **with a timezone**, e.g. `2026-12-10T16:00:00+03:00` or `2026-12-10T13:00:00Z`.

| Method & path | Who | Purpose |
|---|---|---|
| `GET /events` | Logged in | Browse/search **published** events (`q`, `club_id`, `start_time`, `end_time`, `upcoming` (default `true`), `limit`, `offset`) |
| `GET /events?include_unpublished=true&club_id={id}` | Organisers of that club / Admin | Also show drafts and cancelled events (admins may omit `club_id`) |
| `POST /events` | President / Committee Leader / Admin | Create a **draft** event (`club_id`, `title`, `description`, `location`, `start_time`, `end_time`, `capacity`) |
| `GET /events/{id}` | Logged in | Event details (drafts: organisers/admin only, otherwise `404`) |
| `PATCH /events/{id}` | Organisers / Admin | Edit; a time change reschedules all bookings (`409` on conflict); capacity can't go below current registrations (`409`) |
| `POST /events/{id}/publish` | Organisers / Admin | Draft → published |
| `POST /events/{id}/cancel` | Organisers / Admin | `{"reason": "..."}`: release all resources, cancel all registrations (tickets invalid), then cancel the event |
| `GET /events/{id}/bookings` | Organisers / Admin | Resources booked for the event |
| `POST /events/{id}/bookings` | Organisers / Admin | `{"resource_id": 1, "notes": "..."}`: book for the event's time window (`409` if taken) |
| `POST /events/{id}/bookings/{booking_id}/cancel` | Organisers / Admin | Release one resource |

"Organisers" = the event club's President and Committee Leaders, checked live through the Club service.

### 8.3 Resource & Equipment Service — `http://localhost:8006/api/v1`

| Method & path | Who | Purpose |
|---|---|---|
| `GET /resources` | Logged in | Search (`q`, `resource_type`, `min_capacity`, `limit`, `offset`); with `available_from` + `available_to`, only resources free for that whole window. Admins: `include_inactive` |
| `GET /resources/{id}` | Logged in | Resource details |
| `GET /resources/{id}/availability?start_time=…&end_time=…` | Logged in | `is_available` plus the list of busy slots in that window |
| `POST /resources` | Admin | Add (`name`, `resource_type`: `room`/`hall`/`lab`/`equipment`/`other`, `location`, `capacity`, `description`) |
| `PATCH /resources/{id}` | Admin | Edit, or re-activate with `{"is_active": true}` |
| `DELETE /resources/{id}` | Admin | Remove (deactivate, history kept). `409` while it has upcoming bookings |
| `GET /bookings` | Admin | All bookings (`resource_id`, `event_id`, `club_id`, `status_filter`, `start_time`, `end_time`) |
| `GET /bookings/{id}` | Admin | One booking |
| `POST /bookings/{id}/cancel` | Admin | Cancel any booking |
| `POST /internal/bookings` | Services (`X-Service-Key`) | Create a booking (atomic, `409` on overlap) |
| `GET /internal/events/{event_id}/bookings` | Services | An event's bookings |
| `POST /internal/events/{event_id}/bookings/{booking_id}/cancel` | Services | Cancel one of an event's bookings |
| `POST /internal/events/{event_id}/bookings/cancel` | Services | Cascade: cancel all of an event's bookings (safe to repeat) |
| `POST /internal/events/{event_id}/bookings/reschedule` | Services | Move all of an event's bookings (all or nothing) |

Clubs never call the booking endpoints directly. They book through the Event service, which checks their club role first.

### 8.4 Registration & Ticketing Service — `http://localhost:8003/api/v1`

| Method & path | Who | Purpose |
|---|---|---|
| `POST /registrations` | Student | `{"event_id": 1}`: take a seat and get a ticket. `400` full / cancelled / started, `404` unknown or unpublished, `409` already registered |
| `GET /registrations/me` | Logged in | Your registrations (`event_id`, `status_filter`: `confirmed`/`cancelled`) |
| `GET /registrations/{id}` | Owner / Admin | One registration |
| `POST /registrations/{id}/cancel` | Owner | Cancel before the event starts: seat released, ticket invalid |
| `GET /registrations/{id}/ticket` | Owner / Admin | Ticket with `qr_png_data_uri` (PNG data URI, usable directly in `<img src>`) |
| `GET /events/{event_id}/seats` | Logged in | `capacity`, `registered`, `seats_left`, `is_full` |
| `GET /events/{event_id}/registrations` | Organisers / Admin | Registrations with student name, email and university ID (`status_filter`) |
| `POST /internal/events/{event_id}/registrations/cancel` | Services (`X-Service-Key`) | Cascade: cancel all registrations of a cancelled event (safe to repeat) |
| `POST /internal/events/{event_id}/capacity-check` | Services | `{"capacity": 30}` → `409` if more students are registered |

### 8.5 Attendance & Certification Service — `http://localhost:8004/api/v1`

| Method & path | Who | Purpose |
|---|---|---|
| `GET /events/{event_id}/check-in` | Organisers / Admin | Is check-in open; `opens_at` / `closes_at` |
| `POST /events/{event_id}/check-in/open` | Organisers / Admin | Open check-in (published events, within the window; `reason`: `too_early`, `event_ended`, `not_published`) |
| `POST /events/{event_id}/check-in/close` | Organisers / Admin | Close check-in |
| `POST /events/{event_id}/check-ins` | Organisers / Admin | `{"ticket_code": "K7QX-9MPA-3TRZ", "method": "qr" \| "manual"}` → student name, `late`, `certificate_status`, `checked_in_count`. Rejections: `404`/`409` with `reason` |
| `GET /events/{event_id}/check-ins` | Organisers / Admin | Everyone checked in (newest first) with names and certificate status |
| `GET /events/{event_id}/check-ins/summary` | Organisers / Admin | Live counts: `checked_in`, `registered`, `qr_count`, `manual_count`, `last_check_in_at`, open state |
| `GET /certificates/me` | Logged in | Your certificates (`status`: `pending` / `issued` / `failed`, `download_url`) |
| `GET /certificates/{certificate_uid}/download` | Owner only | The PDF (`404` for anyone else) |

Registration service addition (internal): `POST /internal/tickets/check-in` with `{"ticket_code", "event_id"}` → always `200` with `result`: `accepted`, `already_checked_in`, `wrong_event`, `cancelled` or `not_found`.

### 8.6 Feedback & Evaluation Service — `http://localhost:8005/api/v1`

| Method & path | Who | Purpose |
|---|---|---|
| `POST /surveys` | Organisers / Admin | `{"event_id", "title", "description", "questions": [{"text", "type": "rating" \| "text", "required"}]}`: one survey per event (`409 survey_exists`) |
| `GET /events/{event_id}/survey` | Logged in | The survey (`404` with `reason: no_survey` if none) |
| `PATCH /events/{event_id}/survey` | Organisers / Admin | Edit text/questions (before the first response, else `409 has_responses`) or `{"is_open": false}` |
| `GET /events/{event_id}/survey/eligibility` | Logged in | `can_submit` plus `reason`: `no_survey`, `not_a_student`, `event_cancelled`, `already_submitted`, `survey_closed`, `event_not_ended`, `not_attended` (and your response, if any) |
| `POST /events/{event_id}/survey/responses` | Students who attended | `{"rating": 1-5, "comment": "...", "answers": {"q1": 4, "q2": "text"}}`, once, after the event |
| `GET /events/{event_id}/survey/report` | Organisers / Admin | Average, count, distribution (+%), response rate, per-question results, anonymous comments |
| `GET /reports/feedback` | Admin | System-wide: totals, overall distribution, average and response count per event |

Attendance service addition (internal): `GET /internal/events/{event_id}/attendance/{user_id}` → `{"attended": true/false, "checked_in_at": ...}`.

### 8.7 Frontend Pages

| Page | Who | Purpose |
|---|---|---|
| `/index.html` | Logged in | Browse/search clubs, apply to join, see application statuses, jump to a club's events. Visitors see a log-in prompt |
| `/pages/login.html`, `/pages/register.html` | Public | Log in / create a student account |
| `/pages/events.html` | Logged in | Browse and search published events (filter by club, include past events) |
| `/pages/event.html?id=…` | Logged in | Event details and live seat count. Students register / cancel and open their ticket. After an event, attendees get a star-rating feedback form. Organisers also get publish/cancel actions, **Run check-in**, **Feedback & report**, resource booking with live availability, and the registration list |
| `/pages/my-tickets.html` | Students | Upcoming and past registrations; show the QR ticket and code; cancel before the event; **Give feedback** for events you attended; **My certificates** with PDF download |
| `/pages/check-in.html?event_id=…` | Organisers / Admin | Open/close check-in, scan QR codes with the device camera or type codes, instant green/red result with reason (plus sound/vibration), live count vs. registrations, recent check-ins |
| `/pages/manage-events.html` | Presidents / Committee Leaders / Admin | List all of a club's events (incl. drafts), create and edit events |
| `/pages/admin-resources.html` | Admin | Add/edit/remove/restore resources; view and cancel all bookings |
| `/pages/feedback.html?event_id=…` | Organisers / Admin | Create the survey (with a question builder), open/close it, and see the report: average with stars, response count and rate, distribution bars, per-question results, anonymous comments |
| `/pages/admin-reports.html` | Admin | System-wide feedback: overall average, distribution, and every event's response count and average (filter by club) |

---

## 9. Implementation Status

| Sprint | Scope | Status |
|---|---|---|
| 0 | Repository foundation: structure, configuration, README | ✅ Done |
| 1 | Shared core (config, DB, JWT, RBAC) + **Club & Membership** service + `init_db` / `seed` scripts + auth pages | ✅ Done |
| 2 | **Resource & Equipment** (atomic booking) + **Event Management** + event/resource pages | ✅ Done |
| 3 | **Registration & Ticketing** (capacity, QR tickets) + cancellation cascade and capacity checks | ✅ Done |
| 4 | **Attendance & Certification** (QR/manual check-in, PDF certificates) | ✅ Done |
| 5 | **Feedback & Evaluation** (surveys, rating reports) | ✅ Done |
| 6 | Frontend polish, Postman collection, performance & end-to-end testing | ⏳ Next |

Services that are not implemented yet are skipped by `run_all` and get an empty schema from `init_db`. The Postman collection arrives in Sprint 6.
