"""The real clubs workbook (data/udksa_clubs_data.xlsx) and how scripts/import_workbook.py
reads it: every sheet, the logos embedded in cells, and the clean-ups of the data."""

from types import SimpleNamespace

import pytest

from scripts import import_workbook as iw


@pytest.fixture(scope="module")
def wb() -> iw.Workbook:
    return iw.load()


def test_the_workbook_is_in_the_repository_with_all_seven_sheets(wb):
    assert iw.WORKBOOK.is_file()
    counts = {k: len(getattr(wb, k)) for k in vars(wb)}
    assert counts == {
        "clubs": 19,
        "students": 126,
        "venues": 19,
        "equipment": 23,
        "events": 27,
        "announcements": 39,
        "posts": 59,
    }


def test_pictures_placed_in_cells_are_found_and_every_club_logo_is_saved(wb):
    pictures = iw.embedded_pictures(iw.WORKBOOK)
    assert sorted(pictures, key=lambda c: int(c[1:])) == [f"F{r}" for r in range(9, 21)]
    assert all(data[:3] == b"\xff\xd8\xff" and ext == ".jpeg" for data, ext in pictures.values())
    # the CCSIT tracks' logos come from data/ccsit_club_logos.xlsx (club name | Logo)
    ccsit = iw.embedded_pictures(iw.CCSIT_LOGOS)
    assert sorted(ccsit) == [f"B{r}" for r in range(2, 9)]
    assert all(data[1:4] == b"PNG" and ext == ".png" for data, ext in ccsit.values())
    # so every club now has exactly one logo file
    for club in wb.clubs:
        name = club["Club Name (EN)"]
        assert iw.logo_file(name) is not None, name
        assert len(list(iw.LOGO_DIR.glob(f"{iw.slug(name)}.*"))) == 1, name


def test_every_club_name_used_in_the_sheets_resolves_to_a_club(wb):
    index = iw.ClubIndex([c["Club Name (EN)"] for c in wb.clubs])
    names = [s["Club Name"] for s in wb.students]
    names += [f for s in wb.students for f in iw.split_names(s["Favorite Clubs"])]
    names += [r["Club Name"] for r in wb.events + wb.announcements + wb.posts]
    unresolved = {n for n in names if index.resolve(n) is None}
    assert unresolved == set()
    assert index.resolve("Al-Nourian Club") == "Al-Nourain Club"
    assert index.resolve("CBA Club ") == "CBA Club"


def test_colleges_are_matched_despite_spelling_differences():
    colleges = {
        iw.arabic_key(ar): SimpleNamespace(name=en) for en, _short, ar, _order in iw.COLLEGES
    }
    for value, expected, department in [
        ("كلية علوم الحاسب و تقنية المعلومات", "College of Computer Science and", ""),
        ("كلية علوم الحاسب وتقنية المعلومات", "College of Computer Science and", ""),
        ("وكاله عمادة شؤون الطلاب", "Vice Deanship of Student Affairs", ""),
        ("كلية العلوم قسم الأحياء", "College of Science", "الأحياء"),
        ("كلية الآداب", "College of Arts", ""),
    ]:
        college, dept = iw.college_for(value, colleges)
        assert college.name.startswith(expected), value
        assert dept == department


def test_club_profile_fields_are_parsed():
    assert iw.founded_year("The official club ... at IAU, established in 2013.") == 2013
    assert iw.founded_year("A CCSIT track launched in 2019 that ...") == 2019
    assert iw.founded_year("A club focused on engineering.") is None
    assert iw.past_presidents("بشرى المزروع، عمرو العنزي (2025-2026)") == [
        {"name": "بشرى المزروع", "role": "President", "term": "2025-2026"},
        {"name": "عمرو العنزي", "role": "President", "term": "2025-2026"},
    ]
    assert iw.past_presidents("") == []
    assert iw.clean("#VALUE!") == "" and iw.clean("  CBA Club ") == "CBA Club"


def test_committee_names_from_the_student_sheet_find_the_clubs_committees():
    names = [
        "Executive Committee",
        "Google Technologies Development Committee",
        "Media Committee",
        "Events Committee",
        "Mobile App Development Committee",
        "Web Development Committee",
    ]
    committees = {
        iw.committee_key(n): SimpleNamespace(id=i, name=n) for i, n in enumerate(names, start=1)
    }
    # shuffled order (as a database may return them) must not change the answer
    shuffled = dict(reversed(list(committees.items())))
    for given, expected in [
        ("Media", "Media Committee"),
        ("Events", "Events Committee"),
        ("Technical", "Google Technologies Development Committee"),
    ]:
        assert iw.match_committee(given, committees).name == expected
        assert iw.match_committee(given, shuffled).name == expected
    assert iw.match_committee("Recycling Committee", committees) is None
    assert iw.committee_key("Male Students Organization Committee") == iw.committee_key(
        "Male Student Organization Committee"
    )


def test_two_people_sharing_an_email_get_distinct_accounts():
    report = iw.Report()
    rows = [
        {"_row": "68", "Student Name": "سارة العتيبي", "University Email": "Sara@example.edu"},
        {"_row": "86", "Student Name": "سارة الغامدي", "University Email": "sara@example.edu"},
        {"_row": "90", "Student Name": "سارة العتيبي", "University Email": "sara@example.edu"},
    ]
    iw.unique_emails(rows, report)
    assert [r["University Email"] for r in rows] == [
        "sara@example.edu",
        "sara2@example.edu",
        "sara@example.edu",  # the same person again keeps the email
    ]
    assert len(report.warnings) == 1 and "sara2@example.edu" in report.warnings[0]


def test_text_and_time_helpers():
    assert iw.two_languages("مرحبا | Hello") == "مرحبا\n\nHello"
    assert iw.english_part("ورشة Git / Git & GitHub Basics Workshop") == (
        "git & github basics workshop"
    )
    assert iw.english_part("Cultural Dialogue / أمسية حوار") == "cultural dialogue"
    assert iw.hours_ago("3 days ago").days == 3
    assert iw.hours_ago("2 hours ago").seconds == 7200
    start = iw.parse_start("2026-12-06 12:00:00")
    assert start.utcoffset().total_seconds() == 3 * 3600 and start.hour == 12
    assert iw.parse_start("          2027-01-20 10:00".strip()).day == 20
    assert iw.venue_type("معمل الحاسب 110") == "lab"
    assert iw.venue_type("المسرح الرئيسي للكلية") == "hall"
    assert iw.venue_type("مبنى 61 - قاعة 204") == "room"


def test_seeded_ids_are_random_ten_digit_numbers_and_stable():
    from unittest.mock import MagicMock

    from scripts.seed import demo_national_id, demo_university_id

    db = MagicMock()
    db.scalar.return_value = None  # no other account uses the number
    ids = {demo_national_id(db, f"s{i}@example.edu") for i in range(200)}
    uids = {demo_university_id(db, f"s{i}@example.edu") for i in range(200)}
    for numbers in (ids, uids):
        assert len(numbers) == 200  # distinct per student
        assert all(len(n) == 10 and n.isdigit() and n[0] != "0" for n in numbers)
    assert demo_national_id(db, "s1@example.edu") == demo_national_id(db, "s1@example.edu")
    # a number already taken is skipped
    db.scalar.side_effect = [1, None]
    first_taken = demo_university_id(db, "x@example.edu")
    assert len(first_taken) == 10


def test_the_demo_extras_only_use_clubs_committees_and_people_from_the_workbook(wb):
    from scripts import seed_demo_extras as extras

    clubs = {c["Club Name (EN)"]: c for c in wb.clubs}
    members = {(s["University Email"].lower(), s["Club Name"]) for s in wb.students}
    named = [club for _, club, _, _ in extras.DEMO_EXTRA_MEMBERSHIPS]
    named += [club for names in extras.DEMO_FAVORITES.values() for club in names]
    named += list(extras.DEMO_REGISTRATION_WINDOWS)
    assert set(named) <= set(clubs)
    for _, club, committee, _ in extras.DEMO_EXTRA_MEMBERSHIPS:
        assert committee in iw.split_names(clubs[club]["Committees"]), (club, committee)
    for club, channel, author, _, _ in extras.DEMO_CHAT:
        if club == "Computer Science Club":  # the demo club
            assert author in extras.DEMO_EMAILS
            continue
        assert club in clubs
        if channel not in ("members", "leadership"):
            assert channel in iw.split_names(clubs[club]["Committees"]), (club, channel)
        # authors are demo accounts that joined the club, or the club's real members
        joined = {who for who, c, _, _ in extras.DEMO_EXTRA_MEMBERSHIPS if c == club}
        assert author in joined or (author, club) in members, (club, author)
