# CEMF — Campus Event Management Framework

**Course:** ARTI303 - Programming for AI — Semester 1, 2026/2027
**Institution:** Imam Abdulrahman Bin Faisal University — College of Computer Science & Information Technology

## Group Members — ARTI303 - Programming for AI

| # | Student Name | GitHub Account |
|---|--------------|----------------|
| 1 | Jana Khalid Alshammari | [JanaAlshammari](https://github.com/JanaAlshammari) |
| 2 | Norah Mnahi Alshahrani | [Norah-MN](https://github.com/Norah-MN) |
| 3 | | [paste your github account link here]() |
| 4 | | [paste your github account link here]() |
| 5 | | [paste your github account link here]() |

## About the Project

CEMF is a responsive, browser-based web platform for university student clubs and campus life. Students discover clubs and events, apply to join clubs, register for events with QR tickets, check in, collect certificates and volunteer hours, and give feedback. Club leaders run their club (members, committees, announcements, chat groups, events, venue and equipment bookings, check-in), and administrators manage users, clubs, colleges and the campus inventory, approve bookings and export volunteer hours for the national volunteering platform. The interface is in English and shows Arabic text right to left; certificates are printed in Arabic.

The backend uses a **Service-Oriented Architecture (SOA)** made of **six independent FastAPI services**, each with its own PostgreSQL schema. They communicate **only through REST/JSON APIs** under `/api/v1/...`. The frontend is plain HTML, JavaScript and Tailwind CSS with no build step.

The database is seeded with **real data** from the university's clubs workbook (`data/udksa_clubs_data.xlsx`: 19 clubs with their logos, 134 students and officers, venues, equipment, events, announcements and member posts) plus a set of **demo accounts** for trying every feature (section 4.4).

This README describes the project exactly as it is on this branch, from a fresh clone to a running, seeded system.

## Quick Start

For a complete walkthrough, follow sections 3 to 5. In short, with Python 3.11+ and PostgreSQL 14+ installed:

```powershell
git clone https://github.com/JanaAlshammari/CEMF-Campus-Event-Management-Framework.git
cd CEMF-Campus-Event-Management-Framework
git checkout <branch-name>                 # the branch you are running, e.g. final-project

python -m venv venv                        # macOS / Linux: python3 -m venv venv
.\venv\Scripts\Activate.ps1                # macOS / Linux: source venv/bin/activate
pip install -r requirements.txt

# create the PostgreSQL user and the databases cemf + cemf_test (section 4.1), then:
Copy-Item .env.example .env                # macOS / Linux: cp .env.example .env
# edit .env: replace every CHANGE_ME value (section 4.3)

python -m scripts.init_db                  # schemas and tables
python -m scripts.seed                     # demo accounts + the real clubs workbook

.\scripts\run_all.ps1                      # macOS / Linux: bash scripts/run_all.sh
python -m scripts.serve_frontend           # in a new terminal; then open http://localhost:5500
```

Log in as `admin@example.edu`, `president@example.edu`, `leader@example.edu`, `member@example.edu` or `student@example.edu` with the password you set in `SEED_DEFAULT_PASSWORD` (all demo accounts are listed in section 4.4). The imported students use the same password, e.g. `hessa@example.edu`, president of the CCSIT Club.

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
10. [Feature Status & Verification](#10-feature-status--verification)

---

## 1. Project Overview & Scope

### 1.1 Purpose

CEMF puts the whole lifecycle of a club event in one place:

> club profile → membership → event creation → resource booking → registration & QR ticket → check-in → PDF certificate → feedback & reports

### 1.2 Features at a Glance

| Area | What the application does |
|---|---|
| **Clubs & colleges** | Clubs grouped by college (tabs on the Clubs page), club profile pages (English and Arabic name and bio, activities, founded year, achievements, current and past leaders), favorites, one **application form** for every club (bilingual questions, prefilled from the student's profile) with an optional **application window** |
| **Club life** | **Committees** with leaders, **chat groups** (club members, each committee, leadership), official **announcements** (public or members-only) with a campus-wide **Announcements** feed, **member posts**, recorded **club & committee activities** that credit volunteer hours |
| **Events** | In-person and **online** events (meeting link for registered students only; unlimited seats allowed online), drafts and publishing, **venue & equipment bookings** for exact time slots (setup and clean-up included) approved by an admin, cancellation that cascades to registrations and bookings |
| **Registration & check-in** | One seat per student with a **QR ticket**, capacity enforced under concurrency; check-in by **camera QR scan** or ticket code, a **check-in team** of club members on their own phones, and a self check-in **entrance kiosk** |
| **Certificates** | Arabic **attendance certificates** (PDF) published by organisers and **emailed**; **end-of-term volunteering certificates** (one per college) prepared by an admin and published by club presidents; a public **verification** page for every certificate (QR code) |
| **Volunteering** | **Volunteering events** credit hours at check-in; a student's total hours on their profile; admin **Volunteer reports** by term (Term + Academic year) or dates, with **Excel / CSV** exports including National IDs (admins only) |
| **Feedback** | One survey per event (attendees only, after the event, once), event reports, per-club **trends** with a *declining* flag, a system-wide admin report |
| **Community** | Student **profiles** (bio, photo, LinkedIn / X links, clubs), **notifications** sorted into category tabs, a **suggestion box** answered by admins, a bilingual **About Us** page (vision and mission in English and Arabic) |
| **Administration** | Users and roles (including National IDs), clubs and presidents, colleges, the venue & equipment inventory, booking approvals, feedback and volunteer reports, student suggestions |
| **Interface** | Responsive (desktop and phone), light and dark mode, Arabic text shown right to left automatically, accessible markup (labels, focus states, ARIA roles) |

### 1.3 Tech Stack

| Layer | Technology |
|---|---|
| Backend services | **Python 3.11+** (tested on 3.12), **FastAPI**, **Uvicorn**, **Pydantic v2** (validation and `.env` settings) |
| Database | **PostgreSQL 14+**, one schema per service, **SQLAlchemy 2** ORM with `psycopg2`; `btree_gist` exclusion constraints against double-booking |
| Security | **JWT** access tokens (PyJWT, 8 hours), **bcrypt** password hashing, role-based access control, a shared internal service key for service-to-service endpoints |
| Service-to-service | REST/JSON over **httpx** with pooled connections and timeouts (`503` when a dependency is down) |
| Documents & files | **ReportLab** PDF certificates with **IBM Plex Sans Arabic**, `arabic-reshaper` + `python-bidi` for Arabic, **qrcode** for tickets and certificate QR codes, **openpyxl** for Excel exports; uploads and PDFs stored on disk under `storage/` |
| Email | SMTP (STARTTLS or SSL), or `.eml` files in `storage/outbox/` when no mail server is configured |
| Frontend | Plain **HTML + JavaScript** (no build step), **Tailwind CSS**, Google Fonts (*Plus Jakarta Sans*, *IBM Plex Sans Arabic*), the browser's `BarcodeDetector` or **jsQR** for the camera scanner |
| Testing & quality | **pytest** (unit, API and concurrency tests per service), an end-to-end test across the six running services, a generated **Postman** collection, a 100-user load test, **Black** and **Flake8** |

### 1.4 User Roles

| Role | Scope | Main permissions |
|---|---|---|
| **Student** | Global | Register an account; browse and search clubs and published events; apply to clubs with the **application form** (4 questions in English and Arabic, details prefilled from their profile; max **1 pending** application per club, and only while the club's **application window** is open); register for events (max **1 seat** per event, capacity enforced); cancel a registration; view/download QR tickets; download **only their own** certificates; submit feedback **once**, **after** the event ends, and **only if they attended**; check themselves in at an event's **entrance kiosk**. When an organiser adds them to an event's **check-in team**, they can run that event's check-in from their own phone. |
| **Club Committee Leader** | Per club | Event organizer for their club: create/edit/publish/cancel club events; **request venues and equipment** for them (time slots with setup and clean-up, approved by an admin) and withdraw or release them; open check-in, scan QR codes or enter ticket codes manually, see the live check-in count; choose the event's **check-in team** (club members, e.g. a whole committee) and start **entrance kiosks**; create surveys; view registration, attendance and feedback reports for the club's events; **accept/reject membership applications** together with the President; post **club announcements** (public or members-only); add and remove members of **the committees they lead**; chat in the club's **Leadership** group and in their committee's group. |
| **Club President** / **Vice President** | Per club | Everything a Committee Leader can do for their club, **plus**: edit the club profile (name, description, activities, logo) and its **membership application window**; accept/reject membership applications; view the member list; assign/remove the Committee Leader role for club members; **create, rename and delete committees** and choose their leaders; read and post in **every** chat group of the club and delete any message in it. The **Vice President** has exactly the same club permissions (management, official announcements, chats); only the president or an admin appoints or removes the vice president (at most one per club). |
| **System Administrator** | Global | Create/update/deactivate users and assign roles; create/update/deactivate clubs; manage the **venue and equipment inventory** (rooms, halls, labs, and equipment with units in stock); **approve or reject clubs' booking requests** (with a note to the club); manage the list of **colleges**; **volunteer reports** and **Excel / CSV exports** (with National IDs) for the national volunteering platform; prepare **end-of-term volunteering certificates**; answer **student suggestions**; view/cancel any event or booking; system-wide event and feedback reports. |

> **Note:** *Student* and *Admin* are account-level roles. *Club President*, *Vice President* and *Club Committee Leader* are **club-scoped** roles stored on the student's membership in a specific club. **A student can belong to any number of clubs**, with a different role in each (e.g. President of one club and an ordinary member, or a committee member, of another). The only limits are per club: one open (pending or accepted) membership per student per club, one president and one vice president per club. Profiles, *My clubs*, notifications and chat groups cover all of a student's clubs.

### 1.5 The Six Services

| # | Service | Folder | Port | API base URL | Swagger UI | Owns entities |
|---|---|---|---|---|---|---|
| 1 | Club & Membership Management (Auth & RBAC) | `services/club_service` | **8001** | `http://localhost:8001/api/v1` | http://localhost:8001/docs | `User`, `College`, `Club`, `Membership`, `ClubFavorite`, `Committee`, `CommitteeMember`, `ClubAnnouncement`, `ClubPost`, `ChatChannel`, `ChatMessage`, `ChatReadState`, `Notification`, `Suggestion` |
| 2 | Event Management | `services/event_service` | **8002** | `http://localhost:8002/api/v1` | http://localhost:8002/docs | `Event` |
| 3 | Registration & Ticketing | `services/registration_service` | **8003** | `http://localhost:8003/api/v1` | http://localhost:8003/docs | `Registration`, `Ticket`, `EventSeats` |
| 4 | Attendance Tracking & Certification | `services/attendance_service` | **8004** | `http://localhost:8004/api/v1` | http://localhost:8004/docs | `EventCheckIn`, `Attendance`, `Certificate`, `TermCertificate`, `ClubActivity`, `ActivityCredit`, `CheckInStaff`, `KioskSession` |
| 5 | Feedback & Evaluation | `services/feedback_service` | **8005** | `http://localhost:8005/api/v1` | http://localhost:8005/docs | `Survey`, `SurveyResponse` |
| 6 | Resource & Equipment Management | `services/resource_service` | **8006** | `http://localhost:8006/api/v1` | http://localhost:8006/docs | `Resource`, `ResourceBooking` |
| — | Frontend (Tailwind CSS) | `frontend/` | **5500** | `http://localhost:5500` | — | — |

**Shared capabilities spread across the services:**

- **Search:** clubs are searched in the Club service; published events are searched in the Event service.
- **File storage:** role-checked uploads with file type and size validation (club logos in the Club service, certificate PDFs in the Attendance service). Files are saved on disk under `storage/`; PostgreSQL stores only their paths (`logo_path`, `file_path`). Certificates can be downloaded only by their owner.

### 1.6 Architecture Rules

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
| Publishing certificates | Certificates **never appear abruptly**: students only see, download or verify a certificate once it is **published**. **Attendance certificates** are created at check-in as drafts; after the event the club's organisers click **Publish certificates** on the event page, which finalises attendance and releases each verified attendee's certificate, **emails** the PDF and sends a **notification**. **End-of-term certificates** are prepared by an admin as drafts and **reviewed and published by the president or vice president** of a club on the certificate (Manage club → Certificates: preview each PDF, publish selected or all drafts) or by an admin; publishing emails the PDF and notifies the student. |
| Certificate design | In **CEMF's colours** (deep purple `#400080`, yellow `#ffcc00`) and **one typeface** (IBM Plex Sans Arabic), Arabic, right to left, with the **issuing college** (`college_name`: the college of the club, never a fixed college), the **club's logo** (or its name when it has none), a **certificate ID**, the issue date and a **QR code** to the public verification page. There is **no dean name or signature**. **Attendance certificates** are **A4 landscape** and deliberately light: a thin purple and yellow top rule, the club's logo and name, "شهادة حضور · Certificate of Attendance", "تشهد {college} بحضور:", the student's name, the event and date, and a small footer. **End-of-term certificates** are **A4 portrait** and formal: a lavender header band with the club logo(s), a purple strip with the college, the **"شهادة شكر وتقدير" calligraphy emblem** (from the reference certificate's cover, in CEMF purple with yellow dots) between yellow lines, the text, and the footer. The club's college and logo are fetched from the Club service when the PDF is first rendered and kept with the certificate. Dates use campus time (`CERTIFICATE_UTC_OFFSET_HOURS`, default `+3`). |
| End-of-term certificates | **Prepared only after a term has ended**, by an admin from **Volunteer reports** (the term's first and last day, and its name from two lists: **Term**, *First* (الأول) or *Second* (الثاني), and **Academic year**, e.g. 2026-2027; printed consistently as "الفصل الدراسي الأول 2026-2027". The term is suggested from the dates and filled in when a prepared term is picked; `400 term_not_ended` before the term is over). Every student who checked in to a volunteering event that started in the term gets **one certificate per college** whose clubs they volunteered for ("شهادة شكر وتقدير", issued in that college's name, with the clubs' names and logos, the term and the **total volunteer hours**). They start as **drafts** until a club president / vice president (or an admin) publishes them. Preparing the same term again refreshes the hours and PDFs and keeps the certificate IDs. Published certificates appear, with the attendance certificates, under **Certificates** on the student's profile (Arabic cards with **Download PDF**, **Print** and the verification link) |
| Certificate verification | `GET /certificates/verify/{id}` and `/pages/verify.html?code=…` are **public**: anyone with a certificate's ID (or its QR code) sees whether it is genuine, with the student's name, the event or term, the club(s), the college and, for volunteering, the hours. No email or IDs are shown |
| Feedback | One survey per event, created by the club's organisers: a required overall rating (1–5), an optional comment and up to 10 extra `rating`/`text` questions. A student can submit **only after the event ends** (`400 event_not_ended`), **only if they checked in**, verified live with the Attendance service (`403 not_attended`), and **only once** (`409 already_submitted`, also a unique constraint so simultaneous double-submits can't both be saved). Questions are locked after the first response; the survey can still be closed/reopened. Reports show **average rating, response count and 1–5 distribution** (counts and %), response rate vs. attendees, per-question results, and **anonymous** comments. Admins get a system-wide report |
| Venue & equipment bookings | **Time slots, not whole days.** A booking holds a venue or equipment from the start of **setup** to the end of **clean-up** around its event (default 30 minutes each side, at most 6 hours each; the slot must cover the event: `400 slot_must_cover_event` / `buffer_too_long`). As soon as a slot ends, another event can use the same room or equipment (back-to-back slots such as 09:30–12:30 then 12:30–15:00 are allowed). **Venues** (room, hall, lab, other) are booked whole; **equipment** has a quantity in stock, and overlapping bookings share it: the free units are the stock minus the most units in use *at the same moment* during the slot. A request is refused with `409 resource_busy` / `409 insufficient_quantity` when the venue is taken or not enough units are free, `409 already_requested` if the event already has that resource. Checks and saves are atomic in PostgreSQL: the resource row is locked (`SELECT … FOR UPDATE`), and an **exclusion constraint** (`btree_gist`) rejects any overlapping approved booking of a venue (or single-unit equipment) at the database level, so simultaneous requests can never double-book |
| Booking approval | Clubs' requests start **Pending approval** and don't hold the slot yet; an admin **approves** them (checked again under the lock: `409` if the venue or the units were taken meanwhile; `409 not_pending` if already decided) or **rejects** them, optionally with a note. The requester and the club's president and vice president get a notification either way, and the club sees the status and note on its bookings. An admin's own requests are approved at once. Organisers can withdraw a pending request or release an approved booking. Removing a resource is refused while it has upcoming approved or pending bookings; equipment stock can't be lowered below the units approved for one moment (`409 quantity_in_use`) |
| Event visibility | Students see **published** events only; drafts are visible only to the club's President / Committee Leaders and admins |
| Event dates | All fields required, start must be in the future, `end_time > start_time`; times are sent with a timezone (ISO 8601) and stored in UTC |
| Event time change | All of the event's bookings and requests move with it, **each keeping its setup and clean-up time**, all or nothing (`409` if an approved resource is busy at the new time; the event stays unchanged) |
| Event cancellation | 1) releases all resource bookings, 2) closes the event's seats and cancels all registrations (`cancel_reason = event_cancelled`, tickets invalid), so no registration can slip in afterwards, 3) marks the event `cancelled`. Steps 1–2 are idempotent: if a service is unreachable, the event is not marked cancelled (`503`) and the request can simply be retried |
| Colleges & favorites | Clubs belong to a **college** (admin-managed list with English, short and Arabic names); the Clubs page has tabs **All** + one per college. Any student can **favorite** any club without being a member (star on club cards and profiles, *My favorites* filter); favorites also drive notifications about the club's announcements and events. A college that still has clubs can't be deleted (`409`), so no club silently loses its college |
| Student profiles | Every user has a profile (click **your name** in the header): name, major, college, department, bio, photo, optional **LinkedIn** and **X** links (only real linkedin.com / x.com links are accepted, always stored as `https://`; `@handle` works for X), and their clubs with roles. **Email, university ID and National ID are never shown to other students** (the IDs appear on your own profile and to admins), and the favorites list is visible only to its owner. Member names across the app (club members, leaders, post authors, applicants) open the person's profile |
| Club application form | Students apply with one form for every club: their **details prefilled from their profile** (name, email and university ID shown; major, college and department editable, optionally saved back to the profile) and **4 questions shown in English and Arabic** (*Why did you choose this club?*, *What will you add to the club?*, *Suggest an event idea the club could organize.*, and an optional *Additional info about yourself*), answered in either language (max 1000 characters each). The first three are required (`400 answers_required`), and so is a major (`400 major_required`). Each application stores the question text with the answer and a snapshot of the details, so it reads the same later even if the questions or the profile change. The **president and committee leaders** review applications (the first decision wins; the reviewer is recorded and shown). Managing members and roles stays with the president. The questions are defined once in `services/club_service/application_questions.py` |
| Announcements vs. member posts | Two kinds of club content are kept apart. **Announcements** are official news posted *as the club* by its president, committee leaders or an admin, each with an **audience**: **Public** (workshops, events, open volunteer calls: every student sees them on the club page's *Announcements* tab and in the campus-wide **Announcements** feed, which has college tabs and club and type filters) or **Members only** (seen only by the club's accepted members and admins; non-members get `includes_members_only: false`). Each has a type (*announcement*, *workshop / event*, *volunteer call*) and can link one of the club's events. **Member posts** (*Member posts* tab) are written by members as themselves. Club chat groups are a separate feature (below) |
| Committees | A club's **committees** (e.g. *Media*, *Events*; chat groups are named after them, with "committee" added only when the name doesn't already end with it) are set up by the **president or an admin**: name (unique per club, case-insensitive), optional description and a **leader**, who must already have the Committee Leader role (`400 not_committee_leader`). The president, admins and **the committee's own leader** add and remove its members (accepted club members only: `400 not_a_member`, `409 already_in_committee`); a member can leave a committee. When a leader loses the Committee Leader role (or becomes president or vice president) they stop leading their committees. Club members and admins can see the committee list |
| Club chat groups (Messages) | Every club has three kinds of chat groups: **Club members** (every accepted member), one group **per committee** (its members, its leader and the president) and **Leadership** (the president and the committee leaders). **Access is checked on every request against the current membership, role and committee**, so a student only ever sees and opens groups they belong to (`403` otherwise, also for pending applicants); losing a role or leaving a committee removes access at once. Authors edit and delete their own messages (1–2000 characters, marked *edited*); the president deletes any message in the club. **Admins** can read a club's groups and delete messages (moderation) but don't post. Groups of an inactive club are read-only (`409 club_inactive`). Unread counts are kept per user and group; your own messages count as read. Deleting a committee deletes its group and messages |
| National ID | Students can add a **10-digit National ID** (used for official volunteering records) on their profile; admins can set it on the Users page. Exactly 10 digits (`400` otherwise), unique across accounts (`409 national_id_taken`), `""` clears it. Shown only to the student and to admins (profile, Users page, volunteer export). **Club presidents, vice presidents and committee leaders never see it**: applications, member lists, attendee and check-in lists carry name, email and university ID only. Other services get it only through the internal user lookup |
| Online events | Events and workshops are **In person** or **Online** (`mode`). Online events need a **meeting link** (`http(s)://…`), which is never part of the event data: the event page shows **Join meeting** only to the club's organisers, admins and students **registered** for it (`GET /events/{id}/meeting-link`; others see "Register to get the meeting link"). Online events show an *Online* badge, skip the venue picker and use "Online" as their location. **Capacity is optional online**: left empty, the event has **unlimited seats** (never full; the event page shows "N registered · unlimited seats"); in-person events always need a capacity (`400 capacity_required`) |
| Club & committee activities | Internal work that isn't a public event counts too: the president / vice president (any committee, or the whole club) and **committee leaders** (their own committees) record an **activity** in Manage club → **Activities**: an *internal workshop*, *committee meeting*, *club task / contribution* or *other*, its date (today or earlier, within a year), the **hours** credited to each participant (0.5–24, in half hours) and the participants (accepted club members only, `400 not_club_member`). The hours are added to each participant's **volunteer hours** (profile counter, term certificates, admin volunteer reports and exports, marked as *Club activity*). The president / vice president or whoever recorded it can delete an activity, which removes its hours |
| Suggestion box | Students send the admins **suggestions** (Suggestions page, linked from the footer): an **event or workshop idea**, a **team around a shared interest**, a **new club**, a **site improvement** or something else, in Arabic or English (10 a day). They follow the status and the admins' answers there. Admins review them on **Student suggestions** (Administration): filter by status and topic, set a status (*New*, *Under review*, *Planned*, *Done*, *Not planned*) and answer; the student is **notified** of every change |
| Volunteer reports | Admins have a **Volunteer reports** page, separate from **Feedback reports** (the two share tabs, and each has its own card on the Administration page). It shows volunteer hours for all clubs or one club, optionally within a date range or a **term**, chosen with the same two lists as the certificates (**Term**: First / Second, and **Academic year**, e.g. 2026-2027 (26-27)); picking one fills in its dates: those its certificates were prepared with, or else the usual period (first term August-December, second term January-July), which can still be adjusted: totals, then two compact sub-tabs, **Hours per student** (with National IDs; students without one are flagged) and **Check-ins at volunteering events** (with credited club activities). The report updates as soon as a filter changes. The same records download as an **Excel workbook** (`.xlsx`: a *Volunteer hours* sheet with each student's name, email, 10-digit National ID, university ID, total hours, events and clubs, and a *Check-ins* sheet) or a CSV (name, email, National ID, university ID, event, club, event date, check-in time, credited hours); a single event can also be exported from its page, to submit the hours to the **national volunteering platform**. One row per student per event; cancelled events are left out. UTF-8 with a byte order mark so Excel shows Arabic names, and cells that start like a formula are escaped. Downloads are **named automatically** after the term (or the dates) and the club, e.g. `Volunteer hours - الفصل الدراسي الأول 2026-2027 - All clubs.xlsx` or `Volunteer hours - 2026-09-01 to 2026-12-31 - Computer Science Club.csv` (UTF-8 `filename*` with an ASCII fallback) |
| Application window | Clubs can set `registration_start` / `registration_end` (e.g. the first week of the semester); presidents, vice presidents and admins edit them. Each club reports `applications_status`: `open`, `not_open_yet` or `closed`, shown as a badge on club cards, the club page and the apply page. New applications outside the window are refused (`409 applications_not_open` / `applications_closed`); applications already sent can still be reviewed. Either end may be empty; with no window, applications are always open |
| Check-in team | Besides the club's organisers, any **accepted club member** an organiser adds to an event's **check-in team** (one by one, or a whole committee at once) can open the event's check-in page on their own phone: open/close check-in, scan or type tickets, see the live count and start a kiosk. Several devices can check people in at the same time; each ticket is still accepted only once. Only organisers manage the team and issue certificates. Team members find their events under **My tickets → Helping with check-in** and on the event page |
| Entrance kiosk | An organiser or team member starts a **self check-in kiosk** on a shared tablet or laptop (`/pages/kiosk.html`). The device is signed out and only keeps a random kiosk token (stored hashed) that works on the `/kiosk` endpoints, for that event, until the event ends or the kiosk is ended (from the kiosk or remotely from the check-in page). Attendees check themselves in by typing their **email, university ID or National ID** (exact match), or by **finding their name** (at least 3 letters; at most 6 results showing only first name, last initial and a masked email). The usual rules apply: registered, check-in open, once per ticket; certificates and **volunteer hours are credited automatically**. The screen shows no menus or club controls and returns to the start after each check-in |
| Volunteer hours | Organisers mark an event as a **volunteering event** with the hours each volunteer is credited with (`volunteer_hours`: 0.5–24, in half hours; `null` makes it a regular event). A student's **volunteer hours** are the sum of the volunteering events they **checked in** to, plus the hours credited to them for **club and committee activities**; cancelled events don't count. The Attendance service adds them up and asks the Event service for the hours (`POST /internal/events/lookup`), so a correction by the organisers shows straight away. The counter is on the student's profile, visible to the student and to admins |
| Navigation | The header shows **About Us** (first, for everyone), **Clubs**, **Announcements**, **Events** (with *Browse events* / *My tickets* tabs), **Manage** for club leaders and admins (a menu with *Manage club* and *Manage events*, which also share tabs) and **Admin**; on the right the theme switch, messages, the notification bell, **your name** (opens your profile) and log out. **About Us** (about the platform, vision and mission, in English and Arabic) is also in the footer of every page |
| Notifications | A **bell** in the header shows the unread count (checked every minute and when the tab is opened again); the **Notifications** page lists them, opens each one's link (marking it read) and has **Mark all as read**. Notifications are sorted into **tabs** with unread counts: **All**, **My clubs & committees** (application decisions, and announcements / volunteer calls of clubs you're a member of), **Followed clubs** (clubs you favorited), **Events & certificates** (new events and published certificates), **Bookings** (venue / equipment decisions; shown to club officers and admins, or when there are some) and **Other** (e.g. answers to suggestions, shown when there are some), each with an **All / Unread** filter; **Mark all as read** applies to the open tab. A user is notified when their **application is accepted or rejected**, and when a club they **joined** or **favorited** posts an **announcement** or **volunteer call** or **publishes an event**. Members-only announcements notify members only; the person who caused a notification never gets it; deactivated users get none. Notifications are saved in the same transaction as the action. Publishing an event is reported by the Event service to the Club service's internal endpoint in the background, so the publish never fails because of notifications |
| Club posts | Each club has a **Posts** feed that **every logged-in student can read**, members or not (also shown on the author's profile). **Only accepted members can post** in a club (`403 members_only` otherwise); authors edit their own posts (marked *edited*); the author, the president, committee leaders and admins can delete. Posts in inactive clubs are hidden. Official announcements posted as the club are a separate feature |
| Club profiles | Every club has a profile page: its name and description in English and, optionally, **Arabic** (`name_ar`, `description_ar`: shown under the English ones, right to left, and searchable), activities, **founded year**, **college / department**, **achievements & milestones** (year, title, details), **current leadership** (president + committee leaders, names only) and **past leaders** (including leaders from before CEMF). Presidents and admins edit it. When an admin replaces a president, the outgoing president is added to the past-leaders list automatically with their term |
| Club feedback trends | Feedback is also reported **per club** over time: every event in date order, monthly averages and a trend that compares the club's latest 3 events (with feedback) with the 3 before them. A drop of half a star or more is flagged **declining** (a rise of half a star, **improving**). Visible to the club's organisers and admins; admins also see all clubs side by side, declining first |
| Certificates by email | After an event ends, an organiser clicks **Issue & email certificates**: attendance is finalised and every verified attendee (checked in within the attendance threshold) is emailed their PDF at the address registered on their account. It returns at once and sends in the background; each certificate records `sent` / `failed` (+ error). Running it again only sends what hasn't been sent (failed emails are retried). Certificates created at check-in are reused, not duplicated |
| Standard certificate template | One layout for every club; only the **student name**, **event title & date** and **club name** change. Long names and titles shrink to fit their line, so the layout never breaks |
| Certificates with Arabic names | Names, event titles and club names in Arabic (or any non-Latin script) and all other certificate text are drawn with one typeface, the bundled **IBM Plex Sans Arabic** (the website's Arabic font, SIL Open Font License, which also has Latin letters), after joining the letters (`arabic-reshaper`) and right-to-left ordering (`python-bidi`) |

### 1.7 Performance Targets

| Action | Target | Measured with 100 concurrent users* (p95) |
|---|---|---|
| Normal page/API action | < 2.0 s | 16–43 ms (browse clubs/events, seats, tickets, certificates, feedback) |
| Event registration | < 1.0 s | 472 ms while all 100 users register **at the same moment** (max 504 ms); ~20 ms on its own |
| QR check-in | < 500 ms | 283 ms with 10 scanners at once (4 services per check-in); ~30 ms on its own |
| Ticket generation | < 1.5 s | 16 ms (QR PNG) |
| PDF certificate (non-blocking) | < 3.0 s | rendered in the background a few ms after the check-in response |
| Failure response | < 3.0 s | downstream timeout 2.5 s → `503` |
| Capacity | ≥ 100 concurrent users, up to 50 GB storage | 100 users: **0 errors** in 4,728 requests, all targets met (`python -m scripts.load_test`); storage is plain files on disk, limited only by the disk |

\* Windows laptop, all six services (one process each) and PostgreSQL on one machine. Design choices behind these numbers: service URLs use `127.0.0.1` rather than `localhost` (on Windows `localhost` tries IPv6 first, ~2 s per call); all HTTP clients share one TLS context (loading the CA bundle per client costs ~0.4 s); the seat lock never calls another service while held; and the database-session dependency is async, so a burst of requests can't deadlock the connection pool (see [Troubleshooting](#9-troubleshooting)).

### 1.8 Out of Scope

The following are **explicitly not part of CEMF** and must not be built:

- Native iOS or Android apps. CEMF is a **responsive web app** only.
- University financial gateways or tuition/payment systems.
- Physical biometric devices or dedicated barcode/QR hardware scanners. Check-in uses the **browser camera** to scan QR codes, with a **manual ticket-code** fallback.

---

## 2. Project Directory Structure

```
CEMF-Campus-Event-Management-Framework/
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
│   │   └── assets/               ← IBM Plex Sans Arabic (fonts/ + licence), CEMF logo and the calligraphy emblem for certificates
│   ├── feedback_service/         ← 5. Feedback & Evaluation           (port 8005)
│   └── resource_service/         ← 6. Resource & Equipment            (port 8006)
│       (each: main.py, database.py, models/, schemas/, services/, routes/, tests/)
│
├── frontend/                     ← responsive Tailwind CSS web UI     (port 5500)
│   ├── index.html                ← clubs (home)
│   ├── pages/                    ← about, login/register, profile, clubs, announcements, events,
│   │                               tickets, check-in, kiosk, verify, messages, notifications,
│   │                               suggestions, manage club/events, admin pages
│   ├── assets/                   ← logo (light + dark versions), favicon
│   ├── css/theme.css             ← brand colours, light/dark palettes, fonts
│   └── js/                       ← config (service URLs), API client, auth + header + footer,
│                                   theme, certificates, version.json (cache refresh)
│
├── scripts/
│   ├── init_db.py                ← creates the 6 schemas and all tables
│   ├── seed.py                   ← demo accounts and their demo club, then the workbook import
│   ├── import_workbook.py        ← imports data/udksa_clubs_data.xlsx (real clubs data)
│   ├── seed_demo_extras.py       ← demo accounts' extra clubs, favorites, notifications, chat
│   ├── run_all.ps1 / run_all.sh  ← start all six services
│   ├── serve_frontend.py         ← serves frontend/ on port 5500 (no stale caches)
│   ├── build_postman.py          ← generates (and --check runs) the Postman collection
│   └── load_test.py              ← 100-concurrent-user load test
│
├── data/
│   ├── udksa_clubs_data.xlsx     ← the real clubs workbook (7 sheets), imported by the seed
│   ├── ccsit_club_logos.xlsx     ← logos of the seven CCSIT tracks (club name | Logo)
│   └── club_logos/               ← one logo per club, extracted from the two workbooks
├── tests_e2e/                    ← end-to-end test across all six running services
├── postman/                      ← Postman collection + environment
└── storage/                      ← uploaded logos & generated certificates (git-ignored)
```

---

## 3. Prerequisites & Installing Dependencies

### 3.1 Required Software

| Software | Version | Download |
|---|---|---|
| Python | **3.11 or newer** (tested on 3.12) | https://www.python.org/downloads/ (Windows: tick **"Add Python to PATH"** during install) |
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
git clone https://github.com/JanaAlshammari/CEMF-Campus-Event-Management-Framework.git
cd CEMF-Campus-Event-Management-Framework
git checkout <branch-name>      # the branch you want to run, e.g. final-project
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
| `openpyxl` | Excel (`.xlsx`) volunteer export |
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
| `FRONTEND_URL` | Where the web pages are served (default `http://localhost:5500`); certificates print `{FRONTEND_URL}/pages/verify.html?code=…` in their QR code |
| `SEED_DEFAULT_PASSWORD` | The password the demo accounts will use |
| `BCRYPT_ROUNDS` *(optional)* | Password-hashing cost, default `12`. Tests use `4` automatically |
| `CHECKIN_OPENS_MINUTES_BEFORE` | How early organisers may open check-in (default `60` minutes before the start) |
| `CERTIFICATE_MAX_LATE_MINUTES` | Attendance threshold for certificates (default `30` minutes after the start) |
| `CERTIFICATE_UTC_OFFSET_HOURS` | Time zone of the dates printed on certificates (default `3`, Saudi Arabia) |
| `EMAIL_BACKEND` | `auto` (default): real SMTP if `SMTP_HOST` is set, otherwise **no email is sent**: each message is saved as an `.eml` file in `storage/outbox/` (open it with any mail program) and logged. Also `smtp`, `console`, `memory` (used by the tests) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD` | Your mail server, e.g. port `587` with STARTTLS (`SMTP_USE_TLS=true`) or `465` with `SMTP_USE_SSL=true`. Leave `SMTP_HOST` empty during development |
| `SMTP_FROM` | Sender shown on certificate emails, e.g. `CEMF Certificates <no-reply@your-university.edu>` |

Generate random secrets:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

> ⚠️ **Never commit `.env`.** It is already in `.gitignore`. Only `.env.example`, which contains placeholders, belongs in Git.

### 4.4 Create the Tables and Seed the Data

With the virtual environment active, from the project root:

```bash
python -m scripts.init_db     # creates the 6 schemas, all tables and the btree_gist extension
                              # (safe to re-run: missing tables/columns are added, data is kept)
python -m scripts.seed        # demo accounts and their demo club, then the real clubs workbook
```

The seed does two things, and both are safe to re-run (nothing is duplicated or overwritten):

1. **Demo data** (below): six demo accounts around the demo *Computer Science Club*, with events, tickets, certificates, feedback, volunteering and chat, so every feature can be tried straight away.
2. **Real data** (section 4.5): the university's clubs, students, venues, equipment, events, announcements and member posts from `data/udksa_clubs_data.xlsx`.

#### Demo accounts and demo data

All accounts use the password set in `SEED_DEFAULT_PASSWORD`:

| Role | Email | Demo data |
|---|---|---|
| System Administrator | `admin@example.edu` | Global admin |
| Club President | `president@example.edu` | President of *Computer Science Club*; also a member of the *Programming Club* (Competitive Programming Committee) |
| Club Vice President | `vp@example.edu` | Vice President of *Computer Science Club* (same permissions as the president); also a member of the *Tatweer Club* (Planning and Development Committee) |
| Club Committee Leader | `leader@example.edu` | Committee Leader of *Computer Science Club*, leading its **Media** committee (creates and runs the club's events, records activities for Media); also a member of the *AI & Robot Club* (Media Committee) |
| Student | `student@example.edu` | Has a **pending** application to *Computer Science Club*; member of the *Environment Club* (Environmental Awareness Committee) |
| Student (member) | `member@example.edu` | Ordinary member of *Computer Science Club* (Media committee, can be promoted); also a member of the *AI & Robot Club* (Robotics Committee) |

The demo students also look active for presentations (`scripts/seed_demo_extras.py`, run by the seed after the workbook import): **several favorite clubs** each (4–6), **notifications** the app would have sent them (accepted applications, announcements and new events of their clubs and favorites, booking decisions; older ones read, the newest unread) and **conversations** in the chat groups of their clubs and committees with real members of those clubs (the newest messages from others unread). The admin account has no clubs, favorites, notifications or messages (admins aren't club members; they moderate chats from a club's page)

Also created:

- **The demo club:** *Computer Science Club* (College of Computer Science and Information Technology) with a demo profile (founded year, achievements, past leaders). The colleges and every other club are real (section 4.5)
- **Favorites:** `president@` GDSC, CCSIT Club, Tech Entrepreneurship, Cyber Security, Statistics and Data Science; `vp@` CBA, Physics, Biology, Sadu; `leader@` Cyber Security, Programming, Statistics and Data Science, Physics; `member@` AI & Robot, Programming, AWS Cloud, Engineering College, Cyber Security; `student@` Environment, Sadu, Nazaha, Bader, CCSIT, Anamel
- **Profiles & posts:** the demo students have majors, colleges, bios and some LinkedIn / X links; the Computer Science Club feed has 3 posts (one in Arabic)
- **National IDs:** every demo student gets a random 10-digit National ID (the same one on every run)
- **Volunteering:** *Campus Clean-up Day* (published, 9 days ahead, 3 h) and two finished volunteering events with check-ins, *Orientation Week Help Desk* (4 h) and *Charity Coding Workshop for Schools* (3 h). Noura (`student@`) has **7 volunteer hours** and Fahad (`member@`) 4 from events (7.5 in total with his club activities below)
- **Announcements:** the Computer Science Club has a public workshop announcement linked to *Intro to Python Workshop*, a members-only meeting (in Arabic) and a public volunteer call, with the matching notifications. Re-seeding doesn't repeat them
- **Application windows:** the Computer Science Club is recruiting now (closes in 4 days), the Tatweer Club opens in 5 days and the Sadu Club's window closed 10 days ago; the other clubs have no window
- **Check-in team:** Fahad (`member@`) is on the workshop's check-in team, so he sees it under *My tickets → Helping with check-in* and can open its check-in page
- **Committees & chat groups:** the Computer Science Club has a *Media* committee (led by Omar, with Fahad) and an *Events* committee (no leader yet), and a few messages in *Club members* (one in Arabic), *Media* and *Leadership*. Log in as `member@` (Club members + Media), `leader@` (also Leadership) or `president@` (every group) to compare. Re-seeding doesn't repeat them
- **Application:** new demo applications get application-form answers (one in Arabic), so the president and Omar (committee leader) can review a complete example. Re-seeding doesn't change an existing application
- **Venues & equipment:** Main Auditorium (hall, 400), Seminar Room 101 (room, 40), Computer Lab 3 (lab, 30); Portable Projector (4 in stock), Sound System (2), Wireless Microphone (6). Seminar Room 101 is **approved** for the workshop (with 30 minutes of setup and clean-up), and the draft hackathon meeting has two requests **waiting for approval** (Computer Lab 3 and 2 projectors), so the admin's approval queue can be demoed straight away
- **Events (Computer Science Club):** *Intro to Python Workshop* (published, 10 days ahead, Seminar Room 101 booked) and *Hackathon Planning Meeting* (draft, 14 days ahead)
- **Registrations:** `student@example.edu` and `member@example.edu` are registered for the workshop, each with a QR ticket
- **Feedback history:** 4 older finished Computer Science Club events with attendance and ratings that dip, so the club feedback page shows a timeline and the **declining** flag
- **End-of-term certificates:** Noura (`student@`, 7 hours) and Fahad (`member@`, 4 hours) have an end-of-term volunteering certificate for "الفصل الدراسي الأول 2026-2027" (a term that ended yesterday), issued by the College of Computer Science and Information Technology for the Computer Science Club; the PDF is created on first download. **Noura's is published** (Profile → Certificates); **Fahad's is a draft**, so log in as `president@` and publish it from Manage club → Certificates
- **Club activities:** a *Media committee weekly meeting* (9 days ago, 1.5 h for Omar `leader@` and Fahad `member@`) and a club task, *Prepared the Python workshop materials* (4 days ago, 2 h for Fahad); see Manage club → Activities (as `president@` or `leader@`)
- **Online event:** *AI Study Group (online)* (6 days ahead, **unlimited seats**) with a meeting link; Noura (`student@`) is registered, so she sees **Join meeting** on the event page, while other students are asked to register first
- **Suggestions:** a new hackathon idea from Noura and a calendar-view idea from Fahad that an admin has answered (*Planned*); see them on the Suggestions page (as those students) and on Administration → Student suggestions
- **A finished event:** *Data Science Bootcamp* (3 days ago). Both students attended and have a certificate (the PDF is created on first download). It has a survey: `member` already answered, and **`student` can still give feedback**, so the feedback form, the event report and the admin **Feedback reports** page can be demoed straight away. This event is written directly by the seed; through the API, events can't be created in the past

> **`btree_gist`:** the Resource service needs this PostgreSQL extension for its no-double-booking constraint. `init_db` creates it automatically. It is a *trusted* extension, so this works as long as `cemf_user` **owns** the database, as in step 4.1. If you see `permission denied to create extension`, run as the `postgres` user: `psql -U postgres -d cemf -c "CREATE EXTENSION IF NOT EXISTS btree_gist;"`

To start over with an empty database:

```bash
python -m scripts.init_db --reset   # drops and recreates all service schemas (local only!)
python -m scripts.seed
```

### 4.5 The Real Clubs Data (`data/udksa_clubs_data.xlsx`)

`python -m scripts.seed` imports the workbook after the demo data. It can also be imported on its own (again safe to re-run):

```bash
python -m scripts.import_workbook                  # import every sheet
python -m scripts.import_workbook --extract-logos  # rewrite data/club_logos/ from the pictures in the club sheet
```

| Sheet | Rows | Becomes |
|---|---|---|
| `club` | 19 | **Colleges** (6: Computer Science and Information Technology, Business Administration, Engineering, Science, Arts, and the Vice Deanship of Student Affairs) and **clubs**: English and Arabic name and bio, college (and department, e.g. *كلية العلوم قسم الأحياء* → College of Science, Biology), founded year (from "established/launched in …" in the bio), **logo**, **committees** (100) and **past presidents** with their term. Clubs that have no president in the `student` sheet get accounts for the presidents named here: `president.<club>@example.edu` (and `vp.<club>@example.edu` for a second name) |
| `student` | 126 | **Student accounts** with profiles (college, major, bio in Arabic and English), an accepted **membership** in their club with their **role** (president, vice president, committee leader, member), **committee** membership (committee leaders lead the committee they are listed with) and **favorite clubs** |
| `venues` | 19 | **Venues** (Resource service): hall, room, lab or other (from the name), location, capacity, features as the description |
| `equipment` | 23 | **Equipment** with its stock (`Total Quantity`) and category |
| `event` | 27 | **Published events** of each club, 2 hours long, at the given campus time (UTC+3), location and capacity; the matching announcement's text is the description |
| `announcement` | 39 | **Official announcements** (public or members only; workshop / event, volunteer call or general), posted by the role in *Posted By Role*, linked to the club's event of the same name, with their notifications |
| `member post` | 59 | **Member posts** on the clubs' feeds, dated from *Posted Ago* |

**Logos.** Every club has a logo. The club sheet's *Logo / Banner URL* column holds a picture placed in the cell for 12 clubs; the seven CCSIT tracks (CCSIT Club, Cyber Security, GDSC, AI & Robot, Programming, AWS Cloud, Tech Entrepreneurship) get theirs from `data/ccsit_club_logos.xlsx`, which maps each club name to its picture. Pictures are taken only from the cell next to the club's name (found through the cell's rich-value metadata, `xl/media/…`), scaled down to at most 640 px, and kept as `data/club_logos/<club-name>.png|jpg` (one file per club). `python -m scripts.import_workbook --extract-logos` rewrites them from both workbooks; the import copies them into `storage/logos/` for clubs without a logo. The AWS Cloud Club's logo is white on a transparent background, so it is easiest to see in dark mode.

**Accounts.** Imported accounts use `SEED_DEFAULT_PASSWORD`. The workbook has no ID numbers, so every imported student gets a random, unique **10-digit National ID** (رقم الهوية) and a random, unique **10-digit university ID** (the same ones on every run; the demo students get a random National ID too). The demo accounts are never changed by the import.

**Matching and clean-up.** Records are matched by a natural key (email, club name, committee name, resource name, event title, announcement title, post text), so re-running adds only what is missing. Other spellings in the sheets are resolved: club names (*Cybersecurity Club*, *Al-Nourian Club*, *Amazon Web Services Cloud Club* …), college names (*و تقنية* / *وتقنية*, *وكاله* / *وكالة*) and committee names (*Media* → *Media Committee*, *Technical* → the club's technical development committee). The import prints a summary per sheet and a note for everything it had to decide:

- Two different students share an email (`sara@`, `faisal@`): the second one gets `sara2@example.edu` / `faisal2@example.edu`, and their member posts are attributed to the member of that club
- For the seven CCSIT tracks, the club sheet's *President Name* differs from the president in the `student` sheet: the `student` sheet's account is the club's president
- Two committees appear only in the `student` sheet (Environment Club: *Events and Initiatives*, *Recycling*): they are added to the club
- Two events are dated in the past (Nazaha Club 2026-07-08, Engineering College Club 2026-03-09): they are imported as finished events
- Two venues are both called *قاعة المؤتمرات*: the one in D3 is named *قاعة المؤتمرات (D3)*
- The `student` sheet's *Year / Level* column has no field in CEMF and isn't imported; the workbook has no profile pictures

To update the real data, edit the workbook (keep the sheet and column names), then run `python -m scripts.import_workbook`. Existing records keep any changes made in the app; only missing ones are added.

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
curl http://127.0.0.1:8001/health      # likewise 8002 … 8006; each answers {"status": "ok", ...}
```

### 5.2 Serve the Frontend

The frontend is plain HTML/JavaScript styled with Tailwind CSS, so no Node.js build step is needed. In a new terminal:

```bash
python -m scripts.serve_frontend          # or: python -m http.server 5500 --directory frontend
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

The collection is a runnable tour of all six services: 134 requests in 8 folders (authentication, clubs, resources, events, registration, attendance, feedback, clean-up). Each request checks its status code and saves tokens/ids for the next ones.

1. Seed the demo data and start all services.
2. Open Postman → **Import** → select `postman/CEMF.postman_collection.json` and `postman/CEMF.local.postman_environment.json`.
3. Choose the **CEMF Local** environment (top-right) and set `demo_password` to your `SEED_DEFAULT_PASSWORD`. The file deliberately contains no real password.
4. Run the folders in order, or the whole collection with the **Collection Runner**. It creates one demo event and cancels it at the end, so it can be run again.

The collection is generated from `scripts/build_postman.py`. After changing an endpoint, update the request there and regenerate. `--check` runs the same requests from Python against the running services, so you can verify the collection without Postman:

```bash
python -m scripts.build_postman            # regenerate the JSON files
python -m scripts.build_postman --check    # regenerate + run all 134 requests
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
| `main` | Stable, demo-ready code only | Merged from `development` before a demo or submission |
| `development` | Integration branch where finished tasks come together | **Only via reviewed Pull Requests (squash merge)** |
| `feature/<task-name>` | One branch per task (e.g. `feature/club-membership-api`) | The team member working on the task |

**Never commit directly to `main` or `development`.**

### 6.2 First-Time Setup (each team member, once)

```bash
git config --global user.name  "Your Name"
git config --global user.email "your-github-email@example.com"

git clone https://github.com/JanaAlshammari/CEMF-Campus-Event-Management-Framework.git
cd CEMF-Campus-Event-Management-Framework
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

### 6.5 Releasing to `main` (Demo / Submission)

The team lead opens a PR from `development` → `main` once all tests pass and the system has been checked end to end. After it is merged, tag the release:

```bash
git checkout main
git pull origin main
git tag -a v1.0 -m "Demo release"
git push origin v1.0
```

Every branch's `README.md` describes that branch as a complete project: update it in the same change whenever setup steps, settings or features change.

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
| `PATCH /profiles/me` | Logged in | Edit `full_name`, `major`, `college_id`, `department`, `bio`, `linkedin_url`, `x_url` (links validated and normalised; `""` clears) and `national_id` (10 digits; `409 national_id_taken`) |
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
| `POST /suggestions` | Students | Send a suggestion (`category`: `event_idea`, `interest_team`, `new_club`, `site_improvement`, `other`; `title`, `body`); 10 a day (`409 too_many_suggestions`) |
| `GET /suggestions/me` | Logged in | Your suggestions with their status and the admins' answers |
| `GET /suggestions` | Admin | All suggestions with authors (`status`, `category`, `limit`, `offset`) and `new_count` |
| `PATCH /suggestions/{id}` | Admin | `status` and/or `admin_note`; the student is notified |
| `GET /notifications` | Logged in | Your notifications, newest first (`unread_only`, `category`, `limit`, `offset`) with `unread_count`; each has a `category`: `clubs`, `followed`, `events`, `bookings` or `other` |
| `GET /notifications/summary` | Logged in | `unread_count` and, per category, `total` and `unread` (the page's tabs) |
| `GET /notifications/unread-count` | Logged in | `{"unread_count"}` for the header bell |
| `POST /notifications/{id}/read`, `POST /notifications/read-all` | Logged in | Mark one, or all (`?category=` for one tab), as read |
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
| `POST /clubs` | Admin | Create a club (optional `name_ar`, `description_ar`, `college_id`, `president_user_id`) |
| `GET /clubs/{id}` | Logged in | Full club profile: everything above plus `founded_year`, `college`, `department`, `achievements`, `leadership_history` and the current `leaders` (inactive clubs: admins only) |
| `PATCH /clubs/{id}` | President / Admin | Edit name, `name_ar`, description, `description_ar`, activities, `founded_year` (`null` clears it), `college_id` (`null` unlinks it; choosing one replaces any old free-text `college`), `department`, `achievements` `[{year, title, description}]`, `leadership_history` `[{name, role, term}]` (lists replace the stored list; max 50 items), `registration_start` / `registration_end` (the application window; `null` removes an end; `400` if it ends before it starts). `is_active`: admin only |
| `PUT /clubs/{id}/logo` | President / Admin | Upload logo (multipart `file`, PNG/JPEG, max 2 MB) |
| `GET /clubs/{id}/logo` | Public | Logo image (public so `<img>` tags can load it) |
| `PUT /clubs/{id}/president` | Admin | Assign president (previous president becomes a member) |
| `GET /clubs/{id}/access` | Logged in | Caller's global + club role and permissions for this club |
| `GET /clubs/{id}/application-form` | Logged in | The form: `questions` (`key`, `en`, `ar`, `required`, `max_length`), `applicant` (prefilled from the profile), `can_apply` and `blocked_reason` (`pending`, `member`, `not_student`, `club_inactive`, `applications_not_open`, `applications_closed`), plus the window dates |
| `POST /clubs/{id}/applications` | Student | Apply: `{"answers": {"why_this_club": "…", "contribution": "…", "event_idea": "…", "about_you": "…"}, "major", "college_id", "department", "save_to_profile"}` (details optional, profile used otherwise). Max 1 pending per club (`409`); outside the club's window `409 applications_not_open` / `applications_closed` |
| `GET /memberships/me` | Logged in | Own applications: Pending / Accepted / Rejected |
| `GET /clubs/{id}/applications` | President / Committee Leader / Admin | List applications with `answers`, `applicant_details` and `decided_by` (`status_filter`, default `pending`) |
| `PATCH /clubs/{id}/applications/{application_id}` | President / Committee Leader / Admin | `{"decision": "accepted"}` or `{"decision": "rejected"}` |
| `GET /clubs/{id}/members` | President / Admin | Member list with club roles |
| `PUT /clubs/{id}/members/{user_id}/role` | President / Admin | `{"club_role": "committee_leader"}` or `{"club_role": "member"}` |
| `GET /internal/users/{id}` | Services (`X-Service-Key`) | Basic user info |
| `GET /internal/clubs/{id}/access/{user_id}` | Services (`X-Service-Key`) | A user's club access (background jobs) |
| `POST /internal/notifications/certificates` | Services | `{"items": [{"user_id", "title", "body", "link", "club_id"}]}`: notify students that certificates were published |
| `POST /internal/clubs/lookup` | Services | `{"ids": [..]}` → clubs' names and colleges (English and Arabic) |
| `GET /internal/clubs/{id}/emblem` | Services | A club's name, college and logo (base64), for certificates |
| `POST /internal/clubs/{id}/event-published` | Services (`X-Service-Key`) | The Event service reports a published event; the club's members and fans are notified (`{"notified": n}`) |

### 8.2 Event Management Service — `http://localhost:8002/api/v1`

Times are ISO 8601 **with a timezone**, e.g. `2026-12-10T16:00:00+03:00` or `2026-12-10T13:00:00Z`.

| Method & path | Who | Purpose |
|---|---|---|
| `GET /events` | Logged in | Browse/search **published** events (`q`, `club_id`, `start_time`, `end_time`, `upcoming` (default `true`), `volunteer` (`true`: volunteering events only), `limit`, `offset`) |
| `GET /events?include_unpublished=true&club_id={id}` | Organisers of that club / Admin | Also show drafts and cancelled events (admins may omit `club_id`) |
| `POST /events` | President / Committee Leader / Admin | Create a **draft** event (`club_id`, `title`, `description`, `location`, `start_time`, `end_time`, `capacity` (optional for online events: empty means unlimited seats), optional `volunteer_hours` for volunteering events, `mode` `in_person` / `online` with `meeting_url` required for online events) |
| `GET /events/{id}/meeting-link` | Organisers / Admin / registered students | The online event's `meeting_url` (`403 not_registered` for others, `404 no_meeting_link` for in-person events) |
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
| `GET /internal/events/{event_id}/registrations/{user_id}` | Services (`X-Service-Key`) | `{"registered": true/false}` (meeting links of online events) |
| `GET /internal/events/{event_id}/registrants` | Services (`X-Service-Key`) | Confirmed registrations with ticket codes (for the kiosk) |
| `POST /internal/events/{event_id}/registrations/cancel` | Services (`X-Service-Key`) | Cascade: cancel all registrations of a cancelled event (safe to repeat) |
| `POST /internal/events/{event_id}/capacity-check` | Services | `{"capacity": 30}` → `409` if more students are registered |

### 8.5 Attendance & Certification Service — `http://localhost:8004/api/v1`

| Method & path | Who | Purpose |
|---|---|---|
| `GET /events/{event_id}/check-in` | Organisers / team / Admin | Is check-in open; `opens_at` / `closes_at` |
| `POST /events/{event_id}/check-in/open` | Organisers / team / Admin | Open check-in (published events, within the window; `reason`: `too_early`, `event_ended`, `not_published`) |
| `POST /events/{event_id}/check-in/close` | Organisers / team / Admin | Close check-in |
| `POST /events/{event_id}/check-ins` | Organisers / team / Admin | `{"ticket_code": "K7QX-9MPA-3TRZ", "method": "qr" \| "manual"}` → student name, `late`, `certificate_status`, `checked_in_count`. Rejections: `404`/`409` with `reason` |
| `GET /events/{event_id}/check-ins` | Organisers / team / Admin | Everyone checked in (newest first) with names and certificate status |
| `GET /events/{event_id}/check-ins/summary` | Organisers / team / Admin | Live counts: `checked_in`, `registered`, `qr_count`, `manual_count`, `last_check_in_at`, open state |
| `GET /certificates/me` | Logged in | Your attendance certificates (`status`: `pending` / `issued` / `failed`, `download_url`, `college_name`, `verify_url`) |
| `GET /certificates/term/me` | Logged in | Your **published** end-of-term volunteering certificates (term, college, clubs with hours, total `volunteer_hours`) |
| `GET /certificates/term/review?club_id=…` | Club president / vice president / Admin | End-of-term certificates that include the club, drafts and published (`is_published`, `email_status`, `preview_url`) |
| `GET /certificates/term/{certificate_uid}/preview` | Reviewers | The PDF before it is published |
| `POST /certificates/term/publish` | Club president / vice president / Admin | `{"club_id", "certificate_uids": [..]}` (admins may omit `club_id`) → `published`, `already_published`; emails the PDFs and notifies the students |
| `GET /certificates/verify/{certificate_uid}` | **Public** | Is this certificate genuine: kind (`attendance` / `term`), student name, event or term, clubs, college, hours (`404 certificate_not_found`) |
| `POST /volunteering/term-certificates` | Admin | `{"semester": "first" | "second", "academic_year": "2026-2027", "start_time", "end_time"}` (the year may also be written `26-27`, `2026/27` or `27`; the label is built as "الفصل الدراسي الأول 2026-2027"; a ready `term_label` is still accepted instead) → issue (or refresh) the term's certificates; `400 term_not_ended` before the term is over. Returns `created`, `updated`, `students`, `certificates` |
| `GET /volunteering/term-certificates` | Admin | Issued term certificates (`start_time` / `end_time` for one term) |
| `GET /volunteering/me` | Logged in | Your volunteer hours: `total_hours` and the volunteering events you checked in to (newest first) |
| `GET /volunteering/users/{user_id}` | Admin (or yourself) | A student's volunteer hours |
| `GET /volunteering/report` (`event_id` or `club_id`, or neither for all clubs; optional `start_time` / `end_time`) | Admin | Volunteer report: `total_hours`, `student_count`, `event_count`, `missing_national_id`, `students` (hours per student, most first) and `records` |
| `GET /volunteering/terms` | Admin | Terms that certificates were prepared for: `term_label`, `start_time`, `end_time` (the day after the last day), `certificates`, `published`; newest first |
| `GET /clubs/{club_id}/activities` | President / Vice President / Committee Leaders / Admin | The club's internal activities with participants and credited hours (`can_delete`) |
| `POST /clubs/{club_id}/activities` | President / Vice President / Admin; Committee Leaders for their committees | `{"title", "kind": "internal_workshop" \| "committee_meeting" \| "club_task" \| "other", "committee_id", "activity_date", "hours", "participant_ids": [..], "notes"}`; `400 activity_in_future` / `activity_too_old` / `not_club_member` / `committee_required`, `403 not_your_committee` |
| `DELETE /clubs/{club_id}/activities/{id}` | President / Vice President / Admin / who recorded it | Delete it and its credited hours |
| `GET /volunteering/export` (same filters, `format=csv` / `xlsx`, optional `semester` + `academic_year`, or `term_label`, for the file name) | Admin | The same records as a CSV, or an **Excel workbook** (`format=xlsx`: total hours per student + every check-in), with National IDs and credited hours, named after the term or dates and the club, for the national volunteering platform (`400 not_volunteer_event` for a regular event) |
| `GET /events/{event_id}/check-in/access` | Logged in | `can_check_in`, `is_organiser`, `is_staff` for the caller |
| `GET /events/{event_id}/check-in/team` | Organisers / team | The event's check-in team |
| `POST /events/{event_id}/check-in/team` | Organisers / Admin | `{"user_ids": [..]}` add accepted club members (`400 not_club_member` otherwise); returns the team |
| `DELETE /events/{event_id}/check-in/team/{user_id}` | Organisers / Admin | Remove someone from the team |
| `GET /check-in/assignments/me` | Logged in | Upcoming events where you're on the check-in team |
| `POST /events/{event_id}/kiosks` | Organisers / team | Start a self check-in kiosk (`{"label"}`, published upcoming events, max 10 active) → `token` (shown once), `expires_at` |
| `GET /events/{event_id}/kiosks` | Organisers / team | Active kiosks (label, who started it, check-ins) |
| `POST /events/{event_id}/kiosks/{kiosk_id}/end` | Organisers / team | End a kiosk remotely |
| `GET /kiosk` | Kiosk (`X-Kiosk-Token`) | The event, whether check-in is open, live count |
| `POST /kiosk/search` | Kiosk | `{"name"}` (≥ 3 letters) → up to 6 `{registration_id, display_name, email_hint, checked_in}` |
| `POST /kiosk/check-in` | Kiosk | `{"identifier": email / university ID / National ID}` or `{"registration_id"}` → `status` (`checked_in` / `already_checked_in`), first name, `volunteer_hours`, `certificate`; `404 not_registered`, `409 check_in_closed` |
| `POST /kiosk/end` | Kiosk | The kiosk ends itself |
| `GET /certificates/{certificate_uid}/download` | Owner only | The PDF of either kind of certificate (`404` for anyone else) |
| `POST /certificates/events/{event_id}/issue` | Organisers / Admin | After the event: finalise attendance and email every verified attendee's certificate → `202` with `attendees`, `queued`, `already_emailed`, `skipped_late` (`400 event_not_ended` before the end) |
| `GET /certificates/events/{event_id}` | Organisers / Admin | Each attendee's certificate and email status (`sent` / `failed` + error) |

Event service addition (internal): `POST /internal/events/lookup` with `{"event_ids": [...]}` → those events, whatever their status (used for volunteer hours).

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
| `/pages/notifications.html` (`?category=…`) | Logged in | **Notifications** in tabs (*All*, *My clubs & committees*, *Followed clubs*, *Events & certificates*, *Bookings*, *Other*) with unread counts, an all / unread filter, open one (marks it read), **Mark all as read** for the open tab; the header bell shows the unread count |
| `/pages/profile.html` (`?id=…` for others) | Logged in | **Student profile** (your name in the header opens yours): photo, name, major · college · department, bio, LinkedIn / X, clubs with roles, their club posts; on your own: **Edit profile** form (incl. National ID), photo upload, private favorites list, email, university and National ID, and the **Volunteer hours** counter with the events and club activities it comes from (admins see the IDs and hours too); a **Certificates** sub-tab (own student profile; *Profile* / *Certificates* tabs, `#certificates` opens it; Arabic, right to left): end-of-term volunteering and attendance certificates, each with **Download PDF**, **Print** and the verification link |
| `/pages/verify.html?code=…` | **Public** | **Verify a certificate** by its ID (opened by the QR code on every certificate): valid / not found, with the student, event or term, clubs, college and hours |
| `/pages/about.html` | Public | **About Us** (عن المنصة): about the platform, **vision** (الرؤية) and **mission** (الرسالة), each in English and Arabic side by side (stacked on phones); then why CEMF exists, what students, club leaders and the university can do, and its values. Linked from the header (everyone) and the footer |
| `/pages/login.html`, `/pages/register.html` | Public | Log in / create a student account |
| `/pages/events.html` (`?volunteer=true`) | Logged in | **Events → Browse events**: search published events (filter by club, include past events, **volunteering only**); volunteering events carry a *Volunteering · 3 h* badge. Students switch to **My tickets** with the tab above |
| `/pages/event.html?id=…` | Logged in | Event details and live seat count. Students register / cancel and open their ticket. After an event, attendees get a star-rating feedback form. Online events show an *Online* badge and, for organisers and registered students, **Join meeting**. Organisers also get publish/cancel actions, **Run check-in**, **Feedback & report**, **Publish certificates** after the event (each attendee's certificate as *Draft* / *Published* and its email status), the event's **venue & equipment** requests with their status, a request form (setup / clean-up minutes pre-filled to 30, live availability and stock check), and the registration list |
| `/pages/my-tickets.html` | Students | **Events → My tickets**: **Helping with check-in** (events where you're on the check-in team, with *Run check-in*), upcoming and past registrations; show the QR ticket and code; cancel before the event; **Give feedback** for events you attended; **My certificates** with PDF download |
| `/pages/check-in.html?event_id=…` | Organisers / check-in team / Admin | Open/close check-in, scan QR codes with the device camera or type codes, instant green/red result with reason (plus sound/vibration), live count vs. registrations (QR / manual / kiosk), recent check-ins; **Entrance kiosk** (start one on this device, see and end active kiosks); **Check-in team** (organisers add club members or a whole committee, and remove them) |
| `/pages/kiosk.html` | Kiosk device | **Self check-in**: the event, *Email or ID* or *Find my name*, a large welcome screen (with volunteer hours credited) that resets after a few seconds, the live count and *End kiosk*. No header, menu or footer |
| `/pages/manage-events.html` | Presidents / Vice Presidents / Committee Leaders / Admin | List all of a club's events (incl. drafts), create and edit events (format **In person** / **Online** with the meeting link; tick **Volunteering event** to credit check-ins with volunteer hours, pre-filled with the event's length). Opened from **Manage → Manage events**, with tabs to switch to *Manage club*. A new event can pick a **venue** (only venues free for the event plus 30 minutes before and after are listed); after saving, a **Venue & equipment** panel requests more and shows each request's status |
| `/pages/admin-resources.html` | Admin | **Booking requests** queue (each shows whether it can still be approved; approve / reject with a note to the club), the venue & equipment **inventory** (seats, units in stock; add / edit / remove / restore), and all bookings by status |
| `/pages/resources.html` (`?club=…`, `&day=…`, `&view=equipment`) | Presidents / Vice Presidents / Committee Leaders / Admin | **Venues & equipment**: a day calendar of every venue (approved and pending slots, the club's own highlighted), equipment stock with units free that day, a request form for one of the club's upcoming events (setup / clean-up time, availability check, helper note) and the club's bookings with their status (withdraw / release). Linked from Manage club, Manage events and each event |
| `/pages/feedback.html?event_id=…` | Organisers / Admin | Create the survey (with a question builder), open/close it, and see the report: average with stars, response count and rate, distribution bars, per-question results, anonymous comments |
| `/pages/admin-volunteers.html` (`?term=first&year=2026-2027&club=…&from=…&to=…`) | Admin | **Volunteer reports**: **Term** + **Academic year** lists (fill the dates) or your own dates, all clubs or one club, applied as you change them; totals and two sub-tabs, **Hours per student** (National IDs, missing ones flagged) and **Check-ins at volunteering events** (club activities labelled); **Download Excel** (or CSV), named after the term or dates and the club, for the national volunteering platform; **End-of-term volunteering certificates** for the chosen dates (term name, *Prepare certificates*, the list prepared for that term as *Draft* / *Published*, and *Publish all drafts*). Tabs switch to Feedback reports |
| `/pages/admin-reports.html` | Admin | **Feedback reports** (tabs switch to Volunteer reports): system-wide feedback: overall average, distribution, and every event's response count and average (filter by club) |
| `/pages/apply.html?club=…` | Students | **Club application form**: details prefilled from the profile (editable, optional *update my profile*), the 4 questions in English and Arabic (the last one optional) with character counters; after sending, back to the club page |
| `/pages/suggestions.html` | Students | **Send a suggestion** (topic, title, details) and follow your suggestions' status and the admins' answers. Linked from the footer |
| `/pages/admin-suggestions.html` | Admin | **Student suggestions**: filter by status and topic, set the status and answer (the student is notified) |
| `/pages/manage-club.html` | Presidents / Vice Presidents / Committee Leaders / Admin | Opened from **Manage → Manage club** (tabs switch to *Manage events* for the same club). An **Activities** tab (president, vice president, committee leaders, admin) records internal workshops, committee meetings and club tasks and credits volunteer hours to the participants. A **Certificates** tab (president, vice president, admin) lists the club's end-of-term certificates: preview each PDF and **publish** selected ones or all drafts. Tabs: review membership applications (details, bilingual answers, accept/reject, who decided), **Committees** (the president creates, edits and deletes committees and picks leaders; leaders add and remove members of the committees they lead; each links to its chat group). **Committee leaders see only these tabs and Activities**; member list with **Make / remove Committee Leader** and (president / admin) **Make / remove Vice President**, edit profile and logo. Admins can also assign the president and (de)activate the club |
| `/pages/admin.html` | Admin | Administration hub with live counts, linking to all admin pages |
| `/pages/admin-users.html` | Admin | Search users; create accounts with a role; edit, reset password, deactivate |
| `/pages/admin-clubs.html` | Admin | All clubs incl. inactive with their college; create a club with a college and president; activate/deactivate; open club management; **manage the colleges** (add, rename, Arabic name, tab order, delete empty ones) |
| `/pages/club-feedback.html?club_id=…` | Club organisers / Admin | One club's feedback over time: average, responses, trend (declining / stable / improving), a rating-per-event chart with hover details, and tables by month and by event. Linked from Manage club, Manage events and admin Feedback reports |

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
| A page shows an old header or a script error like `... is not defined` after pulling new code | The browser is still using an old cached `auth.js`. Serve the frontend with `python -m scripts.serve_frontend` (it makes browsers check for changes on every load) and reload once with **Ctrl+F5**. When you change a file in `frontend/js` or `frontend/css`, raise the `?v=` number on every page's `<script>` / `<link>` tags, `CEMF_ASSET_VERSION` in `frontend/js/auth.js` **and** `frontend/js/version.json` to the same value (`shared/tests/test_frontend_assets.py` checks they match). The first page opened after an update then downloads every page and shared file again once, so pages the browser saved earlier (even from a plain `http.server`) can't show the old top bar. Tabs left open across an update check `version.json` when they are shown again and reload themselves once with the new pages |
| The browser shows CORS errors | Serve the frontend at an origin listed in `CORS_ORIGINS` (default `http://localhost:5500`) |
| Camera doesn't start on the check-in page | Browsers allow the camera only on `localhost` or HTTPS, and only after permission. Use manual code entry otherwise |
| Logged out unexpectedly | Tokens expire after 8 hours, and a deactivated account is signed out immediately |
| `relation ... does not exist` or `column ... does not exist` | Run `python -m scripts.init_db`: it creates missing tables **and adds missing columns** while keeping your data. For a clean start use `python -m scripts.init_db --reset` then `python -m scripts.seed` (local data is lost) |
| Certificate emails don't arrive | Without `SMTP_HOST` nothing is sent: look in `storage/outbox/` for the `.eml` files. With SMTP configured, the event's Certificates card shows the error of each failed email; fix the settings, restart the Attendance service and click **Issue & email certificates** again (only failed/unsent ones are sent) |
| `[skip] real clubs workbook not found` when seeding | `data/udksa_clubs_data.xlsx` is missing from your checkout; restore it (`git checkout -- data/`) and run `python -m scripts.import_workbook` |
| The Clubs page still shows clubs or colleges that aren't in the workbook | They were created earlier in your local database (the seed and import only add). Start clean with `python -m scripts.init_db --reset` and `python -m scripts.seed` |
| `Address already in use` / port busy | Another copy of the service is running. Close it, or find it with `netstat -ano \| findstr :8001` (Windows) / `lsof -i :8001` |
| Many requests time out at exactly 30 s under heavy load | Database pool exhaustion. Keep `DB_POOL_SIZE + DB_MAX_OVERFLOW` ≥ 40 (the defaults); the session dependency is async so a burst of requests can't deadlock the pool |

---

## 10. Feature Status & Verification

| Area | Status |
|---|---|
| Shared core: configuration, per-service database schemas, JWT authentication, global and club-scoped RBAC, internal service key | ✅ Implemented |
| **Club & Membership** (8001): accounts and profiles, colleges, clubs and club profiles, favorites, application form and window, memberships and club roles, committees, chat groups, announcements, member posts, notifications, suggestion box | ✅ Implemented |
| **Event Management** (8002): in-person and online events, publishing, volunteering events, time changes and cancellation cascade | ✅ Implemented |
| **Registration & Ticketing** (8003): seat-locked registration, QR tickets, cancellation, atomic ticket check-in | ✅ Implemented |
| **Attendance & Certification** (8004): QR / manual check-in, check-in team, entrance kiosk, attendance and end-of-term certificates (publish, email, verify), club activities, volunteer hours, reports and Excel / CSV exports | ✅ Implemented |
| **Feedback & Evaluation** (8005): surveys, event reports, per-club trends, system-wide report | ✅ Implemented |
| **Resource & Equipment** (8006): venue and equipment inventory, time-slot bookings with setup / clean-up, admin approval, no double-booking | ✅ Implemented |
| Frontend: every page for students, club leaders and admins, About Us (English and Arabic), light / dark mode, phone layouts | ✅ Implemented |
| Real data: the university's clubs workbook (clubs, logos, students and roles, committees, venues, equipment, events, announcements, member posts) imported by `seed` / `import_workbook` | ✅ Implemented |
| Tooling: `init_db`, `seed`, `import_workbook`, `run_all`, `serve_frontend`, Postman collection, end-to-end test, load test | ✅ Implemented |

**How this branch is verified** (run these yourself with sections 5.4 to 5.8):

- `pytest`: unit and API tests for every service (492 tests), including concurrency tests for double-booking, overfilling, double check-in and double feedback.
- `pytest tests_e2e`: one complete lifecycle across all six running services.
- `python -m scripts.build_postman --check`: all 134 Postman requests.
- `python -m scripts.load_test`: 100 concurrent users, all SRS targets met with 0 errors (section 1.7).
- `black --check .` and `flake8 .`: no formatting or lint problems.
- Every user role's main flows clicked through in a real browser (Microsoft Edge), at desktop and phone widths, with no script errors.
