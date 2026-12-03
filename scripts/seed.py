"""Create demo accounts, colleges, clubs, resources, events and a booking. Safe to re-run.

Usage (after `python -m scripts.init_db`):
    python -m scripts.seed

All demo accounts use the password in SEED_DEFAULT_PASSWORD (.env).
Existing records are left as they are (nothing is duplicated or overwritten).
"""

import random
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from services.club_service.application_questions import APPLICATION_QUESTIONS
from services.club_service.database import db as club_db
from services.club_service.models import (
    AnnouncementAudience,
    AnnouncementKind,
    ChannelKind,
    ChatChannel,
    ChatMessage,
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
from shared.config import PLACEHOLDER_PREFIX, get_settings
from shared.database import utcnow
from shared.security import hash_password


@dataclass(frozen=True)
class DemoUser:
    """A demo account definition."""

    key: str
    email: str
    full_name: str
    role: GlobalRole
    university_id: str | None = None


DEMO_USERS: list[DemoUser] = [
    DemoUser("admin", "admin@example.edu", "System Administrator", GlobalRole.ADMIN),
    DemoUser("president", "president@example.edu", "Sara Alqahtani", GlobalRole.STUDENT, "2210001"),
    DemoUser("leader", "leader@example.edu", "Omar Alharbi", GlobalRole.STUDENT, "2210002"),
    DemoUser("student", "student@example.edu", "Noura Alshammari", GlobalRole.STUDENT, "2210003"),
    DemoUser("member", "member@example.edu", "Fahad Aldossary", GlobalRole.STUDENT, "2210004"),
    DemoUser("vp", "vp@example.edu", "Reem Alotaibi", GlobalRole.STUDENT, "2210005"),
]

# Placeholder colleges (Clubs page tabs) until the real list is imported.
# (name, short tab label, Arabic name, tab order)
DEMO_COLLEGES: list[tuple[str, str, str, int]] = [
    (
        "College of Computer Science and Information Technology",
        "Computer Science",
        "كلية علوم الحاسب وتقنية المعلومات",
        1,
    ),
    ("College of Engineering", "Engineering", "كلية الهندسة", 2),
    ("College of Medicine", "Medicine", "كلية الطب", 3),
    ("College of Business Administration", "Business", "كلية إدارة الأعمال", 4),
    ("College of Science", "Science", "كلية العلوم", 5),
    ("College of Architecture and Planning", "Architecture", "كلية العمارة والتخطيط", 6),
    ("Deanship of Student Affairs", "Student Affairs", "عمادة شؤون الطلاب", 7),
]

# Demo data only - replace it with the real club data (Manage club -> Profile, or the
# Clubs admin page). Profile fields: founded_year, college, department,
# achievements [{year, title, description}], leadership_history [{name, role, term}].
DEMO_CLUBS: list[dict] = [
    {
        "name": "Computer Science Club",
        "description": "A community for students who love programming, AI and building software.",
        "activities": "Hackathons, coding workshops, tech talks, competitive programming practice.",
        "founded_year": 2015,
        "college": "College of Computer Science and Information Technology",
        "department": "Computer Science",
        "achievements": [
            {
                "year": 2025,
                "title": "1st place, national university hackathon",
                "description": "A team of four members built an accessibility app in 36 hours.",
            },
            {
                "year": 2024,
                "title": "Hosted the first campus AI week",
                "description": "Five days of talks and workshops with 400+ attendees.",
            },
            {"year": 2019, "title": "Reached 100 active members", "description": ""},
        ],
        "leadership_history": [
            {"name": "Reem Alzahrani", "role": "President", "term": "2023–2024"},
            {"name": "Khalid Alotaibi", "role": "President", "term": "2021–2023"},
            {"name": "Huda Almutairi", "role": "Founding President", "term": "2015–2017"},
        ],
    },
    {
        "name": "Photography Club",
        "description": "Learn photography and share your work with fellow students.",
        "activities": "Photo walks, editing workshops, campus exhibitions.",
        "founded_year": 2018,
        "college": "College of Architecture and Planning",
        "department": "",
        "achievements": [
            {"year": 2024, "title": "Annual campus exhibition: 60 photographs", "description": ""},
        ],
        "leadership_history": [{"name": "Lama Alharthi", "role": "President", "term": "2018–2022"}],
    },
    {
        "name": "Debate Club",
        "description": "Sharpen your public speaking and critical thinking skills.",
        # Arabic demo content: shows right-to-left text next to the English interface
        "activities": "مناظرات أسبوعية، بطولات بين الجامعات، وورش عمل في فن الخطابة.",
        "founded_year": 2012,
        "college": "Deanship of Student Affairs",
        "department": "",
        "achievements": [
            {
                "year": 2023,
                "title": "Semi-finalists, inter-university debate league",
                "description": "",
            },
            {
                "year": 2024,
                "title": "المركز الأول في بطولة المناظرات الطلابية",
                "description": "فاز فريق النادي على ١٢ جامعة في البطولة الوطنية.",
            },
        ],
        "leadership_history": [],
    },
    {
        "name": "Medical Society",
        "description": "Health awareness campaigns and talks with practising doctors.",
        "activities": "Awareness days, first-aid training, hospital visits.",
        "founded_year": 2016,
        "college": "College of Medicine",
        "department": "",
        "achievements": [],
        "leadership_history": [],
    },
    {
        "name": "Robotics Club",
        "description": "Design, build and program robots for local and national competitions.",
        "activities": "Build nights, Arduino workshops, robotics competitions.",
        "founded_year": 2019,
        "college": "College of Engineering",
        "department": "Electrical Engineering",
        "achievements": [],
        "leadership_history": [],
    },
]
PROFILE_FIELDS = ("founded_year", "college", "department", "achievements", "leadership_history")

# Demo profile details (filled only while a user's profile is still empty).
DEMO_PROFILES: dict[str, dict] = {
    "president": {
        "major": "Computer Science",
        "college": "College of Computer Science and Information Technology",
        "department": "Computer Science",
        "bio": "Final-year CS student. I love hackathons and helping new members find their way.",
        "linkedin_url": "https://www.linkedin.com/in/sara-alqahtani-demo",
        "x_url": "https://x.com/sara_codes_demo",
    },
    "leader": {
        "major": "Software Engineering",
        "college": "College of Computer Science and Information Technology",
        "department": "Software Engineering",
        "bio": "Organising workshops and study circles for the CS Club.",
        "linkedin_url": "https://www.linkedin.com/in/omar-alharbi-demo",
        "x_url": "",
    },
    "student": {
        "major": "Information Systems",
        "college": "College of Computer Science and Information Technology",
        "department": "",
        "bio": "مهتمة بتحليل البيانات والتصوير.",
        "linkedin_url": "",
        "x_url": "",
    },
    "member": {
        "major": "Electrical Engineering",
        "college": "College of Engineering",
        "department": "Electrical Engineering",
        "bio": "Robotics and embedded systems.",
        "linkedin_url": "",
        "x_url": "https://x.com/fahad_builds_demo",
    },
}

# Members-only club posts: (author key, club, text, hours ago). Added only to clubs
# that have no posts yet.
DEMO_POSTS: list[tuple[str, str, str, int]] = [
    (
        "president",
        "Computer Science Club",
        "Welcome to all our new members! Introduce yourselves below and tell us what you want "
        "to learn this semester.",
        72,
    ),
    (
        "member",
        "Computer Science Club",
        "Does anyone want to form a team for the next hackathon? I can do the hardware side.",
        30,
    ),
    (
        "leader",
        "Computer Science Club",
        "تذكير: ورشة بايثون يوم الأحد القادم، لا تنسوا إحضار أجهزتكم المحمولة.",
        5,
    ),
]

# Favorite clubs (no membership needed): (user key, club name)
DEMO_FAVORITES: list[tuple[str, str]] = [
    ("student", "Photography Club"),
    ("student", "Debate Club"),
    ("member", "Robotics Club"),
]

# (user key, club name, status, club role)
DEMO_MEMBERSHIPS: list[tuple[str, str, MembershipStatus, ClubRole]] = [
    ("president", "Computer Science Club", MembershipStatus.ACCEPTED, ClubRole.PRESIDENT),
    ("leader", "Computer Science Club", MembershipStatus.ACCEPTED, ClubRole.COMMITTEE_LEADER),
    ("member", "Computer Science Club", MembershipStatus.ACCEPTED, ClubRole.MEMBER),
    ("vp", "Computer Science Club", MembershipStatus.ACCEPTED, ClubRole.VICE_PRESIDENT),
    ("student", "Computer Science Club", MembershipStatus.PENDING, ClubRole.MEMBER),
]


def demo_national_id(db: Session, email: str) -> str:
    """A random 10-digit National ID for a demo student (the same one on every run, and
    not used by another account)."""
    rng = random.Random(f"cemf-national-id:{email}")
    while True:
        candidate = str(rng.choice((1, 2))) + "".join(str(rng.randrange(10)) for _ in range(9))
        if db.scalar(select(User.id).where(User.national_id == candidate)) is None:
            return candidate


# Recruitment windows (days from today): the Computer Science Club is recruiting now,
# the Debate Club opens next week and the Photography Club's window has closed. The other
# clubs have no window (applications always open).
DEMO_REGISTRATION_WINDOWS: dict[str, tuple[int, int]] = {
    "Computer Science Club": (-3, 4),
    "Debate Club": (5, 12),
    "Photography Club": (-17, -10),
}


def set_registration_window(club: Club, start_days: int, end_days: int) -> bool:
    """Give a demo club its application window, unless it already has one."""
    if club.registration_start is not None or club.registration_end is not None:
        return False
    base = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    club.registration_start = base + timedelta(days=start_days)
    club.registration_end = base + timedelta(days=end_days)
    return True


def get_or_create_user(db: Session, spec: DemoUser, password_hash: str) -> tuple[User, bool]:
    """Return the existing user with this email, or create it. Demo students get a random
    10-digit National ID (also added to students seeded before National IDs existed)."""
    user = db.scalar(select(User).where(User.email == spec.email))
    if user is not None:
        if user.role == GlobalRole.STUDENT and user.national_id is None:
            user.national_id = demo_national_id(db, spec.email)
            db.flush()
        return user, False
    user = User(
        national_id=(demo_national_id(db, spec.email) if spec.role == GlobalRole.STUDENT else None),
        email=spec.email,
        full_name=spec.full_name,
        university_id=spec.university_id,
        password_hash=password_hash,
        role=spec.role,
        is_active=True,
    )
    db.add(user)
    db.flush()
    return user, True


def get_or_create_college(db: Session, spec: tuple[str, str, str, int]) -> tuple[College, bool]:
    """Return the existing college with this name, or create it."""
    name, short_name, name_ar, sort_order = spec
    college = db.scalar(select(College).where(func.lower(College.name) == name.lower()))
    if college is not None:
        return college, False
    college = College(name=name, short_name=short_name, name_ar=name_ar, sort_order=sort_order)
    db.add(college)
    db.flush()
    return college, True


def get_or_create_club(db: Session, data: dict, colleges: dict[str, College]) -> tuple[Club, bool]:
    """Return the existing club with this name, or create it.

    An existing club whose profile is still empty (e.g. created before the profile
    fields existed) gets the demo profile, and a club without a college is linked to
    its demo college; data someone already filled in is never overwritten.
    """
    college = colleges.get(data["college"].lower())
    club = db.scalar(select(Club).where(func.lower(Club.name) == data["name"].lower()))
    if club is not None:
        if club.founded_year is None and not club.college and not club.achievements:
            for field in PROFILE_FIELDS:
                setattr(club, field, data[field])
        if club.college_id is None and college is not None and club.college in ("", college.name):
            club.college_id, club.college = college.id, ""
        return club, False
    fields = {**data, "college": "" if college else data["college"]}
    club = Club(**fields, college_id=college.id if college else None, is_active=True)
    db.add(club)
    db.flush()
    return club, True


def fill_profile(db: Session, user: User, data: dict, colleges: dict[str, College]) -> bool:
    """Give a demo user profile details unless they already filled in their profile."""
    if user.major or user.bio or user.college_id:
        return False
    college = colleges.get(data["college"].lower())
    user.college_id = college.id if college else None
    for field in ("major", "department", "bio", "linkedin_url", "x_url"):
        setattr(user, field, data[field])
    db.flush()
    return True


def seed_posts(db: Session, users: dict[str, User], clubs: dict[str, Club]) -> int:
    """Add the demo posts to clubs that have no posts yet."""
    added = 0
    has_posts = set(db.scalars(select(ClubPost.club_id).distinct()).all())
    for author_key, club_name, body, hours_ago in DEMO_POSTS:
        club = clubs[club_name]
        if club.id in has_posts:
            continue
        when = utcnow() - timedelta(hours=hours_ago)
        db.add(
            ClubPost(
                club_id=club.id,
                author_id=users[author_key].id,
                body=body,
                created_at=when,
                updated_at=when,
            )
        )
        added += 1
    db.flush()
    return added


# (name, description, leader key or None, member keys)
DEMO_COMMITTEES: list[tuple[str, str, str | None, list[str]]] = [
    ("Media", "Posters, social media and event photos", "leader", ["member"]),
    ("Events", "Plans workshops, talks and the hackathon", None, []),
]

# (channel: "members", "leadership" or a committee name, author key, text, minutes ago)
DEMO_CHAT: list[tuple[str, str, str, int]] = [
    ("members", "president", "Welcome to the club chat! Introduce yourselves here.", 600),
    ("members", "member", "Hi everyone, I'm Fahad, second-year CS.", 590),
    ("members", "leader", "أهلًا بالجميع! لا تنسون ورشة بايثون الأسبوع الجاي.", 300),
    ("Media", "leader", "Can someone design the poster for the Python workshop?", 240),
    ("Media", "member", "I'll do it. I'll share a draft tomorrow.", 230),
    ("leadership", "president", "Let's agree on the hackathon budget before Thursday.", 120),
    ("leadership", "leader", "Sure, I'll bring the numbers from last year.", 95),
]


def seed_chat(db: Session, users: dict[str, User], club: Club) -> int:
    """Demo committees with their chat groups and a few messages, once per database."""
    if db.scalar(select(Committee.id).where(Committee.club_id == club.id)):
        return 0
    channels: dict[str, ChatChannel] = {}
    for kind in (ChannelKind.MEMBERS, ChannelKind.LEADERSHIP):
        channel = db.scalar(
            select(ChatChannel).where(
                ChatChannel.club_id == club.id,
                ChatChannel.kind == kind,
                ChatChannel.committee_id.is_(None),
            )
        )
        if channel is None:
            channel = ChatChannel(club_id=club.id, kind=kind)
            db.add(channel)
        channels[kind.value] = channel
    for name, description, leader_key, member_keys in DEMO_COMMITTEES:
        committee = Committee(
            club_id=club.id,
            name=name,
            description=description,
            leader_user_id=users[leader_key].id if leader_key else None,
        )
        db.add(committee)
        db.flush()
        for key in member_keys:
            db.add(CommitteeMember(committee_id=committee.id, user_id=users[key].id))
        channels[name] = ChatChannel(
            club_id=club.id, kind=ChannelKind.COMMITTEE, committee_id=committee.id
        )
        db.add(channels[name])
    db.flush()
    for channel_key, author_key, body, minutes in DEMO_CHAT:
        when = utcnow() - timedelta(minutes=minutes)
        db.add(
            ChatMessage(
                channel_id=channels[channel_key].id,
                author_id=users[author_key].id,
                body=body,
                created_at=when,
                updated_at=when,
            )
        )
    return len(DEMO_CHAT)


def ensure_favorite(db: Session, user: User, club: Club) -> bool:
    """Add the favorite unless it already exists."""
    if db.get(ClubFavorite, (user.id, club.id)) is not None:
        return False
    db.add(ClubFavorite(user_id=user.id, club_id=club.id))
    db.flush()
    return True


# Demo answers for the pending application (English and Arabic, as students may write).
DEMO_APPLICATION_ANSWERS: dict[str, str] = {
    "why_this_club": "I enjoy programming and want to learn from other students through "
    "the club's workshops and hackathons.",
    "contribution": "Python and web development from my courses, and I can design posters "
    "for the club's events.",
    "event_idea": "ماراثون برمجة لمدة يوم واحد لطلاب السنة الأولى مع مرشدين من الأعضاء.",
    "about_you": "I volunteered at my high school's science fair for two years.",
}


def demo_application(db: Session, user: User) -> tuple[list[dict], dict]:
    """Application form answers and applicant details for a demo application."""
    answers = [
        {
            "key": q.key,
            "question_en": q.en,
            "question_ar": q.ar,
            "answer": DEMO_APPLICATION_ANSWERS[q.key],
        }
        for q in APPLICATION_QUESTIONS
        if q.key in DEMO_APPLICATION_ANSWERS
    ]
    college = db.get(College, user.college_id) if user.college_id else None
    details = {
        "university_id": user.university_id,
        "major": user.major,
        "college_id": user.college_id,
        "college_name": college.name if college else "",
        "college_name_ar": college.name_ar if college else "",
        "department": user.department,
    }
    return answers, details


def ensure_membership(
    db: Session, user: User, club: Club, status: MembershipStatus, role: ClubRole
) -> bool:
    """Create the membership unless the user already has one (any status) in this club.

    Pending applications get application-form answers so reviewers see a full example.
    """
    exists = db.scalar(
        select(Membership.id).where(Membership.user_id == user.id, Membership.club_id == club.id)
    )
    if exists is not None:
        return False
    answers, details = (
        demo_application(db, user) if status == MembershipStatus.PENDING else ([], {})
    )
    db.add(
        Membership(
            user_id=user.id,
            club_id=club.id,
            status=status,
            club_role=role,
            motivation=None if answers else "I would like to join and contribute to the club.",
            answers=answers,
            applicant_details=details,
            decided_at=utcnow() if status == MembershipStatus.ACCEPTED else None,
        )
    )
    db.flush()
    return True


def main() -> int:
    """Entry point."""
    settings = get_settings()
    password = settings.seed_default_password
    if password.startswith(PLACEHOLDER_PREFIX):
        print("Note: SEED_DEFAULT_PASSWORD is still the placeholder from .env.example.")

    password_hash = hash_password(password)
    with club_db.session() as db:
        users: dict[str, User] = {}
        for spec in DEMO_USERS:
            users[spec.key], created = get_or_create_user(db, spec, password_hash)
            print(f"[{'new' if created else 'ok '}] user  {spec.email:<24} ({spec.role.value})")

        colleges: dict[str, College] = {}
        for spec in DEMO_COLLEGES:
            college, created = get_or_create_college(db, spec)
            colleges[college.name.lower()] = college
            print(f"[{'new' if created else 'ok '}] college  {college.name}")

        clubs: dict[str, Club] = {}
        for data in DEMO_CLUBS:
            clubs[data["name"]], created = get_or_create_club(db, data, colleges)
            print(f"[{'new' if created else 'ok '}] club  {data['name']}")

        for name, (start_days, end_days) in DEMO_REGISTRATION_WINDOWS.items():
            created = set_registration_window(clubs[name], start_days, end_days)
            print(f"[{'new' if created else 'ok '}] application window  {name}")

        for user_key, data in DEMO_PROFILES.items():
            created = fill_profile(db, users[user_key], data, colleges)
            print(f"[{'new' if created else 'ok '}] profile  {users[user_key].email}")

        for user_key, club_name in DEMO_FAVORITES:
            created = ensure_favorite(db, users[user_key], clubs[club_name])
            print(
                f"[{'new' if created else 'ok '}] favorite  {users[user_key].email} -> {club_name}"
            )

        for user_key, club_name, status, role in DEMO_MEMBERSHIPS:
            created = ensure_membership(db, users[user_key], clubs[club_name], status, role)
            label = f"{users[user_key].email} -> {club_name} ({status.value}, {role.value})"
            print(f"[{'new' if created else 'ok '}] membership  {label}")

        posts = seed_posts(db, users, clubs)
        print(f"[{'new' if posts else 'ok '}] club posts  {posts} added")

        chat = seed_chat(db, users, clubs["Computer Science Club"])
        print(f"[{'new' if chat else 'ok '}] committees and chat groups  {chat} messages added")

        db.commit()
        cs_club_id = clubs["Computer Science Club"].id
        cs_club = clubs["Computer Science Club"]
        cs_college = (
            (cs_club.college_ref.name, cs_club.college_ref.name_ar, cs_club.college_id)
            if cs_club.college_ref
            else ("", "", None)
        )
        admin_id = users["admin"].id
        organiser_id = users["leader"].id
        attendee_ids = {users[k].email: users[k].id for k in ("student", "member")}
        announcement_refs = {
            "clubs": {name: club.id for name, club in clubs.items()},
            "users": {key: user.id for key, user in users.items()},
        }

    resources = seed_resources()
    events = seed_events(cs_club_id, organiser_id)
    seed_bookings(events, resources, cs_club_id, organiser_id)
    seed_registrations(events["Intro to Python Workshop"], cs_club_id, attendee_ids)
    seed_announcements(announcement_refs, events["Intro to Python Workshop"])
    seed_past_event(cs_club_id, organiser_id, attendee_ids)
    seed_feedback_history(cs_club_id, organiser_id, attendee_ids)
    seed_volunteer_events(cs_club_id, organiser_id, attendee_ids)
    seed_term_certificates(cs_club_id, "Computer Science Club", cs_college, attendee_ids, admin_id)
    seed_online_event(cs_club_id, organiser_id, attendee_ids["student@example.edu"])
    seed_suggestions(announcement_refs["users"], admin_id)
    seed_activities(cs_club_id, announcement_refs["users"])
    seed_checkin_team(
        events["Intro to Python Workshop"],
        cs_club_id,
        attendee_ids["member@example.edu"],
        organiser_id,
    )

    print("\nSeed complete. Log in with any demo email and the SEED_DEFAULT_PASSWORD value.")
    return 0


# (club, author key, audience, kind, title, body, link the workshop event?, hours ago)
DEMO_ANNOUNCEMENTS: list[tuple[str, str, str, str, str, str, bool, int]] = [
    (
        "Computer Science Club",
        "leader",
        "public",
        "workshop",
        "Intro to Python Workshop: registration is open",
        "A hands-on introduction to Python for beginners. Bring your laptop; seats are "
        "limited, so register from the event page.",
        True,
        30,
    ),
    (
        "Computer Science Club",
        "president",
        "members",
        "general",
        "اجتماع الأعضاء يوم الخميس",
        "اجتماع الأعضاء يوم الخميس الساعة الواحدة ظهرًا في القاعة 2051. "
        "سنناقش خطة الفصل القادم وتوزيع اللجان.",
        False,
        20,
    ),
    (
        "Computer Science Club",
        "president",
        "public",
        "volunteer_call",
        "Volunteers needed for the spring hackathon",
        "We need volunteers for registration, mentoring and logistics. Any student can "
        "help, members or not. Reply to the club's president to sign up.",
        False,
        6,
    ),
    (
        "Photography Club",
        "admin",
        "public",
        "workshop",
        "Campus photo walk this weekend",
        "Join a guided photo walk around campus at sunset. Phones and cameras welcome.",
        False,
        3,
    ),
]


def seed_announcements(refs: dict[str, dict[str, int]], workshop_event_id: int) -> None:
    """Demo announcements (public and members-only) with the notifications they cause.

    Added only when the Computer Science Club has no announcements yet, so re-seeding
    never repeats them or their notifications.
    """
    from services.club_service.services.announcements import notify_announcement

    with club_db.session() as db:
        cs_id = refs["clubs"]["Computer Science Club"]
        if db.scalar(select(ClubAnnouncement.id).where(ClubAnnouncement.club_id == cs_id)):
            print("[ok ] announcements  already there")
            return
        for club_name, author_key, audience, kind, title, body, link, hours in DEMO_ANNOUNCEMENTS:
            club = db.get(Club, refs["clubs"][club_name])
            author = db.get(User, refs["users"][author_key])
            when = utcnow() - timedelta(hours=hours)
            announcement = ClubAnnouncement(
                club_id=club.id,
                author_id=author.id,
                audience=AnnouncementAudience(audience),
                kind=AnnouncementKind(kind),
                title=title,
                body=body,
                event_id=workshop_event_id if link else None,
                created_at=when,
                updated_at=when,
            )
            db.add(announcement)
            db.flush()
            notify_announcement(db, announcement, club, author)
            print(f"[new] announcement  {club_name}: {title} ({audience})")
        db.commit()


# --------------------------------------------------------------------------
# Each section below writes only through that service's own models (its own
# schema). Ids from other services (club_id, event_id, user ids) are stored as
# logical references, exactly as the services do at runtime.
# --------------------------------------------------------------------------

DEMO_RESOURCES: list[dict] = [
    {"name": "Main Auditorium", "resource_type": "hall", "location": "Building 1", "capacity": 400},
    {"name": "Seminar Room 101", "resource_type": "room", "location": "Building 2", "capacity": 40},
    {"name": "Computer Lab 3", "resource_type": "lab", "location": "Building 2", "capacity": 30},
    {
        "name": "Portable Projector",
        "resource_type": "equipment",
        "location": "IT Store",
        "quantity": 4,
    },
    {"name": "Sound System", "resource_type": "equipment", "location": "IT Store", "quantity": 2},
    {
        "name": "Wireless Microphone",
        "resource_type": "equipment",
        "location": "IT Store",
        "quantity": 6,
    },
]


def seed_resources() -> dict[str, int]:
    """Create demo venues and equipment (Resource service schema). Returns name -> id.

    Equipment created before quantities existed (quantity 1) gets its demo stock.
    """
    from services.resource_service.database import db as resource_db
    from services.resource_service.models import Resource

    ids: dict[str, int] = {}
    with resource_db.session() as db:
        for data in DEMO_RESOURCES:
            resource = db.scalar(
                select(Resource).where(func.lower(Resource.name) == data["name"].lower())
            )
            created = resource is None
            if created:
                resource = Resource(description="", is_active=True, **data)
                db.add(resource)
                db.flush()
            elif resource.quantity == 1 and data.get("quantity", 1) > 1:
                resource.quantity = data["quantity"]
            ids[data["name"]] = resource.id
            print(f"[{'new' if created else 'ok '}] resource  {data['name']}")
        db.commit()
    return ids


def _days_ahead(days: int, hour_utc: int) -> datetime:
    """A whole-hour UTC time `days` from today."""
    base = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    return (base + timedelta(days=days)).replace(hour=hour_utc)


def seed_events(club_id: int, organiser_id: int) -> dict[str, int]:
    """Create one published and one draft event (Event service schema). Returns title -> id."""
    from services.event_service.database import db as event_db
    from services.event_service.models import Event, EventStatus

    demo = [
        (
            "Intro to Python Workshop",
            EventStatus.PUBLISHED,
            10,
            "Seminar Room 101",
            35,
            "Hands-on introduction to Python for beginners. Bring your laptop!",
        ),
        (
            "Hackathon Planning Meeting",
            EventStatus.DRAFT,
            14,
            "Computer Lab 3",
            25,
            "Organising committee meeting for the spring hackathon.",
        ),
    ]
    ids: dict[str, int] = {}
    with event_db.session() as db:
        for title, status, days, location, capacity, description in demo:
            event = db.scalar(select(Event).where(Event.club_id == club_id, Event.title == title))
            created = event is None
            if created:
                start = _days_ahead(days, 13)  # 13:00 UTC = 16:00 in Saudi Arabia
                event = Event(
                    club_id=club_id,
                    title=title,
                    description=description,
                    location=location,
                    start_time=start,
                    end_time=start + timedelta(hours=2),
                    capacity=capacity,
                    status=status,
                    created_by_user_id=organiser_id,
                    published_at=utcnow() if status == EventStatus.PUBLISHED else None,
                )
                db.add(event)
                db.flush()
            ids[title] = event.id
            print(f"[{'new' if created else 'ok '}] event  {title} ({status.value})")
        db.commit()
    return ids


def seed_bookings(
    events: dict[str, int], resources: dict[str, int], club_id: int, organiser_id: int
) -> None:
    """Book the seminar room for the published workshop (approved, as if by an admin) with
    30 minutes of setup and clean-up, and leave two requests waiting for approval for the
    draft hackathon meeting (Computer Lab 3 and two projectors)."""
    from services.event_service.database import db as event_db
    from services.event_service.models import Event
    from services.resource_service.database import db as resource_db
    from services.resource_service.models import BookingStatus, ResourceBooking
    from services.resource_service.schemas.resources import BookingCreate
    from services.resource_service.services.bookings import create_booking

    buffer = timedelta(minutes=30)
    demo = [
        # (event, resource, quantity, approved?)
        ("Intro to Python Workshop", "Seminar Room 101", 1, True),
        ("Hackathon Planning Meeting", "Computer Lab 3", 1, False),
        ("Hackathon Planning Meeting", "Portable Projector", 2, False),
    ]
    for title, resource_name, quantity, approved in demo:
        event_id = events[title]
        resource_id = resources[resource_name]
        with event_db.session() as edb:
            event = edb.get(Event, event_id)
            start, end = event.start_time - buffer, event.end_time + buffer
        with resource_db.session() as db:
            exists = db.scalar(
                select(ResourceBooking.id).where(
                    ResourceBooking.event_id == event_id,
                    ResourceBooking.resource_id == resource_id,
                    ResourceBooking.status.in_([BookingStatus.CONFIRMED, BookingStatus.PENDING]),
                )
            )
            if exists is None:
                create_booking(
                    db,
                    BookingCreate(
                        resource_id=resource_id,
                        event_id=event_id,
                        club_id=club_id,
                        booked_by_user_id=organiser_id,
                        start_time=start,
                        end_time=end,
                        quantity=quantity,
                        auto_approve=approved,
                    ),
                )
            label = (
                f"{resource_name} x{quantity} -> {title} ({'approved' if approved else 'pending'})"
            )
            print(f"[{'new' if exists is None else 'ok '}] booking  {label}")


def seed_registrations(event_id: int, club_id: int, attendees: dict[str, int]) -> None:
    """Register demo students for the published workshop, each with a ticket."""
    from services.registration_service.database import db as registration_db
    from services.registration_service.models import Registration, RegistrationStatus, Ticket
    from services.registration_service.services.tickets import new_ticket_code

    with registration_db.session() as db:
        for email, user_id in attendees.items():
            exists = db.scalar(
                select(Registration.id).where(
                    Registration.event_id == event_id,
                    Registration.user_id == user_id,
                    Registration.status == RegistrationStatus.CONFIRMED,
                )
            )
            if exists is None:
                registration = Registration(
                    event_id=event_id,
                    club_id=club_id,
                    user_id=user_id,
                    status=RegistrationStatus.CONFIRMED,
                )
                registration.ticket = Ticket(ticket_code=new_ticket_code(), is_valid=True)
                db.add(registration)
            label = f"{email} -> Intro to Python Workshop"
            print(f"[{'new' if exists is None else 'ok '}] registration  {label}")
        db.commit()


PAST_EVENT_TITLE = "Data Science Bootcamp"


def seed_past_event(club_id: int, organiser_id: int, attendees: dict[str, int]) -> None:
    """A finished event with attendance, certificates and a survey, for demos.

    Normally an event can't be created in the past; the seed writes it directly so
    reports and feedback can be shown without waiting for an event to end.
    `member` has already given feedback; `student` can still do it.
    """
    from services.attendance_service.database import db as attendance_db
    from services.attendance_service.models import (
        Attendance,
        Certificate,
        CertificateStatus,
        CheckInMethod,
    )
    from services.attendance_service.services.certificates import new_certificate_uid
    from services.event_service.database import db as event_db
    from services.event_service.models import Event, EventStatus
    from services.feedback_service.database import db as feedback_db
    from services.feedback_service.models import Survey, SurveyResponse
    from services.registration_service.database import db as registration_db
    from services.registration_service.models import Registration, RegistrationStatus, Ticket
    from services.registration_service.services.tickets import new_ticket_code

    start = _days_ahead(-3, 13)
    end = start + timedelta(hours=3)
    with event_db.session() as db:
        event = db.scalar(
            select(Event).where(Event.club_id == club_id, Event.title == PAST_EVENT_TITLE)
        )
        if event is not None:
            print(f"[ok ] past event  {PAST_EVENT_TITLE} (attendance, certificates, survey)")
            return
        event = Event(
            club_id=club_id,
            title=PAST_EVENT_TITLE,
            description="A full-afternoon introduction to data analysis with Python and pandas.",
            location="Computer Lab 3",
            start_time=start,
            end_time=end,
            capacity=30,
            status=EventStatus.PUBLISHED,
            created_by_user_id=organiser_id,
            published_at=start - timedelta(days=14),
        )
        db.add(event)
        db.commit()
        event_id, event_title = event.id, event.title

    names = {"student@example.edu": "Noura Alshammari", "member@example.edu": "Fahad Aldossary"}
    checked_in_at = start - timedelta(minutes=10)
    with registration_db.session() as rdb, attendance_db.session() as adb:
        for email, user_id in attendees.items():
            registration = Registration(
                event_id=event_id,
                club_id=club_id,
                user_id=user_id,
                status=RegistrationStatus.CONFIRMED,
            )
            registration.ticket = Ticket(
                ticket_code=new_ticket_code(), is_valid=True, checked_in_at=checked_in_at
            )
            rdb.add(registration)
            rdb.flush()
            attendance = Attendance(
                event_id=event_id,
                club_id=club_id,
                registration_id=registration.id,
                user_id=user_id,
                ticket_code=registration.ticket.ticket_code,
                method=CheckInMethod.QR,
                checked_in_at=checked_in_at,
                checked_in_by_user_id=organiser_id,
            )
            # The PDF is rendered on the student's first download.
            attendance.certificate = Certificate(
                certificate_uid=new_certificate_uid(),
                event_id=event_id,
                user_id=user_id,
                status=CertificateStatus.PENDING,
                student_name=names.get(email, email),
                event_title=event_title,
                club_name="Computer Science Club",
                event_start=start,
                event_end=end,
                # the organisers published the certificates after the event
                is_published=True,
                published_at=end + timedelta(days=1),
                published_by_user_id=organiser_id,
            )
            adb.add(attendance)
        rdb.commit()
        adb.commit()

    with feedback_db.session() as fdb:
        survey = Survey(
            event_id=event_id,
            club_id=club_id,
            title="How was the Data Science Bootcamp?",
            description="Your answers help us plan the next bootcamp.",
            questions=[
                {
                    "id": "q1",
                    "text": "How useful was the content?",
                    "type": "rating",
                    "required": True,
                },
                {
                    "id": "q2",
                    "text": "What topic should we cover next?",
                    "type": "text",
                    "required": False,
                },
            ],
            is_open=True,
            created_by_user_id=organiser_id,
            event_title=event_title,
            club_name="Computer Science Club",
            event_end=end,
        )
        fdb.add(survey)
        fdb.flush()
        fdb.add(
            SurveyResponse(
                survey_id=survey.id,
                event_id=event_id,
                user_id=attendees["member@example.edu"],
                rating=4,
                comment="Great hands-on exercises, a bit fast at the end.",
                answers={"q1": 5, "q2": "Machine learning basics"},
            )
        )
        fdb.commit()
    print(f"[new] past event  {PAST_EVENT_TITLE} (attendance, certificates, survey)")


# Older finished events of the Computer Science Club with attendance and feedback, so
# the club feedback page has a timeline. Ratings dip on purpose to show the
# "declining" trend flag. (title, days ago, student rating, member rating)
FEEDBACK_HISTORY = [
    ("Git & GitHub Basics", 150, 5, 5),
    ("Web Development Night", 115, 5, 4),
    ("Algorithms Study Circle", 80, 4, 4),
    ("Cloud Computing Talk", 45, 3, 3),
]


def seed_feedback_history(club_id: int, organiser_id: int, attendees: dict[str, int]) -> None:
    """Write the FEEDBACK_HISTORY events across the Event, Registration, Attendance and
    Feedback schemas (consistent data: every response comes from a checked-in student)."""
    from services.attendance_service.database import db as attendance_db
    from services.attendance_service.models import Attendance, CheckInMethod
    from services.event_service.database import db as event_db
    from services.event_service.models import Event, EventStatus
    from services.feedback_service.database import db as feedback_db
    from services.feedback_service.models import Survey, SurveyResponse
    from services.registration_service.database import db as registration_db
    from services.registration_service.models import Registration, RegistrationStatus, Ticket
    from services.registration_service.services.tickets import new_ticket_code

    student_id = attendees["student@example.edu"]
    member_id = attendees["member@example.edu"]
    created = 0
    for title, days_ago, student_rating, member_rating in FEEDBACK_HISTORY:
        with event_db.session() as edb:
            if edb.scalar(select(Event.id).where(Event.club_id == club_id, Event.title == title)):
                continue
            start = _days_ahead(-days_ago, 13)
            end = start + timedelta(hours=2)
            event = Event(
                club_id=club_id,
                title=title,
                description=f"{title} (demo history).",
                location="Computer Lab 3",
                start_time=start,
                end_time=end,
                capacity=40,
                status=EventStatus.PUBLISHED,
                created_by_user_id=organiser_id,
                published_at=start - timedelta(days=10),
            )
            edb.add(event)
            edb.commit()
            event_id = event.id
        with registration_db.session() as rdb, attendance_db.session() as adb:
            for user_id in (student_id, member_id):
                registration = Registration(
                    event_id=event_id,
                    club_id=club_id,
                    user_id=user_id,
                    status=RegistrationStatus.CONFIRMED,
                )
                registration.ticket = Ticket(
                    ticket_code=new_ticket_code(),
                    is_valid=True,
                    checked_in_at=start - timedelta(minutes=5),
                )
                rdb.add(registration)
                rdb.flush()
                adb.add(
                    Attendance(
                        event_id=event_id,
                        club_id=club_id,
                        registration_id=registration.id,
                        user_id=user_id,
                        ticket_code=registration.ticket.ticket_code,
                        method=CheckInMethod.QR,
                        checked_in_at=start - timedelta(minutes=5),
                        checked_in_by_user_id=organiser_id,
                    )
                )
            rdb.commit()
            adb.commit()
        with feedback_db.session() as fdb:
            survey = Survey(
                event_id=event_id,
                club_id=club_id,
                title=f"How was {title}?",
                description="",
                questions=[],
                is_open=False,
                created_by_user_id=organiser_id,
                event_title=title,
                club_name="Computer Science Club",
                event_end=end,
            )
            fdb.add(survey)
            fdb.flush()
            for user_id, rating in ((student_id, student_rating), (member_id, member_rating)):
                fdb.add(
                    SurveyResponse(
                        survey_id=survey.id,
                        event_id=event_id,
                        user_id=user_id,
                        rating=rating,
                        answers={},
                    )
                )
            fdb.commit()
        created += 1
    status = "new" if created else "ok "
    print(f"[{status}] feedback history  {len(FEEDBACK_HISTORY)} past events with ratings")


# Volunteering events of the Computer Science Club: one coming up, and two finished ones
# with check-ins, so the volunteer hours counter on profiles shows real numbers
# (student: 4 + 3 = 7 hours, member: 4 hours).
# (title, days from today, length in hours, volunteer hours, who attended)
VOLUNTEER_EVENTS = [
    ("Campus Clean-up Day", 9, 3, 3.0, ()),
    ("Orientation Week Help Desk", -40, 4, 4.0, ("student@example.edu", "member@example.edu")),
    ("Charity Coding Workshop for Schools", -12, 3, 3.0, ("student@example.edu",)),
]


def seed_volunteer_events(club_id: int, organiser_id: int, attendees: dict[str, int]) -> None:
    """Write VOLUNTEER_EVENTS (Event, Registration and Attendance schemas)."""
    from services.attendance_service.database import db as attendance_db
    from services.attendance_service.models import Attendance, CheckInMethod
    from services.event_service.database import db as event_db
    from services.event_service.models import Event, EventStatus
    from services.registration_service.database import db as registration_db
    from services.registration_service.models import Registration, RegistrationStatus, Ticket
    from services.registration_service.services.tickets import new_ticket_code

    for title, days, length, hours, attended_by in VOLUNTEER_EVENTS:
        with event_db.session() as edb:
            if edb.scalar(select(Event.id).where(Event.club_id == club_id, Event.title == title)):
                print(f"[ok ] volunteering event  {title}")
                continue
            start = _days_ahead(days, 6 if days < 0 else 13)
            event = Event(
                club_id=club_id,
                title=title,
                description=(
                    f"{title}: a volunteering event. Every volunteer who checks in is "
                    f"credited with {hours:g} volunteer hours."
                ),
                location="Main Auditorium" if days < 0 else "Campus Main Gate",
                start_time=start,
                end_time=start + timedelta(hours=length),
                capacity=40,
                volunteer_hours=hours,
                status=EventStatus.PUBLISHED,
                created_by_user_id=organiser_id,
                published_at=min(utcnow(), start - timedelta(days=10)),
            )
            edb.add(event)
            edb.commit()
            event_id = event.id
        with registration_db.session() as rdb, attendance_db.session() as adb:
            for email in attended_by:
                registration = Registration(
                    event_id=event_id,
                    club_id=club_id,
                    user_id=attendees[email],
                    status=RegistrationStatus.CONFIRMED,
                )
                registration.ticket = Ticket(
                    ticket_code=new_ticket_code(),
                    is_valid=True,
                    checked_in_at=start - timedelta(minutes=10),
                )
                rdb.add(registration)
                rdb.flush()
                adb.add(
                    Attendance(
                        event_id=event_id,
                        club_id=club_id,
                        registration_id=registration.id,
                        user_id=attendees[email],
                        ticket_code=registration.ticket.ticket_code,
                        method=CheckInMethod.QR,
                        checked_in_at=start - timedelta(minutes=10),
                        checked_in_by_user_id=organiser_id,
                    )
                )
            rdb.commit()
            adb.commit()
        print(f"[new] volunteering event  {title} ({hours:g} h, {len(attended_by)} attended)")


TERM_LABEL = "الفصل الدراسي الأول 2026-2027"


def seed_term_certificates(
    club_id: int,
    club_name: str,
    college: tuple[str, str, int | None],
    attendees: dict[str, int],
    admin_id: int,
) -> None:
    """Sample end-of-term volunteering certificates for the finished VOLUNTEER_EVENTS
    (a term that ended yesterday): student 7 hours, member 4 hours. The PDFs are
    rendered on first download, like the attendance certificates."""
    from services.attendance_service.database import db as attendance_db
    from services.attendance_service.models import CertificateStatus, TermCertificate
    from services.attendance_service.services.certificates import new_certificate_uid

    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    names = {"student@example.edu": "Noura Alshammari", "member@example.edu": "Fahad Aldossary"}
    created = 0
    with attendance_db.session() as adb:
        for email, user_id in attendees.items():
            hours = [h for _, days, _, h, who in VOLUNTEER_EVENTS if days < 0 and email in who]
            exists = adb.scalar(
                select(TermCertificate.id).where(
                    TermCertificate.user_id == user_id, TermCertificate.term_label == TERM_LABEL
                )
            )
            if not hours or exists:
                continue
            adb.add(
                TermCertificate(
                    certificate_uid=new_certificate_uid(),
                    user_id=user_id,
                    student_name=names.get(email, email),
                    term_label=TERM_LABEL,
                    period_start=today - timedelta(days=120),
                    period_end=today,
                    college_key=college[2] or 0,
                    college_name=college[0],
                    college_name_ar=college[1],
                    clubs=[{"id": club_id, "name": club_name, "hours": sum(hours)}],
                    volunteer_hours=sum(hours),
                    event_count=len(hours),
                    status=CertificateStatus.PENDING,
                    issued_at=utcnow(),
                    issued_by_user_id=admin_id,
                    is_published=email == "student@example.edu",
                    published_at=utcnow() if email == "student@example.edu" else None,
                    published_by_user_id=admin_id if email == "student@example.edu" else None,
                )
            )
            created += 1
        adb.commit()
    status = "new" if created else "ok "
    print(
        f"[{status}] end-of-term certificates  first semester 2026-2027 "
        "(student 7 h published, member 4 h draft)"
    )


ONLINE_EVENT_TITLE = "AI Study Group (online)"


def seed_online_event(club_id: int, organiser_id: int, student_id: int) -> None:
    """An upcoming online workshop with a meeting link; Noura (student@) is registered,
    so she sees "Join meeting" on the event page and others are asked to register."""
    from services.event_service.database import db as event_db
    from services.event_service.models import Event, EventMode, EventStatus
    from services.registration_service.database import db as registration_db
    from services.registration_service.models import (
        EventSeats,
        Registration,
        RegistrationStatus,
        Ticket,
    )
    from services.registration_service.services.tickets import new_ticket_code

    with event_db.session() as edb:
        event = edb.scalar(
            select(Event).where(Event.club_id == club_id, Event.title == ONLINE_EVENT_TITLE)
        )
        created = event is None
        if created:
            start = _days_ahead(6, 16)  # 16:00 UTC = 19:00 in Saudi Arabia
            event = Event(
                club_id=club_id,
                title=ONLINE_EVENT_TITLE,
                description="A weekly online study group on machine learning basics. "
                "Registered students get the meeting link on the event page.",
                location="Online",
                mode=EventMode.ONLINE,
                meeting_url="https://meet.example.com/cemf-ai-study-group",
                start_time=start,
                end_time=start + timedelta(hours=1, minutes=30),
                capacity=None,  # online: unlimited seats
                status=EventStatus.PUBLISHED,
                created_by_user_id=organiser_id,
                published_at=utcnow(),
            )
            edb.add(event)
            edb.commit()
        elif event.capacity is not None:  # older seed: make it unlimited like new online events
            event.capacity = None
            edb.commit()
        event_id = event.id
    with registration_db.session() as rdb:
        seats = rdb.get(EventSeats, event_id)
        if seats is not None and seats.capacity is not None:
            seats.capacity = None
            rdb.commit()
    if created:
        with registration_db.session() as rdb:
            if rdb.get(EventSeats, event_id) is None:
                rdb.add(EventSeats(event_id=event_id, capacity=None))
            registration = Registration(
                event_id=event_id,
                club_id=club_id,
                user_id=student_id,
                status=RegistrationStatus.CONFIRMED,
            )
            registration.ticket = Ticket(ticket_code=new_ticket_code(), is_valid=True)
            rdb.add(registration)
            rdb.commit()
    print(
        f"[{'new' if created else 'ok '}] online event  {ONLINE_EVENT_TITLE} "
        "(unlimited seats, student registered)"
    )


# (title, kind, committee name or None, days ago, hours, participant keys, recorded by)
DEMO_ACTIVITIES = [
    (
        "Media committee weekly meeting",
        "committee_meeting",
        "Media",
        9,
        1.5,
        ["leader", "member"],
        "leader",
    ),
    (
        "Prepared the Python workshop materials",
        "club_task",
        None,
        4,
        2.0,
        ["member"],
        "president",
    ),
]


def seed_activities(club_id: int, users: dict[str, int]) -> None:
    """Internal club / committee activities whose hours count as volunteer hours: a Media
    committee meeting (leader@ and member@, 1.5 h) and a club task (member@, 2 h)."""
    from services.attendance_service.database import db as attendance_db
    from services.attendance_service.models import ActivityCredit, ActivityKind, ClubActivity
    from services.club_service.database import db as club_db
    from services.club_service.models import Committee

    with club_db.session() as cdb:
        committees = {
            c.name: c.id
            for c in cdb.scalars(select(Committee).where(Committee.club_id == club_id)).all()
        }
    today = datetime.now(timezone.utc).date()
    created = 0
    with attendance_db.session() as adb:
        for title, kind, committee, days, hours, who, author in DEMO_ACTIVITIES:
            exists = adb.scalar(
                select(ClubActivity.id).where(
                    ClubActivity.club_id == club_id, ClubActivity.title == title
                )
            )
            if exists:
                continue
            activity = ClubActivity(
                club_id=club_id,
                committee_id=committees.get(committee) if committee else None,
                committee_name=committee or "",
                title=title,
                kind=ActivityKind(kind),
                activity_date=today - timedelta(days=days),
                notes="",
                created_by_user_id=users[author],
            )
            activity.credits = [
                ActivityCredit(club_id=club_id, user_id=users[key], hours=hours) for key in who
            ]
            adb.add(activity)
            created += 1
        adb.commit()
    print(
        f"[{'new' if created else 'ok '}] club activities  {len(DEMO_ACTIVITIES)} "
        "(Media committee meeting, club task)"
    )


# (author key, category, title, body, status, admin answer)
DEMO_SUGGESTIONS = [
    (
        "student",
        "event_idea",
        "Weekend hackathon for first-year students",
        "A beginner-friendly hackathon on a weekend, with mentors from the Computer Science "
        "Club, would help new students meet each other and build their first project.",
        "new",
        "",
    ),
    (
        "member",
        "site_improvement",
        "Calendar view for events",
        "It would be easier to plan my week with a monthly calendar of all club events.",
        "planned",
        "Good idea, thank you! A calendar view is planned for next term.",
    ),
]


def seed_suggestions(users: dict[str, int], admin_id: int) -> None:
    """Two demo suggestions: one new, one answered by an admin."""
    from services.club_service.models import Suggestion, SuggestionCategory, SuggestionStatus

    created = 0
    with club_db.session() as db:
        for key, category, title, body, status, note in DEMO_SUGGESTIONS:
            exists = db.scalar(
                select(Suggestion.id).where(
                    Suggestion.user_id == users[key], Suggestion.title == title
                )
            )
            if exists:
                continue
            db.add(
                Suggestion(
                    user_id=users[key],
                    category=SuggestionCategory(category),
                    title=title,
                    body=body,
                    status=SuggestionStatus(status),
                    admin_note=note,
                    reviewed_by_user_id=admin_id if note else None,
                    reviewed_at=utcnow() if note else None,
                )
            )
            created += 1
        db.commit()
    print(f"[{'new' if created else 'ok '}] suggestions  {len(DEMO_SUGGESTIONS)} demo suggestions")


def seed_checkin_team(event_id: int, club_id: int, member_id: int, organiser_id: int) -> None:
    """Fahad (member@, Media committee) helps check people in at the workshop, from his
    own phone: he is on the event's check-in team."""
    from services.attendance_service.database import db as attendance_db
    from services.attendance_service.models import CheckInStaff

    with attendance_db.session() as adb:
        exists = adb.scalar(
            select(CheckInStaff.id).where(
                CheckInStaff.event_id == event_id, CheckInStaff.user_id == member_id
            )
        )
        if exists is None:
            adb.add(
                CheckInStaff(
                    event_id=event_id,
                    club_id=club_id,
                    user_id=member_id,
                    added_by_user_id=organiser_id,
                )
            )
            adb.commit()
    print(f"[{'ok ' if exists else 'new'}] check-in team  member@example.edu -> workshop")


if __name__ == "__main__":
    sys.exit(main())
