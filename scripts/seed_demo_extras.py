"""Make the demo accounts look lived-in for a presentation. Run by `python -m scripts.seed`
after the real clubs workbook is imported (it uses the real clubs). Safe to re-run.

- **More than one club:** each demo student is also an accepted member of a real club,
  in one of its committees (a student can belong to any number of clubs; only one
  open membership per club, one president and one vice president per club).
- **Favorites:** several real clubs per demo student.
- **Application windows:** Tatweer Club opens next week, Sadu Club's window has closed.
- **Notifications:** what the app would have sent them: accepted applications, the
  announcements and new events of their clubs and favorites, booking decisions. Older
  ones are read, the newest are unread.
- **Messages:** conversations in the chat groups of their new clubs and committees,
  with real members of those clubs, and a few new ones in the demo club. The last
  messages from others are left unread.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from services.club_service.database import db as club_db
from services.club_service.models import (
    AnnouncementAudience,
    AnnouncementKind,
    ChannelKind,
    ChatChannel,
    ChatMessage,
    ChatReadState,
    Club,
    ClubAnnouncement,
    ClubFavorite,
    ClubRole,
    Committee,
    CommitteeMember,
    Membership,
    MembershipStatus,
    Notification,
    NotificationKind,
    User,
)
from shared.database import utcnow

DEMO_EMAILS = {
    "admin": "admin@example.edu",
    "president": "president@example.edu",
    "vp": "vp@example.edu",
    "leader": "leader@example.edu",
    "member": "member@example.edu",
    "student": "student@example.edu",
}

# A second (or first accepted) club for each demo student: (user, club, committee, days ago)
DEMO_EXTRA_MEMBERSHIPS: list[tuple[str, str, str, int]] = [
    ("president", "Programming Club", "Competitive Programming Committee", 40),
    ("vp", "Tatweer Club", "Planning and Development Committee", 35),
    ("leader", "AI & Robot Club", "Media Committee", 30),
    ("member", "AI & Robot Club", "Robotics Committee", 28),
    ("student", "Environment Club", "Environmental Awareness Committee", 21),
]

# Favorite clubs (no membership needed)
DEMO_FAVORITES: dict[str, list[str]] = {
    "president": [
        "Google Developer Student Clubs (GDSC)",
        "CCSIT Club",
        "Tech Entrepreneurship Club",
        "Cyber Security Club",
        "Statistics and Data Science Club",
    ],
    "vp": ["CBA Club", "Physics Club", "Biology Club", "Sadu Club"],
    "leader": [
        "Cyber Security Club",
        "Programming Club",
        "Statistics and Data Science Club",
        "Physics Club",
    ],
    "member": [
        "AI & Robot Club",
        "Programming Club",
        "AWS Cloud Club",
        "Engineering College Club",
        "Cyber Security Club",
    ],
    "student": [
        "Environment Club",
        "Sadu Club",
        "Nazaha Club",
        "Bader Club",
        "CCSIT Club",
        "Anamel Club",
    ],
}

# Recruitment windows (days from today) for two real clubs
DEMO_REGISTRATION_WINDOWS: dict[str, tuple[int, int]] = {
    "Tatweer Club": (5, 12),
    "Sadu Club": (-17, -10),
}

# Chat: (club, channel: "members", "leadership" or a committee name, author: a demo key or
# an email from the workbook, text, minutes ago)
DEMO_CHAT: list[tuple[str, str, str, str, int]] = [
    # AI & Robot Club: Fahad (member@) and Omar (leader@) joined
    (
        "AI & Robot Club",
        "members",
        "sadeem@example.edu",
        "أهلًا فهد وعمر! سعداء بانضمامكم لنادي الذكاء الاصطناعي والروبوت 🤖",
        2900,
    ),
    (
        "AI & Robot Club",
        "members",
        "member",
        "Thanks! Excited to work on the robotics demo day.",
        2880,
    ),
    (
        "AI & Robot Club",
        "members",
        "leader",
        "Happy to help with media coverage for the Robotics Demo Day.",
        2860,
    ),
    (
        "AI & Robot Club",
        "members",
        "aseel@example.edu",
        "تذكير: ورشة تعلم الآلة بايثون يوم الأحد، أحضروا أجهزتكم.",
        300,
    ),
    (
        "AI & Robot Club",
        "members",
        "muneera@example.edu",
        "Who can bring an extra extension cable for the lab?",
        95,
    ),
    (
        "AI & Robot Club",
        "Robotics Committee",
        "sadeem@example.edu",
        "Fahad, can you check the Arduino kits before the demo day?",
        1500,
    ),
    (
        "AI & Robot Club",
        "Robotics Committee",
        "member",
        "Sure, I'll test all 10 kits on Thursday and report back.",
        1480,
    ),
    (
        "AI & Robot Club",
        "Robotics Committee",
        "sadeem@example.edu",
        "ممتاز، وإذا احتجت قطع غيار أخبرني.",
        60,
    ),
    (
        "AI & Robot Club",
        "Media Committee",
        "nuha@example.edu",
        "Omar, welcome to Media! We need a poster for Robotics Demo Day.",
        1300,
    ),
    ("AI & Robot Club", "Media Committee", "leader", "On it. Draft by tomorrow evening.", 1290),
    (
        "AI & Robot Club",
        "Media Committee",
        "nuha@example.edu",
        "Looks great 👏 can we add the date in Arabic too?",
        45,
    ),
    # Programming Club: Sara (president@) joined
    (
        "Programming Club",
        "members",
        "razan@example.edu",
        "Welcome Sara! Glad to have the Computer Science Club's president with us.",
        3100,
    ),
    (
        "Programming Club",
        "members",
        "president",
        "Thank you! Let's plan a joint hackathon between our clubs.",
        3080,
    ),
    (
        "Programming Club",
        "members",
        "dalal@example.edu",
        "فكرة رائعة! نقدر نستخدم معمل الحاسب 110.",
        400,
    ),
    (
        "Programming Club",
        "Competitive Programming Committee",
        "razan@example.edu",
        "Practice problems for this week are posted. Contest on Saturday 8 pm.",
        700,
    ),
    (
        "Programming Club",
        "Competitive Programming Committee",
        "president",
        "I'll join. Can we do a Python-only round for beginners?",
        690,
    ),
    (
        "Programming Club",
        "Competitive Programming Committee",
        "razan@example.edu",
        "Good idea, let's add one.",
        30,
    ),
    # Tatweer Club: Reem (vp@) joined
    (
        "Tatweer Club",
        "members",
        "ghala025@example.edu",
        "أهلًا ريم! نتطلع لمشاركتك في عيادة السيرة الذاتية.",
        2500,
    ),
    ("Tatweer Club", "members", "vp", "شكرًا غلا! جاهزة للمساعدة في التنظيم.", 2490),
    (
        "Tatweer Club",
        "Planning and Development Committee",
        "ali027@example.edu",
        "Reem, can you draft next month's workshop plan?",
        600,
    ),
    (
        "Tatweer Club",
        "Planning and Development Committee",
        "vp",
        "Yes, I'll share it in the group on Sunday.",
        590,
    ),
    (
        "Tatweer Club",
        "members",
        "manal026@example.edu",
        "Registration for the CV Clinic is open, please share it!",
        120,
    ),
    # Environment Club: Noura (student@) joined
    (
        "Environment Club",
        "members",
        "nouf033@example.edu",
        "مرحبًا نورة، أهلًا بك في نادي البيئة 🌱",
        2000,
    ),
    (
        "Environment Club",
        "members",
        "student",
        "شكرًا! متحمسة لمبادرة الحرم الجامعي المستدام.",
        1990,
    ),
    (
        "Environment Club",
        "members",
        "maram034@example.edu",
        "Reminder: recycling talk on the 20th, bring a friend!",
        240,
    ),
    (
        "Environment Club",
        "Environmental Awareness Committee",
        "hassan035@example.edu",
        "Noura, we're preparing awareness posters. Can you help with the Arabic text?",
        500,
    ),
    (
        "Environment Club",
        "Environmental Awareness Committee",
        "student",
        "أكيد، أرسل لي المسودة.",
        480,
    ),
    (
        "Environment Club",
        "Environmental Awareness Committee",
        "hassan035@example.edu",
        "Sent! Thanks Noura 🙏",
        20,
    ),
    # The demo club: a few new messages so its groups look current
    (
        "Computer Science Club",
        "members",
        "vp",
        "Reminder: Intro to Python Workshop registrations close soon, share it with friends!",
        180,
    ),
    ("Computer Science Club", "members", "member", "Shared it in my study group 👍", 150),
    (
        "Computer Science Club",
        "leadership",
        "vp",
        "I booked Computer Lab 3 for the hackathon planning meeting, waiting for approval.",
        90,
    ),
    ("Computer Science Club", "leadership", "president", "Great, thanks Reem.", 70),
    (
        "Computer Science Club",
        "Media",
        "leader",
        "Poster for the workshop is ready, check it out!",
        40,
    ),
]

# How many of the newest messages from others each demo user hasn't read yet, per group
UNREAD_PER_CHANNEL = 2
READ_AFTER = timedelta(days=2)  # notifications older than this are already read


def _user(db: Session, who: str) -> User | None:
    email = DEMO_EMAILS.get(who, who)
    return db.scalar(select(User).where(User.email == email))


def _club(db: Session, name: str) -> Club | None:
    return db.scalar(select(Club).where(func.lower(Club.name) == name.lower()))


def _committee(db: Session, club: Club, name: str) -> Committee | None:
    return db.scalar(
        select(Committee).where(
            Committee.club_id == club.id, func.lower(Committee.name) == name.lower()
        )
    )


def _notify(db: Session, user: User, kind, title: str, body: str, link: str, club_id, when):
    """Add a notification unless the user already has it (read if it's old)."""
    if db.scalar(
        select(Notification.id).where(
            Notification.user_id == user.id, Notification.kind == kind, Notification.title == title
        )
    ):
        return 0
    db.add(
        Notification(
            user_id=user.id,
            kind=kind,
            title=title[:255],
            body=body[:500],
            link=link,
            club_id=club_id,
            created_at=when,
            read_at=when + timedelta(hours=1) if utcnow() - when > READ_AFTER else None,
        )
    )
    return 1


def seed_memberships(db: Session) -> int:
    """The demo students' memberships in real clubs, each with an accepted-application
    notification, and their committee."""
    added = 0
    for who, club_name, committee_name, days in DEMO_EXTRA_MEMBERSHIPS:
        user, club = _user(db, who), _club(db, club_name)
        if user is None or club is None:
            print(f"[skip] membership  {who} -> {club_name} (not found)")
            continue
        when = utcnow() - timedelta(days=days)
        membership = db.scalar(
            select(Membership).where(Membership.user_id == user.id, Membership.club_id == club.id)
        )
        if membership is None:
            db.add(
                Membership(
                    user_id=user.id,
                    club_id=club.id,
                    status=MembershipStatus.ACCEPTED,
                    club_role=ClubRole.MEMBER,
                    answers=[],
                    applicant_details={},
                    decided_at=when,
                    created_at=when - timedelta(days=2),
                )
            )
            added += 1
        committee = _committee(db, club, committee_name)
        if committee and db.get(CommitteeMember, (committee.id, user.id)) is None:
            db.add(CommitteeMember(committee_id=committee.id, user_id=user.id))
        _notify(
            db,
            user,
            NotificationKind.APPLICATION_ACCEPTED,
            f"Welcome to {club.name}! Your application was accepted",
            "You're now a member: you can post in the club and see its member announcements.",
            f"/pages/club.html?id={club.id}",
            club.id,
            when,
        )
        print(f"[{'new' if membership is None else 'ok '}] membership  {user.email} -> {club_name}")
    db.flush()
    return added


def seed_favorites(db: Session) -> int:
    added = 0
    for who, names in DEMO_FAVORITES.items():
        user = _user(db, who)
        for name in names:
            club = _club(db, name)
            if user is None or club is None:
                print(f"[skip] favorite  {who} -> {name} (not found)")
                continue
            if db.get(ClubFavorite, (user.id, club.id)) is None:
                db.add(ClubFavorite(user_id=user.id, club_id=club.id))
                added += 1
    db.flush()
    print(f"[{'new' if added else 'ok '}] favorites  {added} added")
    return added


def seed_windows(db: Session) -> None:
    base = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    for name, (start_days, end_days) in DEMO_REGISTRATION_WINDOWS.items():
        club = _club(db, name)
        if club is None or club.registration_start or club.registration_end:
            continue
        club.registration_start = base + timedelta(days=start_days)
        club.registration_end = base + timedelta(days=end_days)
        print(f"[new] application window  {name}")


def seed_notifications(db: Session, events: dict[int, list[tuple[int, str, str, datetime]]]) -> int:
    """For each demo student: the announcements and new events of the clubs they belong
    to or favorited (as the app sends them), and booking decisions for the demo club's
    president, vice president and organiser."""
    added = 0
    for who in ("president", "vp", "leader", "member", "student"):
        user = _user(db, who)
        if user is None:
            continue
        member_of = set(
            db.scalars(
                select(Membership.club_id).where(
                    Membership.user_id == user.id, Membership.status == MembershipStatus.ACCEPTED
                )
            )
        )
        favorites = set(
            db.scalars(select(ClubFavorite.club_id).where(ClubFavorite.user_id == user.id))
        )
        for club_id in member_of | favorites:
            club = db.get(Club, club_id)
            audiences = [AnnouncementAudience.PUBLIC]
            if club_id in member_of:
                audiences.append(AnnouncementAudience.MEMBERS)
            for a in db.scalars(
                select(ClubAnnouncement).where(
                    ClubAnnouncement.club_id == club_id,
                    ClubAnnouncement.audience.in_(audiences),
                    ClubAnnouncement.author_id != user.id,
                )
            ):
                if a.kind == AnnouncementKind.VOLUNTEER_CALL:
                    kind, title = (
                        NotificationKind.VOLUNTEER_CALL,
                        f"Volunteer call from {club.name}: {a.title}",
                    )
                else:
                    kind, title = NotificationKind.ANNOUNCEMENT, f"{club.name}: {a.title}"
                added += _notify(
                    db,
                    user,
                    kind,
                    title,
                    a.body,
                    f"/pages/club.html?id={club.id}#announcements",
                    club.id,
                    a.created_at,
                )
            for event_id, title, location, published in events.get(club_id, []):
                added += _notify(
                    db,
                    user,
                    NotificationKind.EVENT_PUBLISHED,
                    f"New event from {club.name}: {title}",
                    f"Registration is open. {location}".strip(),
                    f"/pages/event.html?id={event_id}",
                    club.id,
                    published,
                )
    cs = _club(db, "Computer Science Club")
    if cs is not None:
        for who, resource, verb, hours in (
            ("leader", "Seminar Room 101", "approved", 50),
            ("president", "Seminar Room 101", "approved", 50),
            ("vp", "Seminar Room 101", "approved", 50),
        ):
            user = _user(db, who)
            if user:
                added += _notify(
                    db,
                    user,
                    NotificationKind.BOOKING_APPROVED,
                    f"Booking {verb}: {resource}",
                    f"{cs.name}'s request for {resource} was {verb}.",
                    f"/pages/resources.html?club={cs.id}#requests",
                    cs.id,
                    utcnow() - timedelta(hours=hours),
                )
    db.flush()
    print(f"[{'new' if added else 'ok '}] notifications  {added} added for the demo accounts")
    return added


def _channel(db: Session, club: Club, key: str) -> ChatChannel | None:
    if key in ("members", "leadership"):
        kind = ChannelKind.MEMBERS if key == "members" else ChannelKind.LEADERSHIP
        return db.scalar(
            select(ChatChannel).where(
                ChatChannel.club_id == club.id,
                ChatChannel.kind == kind,
                ChatChannel.committee_id.is_(None),
            )
        )
    committee = _committee(db, club, key)
    if committee is None:
        return None
    return db.scalar(select(ChatChannel).where(ChatChannel.committee_id == committee.id))


def seed_chat(db: Session) -> int:
    """Conversations in the demo students' clubs and committees, then read markers that
    leave the newest messages from others unread."""
    from services.club_service.services.chat import ensure_club_channels

    added = 0
    touched: set[int] = set()
    for club_name, key, author_key, body, minutes in DEMO_CHAT:
        club = _club(db, club_name)
        author = _user(db, author_key)
        if club is None or author is None:
            print(f"[skip] message  {club_name}/{key} by {author_key} (not found)")
            continue
        ensure_club_channels(db, club.id)
        channel = _channel(db, club, key)
        if channel is None:
            print(f"[skip] message  {club_name}/{key} (no such group)")
            continue
        touched.add(channel.id)
        if db.scalar(
            select(ChatMessage.id).where(
                ChatMessage.channel_id == channel.id,
                ChatMessage.author_id == author.id,
                ChatMessage.body == body,
            )
        ):
            continue
        when = utcnow() - timedelta(minutes=minutes)
        db.add(
            ChatMessage(
                channel_id=channel.id,
                author_id=author.id,
                body=body,
                created_at=when,
                updated_at=when,
            )
        )
        added += 1
    db.flush()

    # read markers: each demo user has read everything but the newest messages of others
    for who in ("president", "vp", "leader", "member", "student"):
        user = _user(db, who)
        if user is None:
            continue
        for channel_id in touched:
            others = db.scalars(
                select(ChatMessage.id)
                .where(ChatMessage.channel_id == channel_id, ChatMessage.author_id != user.id)
                .order_by(ChatMessage.id.desc())
                .limit(UNREAD_PER_CHANNEL + 1)
            ).all()
            if len(others) <= UNREAD_PER_CHANNEL:
                continue
            read_up_to = others[UNREAD_PER_CHANNEL]
            state = db.scalar(
                select(ChatReadState).where(
                    ChatReadState.user_id == user.id, ChatReadState.channel_id == channel_id
                )
            )
            if state is None:
                db.add(
                    ChatReadState(
                        user_id=user.id, channel_id=channel_id, last_read_message_id=read_up_to
                    )
                )
            elif added:  # new messages: move the marker so the newest stay unread
                state.last_read_message_id = read_up_to
    db.flush()
    print(f"[{'new' if added else 'ok '}] chat messages  {added} added")
    return added


def published_events() -> dict[int, list[tuple[int, str, str, datetime]]]:
    """Upcoming published events per club (Event service), for 'new event' notices."""
    from services.event_service.database import db as event_db
    from services.event_service.models import Event, EventStatus

    out: dict[int, list[tuple[int, str, str, datetime]]] = {}
    with event_db.session() as db:
        for e in db.scalars(
            select(Event).where(Event.status == EventStatus.PUBLISHED, Event.start_time > utcnow())
        ):
            published = e.published_at or utcnow()
            # spread the notices over the past week instead of the seeding moment
            published = min(published, utcnow() - timedelta(hours=6 + (e.id % 7) * 20))
            out.setdefault(e.club_id, []).append((e.id, e.title, e.location, published))
    return out


def seed_demo_extras() -> None:
    """Everything above, in one transaction."""
    events = published_events()
    with club_db.session() as db:
        seed_memberships(db)
        seed_favorites(db)
        seed_windows(db)
        seed_notifications(db, events)
        seed_chat(db)
        db.commit()
