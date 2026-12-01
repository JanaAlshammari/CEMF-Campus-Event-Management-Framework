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
9. [Troubleshooting](#9-troubleshooting)
10. [Implementation Status](#10-implementation-status)

---

## 1. Project Overview & Scope

### 1.1 Purpose

CEMF puts the whole lifecycle of a club event in one place:

> club profile → membership → event creation → resource booking → registration & QR ticket → check-in → PDF certificate → feedback & reports

### 1.2 User Roles

| Role | Scope | Main permissions |
|---|---|---|
| **Student** | Global | Register an account; browse and search clubs and published events; apply to clubs with the **application form** (4 questions in English and Arabic, details prefilled from their profile; max **1 pending** application per club); register for events (max **1 seat** per event, capacity enforced); cancel a registration; view/download QR tickets; download **only their own** certificates; submit feedback **once**, **after** the event ends, and **only if they attended**. |
| **Club Committee Leader** | Per club | Event organizer for their club: create/edit/publish/cancel club events; **request venues and equipment** for them (time slots with setup and clean-up, approved by an admin) and withdraw or release them; open check-in, scan QR codes or enter ticket codes manually, see the live check-in count; create surveys; view registration, attendance and feedback reports for the club's events; **accept/reject membership applications** together with the President; post **club announcements** (public or members-only); add and remove members of **the committees they lead**; chat in the club's **Leadership** group and in their committee's group. |
| **Club President** / **Vice President** | Per club | Everything a Committee Leader can do for their club, **plus**: edit the club profile (name, description, activities, logo); accept/reject membership applications; view the member list; assign/remove the Committee Leader role for club members; **create, rename and delete committees** and choose their leaders; read and post in **every** chat group of the club and delete any message in it. The **Vice President** has exactly the same club permissions (management, official announcements, chats); only the president or an admin appoints or removes the vice president (at most one per club). |
| **System Administrator** | Global | Create/update/deactivate users and assign roles; create/update/deactivate clubs; manage the **venue and equipment inventory** (rooms, halls, labs, and equipment with units in stock); **approve or reject clubs' booking requests** (with a note to the club); view/cancel any event or booking; system-wide event/feedback reports. |

> **Note:** *Student* and *Admin* are account-level roles. *Club President*, *Vice President* and *Club Committee Leader* are **club-scoped** roles stored on the student's membership in a specific club. One student can be a President of one club and an ordinary member of another.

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
| Club-scoped | `member`, `committee_leader`, `vice_president`, `president` | `Membership.club_role` for **accepted** members of one club | Resolved live by the Club service. Other services call `GET /api/v1/clubs/{club_id}/access`, forwarding the user's token |

Club roles are deliberately **not** stored in the JWT. A token lives for 8 hours, and a president can promote or demote a committee leader at any moment, so club roles are always looked up live. The `/access` response returns both levels together:

```json
{ "club_id": 1, "user_id": 3, "global_role": "student",
  "membership_status": "accepted", "club_role": "committee_leader",
  "can_manage_events": true, "can_manage_club": false }
```

| Permission (for one club) | Admin | President / Vice President | Committee Leader | Member |
|---|---|---|---|---|
| `can_manage_events`: create/edit events, bookings, check-in, surveys, reports | ✅ | ✅ | ✅ | ❌ |
| `can_review_applications`: see application answers, accept/reject applicants | ✅ | ✅ | ✅ | ❌ |
| `can_manage_club`: edit profile, member list, assign leaders, set up committees | ✅ | ✅ | ❌ | ❌ |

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
| Event capacity and max 1 registration per student per event | `400` when full, `409` on duplicate. The Registration service keeps a **seat row per event** (`event_seats`: capacity + closed flag). Each registration locks that row (`SELECT … FOR UPDATE`), counts the confirmed seats and inserts, all in one short transaction with **no calls to other services while locked**, so simultaneous students can never overfill an event (verified: 100 simultaneous requests for 60 seats → exactly 60). A partial unique index also guarantees one confirmed registration per student per event. Registration closes when the event starts |
| Cancelling a registration or an event | Registration/booking → `Cancelled`, ticket `is_valid = false`, seat/resource released. Students can cancel their own registration until the event starts, and may register again later |
| Changing event capacity | Every change is sent to the Registration service **before** the event saves it, and applied there under the same seat-row lock as registrations. Lowering it below the number already registered → `409` and nothing changes. If a later step of the edit fails, the old capacity is restored |
| QR tickets | Every registration gets a random, human-friendly code (e.g. `K7QX-9MPA-3TRZ`, no look-alike characters). The QR code encodes **only** this code; only the ticket's owner can open it |
| Max 1 check-in per ticket (`QR` or `manual`) | Organisers **open check-in** (from `CHECKIN_OPENS_MINUTES_BEFORE` before the start until the event ends). The Registration service validates the ticket and marks it used in **one atomic UPDATE** (`WHERE checked_in_at IS NULL`), so simultaneous scans of the same ticket can't both succeed; the Attendance table's unique constraints are a second guard. Rejections return `404`/`409` with `{"detail": "...", "reason": "..."}`: `not_found`, `wrong_event`, `cancelled`, `already_checked_in`, `check_in_closed`, `event_cancelled` |
| Certificate | **Attendance threshold:** the student checked in no later than `CERTIFICATE_MAX_LATE_MINUTES` (default 30) after the event's start. Then a certificate with a unique id (e.g. `CEMF-2026-7KQ2-M9XA`) is created with the check-in, and its PDF (ReportLab) is rendered in a **background task after the scanner already got its response**, so check-ins are never delayed. If rendering fails, the PDF is produced on the owner's next download. **Only the owner** can list or download it (`404` for everyone else, including organisers) |
| Feedback | One survey per event, created by the club's organisers: a required overall rating (1–5), an optional comment and up to 10 extra `rating`/`text` questions. A student can submit **only after the event ends** (`400 event_not_ended`), **only if they checked in**, verified live with the Attendance service (`403 not_attended`), and **only once** (`409 already_submitted`, also a unique constraint so simultaneous double-submits can't both be saved). Questions are locked after the first response; the survey can still be closed/reopened. Reports show **average rating, response count and 1–5 distribution** (counts and %), response rate vs. attendees, per-question results, and **anonymous** comments. Admins get a system-wide report |
| Venue & equipment bookings | **Time slots, not whole days.** A booking holds a venue or equipment from the start of **setup** to the end of **clean-up** around its event (default 30 minutes each side, at most 6 hours each; the slot must cover the event: `400 slot_must_cover_event` / `buffer_too_long`). As soon as a slot ends, another event can use the same room or equipment (back-to-back slots such as 09:30–12:30 then 12:30–15:00 are allowed). **Venues** (room, hall, lab, other) are booked whole; **equipment** has a quantity in stock, and overlapping bookings share it: the free units are the stock minus the most units in use *at the same moment* during the slot. A request is refused with `409 resource_busy` / `409 insufficient_quantity` when the venue is taken or not enough units are free, `409 already_requested` if the event already has that resource. Checks and saves are atomic in PostgreSQL: the resource row is locked (`SELECT … FOR UPDATE`), and an **exclusion constraint** (`btree_gist`) rejects any overlapping approved booking of a venue (or single-unit equipment) at the database level, so simultaneous requests can never double-book |
| Booking approval | Clubs' requests start **Pending approval** and don't hold the slot yet; an admin **approves** them (checked again under the lock: `409` if the venue or the units were taken meanwhile; `409 not_pending` if already decided) or **rejects** them, optionally with a note. The requester and the club's president and vice president get a notification either way, and the club sees the status and note on its bookings. An admin's own requests are approved at once. Organisers can withdraw a pending request or release an approved booking. Removing a resource is refused while it has upcoming approved or pending bookings; equipment stock can't be lowered below the units approved for one moment (`409 quantity_in_use`) |
| Event visibility | Students see **published** events only; drafts are visible only to the club's President / Committee Leaders and admins |
| Event dates | All fields required, start must be in the future, `end_time > start_time`; times are sent with a timezone (ISO 8601) and stored in UTC |
| Event time change | All of the event's bookings and requests move with it, **each keeping its setup and clean-up time**, all or nothing (`409` if an approved resource is busy at the new time; the event stays unchanged) |
| Event cancellation | 1) releases all resource bookings, 2) closes the event's seats and cancels all registrations (`cancel_reason = event_cancelled`, tickets invalid), so no registration can slip in afterwards, 3) marks the event `cancelled`. Steps 1–2 are idempotent: if a service is unreachable, the event is not marked cancelled (`503`) and the request can simply be retried |
| Colleges & favorites | Clubs belong to a **college** (admin-managed list with English, short and Arabic names); the Clubs page has tabs **All** + one per college. Any student can **favorite** any club without being a member (star on club cards and profiles, *My favorites* filter); favorites will also drive notifications about the club's announcements and events. A college that still has clubs can't be deleted (`409`), so no club silently loses its college |
| Student profiles | Every user has a profile (*My profile* in the header): name, major, college, department, bio, photo, optional **LinkedIn** and **X** links (only real linkedin.com / x.com links are accepted, always stored as `https://`; `@handle` works for X), and their clubs with roles. **Email and university ID never appear on a profile**, and the favorites list is visible only to its owner. Member names across the app (club members, leaders, post authors, applicants) open the person's profile |
| Club application form | Students apply with one form for every club: their **details prefilled from their profile** (name, email and university ID shown; major, college and department editable, optionally saved back to the profile) and **4 questions shown in English and Arabic** (*Why did you choose this club?*, *What will you add to the club?*, *Suggest an event idea the club could organize.*, and an optional *Additional info about yourself*), answered in either language (max 1000 characters each). The first three are required (`400 answers_required`), and so is a major (`400 major_required`). Each application stores the question text with the answer and a snapshot of the details, so it reads the same later even if the questions or the profile change. The **president and committee leaders** review applications (the first decision wins; the reviewer is recorded and shown). Managing members and roles stays with the president. The questions are defined once in `services/club_service/application_questions.py` |
| Announcements vs. member posts | Two kinds of club content are kept apart. **Announcements** are official news posted *as the club* by its president, committee leaders or an admin, each with an **audience**: **Public** (workshops, events, open volunteer calls: every student sees them on the club page's *Announcements* tab and in the campus-wide **Announcements** feed, which has college tabs and club and type filters) or **Members only** (seen only by the club's accepted members and admins; non-members get `includes_members_only: false`). Each has a type (*announcement*, *workshop / event*, *volunteer call*) and can link one of the club's events. **Member posts** (*Member posts* tab) are written by members as themselves. Club chat groups are a separate feature (below) |
| Committees | A club's **committees** (e.g. *Media*, *Events*) are set up by the **president or an admin**: name (unique per club, case-insensitive), optional description and a **leader**, who must already have the Committee Leader role (`400 not_committee_leader`). The president, admins and **the committee's own leader** add and remove its members (accepted club members only: `400 not_a_member`, `409 already_in_committee`); a member can leave a committee. When a leader loses the Committee Leader role (or becomes president or vice president) they stop leading their committees. Club members and admins can see the committee list |
| Club chat groups (Messages) | Every club has three kinds of chat groups: **Club members** (every accepted member), one group **per committee** (its members, its leader and the president) and **Leadership** (the president and the committee leaders). **Access is checked on every request against the current membership, role and committee**, so a student only ever sees and opens groups they belong to (`403` otherwise, also for pending applicants); losing a role or leaving a committee removes access at once. Authors edit and delete their own messages (1–2000 characters, marked *edited*); the president deletes any message in the club. **Admins** can read a club's groups and delete messages (moderation) but don't post. Groups of an inactive club are read-only (`409 club_inactive`). Unread counts are kept per user and group; your own messages count as read. Deleting a committee deletes its group and messages |
| Notifications | A **bell** in the header shows the unread count (checked every minute and when the tab is opened again); the **Notifications** page lists them, opens each one's link (marking it read) and has **Mark all as read**. A user is notified when their **application is accepted or rejected**, and when a club they **joined** or **favorited** posts an **announcement** or **volunteer call** or **publishes an event**. Members-only announcements notify members only; the person who caused a notification never gets it; deactivated users get none. Notifications are saved in the same transaction as the action. Publishing an event is reported by the Event service to the Club service's internal endpoint in the background, so the publish never fails because of notifications |
| Club posts | Each club has a **Posts** feed that **every logged-in student can read**, members or not (also shown on the author's profile). **Only accepted members can post** in a club (`403 members_only` otherwise); authors edit their own posts (marked *edited*); the author, the president, committee leaders and admins can delete. Posts in inactive clubs are hidden. Official announcements posted as the club are a separate feature |
| Club profiles | Every club has a profile page: description, activities, **founded year**, **college / department**, **achievements & milestones** (year, title, details), **current leadership** (president + committee leaders, names only) and **past leaders** (including leaders from before CEMF). Presidents and admins edit it. When an admin replaces a president, the outgoing president is added to the past-leaders list automatically with their term |
| Club feedback trends | Feedback is also reported **per club** over time: every event in date order, monthly averages and a trend that compares the club's latest 3 events (with feedback) with the 3 before them. A drop of half a star or more is flagged **declining** (a rise of half a star, **improving**). Visible to the club's organisers and admins; admins also see all clubs side by side, declining first |
| Certificates by email | After an event ends, an organiser clicks **Issue & email certificates**: attendance is finalised and every verified attendee (checked in within the attendance threshold) is emailed their PDF at the address registered on their account. It returns at once and sends in the background; each certificate records `sent` / `failed` (+ error). Running it again only sends what hasn't been sent (failed emails are retried). Certificates created at check-in are reused, not duplicated |
| Standard certificate template | One layout for every club; only the **student name**, **event title & date** and **club name** change. Long names and titles shrink to fit their line, so the layout never breaks |
| Certificates with Arabic names | Names, event titles and club names in Arabic (or any non-Latin script) are drawn with the bundled **Amiri** font (SIL Open Font License) after joining the letters (`arabic-reshaper`) and right-to-left ordering (`python-bidi`); Latin text keeps Helvetica |

### 1.5 Performance Targets

| Action | Target | Measured with 100 concurrent users* (p95) |
|---|---|---|
| Normal page/API action | < 2.0 s | 16–43 ms (browse clubs/events, seats, tickets, certificates, feedback) |
| Event registration | < 1.0 s | 472 ms while all 100 users register **at the same moment** (max 504 ms); ~20 ms on its own |
| QR check-in | < 500 ms | 283 ms with 10 scanners at once (4 services per check-in); ~30 ms on its own |
| Ticket generation | < 1.5 s | 16 ms (QR PNG) |
| PDF certificate (non-blocking) | < 3.0 s | rendered in the background a few ms after the check-in response |
| Failure response | < 3.0 s | downstream timeout 2.5 s → `503` |
| Capacity | ≥ 100 concurrent users, up to 50 GB storage | 100 users: **0 errors** in 4,728 requests, all targets met (`python -m scripts.load_test`); storage is plain files on disk, limited only by the disk |

\* Windows laptop, all six services (one process each) and PostgreSQL on one machine. Getting here took four fixes found by measuring, all now in the code: service URLs use `127.0.0.1` instead of `localhost` (IPv6 fallback cost ~2 s per call); all HTTP clients share one TLS context (each new `httpx` client loaded the CA bundle, ~0.4 s); the seat lock no longer calls another service while held; and the database-session dependency is async, so a burst of requests can't deadlock the connection pool (see [Troubleshooting](#9-troubleshooting)).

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
├── .gitignore, .gitattributes
├── pyproject.toml                ← Black + pytest configuration
├── .flake8                       ← Flake8 configuration
├── conftest.py                   ← points every test at the cemf_test database
│
├── shared/                       ← small common library used by every service
│   ├── config.py                 ← settings loaded from .env
│   ├── database.py               ← SQLAlchemy engine/session per service schema
│   ├── security.py               ← bcrypt hashing, JWT creation/verification
│   ├── auth.py                   ← current user, global roles, internal service key
│   ├── errors.py                 ← standard JSON errors ({"detail", "reason"})
│   ├── service_client.py         ← pooled httpx client for service-to-service calls
│   ├── clients.py                ← Club and Event gateways used by several services
│   ├── schemas.py                ← Page, club-access contract
│   ├── storage.py                ← validated uploads, files on disk
│   ├── app_factory.py, enums.py, query.py, testing.py
│   └── tests/
│
├── services/                     ← one folder per independent service
│   ├── club_service/             ← 1. Club & Membership + Auth/RBAC   (port 8001)
│   │   ├── main.py               ← FastAPI app entry point
│   │   ├── database.py           ← binds the service to its schema (club_svc)
│   │   ├── models/               ← SQLAlchemy models (User, Club, Membership)
│   │   ├── schemas/              ← Pydantic request/response schemas
│   │   ├── services/             ← business logic (+ gateways to other services)
│   │   ├── routes/               ← FastAPI routers (/api/v1/..., /api/v1/internal/...)
│   │   └── tests/                ← pytest tests for this service
│   ├── event_service/            ← 2. Event Management                (port 8002)
│   ├── registration_service/     ← 3. Registration & Ticketing        (port 8003)
│   ├── attendance_service/       ← 4. Attendance & Certification      (port 8004)
│   │   └── assets/fonts/         ← Amiri font (Arabic) for certificates + licence
│   ├── feedback_service/         ← 5. Feedback & Evaluation           (port 8005)
│   └── resource_service/         ← 6. Resource & Equipment            (port 8006)
│       (each: main.py, database.py, models/, schemas/, services/, routes/, tests/)
│
├── frontend/                     ← responsive Tailwind CSS web UI     (port 5500)
│   ├── index.html                ← clubs (home)
│   ├── pages/                    ← login, events, tickets, check-in, management, admin…
│   ├── assets/                   ← logo (light + dark versions), favicon
│   ├── css/theme.css             ← brand colours, light/dark palettes, fonts
│   └── js/                       ← config (service URLs), API client, auth + header, theme
│
├── scripts/
│   ├── init_db.py                ← creates the 6 schemas and all tables
│   ├── seed.py                   ← demo accounts, clubs, resources, events, feedback
│   ├── run_all.ps1 / run_all.sh  ← start all services + frontend
│   ├── build_postman.py          ← generates (and --check runs) the Postman collection
│   └── load_test.py              ← 100-concurrent-user load test
│
├── tests_e2e/                    ← end-to-end test across all six running services
├── postman/                      ← Postman collection + environment
├── docs/                         ← SRS, SPMP, diagrams and other project documents
└── storage/                      ← uploaded logos & generated certificates (git-ignored)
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
| `httpx`, `certifi` | REST calls between services (one shared TLS context) |
| `qrcode[pil]` | Ticket QR codes |
| `reportlab` | PDF certificates |
| `arabic-reshaper`, `python-bidi` | Correct Arabic text on certificates |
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
| `EMAIL_BACKEND` | `auto` (default): real SMTP if `SMTP_HOST` is set, otherwise **no email is sent**: each message is saved as an `.eml` file in `storage/outbox/` (open it with any mail program) and logged. Also `smtp`, `console`, `memory` (used by the tests) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD` | Your mail server, e.g. port `587` with STARTTLS (`SMTP_USE_TLS=true`) or `465` with `SMTP_USE_SSL=true`. Leave `SMTP_HOST` empty during development |
| `SMTP_FROM` | Sender shown on certificate emails, e.g. `CEMF Certificates <no-reply@your-university.edu>` |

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
                              # and adds new columns to existing tables after an upgrade (data is kept)
python -m scripts.seed        # creates demo accounts and sample data
```

Seeded demo accounts. All of them use the password set in `SEED_DEFAULT_PASSWORD`:

| Role | Email | Demo data |
|---|---|---|
| System Administrator | `admin@example.edu` | Global admin |
| Club President | `president@example.edu` | President of *Computer Science Club* |
| Club Vice President | `vp@example.edu` | Vice President of *Computer Science Club* (same permissions as the president) |
| Club Committee Leader | `leader@example.edu` | Committee Leader of *Computer Science Club* |
| Student | `student@example.edu` | Has a **pending** application to *Computer Science Club* |
| Student (member) | `member@example.edu` | Ordinary member of *Computer Science Club* (can be promoted) |

Also created:

- **Colleges (placeholders):** 7 colleges with English, short and Arabic names, to be replaced with the real list
- **Clubs:** *Computer Science Club*, *Photography Club*, *Debate Club*, *Medical Society*, *Robotics Club*, each linked to a college with a demo profile (founded year, achievements, past leaders) to be replaced with the real club data
- **Favorites:** Noura (`student@`) has favorited Photography and Debate; Fahad (`member@`) Robotics
- **Profiles & posts:** the demo students have majors, colleges, bios and some LinkedIn / X links; the Computer Science Club feed has 3 posts (one in Arabic)
- **Announcements:** the Computer Science Club has a public workshop announcement linked to *Intro to Python Workshop*, a members-only meeting (in Arabic) and a public volunteer call; the Photography Club has a public photo walk. They create the matching notifications (e.g. Noura gets the photo walk because she favorited the Photography Club). Re-seeding doesn't repeat them
- **Committees & chat groups:** the Computer Science Club has a *Media* committee (led by Omar, with Fahad) and an *Events* committee (no leader yet), and a few messages in *Club members* (one in Arabic), *Media* and *Leadership*. Log in as `member@` (Club members + Media), `leader@` (also Leadership) or `president@` (every group) to compare. Re-seeding doesn't repeat them
- **Application:** new demo applications get application-form answers (one in Arabic), so the president and Omar (committee leader) can review a complete example. Re-seeding doesn't change an existing application
- **Venues & equipment:** Main Auditorium (hall, 400), Seminar Room 101 (room, 40), Computer Lab 3 (lab, 30); Portable Projector (4 in stock), Sound System (2), Wireless Microphone (6). Seminar Room 101 is **approved** for the workshop (with 30 minutes of setup and clean-up), and the draft hackathon meeting has two requests **waiting for approval** (Computer Lab 3 and 2 projectors), so the admin's approval queue can be demoed straight away
- **Events (Computer Science Club):** *Intro to Python Workshop* (published, 10 days ahead, Seminar Room 101 booked) and *Hackathon Planning Meeting* (draft, 14 days ahead)
- **Registrations:** `student@example.edu` and `member@example.edu` are registered for the workshop, each with a QR ticket
- **Feedback history:** 4 older finished Computer Science Club events with attendance and ratings that dip, so the club feedback page shows a timeline and the **declining** flag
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

> **Look and feel:** the brand colours are deep purple `#400080` and yellow `#ffcc00`; English text uses *Plus Jakarta Sans* and Arabic text *IBM Plex Sans Arabic* (both from Google Fonts). The moon/sun button in the header switches between light and dark mode; the choice is remembered in the browser (until then the device setting is used). All colours are defined once in `frontend/css/theme.css`, so pages keep using normal Tailwind classes (`bg-surface`, `text-slate-600`, `bg-brand-600 text-on-brand` …) and both modes follow automatically; avoid hard-coded colours such as `bg-white` or hex values. The interface is in English; any Arabic text people write (club details, answers, comments) is detected automatically and shown right-to-left.
>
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

The collection is a runnable tour of all six services: 97 requests in 8 folders (authentication, clubs, resources, events, registration, attendance, feedback, clean-up). Each request checks its status code and saves tokens/ids for the next ones.

1. Seed the demo data and start all services.
2. Open Postman → **Import** → select `postman/CEMF.postman_collection.json` and `postman/CEMF.local.postman_environment.json`.
3. Choose the **CEMF Local** environment (top-right) and set `demo_password` to your `SEED_DEFAULT_PASSWORD`. The file deliberately contains no real password.
4. Run the folders in order, or the whole collection with the **Collection Runner**. It creates one demo event and cancels it at the end, so it can be run again.

The collection is generated from `scripts/build_postman.py`. After changing an endpoint, update the request there and regenerate. `--check` runs the same requests from Python against the running services, so you can verify the collection without Postman:

```bash
python -m scripts.build_postman            # regenerate the JSON files
python -m scripts.build_postman --check    # regenerate + run all 97 requests
```

### 5.6 End-to-End Test (all six services)

`tests_e2e/` drives one complete lifecycle through the real services:
- Admin creates a club → a student applies → the president accepts and promotes them to Committee Leader.
- The leader creates an event, requests a free hall and equipment for it, and publishes; the admin approves the hall.
- Students register; capacity and duplicate checks are exercised.
- QR and manual check-in; a duplicate scan is rejected.
- A PDF certificate is issued (owner-only download).
- Feedback is refused before the event ends and from a non-attendee, accepted after; the report is checked.
- A second event is cancelled and its registrations and booking are cascaded.

```bash
# start all services first (scripts/run_all.ps1 or run_all.sh), then:
pytest tests_e2e -v        # ~2 minutes: it waits for a short real event to end
```

It is skipped when the services aren't running, and it isn't part of the default `pytest` run. It creates uniquely named data, so it can run repeatedly.

### 5.7 Load Test (100 concurrent users)

```bash
python -m scripts.load_test                         # 100 users, 60 s of browsing
python -m scripts.load_test --users 150 --duration 120
```

The test has three phases:
1. **Simultaneous registration:** all users register at the same moment for an event with seats for 60% of them. Exactly that many must succeed.
2. **Concurrent check-in:** 10 scanners check in every ticket, which also queues the background certificates.
3. **Browsing:** every user keeps browsing (clubs, events, seats, tickets, certificates, feedback) with realistic pauses.

It prints p50/p95/max per action against the SRS targets and exits with code 1 if any target is missed, more than 1% of requests fail, or capacity is exceeded. Load-test accounts stay in the database; `python -m scripts.init_db --reset` followed by `python -m scripts.seed` removes them.

### 5.8 Code Formatting & Linting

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
| `GET /clubs` | Logged in | Browse/search active clubs (`q`, `college_id`, `favorites=true`, `limit`, `offset`; admins: `include_inactive`). Each club includes `college_id`, `college_short_name`, `college_name_ar` and the caller's `is_favorite` |
| `GET /profiles/me` | Logged in | Your profile, including your email and favorite clubs |
| `PATCH /profiles/me` | Logged in | Edit `full_name`, `major`, `college_id`, `department`, `bio`, `linkedin_url`, `x_url` (links validated and normalised; `""` clears) |
| `PUT /profiles/me/avatar`, `DELETE /profiles/me/avatar` | Logged in | Upload (PNG/JPEG, max 2 MB) or remove your photo |
| `GET /profiles/{user_id}` | Logged in | A member's profile and clubs (no email, university ID or favorites; deactivated users: admins only) |
| `GET /profiles/{user_id}/avatar` | Public | Profile photo (public so `<img>` tags can load it) |
| `GET /profiles/{user_id}/posts` | Logged in | Their club posts, newest first |
| `GET /clubs/{id}/roster` | Logged in | Accepted members (president, leaders, members) with names, majors and photos; no contact details |
| `GET /clubs/{id}/posts` | Logged in | Club feed, newest first (public to all students) |
| `POST /clubs/{id}/posts` | Members | Share a post (1–2000 characters); non-members get `403 members_only` |
| `PATCH /clubs/{id}/posts/{post_id}` | Author | Edit your post |
| `DELETE /clubs/{id}/posts/{post_id}` | Author / President / Committee Leader / Admin | Remove a post |
| `GET /announcements` | Logged in | Campus feed: **public** announcements of active clubs, newest first (`college_id`, `club_id`, `kind`, `limit`, `offset`); `mine=true` gives your clubs' announcements (members-only included) plus your favorite clubs' public ones, and `audience=public\|members` filters them |
| `GET /announcements/clubs` | Logged in | Clubs for the feed's club filter, by name: all active clubs, or with `mine=true` the ones you joined (`is_member`) or favorited (`college_id` narrows it) |
| `GET /clubs/{id}/announcements` | Logged in | The club's announcements: public for everyone, members-only too for members and admins (`includes_members_only`); `audience=public\|members` shows one kind |
| `POST /clubs/{id}/announcements` | President / Committee Leader / Admin | `{"title", "body", "audience": "public" \| "members", "kind": "general" \| "workshop" \| "volunteer_call", "event_id"}`: posts as the club and notifies its audience |
| `PATCH /clubs/{id}/announcements/{announcement_id}`, `DELETE …` | President / Committee Leader / Admin | Edit (no new notifications) or remove |
| `GET /notifications` | Logged in | Your notifications, newest first (`unread_only`, `limit`, `offset`) with `unread_count` |
| `GET /notifications/unread-count` | Logged in | `{"unread_count"}` for the header bell |
| `POST /notifications/{id}/read`, `POST /notifications/read-all` | Logged in | Mark one, or all, as read |
| `GET /clubs/{id}/committees` | Club members / Admin | Committees with `leader`, `member_count`, `is_member`, what you may do (`can_manage`, `can_manage_members`) and `channel_id` if you can open its chat group |
| `POST /clubs/{id}/committees` | President / Admin | `{"name", "description", "leader_user_id"}`: adds a committee and its chat group |
| `PATCH /clubs/{id}/committees/{committee_id}`, `DELETE …` | President / Admin | Rename, change the leader (`null` removes it), or delete (with its chat group) |
| `GET /clubs/{id}/committees/{committee_id}/members` | Club members / Admin | The leader and the members |
| `GET /clubs/{id}/committees/{committee_id}/candidates` | President / Admin / that committee's leader | Club members not yet in it |
| `POST /clubs/{id}/committees/{committee_id}/members` | President / Admin / that committee's leader | `{"user_id"}`: add a club member |
| `DELETE /clubs/{id}/committees/{committee_id}/members/{user_id}` | President / Admin / that committee's leader, or the member themselves | Remove from (or leave) the committee |
| `GET /chat/channels` | Logged in | **Your** chat groups by club (members, committees, leadership) with `member_count`, `unread_count`, `last_message`, `can_post`; `club_id` for one club (admins use it to moderate) |
| `GET /chat/unread-count` | Logged in | Unread messages across your groups (header badge) |
| `GET /chat/channels/{id}`, `GET /chat/channels/{id}/members` | Members of the group / Admin | One group, and who is in it |
| `GET /chat/channels/{id}/messages` | Members of the group / Admin | Oldest first: the newest page, older with `before_id`, newer with `after_id` (`has_more`) |
| `POST /chat/channels/{id}/messages` | Members of the group | `{"body"}` (1–2000 characters) |
| `POST /chat/channels/{id}/read` | Members of the group / Admin | Mark read up to `message_id` (default: newest); never moves back |
| `PATCH /chat/messages/{id}` | Author | Edit your message |
| `DELETE /chat/messages/{id}` | Author / President / Admin | Delete a message |
| `PUT /clubs/{id}/favorite` | Logged in | Add the club to your favorites (no membership needed; repeating is harmless) |
| `DELETE /clubs/{id}/favorite` | Logged in | Remove it from your favorites |
| `GET /colleges` | Logged in | Colleges in tab order with `name`, `short_name`, `name_ar`, `sort_order`, `club_count` |
| `POST /colleges`, `PATCH /colleges/{id}` | Admin | Add / rename / reorder a college |
| `DELETE /colleges/{id}` | Admin | Remove a college without clubs (`409 college_has_clubs` otherwise) |
| `POST /clubs` | Admin | Create a club (optional `college_id`, `president_user_id`) |
| `GET /clubs/{id}` | Logged in | Full club profile: everything above plus `founded_year`, `college`, `department`, `achievements`, `leadership_history` and the current `leaders` (inactive clubs: admins only) |
| `PATCH /clubs/{id}` | President / Admin | Edit name, description, activities, `founded_year` (`null` clears it), `college_id` (`null` unlinks it; choosing one replaces any old free-text `college`), `department`, `achievements` `[{year, title, description}]`, `leadership_history` `[{name, role, term}]` (lists replace the stored list; max 50 items). `is_active`: admin only |
| `PUT /clubs/{id}/logo` | President / Admin | Upload logo (multipart `file`, PNG/JPEG, max 2 MB) |
| `GET /clubs/{id}/logo` | Public | Logo image (public so `<img>` tags can load it) |
| `PUT /clubs/{id}/president` | Admin | Assign president (previous president becomes a member) |
| `GET /clubs/{id}/access` | Logged in | Caller's global + club role and permissions for this club |
| `GET /clubs/{id}/application-form` | Logged in | The form: `questions` (`key`, `en`, `ar`, `required`, `max_length`), `applicant` (prefilled from the profile), `can_apply` and `blocked_reason` (`pending`, `member`, `not_student`, `club_inactive`) |
| `POST /clubs/{id}/applications` | Student | Apply: `{"answers": {"why_this_club": "…", "contribution": "…", "event_idea": "…", "about_you": "…"}, "major", "college_id", "department", "save_to_profile"}` (details optional, profile used otherwise). Max 1 pending per club (`409`) |
| `GET /memberships/me` | Logged in | Own applications: Pending / Accepted / Rejected |
| `GET /clubs/{id}/applications` | President / Committee Leader / Admin | List applications with `answers`, `applicant_details` and `decided_by` (`status_filter`, default `pending`) |
| `PATCH /clubs/{id}/applications/{application_id}` | President / Committee Leader / Admin | `{"decision": "accepted"}` or `{"decision": "rejected"}` |
| `GET /clubs/{id}/members` | President / Admin | Member list with club roles |
| `PUT /clubs/{id}/members/{user_id}/role` | President / Admin | `{"club_role": "committee_leader"}` or `{"club_role": "member"}` |
| `GET /internal/users/{id}` | Services (`X-Service-Key`) | Basic user info |
| `GET /internal/clubs/{id}/access/{user_id}` | Services (`X-Service-Key`) | A user's club access (background jobs) |
| `POST /internal/clubs/{id}/event-published` | Services (`X-Service-Key`) | The Event service reports a published event; the club's members and fans are notified (`{"notified": n}`) |

### 8.2 Event Management Service — `http://localhost:8002/api/v1`

Times are ISO 8601 **with a timezone**, e.g. `2026-12-10T16:00:00+03:00` or `2026-12-10T13:00:00Z`.

| Method & path | Who | Purpose |
|---|---|---|
| `GET /events` | Logged in | Browse/search **published** events (`q`, `club_id`, `start_time`, `end_time`, `upcoming` (default `true`), `limit`, `offset`) |
| `GET /events?include_unpublished=true&club_id={id}` | Organisers of that club / Admin | Also show drafts and cancelled events (admins may omit `club_id`) |
| `POST /events` | President / Committee Leader / Admin | Create a **draft** event (`club_id`, `title`, `description`, `location`, `start_time`, `end_time`, `capacity`) |
| `GET /events/{id}` | Logged in | Event details (drafts: organisers/admin only, otherwise `404`) |
| `PATCH /events/{id}` | Organisers / Admin | Edit; a time change moves all bookings, keeping their setup and clean-up time (`409` on conflict); capacity can't go below current registrations (`409`) |
| `POST /events/{id}/publish` | Organisers / Admin | Draft → published; afterwards the club's members and fans are notified (background call to the Club service; a failure is logged and never undoes the publish) |
| `POST /events/{id}/cancel` | Organisers / Admin | `{"reason": "..."}`: release all resources, cancel all registrations (tickets invalid), then cancel the event |
| `GET /events/{id}/bookings` | Organisers / Admin | Venues and equipment requested for the event, with status (`pending`, `confirmed` = approved, `rejected` with the admin's note, `cancelled`) |
| `POST /events/{id}/bookings` | Organisers / Admin | `{"resource_id", "quantity", "start_time", "end_time", "notes"}`: request a venue or equipment for a slot covering setup + event + clean-up (default: 30 minutes each side). Pending until an admin approves (an admin's own request is approved at once). `409 resource_busy` / `insufficient_quantity` / `already_requested`, `400 slot_must_cover_event` / `buffer_too_long` |
| `POST /events/{id}/bookings/{booking_id}/cancel` | Organisers / Admin | Withdraw a request or release an approved booking |
| `GET /clubs/{id}/bookings` | Organisers / Admin | The club's upcoming bookings and requests with each event's title and time |

"Organisers" = the event club's President and Committee Leaders, checked live through the Club service.

### 8.3 Resource & Equipment Service — `http://localhost:8006/api/v1`

| Method & path | Who | Purpose |
|---|---|---|
| `GET /resources` | Logged in | Search (`q`, `resource_type`, `venues=true\|false`, `min_capacity`, `limit`, `offset`); with `available_from` + `available_to`, only resources with at least `quantity` units free for that whole window (`available_quantity`). Admins: `include_inactive` |
| `GET /resources/schedule?start_time=…&end_time=…` | Logged in | Every active resource (venues first) with its approved and pending slots in the window (up to 31 days) and the units free for the whole window (`venues=true\|false`) |
| `GET /resources/{id}` | Logged in | Resource details |
| `GET /resources/{id}/availability?start_time=…&end_time=…&quantity=…` | Logged in | `total_quantity`, `available_quantity`, `is_available`, approved slots (`busy`) and requests waiting (`pending`) in that window |
| `POST /resources` | Admin | Add (`name`, `resource_type`: `room`/`hall`/`lab`/`other` (venues) or `equipment`, `location`, `capacity`, `quantity` in stock (equipment; venues are always 1), `description`) |
| `PATCH /resources/{id}` | Admin | Edit, or re-activate with `{"is_active": true}`; stock can't go below the units approved for one moment (`409 quantity_in_use`) |
| `DELETE /resources/{id}` | Admin | Remove (deactivate, history kept). `409` while it has upcoming approved or pending bookings |
| `GET /bookings` | Admin | All bookings (`resource_id`, `event_id`, `club_id`, `status_filter` (e.g. `pending` for the approval queue), `start_time`, `end_time`) |
| `GET /bookings/{id}` | Admin | One booking |
| `POST /bookings/{id}/approve`, `POST /bookings/{id}/reject` | Admin | `{"note": "..."}` (optional): decide a pending request (approval re-checks availability: `409`; `409 not_pending` if already decided). The club is notified |
| `POST /bookings/{id}/cancel` | Admin | Cancel any booking or request |
| `POST /internal/bookings` | Services (`X-Service-Key`) | Request a booking (atomic; `auto_approve` for admins; `409` when taken or out of stock) |
| `GET /internal/clubs/{club_id}/bookings` | Services | A club's bookings that haven't ended |
| `GET /internal/events/{event_id}/bookings` | Services | An event's bookings |
| `POST /internal/events/{event_id}/bookings/{booking_id}/cancel` | Services | Cancel one of an event's bookings |
| `POST /internal/events/{event_id}/bookings/cancel` | Services | Cascade: cancel all of an event's bookings (safe to repeat) |
| `POST /internal/events/{event_id}/bookings/reschedule` | Services | Move an event's bookings to its new time, keeping their setup and clean-up time when `previous_start_time` / `previous_end_time` are sent (all or nothing) |

Clubs never call the booking endpoints directly. They book through the Event service, which checks their club role first. When an admin decides a request, the Resource service tells the Club service (`POST /internal/clubs/{id}/booking-decision`), which notifies the requester, the president and the vice president.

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
| `POST /certificates/events/{event_id}/issue` | Organisers / Admin | After the event: finalise attendance and email every verified attendee's certificate → `202` with `attendees`, `queued`, `already_emailed`, `skipped_late` (`400 event_not_ended` before the end) |
| `GET /certificates/events/{event_id}` | Organisers / Admin | Each attendee's certificate and email status (`sent` / `failed` + error) |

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
| `GET /reports/feedback/clubs` | Admin | Per club: events, responses, average and trend (`declining` first) |
| `GET /clubs/{club_id}/feedback/report` | Club organisers / Admin | One club over time: overall stats, `events` (oldest first), `months`, `trend` (`direction`, `recent_average`, `previous_average`, `change`) |

Attendance service addition (internal): `GET /internal/events/{event_id}/attendance/{user_id}` → `{"attended": true/false, "checked_in_at": ...}`.

### 8.7 Frontend Pages

| Page | Who | Purpose |
|---|---|---|
| `/index.html` | Logged in | Browse/search clubs by **college tab** (wrapping pills: *All colleges* + each college, keyboard-navigable, kept in the URL), star clubs and filter **My favorites**, open a club's profile, apply to join, see application statuses. Visitors see a log-in prompt |
| `/pages/club.html?id=…` | Logged in | **Club profile page**: logo, college/department, founded year, members, president, **Apply to join** button (opens the application form), **Chat groups** button for members and admins, favorite star; tabs for About, **Announcements** (public + members-only for members, with an *All / Public / Members only* switch; organisers post, edit and delete them with a type, audience and optional event), Achievements (timeline), Leadership (current + past), Events (upcoming + past), **Members** (links to profiles) and **Member posts** (public feed; members share, edit, delete) |
| `/pages/announcements.html` | Logged in | **Campus announcements feed**: *Campus-wide* (public announcements) or *My clubs* (your clubs incl. members-only, plus your favorites' public news). **College tabs** (wrapping pills), a **Club** filter listing the clubs in the current view (joined / favorites grouped in *My clubs*), a **Type** filter and, in *My clubs*, an **Audience** switch (All / Public / Members only); *Clear filters*; each card's club name opens that club's Announcements tab; filters are kept in the URL |
| `/pages/messages.html` (`?club=…`, `&channel=…`) | Club members / Admin | **Messages**: your chat groups grouped by club with unread badges and the last message; the open group shows messages by day with role badges, *Load older*, edit / delete, a member list and a composer (Enter sends, Shift+Enter new line). New messages appear within a few seconds; the header's chat icon shows the unread total. Admins open a club's groups from its page (read-only) |
| `/pages/notifications.html` | Logged in | **Notifications**: all / unread, open one (marks it read), **Mark all as read**; the header bell shows the unread count |
| `/pages/profile.html` (`?id=…` for others) | Logged in | **Student profile**: photo, name, major · college · department, bio, LinkedIn / X, clubs with roles, their club posts; on your own: **Edit profile** form, photo upload, private favorites list and email |
| `/pages/login.html`, `/pages/register.html` | Public | Log in / create a student account |
| `/pages/events.html` | Logged in | Browse and search published events (filter by club, include past events) |
| `/pages/event.html?id=…` | Logged in | Event details and live seat count. Students register / cancel and open their ticket. After an event, attendees get a star-rating feedback form. Organisers also get publish/cancel actions, **Run check-in**, **Feedback & report**, the event's **venue & equipment** requests with their status, a request form (setup / clean-up minutes pre-filled to 30, live availability and stock check), and the registration list |
| `/pages/my-tickets.html` | Students | Upcoming and past registrations; show the QR ticket and code; cancel before the event; **Give feedback** for events you attended; **My certificates** with PDF download |
| `/pages/check-in.html?event_id=…` | Organisers / Admin | Open/close check-in, scan QR codes with the device camera or type codes, instant green/red result with reason (plus sound/vibration), live count vs. registrations, recent check-ins |
| `/pages/manage-events.html` | Presidents / Vice Presidents / Committee Leaders / Admin | List all of a club's events (incl. drafts), create and edit events. A new event can pick a **venue** (only venues free for the event plus 30 minutes before and after are listed); after saving, a **Venue & equipment** panel requests more and shows each request's status |
| `/pages/admin-resources.html` | Admin | **Booking requests** queue (each shows whether it can still be approved; approve / reject with a note to the club), the venue & equipment **inventory** (seats, units in stock; add / edit / remove / restore), and all bookings by status |
| `/pages/resources.html` (`?club=…`, `&day=…`, `&view=equipment`) | Presidents / Vice Presidents / Committee Leaders / Admin | **Venues & equipment**: a day calendar of every venue (approved and pending slots, the club's own highlighted), equipment stock with units free that day, a request form for one of the club's upcoming events (setup / clean-up time, availability check, helper note) and the club's bookings with their status (withdraw / release). Linked from Manage club, Manage events and each event |
| `/pages/feedback.html?event_id=…` | Organisers / Admin | Create the survey (with a question builder), open/close it, and see the report: average with stars, response count and rate, distribution bars, per-question results, anonymous comments |
| `/pages/admin-reports.html` | Admin | System-wide feedback: overall average, distribution, and every event's response count and average (filter by club) |
| `/pages/apply.html?club=…` | Students | **Club application form**: details prefilled from the profile (editable, optional *update my profile*), the 4 questions in English and Arabic (the last one optional) with character counters; after sending, back to the club page |
| `/pages/manage-club.html` | Presidents / Vice Presidents / Committee Leaders / Admin | Tabs: review membership applications (details, bilingual answers, accept/reject, who decided), **Committees** (the president creates, edits and deletes committees and picks leaders; leaders add and remove members of the committees they lead; each links to its chat group). **Committee leaders see only these two tabs**; member list with **Make / remove Committee Leader** and (president / admin) **Make / remove Vice President**, edit profile and logo. Admins can also assign the president and (de)activate the club |
| `/pages/admin.html` | Admin | Administration hub with live counts, linking to all admin pages |
| `/pages/admin-users.html` | Admin | Search users; create accounts with a role; edit, reset password, deactivate |
| `/pages/admin-clubs.html` | Admin | All clubs incl. inactive with their college; create a club with a college and president; activate/deactivate; open club management; **manage the colleges** (add, rename, Arabic name, tab order, delete empty ones) |
| `/pages/club-feedback.html?club_id=…` | Club organisers / Admin | One club's feedback over time: average, responses, trend (declining / stable / improving), a rating-per-event chart with hover details, and tables by month and by event. Linked from Manage club, Manage events and admin Reports |

**Accessibility:** every page has a *skip to main content* link, a visible keyboard focus outline, labelled form fields, `role="alert"` messages, keyboard-operable tabs and dialogs, table captions, and text contrast that meets WCAG AA. Layouts were checked down to phone width (390 px) with no sideways scrolling.

---

## 9. Troubleshooting

| Problem | Fix |
|---|---|
| `DATABASE_URL still contains a CHANGE_ME placeholder` | Edit `.env` (section 4.3) |
| `Could not connect to PostgreSQL` / `password authentication failed` | Check that PostgreSQL is running and the user/password/database in `DATABASE_URL` match step 4.1 |
| `permission denied for database` when running `init_db` | The database isn't owned by `cemf_user`. Run as postgres: `ALTER DATABASE cemf OWNER TO cemf_user;` (or create a new database owned by `cemf_user`) |
| `permission denied to create extension "btree_gist"` | As postgres: `psql -U postgres -d cemf -c "CREATE EXTENSION IF NOT EXISTS btree_gist;"` |
| Every action between services takes ~2 s more than it should (Windows) | Your `.env` still uses `localhost` in `*_SERVICE_URL`; change it to `127.0.0.1` and restart the services |
| `A required service is temporarily unavailable` (`503`) | A service the request depends on isn't running. Start all of them with `run_all` |
| Internal endpoints always return `403` | `INTERNAL_SERVICE_KEY` is still the `CHANGE_ME` placeholder, or differs between services |
| The browser shows CORS errors | Serve the frontend at an origin listed in `CORS_ORIGINS` (default `http://localhost:5500`) |
| Camera doesn't start on the check-in page | Browsers allow the camera only on `localhost` or HTTPS, and only after permission. Use manual code entry otherwise |
| Logged out unexpectedly | Tokens expire after 8 hours, and a deactivated account is signed out immediately |
| New columns/tables missing after pulling | Run `python -m scripts.init_db`: it creates missing tables **and adds missing columns** while keeping your data. Only renamed or removed columns need `--reset` (local data is lost) |
| Certificate emails don't arrive | Without `SMTP_HOST` nothing is sent: look in `storage/outbox/` for the `.eml` files. With SMTP configured, the event's Certificates card shows the error of each failed email; fix the settings, restart the Attendance service and click **Issue & email certificates** again (only failed/unsent ones are sent) |
| `Address already in use` / port busy | Another copy of the service is running. Close it, or find it with `netstat -ano \| findstr :8001` (Windows) / `lsof -i :8001` |
| Many requests time out at exactly 30 s under heavy load | Database pool exhaustion. Keep `DB_POOL_SIZE + DB_MAX_OVERFLOW` ≥ 40 (the defaults). This was the cause of a deadlock found by the load test, now fixed by making the session dependency async |

---

## 10. Implementation Status

| Sprint | Scope | Status |
|---|---|---|
| 0 | Repository foundation: structure, configuration, README | ✅ Done |
| 1 | Shared core (config, DB, JWT, RBAC) + **Club & Membership** service + `init_db` / `seed` scripts + auth pages | ✅ Done |
| 2 | **Resource & Equipment** (atomic booking) + **Event Management** + event/resource pages | ✅ Done |
| 3 | **Registration & Ticketing** (capacity, QR tickets) + cancellation cascade and capacity checks | ✅ Done |
| 4 | **Attendance & Certification** (QR/manual check-in, PDF certificates) | ✅ Done |
| 5 | **Feedback & Evaluation** (surveys, rating reports) | ✅ Done |
| 6 | Arabic certificates, club & admin management UI, accessibility, Postman collection, 100-user load test, end-to-end test | ✅ Done |
| + | Club profile pages, per-club feedback trends, post-event certificate emailing (SMTP with outbox fallback), standard certificate template, column-preserving `init_db` upgrades | ✅ Done |

**Verification at the end of Sprint 6:**
- `pytest`: unit and API tests for every service. They pass, including concurrency tests for double-booking, overfilling, double check-in and double feedback.
- `pytest tests_e2e`: one complete lifecycle across all six running services.
- `python -m scripts.build_postman --check`: all 97 Postman requests.
- `python -m scripts.load_test`: 100 concurrent users, all SRS targets met with 0 errors.
- Every user role's main flows clicked through in a real browser (Microsoft Edge), at desktop and phone widths, with no script errors.
