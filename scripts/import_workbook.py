"""Import the real clubs workbook (`data/udksa_clubs_data.xlsx`) into CEMF. Safe to re-run.

Usage (after `python -m scripts.init_db`; `python -m scripts.seed` also runs it):
    python -m scripts.import_workbook                  # import everything
    python -m scripts.import_workbook --extract-logos  # (re)write data/club_logos/ from the
                                                       # pictures in the club sheet and in
                                                       # data/ccsit_club_logos.xlsx

Sheets and what they become:
    club          colleges, clubs (English + Arabic name and bio, college, department,
                  founded year, logo, committees, past presidents)
    student       student accounts (password: SEED_DEFAULT_PASSWORD), profiles, club
                  memberships and roles, committee membership and leaders, favorites
    venues        venues (Resource service)
    equipment     equipment with its stock (Resource service)
    event         published events (Event service), 2 hours long, in campus time (UTC+3)
    announcement  official club announcements (public or members only)
    member post   member posts on the clubs' feeds

Records are matched by a natural key (email, club name, committee name, resource name,
event title, announcement title, post text), so running the import again adds only what is
missing and never duplicates anything. Problems in the data (unknown clubs, duplicate
emails, ...) are reported at the end instead of stopping the import.
"""

import argparse
import re
import sys
import warnings
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree

import openpyxl
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from services.club_service.database import db as club_db
from services.club_service.models import (
    AnnouncementAudience,
    AnnouncementKind,
    Club,
    ClubAnnouncement,
    ClubFavorite,
    ClubPost,
    ClubRole,
    College,
    Committee,
    CommitteeMember,
    GlobalRole,
    Membership,
    MembershipStatus,
    User,
)
from shared.config import get_settings
from shared.database import utcnow
from shared.security import hash_password
from shared.storage import resolve_path, save_bytes

ROOT = Path(__file__).resolve().parents[1]
WORKBOOK = ROOT / "data" / "udksa_clubs_data.xlsx"
LOGO_DIR = ROOT / "data" / "club_logos"
# Logos of the seven CCSIT tracks, one picture per club (club name | Logo)
CCSIT_LOGOS = ROOT / "data" / "ccsit_club_logos.xlsx"
LOGO_MAX_PX = 640
CAMPUS_TZ = timezone(timedelta(hours=3))  # dates in the workbook are Saudi local time
EVENT_LENGTH = timedelta(hours=2)  # the workbook gives start times only

# (English name, short tab label, Arabic name, tab order). The demo seed uses the same list.
COLLEGES: list[tuple[str, str, str, int]] = [
    (
        "College of Computer Science and Information Technology",
        "Computer Science",
        "كلية علوم الحاسب وتقنية المعلومات",
        1,
    ),
    ("College of Business Administration", "Business", "كلية إدارة الأعمال", 2),
    ("College of Engineering", "Engineering", "كلية الهندسة", 3),
    ("College of Science", "Science", "كلية العلوم", 4),
    ("College of Arts", "Arts", "كلية الآداب", 5),
    ("Vice Deanship of Student Affairs", "Student Affairs", "وكالة عمادة شؤون الطلاب", 6),
]

# Other spellings of club names used in the student and member post sheets.
CLUB_ALIASES = {
    "cybersecurity club": "Cyber Security Club",
    "google developer student clubs": "Google Developer Student Clubs (GDSC)",
    "gdsc": "Google Developer Student Clubs (GDSC)",
    "artificial intelligence and robotics club": "AI & Robot Club",
    "college of business administration club": "CBA Club",
    "college of computer science and it club": "CCSIT Club",
    "amazon web services cloud club": "AWS Cloud Club",
    "al-nourian club": "Al-Nourain Club",
}

ROLES = {
    "president": ClubRole.PRESIDENT,
    "vice president": ClubRole.VICE_PRESIDENT,
    "committee leader": ClubRole.COMMITTEE_LEADER,
    "member": ClubRole.MEMBER,
}

ANNOUNCEMENT_KINDS = {
    "workshop": AnnouncementKind.WORKSHOP,
    "event": AnnouncementKind.WORKSHOP,
    "volunteer": AnnouncementKind.VOLUNTEER_CALL,
    "announcement": AnnouncementKind.GENERAL,
}


# ---------------------------------------------------------------- text helpers


def clean(value) -> str:
    """A cell as tidy text ('' for empty cells and Excel errors such as #VALUE!)."""
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.startswith("#") and text.endswith("!") else re.sub(r"[ \t]+", " ", text)


def arabic_key(text: str) -> str:
    """Comparable form of an Arabic or English name: no diacritics, unified letter
    forms, no spaces, lowercase ("وكاله"/"وكالة" and "و تقنية"/"وتقنية" match)."""
    text = re.sub(r"[ً-ْـ]", "", text)  # harakat and tatweel
    text = re.sub("[أإآ]", "ا", text).replace("ة", "ه").replace("ى", "ي")
    return re.sub(r"\s+", "", text).lower()


def slug(name: str) -> str:
    """'Google Developer Student Clubs (GDSC)' -> 'google-developer-student-clubs-gdsc'."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def split_names(text: str) -> list[str]:
    """Names separated by Arabic or Latin commas."""
    return [n.strip() for n in re.split(r"[،,]", text) if n.strip()]


def two_languages(text: str) -> str:
    """'Arabic | English' cells become two paragraphs."""
    parts = [p.strip() for p in text.split(" | ") if p.strip()]
    return "\n\n".join(parts)


def english_part(title: str) -> str:
    """The English half of an 'Arabic / English' (or 'English / Arabic') title."""
    for part in title.split(" / "):
        if re.search(r"[A-Za-z]", part) and not re.search(r"[؀-ۿ]", part):
            return part.strip().lower()
    return title.strip().lower()


def hours_ago(text: str) -> timedelta:
    """'2 hours ago' / '1 day ago' / '3 days ago' -> a timedelta (default: 1 hour)."""
    match = re.match(r"(\d+)\s*(minute|hour|day|week)", text.lower())
    if not match:
        return timedelta(hours=1)
    amount, unit = int(match.group(1)), match.group(2)
    return timedelta(**{f"{unit}s": amount})


# ---------------------------------------------------------------- the report


@dataclass
class Report:
    """What the import did, per sheet, and the problems it found in the data."""

    counts: dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))
    warnings: list[str] = field(default_factory=list)

    def add(self, sheet: str, what: str, n: int = 1) -> None:
        self.counts[sheet][what] += n

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    def print(self) -> None:
        print("\nWorkbook import summary")
        for sheet, counter in self.counts.items():
            parts = ", ".join(f"{k}: {v}" for k, v in counter.items())
            print(f"  {sheet:<13} {parts}")
        if self.warnings:
            print(f"\n{len(self.warnings)} note(s) about the data:")
            for message in self.warnings:
                print(f"  - {message}")


# ---------------------------------------------------------------- reading the workbook


def read_sheet(wb, name: str) -> list[dict[str, str]]:
    """The rows of a sheet as {header: text}, skipping empty rows (row numbers kept)."""
    ws = wb[name]
    rows = ws.iter_rows(values_only=True)
    headers = [clean(h) for h in next(rows)]
    out = []
    for number, row in enumerate(rows, start=2):
        record = {h: clean(v) for h, v in zip(headers, row) if h}
        if any(record.values()):
            record["_row"] = str(number)
            out.append(record)
    return out


def embedded_pictures(path: Path, sheet_index: int = 1) -> dict[str, tuple[bytes, str]]:
    """Pictures placed *in cells* (Excel's "Place in cell") of one sheet: {cell: (bytes,
    extension)}. openpyxl doesn't read these, so follow the workbook's rich-value chain:
    cell vm -> value metadata -> rich value -> relationship -> xl/media file."""
    ns = {
        "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
        "rv": "http://schemas.microsoft.com/office/spreadsheetml/2017/richdata",
        "rel": "http://schemas.microsoft.com/office/spreadsheetml/2022/richvaluerel",
        "xlrd": "http://schemas.microsoft.com/office/spreadsheetml/2017/richdata",
        "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
        "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    }
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        if "xl/metadata.xml" not in names or "xl/richData/rdrichvalue.xml" not in names:
            return {}
        meta = ElementTree.fromstring(z.read("xl/metadata.xml"))
        # future metadata block index -> rich value index
        future = [
            int(rvb.get("i"))
            for rvb in meta.iterfind(".//m:futureMetadata[@name='XLRICHVALUE']/m:bk//xlrd:rvb", ns)
        ]
        value_meta = meta.find("m:valueMetadata", ns)
        # value metadata block (1-based, the cell's vm) -> rich value index
        vm_to_rv = {}
        if value_meta is not None:
            for number, bk in enumerate(value_meta.iterfind("m:bk", ns), start=1):
                rc = bk.find("m:rc", ns)
                vm_to_rv[number] = future[int(rc.get("v"))]
        rich_values = [
            [int(v.text) for v in rv.iterfind("rv:v", ns)]
            for rv in ElementTree.fromstring(z.read("xl/richData/rdrichvalue.xml")).iterfind(
                "rv:rv", ns
            )
        ]
        rel_ids = [
            rel.get(f"{{{ns['r']}}}id")
            for rel in ElementTree.fromstring(z.read("xl/richData/richValueRel.xml"))
        ]
        targets = {
            rel.get("Id"): rel.get("Target")
            for rel in ElementTree.fromstring(
                z.read("xl/richData/_rels/richValueRel.xml.rels")
            ).iterfind("pr:Relationship", ns)
        }
        sheet = ElementTree.fromstring(z.read(f"xl/worksheets/sheet{sheet_index}.xml"))
        pictures = {}
        for cell in sheet.iterfind(".//m:c[@vm]", ns):
            rv_index = vm_to_rv.get(int(cell.get("vm")))
            if rv_index is None or rv_index >= len(rich_values):
                continue
            rel_index = rich_values[rv_index][0]
            target = targets.get(rel_ids[rel_index]) if rel_index < len(rel_ids) else None
            if not target:
                continue
            media = "xl/" + target.replace("../", "")
            pictures[cell.get("r")] = (z.read(media), Path(media).suffix.lower())
        return pictures


def extract_logos(path: Path) -> list[Path]:
    """Write the club logos placed in cells of a workbook to data/club_logos/<club>.<ext>.

    In every sheet, a column whose header contains "Logo" holds the pictures and the
    column headed "Club Name ..." names the club on the same row (the clubs workbook's
    club sheet, and data/ccsit_club_logos.xlsx for the CCSIT tracks). Large pictures are
    scaled down to at most LOGO_MAX_PX on their longer side.
    """
    from io import BytesIO

    from openpyxl.utils import get_column_letter
    from PIL import Image

    wb = openpyxl.load_workbook(path, read_only=True)
    LOGO_DIR.mkdir(parents=True, exist_ok=True)
    written = []
    for sheet_index, ws in enumerate(wb.worksheets, start=1):
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            continue
        headers = [clean(h).lower() for h in rows[0]]
        name_col = next((i for i, h in enumerate(headers) if h.startswith("club name")), None)
        logo_col = next((i for i, h in enumerate(headers) if "logo" in h), None)
        if name_col is None or logo_col is None:
            continue
        names = {r: clean(row[name_col]) for r, row in enumerate(rows[1:], start=2)}
        letter = get_column_letter(logo_col + 1)
        for cell, (data, ext) in embedded_pictures(path, sheet_index).items():
            column, row = re.match(r"([A-Z]+)(\d+)", cell).groups()
            club = names.get(int(row))
            if column != letter or not club:
                continue
            image = Image.open(BytesIO(data))
            if max(image.size) > LOGO_MAX_PX:
                image.thumbnail((LOGO_MAX_PX, LOGO_MAX_PX))
                out = BytesIO()
                image.save(out, format="PNG" if ext == ".png" else "JPEG", optimize=True)
                data = out.getvalue()
            target = LOGO_DIR / f"{slug(club)}{'.jpg' if ext == '.jpeg' else ext}"
            for old in LOGO_DIR.glob(f"{slug(club)}.*"):  # one logo file per club
                if old != target:
                    old.unlink()
            target.write_bytes(data)
            written.append(target)
    return written


@dataclass
class Workbook:
    """The workbook's sheets, read once."""

    clubs: list[dict]
    students: list[dict]
    venues: list[dict]
    equipment: list[dict]
    events: list[dict]
    announcements: list[dict]
    posts: list[dict]


def load(path: Path = WORKBOOK) -> Workbook:
    """Read every sheet of the workbook."""
    # the workbook's drop-down lists use an Excel extension openpyxl skips (harmless)
    warnings.filterwarnings("ignore", message="Data Validation extension", module="openpyxl")
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    return Workbook(
        clubs=read_sheet(wb, "club"),
        students=read_sheet(wb, "student"),
        venues=read_sheet(wb, "venues"),
        equipment=read_sheet(wb, "equipment"),
        events=read_sheet(wb, "event"),
        announcements=read_sheet(wb, "announcement"),
        posts=read_sheet(wb, "member post"),
    )


# ---------------------------------------------------------------- club service data


@dataclass
class ClubRefs:
    """Ids the other services' imports need."""

    clubs: dict[str, int] = field(default_factory=dict)  # canonical club name -> id
    leaders: dict[str, dict[str, int]] = field(default_factory=dict)  # club -> role -> user
    admin_id: int | None = None


class ClubIndex:
    """Resolves the club names used across the sheets to the club sheet's names."""

    def __init__(self, names: list[str]):
        self.by_key = {n.lower(): n for n in names}

    def resolve(self, value: str) -> str | None:
        key = value.strip().lower()
        if key in self.by_key:
            return self.by_key[key]
        alias = CLUB_ALIASES.get(key)
        return alias if alias and alias.lower() in self.by_key else None


def college_for(value: str, colleges: dict[str, College]) -> tuple[College | None, str]:
    """The college an Arabic college name belongs to, plus any department written after
    it ("كلية العلوم قسم الأحياء" -> College of Science, "الأحياء")."""
    key = arabic_key(value)
    for ar_key in sorted(colleges, key=len, reverse=True):
        if key.startswith(ar_key):
            rest = value.split("قسم", 1)[1].strip() if "قسم" in value else ""
            return colleges[ar_key], rest
    return None, ""


def ensure_colleges(db: Session) -> dict[str, College]:
    """The real colleges (created if missing). Returns {arabic_key(name_ar): college}."""
    out = {}
    for name, short, name_ar, order in COLLEGES:
        college = db.scalar(select(College).where(func.lower(College.name) == name.lower()))
        if college is None:
            college = College(name=name, short_name=short, name_ar=name_ar, sort_order=order)
            db.add(college)
            db.flush()
        out[arabic_key(name_ar)] = college
    return out


def founded_year(bio: str) -> int | None:
    """'established in 2013' / 'launched in 2019' -> the year."""
    match = re.search(r"(?:established|founded|launched) in (\d{4})", bio, re.I)
    return int(match.group(1)) if match else None


def past_presidents(text: str) -> list[dict]:
    """'Name، Name (2025-2026)' -> [{"name", "role", "term"}, ...]."""
    term_match = re.search(r"\(([^)]*)\)", text)
    term = term_match.group(1).strip() if term_match else ""
    names = split_names(re.sub(r"\([^)]*\)", "", text))
    return [{"name": n, "role": "President", "term": term} for n in names if len(n) >= 2]


def logo_file(club_name: str) -> Path | None:
    """The club's logo in data/club_logos (PNG or JPEG), if there is one."""
    for ext in (".png", ".jpg", ".jpeg"):
        path = LOGO_DIR / f"{slug(club_name)}{ext}"
        if path.is_file():
            return path
    return None


def attach_logo(club: Club, report: Report) -> None:
    """Store the club's logo unless it already has one that still exists on disk."""
    if club.logo_path:
        try:
            resolve_path(club.logo_path)
            return
        except Exception:  # the file was removed: store it again
            pass
    path = logo_file(club.name)
    if path is None:
        return
    club.logo_path = save_bytes(
        path.read_bytes(), "logos", ".jpg" if path.suffix != ".png" else ".png"
    )
    report.add("club", "logos")


def unique_emails(students: list[dict], report: Report) -> None:
    """Give a second *different* person sharing an email a free variant (sara2@...)."""
    seen: dict[str, str] = {}
    taken = {s["University Email"].lower() for s in students}
    for s in students:
        email = s["University Email"].lower()
        if email in seen and seen[email] != s["Student Name"]:
            local, domain = email.split("@", 1)
            n = 2
            while f"{local}{n}@{domain}" in taken:
                n += 1
            new = f"{local}{n}@{domain}"
            taken.add(new)
            report.warn(
                f"student row {s['_row']}: {email} is already used by {seen[email]} "
                f"(row of another club); {s['Student Name']} was given {new}"
            )
            s["University Email"] = new
        else:
            seen.setdefault(email, s["Student Name"])
            s["University Email"] = email


def get_or_create_user(
    db: Session, email: str, name: str, password_hash: str, report: Report, sheet: str
) -> User:
    """The account with this email (created with the seed password if missing). Every
    imported student has a random, unique 10-digit National ID and university ID."""
    from scripts.seed import demo_national_id, demo_university_id

    user = db.scalar(select(User).where(User.email == email))
    if user is not None:
        report.add(sheet, "accounts already there")
        if user.role == GlobalRole.STUDENT:  # fill IDs missing from earlier imports
            user.national_id = user.national_id or demo_national_id(db, email)
            user.university_id = user.university_id or demo_university_id(db, email)
        return user
    user = User(
        email=email,
        full_name=name,
        password_hash=password_hash,
        role=GlobalRole.STUDENT,
        is_active=True,
        national_id=demo_national_id(db, email),
        university_id=demo_university_id(db, email),
    )
    db.add(user)
    db.flush()
    report.add(sheet, "accounts")
    return user


def ensure_membership(db: Session, user: User, club: Club, role: ClubRole, report: Report) -> None:
    """An accepted membership with this role (an existing one keeps its status/role)."""
    membership = db.scalar(
        select(Membership).where(Membership.user_id == user.id, Membership.club_id == club.id)
    )
    if membership is not None:
        report.add("student", "memberships already there")
        return
    db.add(
        Membership(
            user_id=user.id,
            club_id=club.id,
            status=MembershipStatus.ACCEPTED,
            club_role=role,
            answers=[],
            applicant_details={},
            decided_at=utcnow(),
        )
    )
    db.flush()
    report.add("student", "memberships")


def committee_key(name: str) -> str:
    """'Media Committee' and 'Media' compare equal; so do small spelling differences."""
    words = re.sub(r"[^a-z& ]", " ", name.lower()).split()
    return " ".join(w.rstrip("s") for w in words if w != "committee")


def match_committee(name: str, committees: dict[str, Committee]) -> Committee | None:
    """The club's committee a student sheet entry means ("Media" -> "Media Committee",
    "Technical" -> the club's technical development committee)."""
    key = committee_key(name)
    if key in committees:
        return committees[key]
    # oldest first (the club sheet's order), so the same row always picks the same committee
    ordered = sorted(committees.items(), key=lambda item: item[1].id)
    if key == "technical":
        for k, c in ordered:
            if "technical" in k:
                return c
        specialised = ("business", "web", "mobile", "app", "game")
        for k, c in ordered:  # e.g. "Google Technologies Development Committee"
            if "development" in k and not any(word in k.split() for word in specialised):
                return c
    for k, c in ordered:  # "Events" -> "Activities and Events Committee"
        if key and (k.endswith(" " + key) or k.startswith(key + " ")):
            return c
    return None


def import_club_service(db: Session, wb: Workbook, password_hash: str, report: Report) -> ClubRefs:
    """Colleges, clubs, accounts, memberships, committees, favorites, announcements and
    member posts (everything in the Club service's schema)."""
    from services.club_service.services.chat import ensure_club_channels

    refs = ClubRefs()
    colleges = ensure_colleges(db)
    index = ClubIndex([c["Club Name (EN)"] for c in wb.clubs])
    clubs: dict[str, Club] = {}
    committees: dict[str, dict[str, Committee]] = {}

    # -- clubs
    for row in wb.clubs:
        name = row["Club Name (EN)"]
        college, department = college_for(row["College"], colleges)
        if college is None:
            report.warn(f"club row {row['_row']}: unknown college '{row['College']}' for {name}")
        club = db.scalar(select(Club).where(func.lower(Club.name) == name.lower()))
        if club is None:
            club = Club(
                name=name,
                name_ar=row["Club Name (AR)"],
                description=row["Short Bio (EN)"],
                description_ar=row["Short Bio (AR)"],
                activities="",
                founded_year=founded_year(row["Short Bio (EN)"]),
                college_id=college.id if college else None,
                college="" if college else row["College"],
                department=department,
                achievements=[],
                leadership_history=past_presidents(row["Past Presidents (Names & Periods)"]),
                is_active=True,
            )
            db.add(club)
            db.flush()
            report.add("club", "clubs")
        else:
            report.add("club", "clubs already there")
            # fill the Arabic name and bio of clubs created before they existed
            club.name_ar = club.name_ar or row["Club Name (AR)"]
            club.description_ar = club.description_ar or row["Short Bio (AR)"]
        attach_logo(club, report)
        clubs[name] = club
        refs.clubs[name] = club.id

        committees[name] = {
            committee_key(c.name): c
            for c in db.scalars(select(Committee).where(Committee.club_id == club.id))
        }
        for committee_name in split_names(row["Committees"]):
            committee_name = re.sub(r"\bCommitte\b", "Committee", committee_name)
            if committee_key(committee_name) in committees[name]:
                continue
            committee = Committee(club_id=club.id, name=committee_name[:80], description="")
            db.add(committee)
            db.flush()
            committees[name][committee_key(committee_name)] = committee
            report.add("club", "committees")

    # -- students, memberships, committees, favorites
    unique_emails(wb.students, report)
    accounts: dict[tuple[str, str], User] = {}  # (email, club) -> user, for posts
    by_email: dict[str, User] = {}
    leaders: dict[str, dict[str, int]] = defaultdict(dict)
    for row in wb.students:
        club_name = index.resolve(row["Club Name"])
        user = get_or_create_user(
            db, row["University Email"], row["Student Name"], password_hash, report, "student"
        )
        by_email[user.email] = user
        if not (user.major or user.bio or user.college_id):  # never overwrite a filled profile
            college, department = college_for(row["College"], colleges)
            user.college_id = college.id if college else None
            user.major = row["Major"][:120]
            user.department = department
            user.bio = two_languages(row["Profile Bio"])
        if club_name is None:
            report.warn(f"student row {row['_row']}: unknown club '{row['Club Name']}'")
            continue
        club = clubs[club_name]
        role = ROLES.get(row["Role in Club"].lower(), ClubRole.MEMBER)
        ensure_membership(db, user, club, role, report)
        accounts[(user.email, club_name)] = user
        leaders[club_name].setdefault(role.value, user.id)

        if row["Committee Name"]:
            committee = match_committee(row["Committee Name"], committees[club_name])
            if committee is None:  # a committee the club sheet doesn't list
                committee = Committee(club_id=club.id, name=row["Committee Name"][:80])
                db.add(committee)
                db.flush()
                committees[club_name][committee_key(committee.name)] = committee
                report.add("student", "committees added")
                report.warn(
                    f"student row {row['_row']}: committee '{row['Committee Name']}' is not "
                    f"in {club_name}'s list in the club sheet; it was added"
                )
            if role == ClubRole.COMMITTEE_LEADER and committee.leader_user_id is None:
                committee.leader_user_id = user.id
                report.add("student", "committee leaders")
            elif role != ClubRole.COMMITTEE_LEADER and committee.leader_user_id != user.id:
                if db.get(CommitteeMember, (committee.id, user.id)) is None:
                    db.add(CommitteeMember(committee_id=committee.id, user_id=user.id))
                    report.add("student", "committee members")

        for fav in split_names(row["Favorite Clubs"]):
            fav_name = index.resolve(fav)
            if fav_name is None:
                report.warn(f"student row {row['_row']}: unknown favorite club '{fav}'")
                continue
            if db.get(ClubFavorite, (user.id, clubs[fav_name].id)) is None:
                db.add(ClubFavorite(user_id=user.id, club_id=clubs[fav_name].id))
                db.flush()
                report.add("student", "favorites")

    # -- presidents from the club sheet for clubs the student sheet gives none
    for row in wb.clubs:
        name = row["Club Name (EN)"]
        names = split_names(row["President Name"])
        if "president" in leaders[name]:
            student_president = db.get(User, leaders[name]["president"]).full_name
            if names and arabic_key(student_president) not in {arabic_key(n) for n in names}:
                report.warn(
                    f"{name}: the club sheet names {' / '.join(names)} as president(s), the "
                    f"student sheet {student_president}; the student sheet's account is used"
                )
            continue
        for position, person in enumerate(names[:2]):
            role = ClubRole.PRESIDENT if position == 0 else ClubRole.VICE_PRESIDENT
            if role.value in leaders[name]:
                continue
            prefix = "president" if position == 0 else "vp"
            user = get_or_create_user(
                db, f"{prefix}.{slug(name)}@example.edu", person, password_hash, report, "club"
            )
            ensure_membership(db, user, clubs[name], role, report)
            leaders[name][role.value] = user.id
            accounts[(user.email, name)] = user
        if len(names) > 2:
            report.warn(f"{name}: only the first two of {len(names)} president names were used")

    for name, club in clubs.items():
        ensure_club_channels(db, club.id)
    refs.leaders = {k: dict(v) for k, v in leaders.items()}
    refs.admin_id = db.scalar(select(User.id).where(User.role == GlobalRole.ADMIN).limit(1))
    db.flush()

    import_member_posts(db, wb, index, accounts, by_email, clubs, report)
    return refs


def author_for(club: str, role: str, refs: ClubRefs) -> int | None:
    """The account posting as `role` (falling back to the president, then any leader)."""
    leaders = refs.leaders.get(club, {})
    wanted = ROLES.get(role.lower(), ClubRole.PRESIDENT).value
    for key in (wanted, "president", "vice_president", "committee_leader"):
        if key in leaders:
            return leaders[key]
    return refs.admin_id


def import_member_posts(db, wb, index, accounts, by_email, clubs, report: Report) -> None:
    """Member posts, written by accepted members of the club."""
    for row in wb.posts:
        club_name = index.resolve(row["Club Name"])
        email = row["Author Email"].lower()
        if club_name is None:
            report.warn(f"member post row {row['_row']}: unknown club '{row['Club Name']}'")
            continue
        # the same email may belong to two people (see the student notes): use the member
        user = accounts.get((email, club_name))
        if user is None:
            for (e, c), candidate in accounts.items():
                if c == club_name and e.split("@")[0].rstrip("0123456789") == email.split("@")[0]:
                    user = candidate
                    break
        if user is None:
            report.warn(
                f"member post row {row['_row']}: {email} is not a member of {club_name}; skipped"
            )
            report.add("member post", "skipped")
            continue
        body = two_languages(row["Post Content"])
        club = clubs[club_name]
        exists = db.scalar(
            select(ClubPost.id).where(
                ClubPost.club_id == club.id, ClubPost.author_id == user.id, ClubPost.body == body
            )
        )
        if exists:
            report.add("member post", "already there")
            continue
        when = utcnow() - hours_ago(row["Posted Ago"])
        db.add(
            ClubPost(
                club_id=club.id, author_id=user.id, body=body, created_at=when, updated_at=when
            )
        )
        report.add("member post", "posts")
    db.flush()


def import_announcements(wb: Workbook, refs: ClubRefs, events: dict, report: Report) -> None:
    """Official announcements (with their notifications), linked to the club's event of
    the same name when there is one."""
    from services.club_service.services.announcements import notify_announcement

    index = ClubIndex(list(refs.clubs))
    with club_db.session() as db:
        for position, row in enumerate(wb.announcements):
            club_name = index.resolve(row["Club Name"])
            if club_name is None:
                report.warn(f"announcement row {row['_row']}: unknown club '{row['Club Name']}'")
                continue
            club = db.get(Club, refs.clubs[club_name])
            title = row["Title (AR / EN)"][:200]
            if db.scalar(
                select(ClubAnnouncement.id).where(
                    ClubAnnouncement.club_id == club.id, ClubAnnouncement.title == title
                )
            ):
                report.add("announcement", "already there")
                continue
            author = db.get(User, author_for(club_name, row["Posted By Role"], refs))
            audience = (
                AnnouncementAudience.MEMBERS
                if "member" in row["Audience"].lower()
                else AnnouncementAudience.PUBLIC
            )
            kind = ANNOUNCEMENT_KINDS.get(row["Type"].lower(), AnnouncementKind.GENERAL)
            when = utcnow() - timedelta(hours=len(wb.announcements) - position)
            announcement = ClubAnnouncement(
                club_id=club.id,
                author_id=author.id,
                audience=audience,
                kind=kind,
                title=title,
                body=two_languages(row["Content"]),
                event_id=events.get((club_name, english_part(title))),
                created_at=when,
                updated_at=when,
            )
            db.add(announcement)
            db.flush()
            notify_announcement(db, announcement, club, author)
            report.add("announcement", "announcements")
        db.commit()


# ---------------------------------------------------------------- other services


def venue_type(name: str) -> str:
    """The resource type a venue's Arabic name suggests."""
    if "معمل" in name:
        return "lab"
    if "مسرح" in name or "المؤتمرات" in name or "العثمان" in name or "ملتقى" in name:
        return "hall"
    if "الساحة" in name:
        return "other"
    return "room"


def import_resources(wb: Workbook, report: Report) -> None:
    """Venues and equipment (Resource service)."""
    from services.resource_service.database import db as resource_db
    from services.resource_service.models import Resource

    with resource_db.session() as db:
        seen: set[str] = set()
        for row in wb.venues:
            name = row["Venue Name"]
            if name.lower() in seen:  # two venues share a name: tell them apart by location
                name = f"{name} ({row['Location / Building']})"
            seen.add(name.lower())
            if db.scalar(select(Resource.id).where(func.lower(Resource.name) == name.lower())):
                report.add("venues", "already there")
                continue
            db.add(
                Resource(
                    name=name[:150],
                    resource_type=venue_type(name),
                    location=row["Location / Building"][:200],
                    capacity=int(float(row["Capacity"])) if row["Capacity"] else None,
                    description=row["Features"],
                    quantity=1,
                    is_active=True,
                )
            )
            report.add("venues", "venues")
            if name != row["Venue Name"]:
                report.warn(
                    f"venues row {row['_row']}: a second '{row['Venue Name']}' was named '{name}'"
                )
        for row in wb.equipment:
            name = row["Item Name"]
            if db.scalar(select(Resource.id).where(func.lower(Resource.name) == name.lower())):
                report.add("equipment", "already there")
                continue
            db.add(
                Resource(
                    name=name[:150],
                    resource_type="equipment",
                    location="",
                    capacity=None,
                    description=f"Category: {row['Category']}" if row["Category"] else "",
                    quantity=max(1, int(float(row["Total Quantity"] or 1))),
                    is_active=True,
                )
            )
            report.add("equipment", "items")
        db.commit()


def parse_start(value: str) -> datetime | None:
    """'2026-12-06 12:00:00' (campus time) -> an aware UTC datetime."""
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(value.strip(), fmt).replace(tzinfo=CAMPUS_TZ)
        except ValueError:
            continue
    return None


def import_events(wb: Workbook, refs: ClubRefs, report: Report) -> dict[tuple[str, str], int]:
    """Published events (Event service). Returns {(club, English title): event id}."""
    from services.event_service.database import db as event_db
    from services.event_service.models import Event, EventStatus

    index = ClubIndex(list(refs.clubs))
    blurbs = {  # the matching announcement's text describes the event
        (index.resolve(a["Club Name"]), english_part(a["Title (AR / EN)"])): two_languages(
            a["Content"]
        )
        for a in wb.announcements
    }
    ids: dict[tuple[str, str], int] = {}
    now = datetime.now(timezone.utc)
    with event_db.session() as db:
        for row in wb.events:
            club_name = index.resolve(row["Club Name"])
            start = parse_start(row["Date & Time"])
            if club_name is None or start is None:
                report.warn(f"event row {row['_row']}: unknown club or date; skipped")
                report.add("event", "skipped")
                continue
            title = row["Event Title"][:200]
            key = (club_name, english_part(title))
            event = db.scalar(
                select(Event).where(Event.club_id == refs.clubs[club_name], Event.title == title)
            )
            if event is None:
                description = blurbs.get(key) or f"{title}\n\nOrganised by {club_name}."
                event = Event(
                    club_id=refs.clubs[club_name],
                    title=title,
                    description=description,
                    location=row["Location"][:200] or "TBA",
                    start_time=start,
                    end_time=start + EVENT_LENGTH,
                    capacity=int(float(row["Capacity"])) if row["Capacity"] else None,
                    status=EventStatus.PUBLISHED,
                    created_by_user_id=author_for(club_name, "president", refs),
                    published_at=utcnow(),
                )
                db.add(event)
                db.flush()
                report.add("event", "events")
                if start < now:
                    report.warn(
                        f"event row {row['_row']}: {title} is in the past "
                        f"({row['Date & Time']}); imported as a finished event"
                    )
            else:
                report.add("event", "already there")
            ids[key] = event.id
        db.commit()
    return ids


# ---------------------------------------------------------------- entry points


def utf8_output() -> None:
    """Print Arabic names safely, also when the output is redirected on Windows."""
    for stream in (sys.stdout, sys.stderr):
        if (stream.encoding or "").lower().replace("-", "") != "utf8":
            stream.reconfigure(encoding="utf-8", errors="replace")


def import_workbook(path: Path = WORKBOOK, password_hash: str | None = None) -> Report:
    """Import every sheet. Returns the report (also printed)."""
    report = Report()
    if password_hash is None:
        password_hash = hash_password(get_settings().seed_default_password)
    wb = load(path)
    with club_db.session() as db:
        refs = import_club_service(db, wb, password_hash, report)
        db.commit()
    import_resources(wb, report)
    events = import_events(wb, refs, report)
    import_announcements(wb, refs, events, report)
    report.print()
    return report


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--file", type=Path, default=WORKBOOK, help="workbook to import")
    parser.add_argument(
        "--extract-logos",
        action="store_true",
        help="only write the logos embedded in the club sheet to data/club_logos/",
    )
    args = parser.parse_args(argv)
    utf8_output()
    if not args.file.is_file():
        print(f"Workbook not found: {args.file}")
        return 1
    if args.extract_logos:
        for source in (args.file, CCSIT_LOGOS):
            if source.is_file():
                for path in extract_logos(source):
                    print(f"[new] logo  {path.relative_to(ROOT)}  (from {source.name})")
        return 0
    import_workbook(args.file)
    return 0


if __name__ == "__main__":
    sys.exit(main())
