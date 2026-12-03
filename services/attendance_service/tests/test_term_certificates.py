"""Tests for the certificate layout details (college, club logo, verification) and for
end-of-term volunteering certificates."""

from datetime import timedelta

from services.attendance_service.database import db
from services.attendance_service.models import (
    Attendance,
    Certificate,
    CheckInMethod,
    TermCertificate,
)
from services.attendance_service.services import certificate_design as design
from services.attendance_service.tests.conftest import (
    ADMIN,
    CLUB_ID,
    LEADER,
    LEADER_ID,
    OTHER_CLUB_ID,
    STUDENT,
    STUDENT2,
    STUDENT2_ID,
    STUDENT_ID,
    VOLUNTEER,
    VOLUNTEER_CANCELLED,
    VOLUNTEER_OTHER_CLUB,
    now,
    open_check_in,
    publish_all,
    scan,
)

TERM = "/api/v1/volunteering/term-certificates"


def term_body(**overrides):
    body = {
        "term_label": "الفصل الدراسي الأول 2026-2027",
        "start_time": (now() - timedelta(days=30)).isoformat(),
        "end_time": (now() - timedelta(minutes=1)).isoformat(),
    }
    body.update(overrides)
    return body


def attend(user_id: int, event_id: int, club_id: int = CLUB_ID) -> None:
    with db.session() as session:
        session.add(
            Attendance(
                event_id=event_id,
                club_id=club_id,
                registration_id=user_id * 1000 + event_id,
                user_id=user_id,
                ticket_code=f"T{user_id}-{event_id}",
                method=CheckInMethod.QR,
                checked_in_at=now(),
                checked_in_by_user_id=LEADER_ID,
            )
        )
        session.commit()


# ---------------------------------------------------------------- attendance certificates


def test_attendance_certificate_prints_the_club_college_and_logo(client, fake_emblems):
    open_check_in(client)
    scan(client, "AAAA-AAAA-AAAA")
    publish_all()
    [mine] = client.get("/api/v1/certificates/me", headers=STUDENT).json()
    assert mine["college_name"] == "College of Computing"
    assert mine["college_name_ar"] == "كلية الحوسبة"
    assert mine["verify_url"].endswith(f"/pages/verify.html?code={mine['certificate_uid']}")
    with db.session() as session:
        certificate = session.query(Certificate).one()
        assert certificate.club_id == CLUB_ID
        assert certificate.club_logo_path  # the logo was copied for the PDF
        assert certificate.template_version == design.TEMPLATE_VERSION
    assert fake_emblems == [CLUB_ID]  # fetched once, then kept on the certificate


def test_old_layout_pdfs_are_rendered_again(client):
    open_check_in(client)
    scan(client, "AAAA-AAAA-AAAA")
    publish_all()
    with db.session() as session:
        certificate = session.query(Certificate).one()
        certificate.template_version = 1
        old_path = certificate.file_path
        session.commit()
        uid = certificate.certificate_uid
    response = client.get(f"/api/v1/certificates/{uid}/download", headers=STUDENT)
    assert response.status_code == 200 and response.content.startswith(b"%PDF")
    with db.session() as session:
        certificate = session.query(Certificate).one()
        assert certificate.template_version == design.TEMPLATE_VERSION
        assert certificate.file_path != old_path


def test_both_layouts_render_arabic_without_a_signature_block():
    common = dict(
        certificate_uid="CEMF-2026-ABCD-EFGH",
        issued_at=now(),
        student_name="جنا خالد الشمري",
        college_name_ar="كلية علوم الحاسب وتقنية المعلومات",
        college_name="College of Computer Science and Information Technology",
        verify_url=design.verify_url("CEMF-2026-ABCD-EFGH"),
    )
    attendance = design.render(
        design.CertificateDesign(
            kind="attendance",
            clubs=[design.ClubMark("نادي علوم الحاسب")],
            event_title="Intro to Python",
            event_date=now(),
            **common,
        )
    )
    term = design.render(
        design.CertificateDesign(
            kind="term",
            clubs=[design.ClubMark("Computer Science Club"), design.ClubMark("Robotics Club")],
            term_label="الفصل الدراسي الأول 2026-2027",
            volunteer_hours=19,
            **common,
        )
    )
    for pdf in (attendance, term):
        assert pdf.startswith(b"%PDF") and b"IBMPlexSansArabic" in pdf
    assert b"Certificate of Appreciation" in term and b"Certificate of Attendance" in attendance


def test_arabic_lines_starting_with_english_stay_right_to_left():
    line = design.shape("Computer Science Club خلال الفصل")
    # right to left: the Arabic words come first in display order, the club name last
    assert line.endswith("Computer Science Club")


def test_arabic_dates_use_campus_time():
    from datetime import datetime, timezone

    late_evening_utc = datetime(2026, 12, 9, 22, 30, tzinfo=timezone.utc)
    assert design.arabic_date(late_evening_utc) == "10 ديسمبر 2026"  # 01:30 in Saudi Arabia
    assert design.hours_text(19.0) == "19" and design.hours_text(7.5) == "7.5"


# ---------------------------------------------------------------- end-of-term certificates


def test_admin_issues_term_certificates_per_student_and_college(client, fake_emblems):
    attend(STUDENT_ID, VOLUNTEER)
    attend(STUDENT_ID, VOLUNTEER_CANCELLED)  # cancelled: doesn't count
    attend(STUDENT_ID, VOLUNTEER_OTHER_CLUB, OTHER_CLUB_ID)  # another college
    attend(STUDENT2_ID, VOLUNTEER)

    response = client.post(TERM, headers=ADMIN, json=term_body())
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["created"] == 3 and result["updated"] == 0 and result["students"] == 2
    by_key = {(c["user_id"], c["college_name"]): c for c in result["certificates"]}
    computing = by_key[(STUDENT_ID, "College of Computing")]
    assert computing["volunteer_hours"] == 3 and computing["event_count"] == 1
    assert [c["name"] for c in computing["clubs"]] == ["Computer Science Club"]
    engineering = by_key[(STUDENT_ID, "College of Engineering")]
    assert engineering["volunteer_hours"] == 2 and engineering["college_name_ar"] == "كلية الهندسة"

    # drafts until published; rendered in the background, with the club logos
    assert client.get("/api/v1/certificates/term/me", headers=STUDENT).json() == []
    uids = [c["certificate_uid"] for c in result["certificates"]]
    client.post("/api/v1/certificates/term/publish", headers=ADMIN, json={"certificate_uids": uids})
    mine = client.get("/api/v1/certificates/term/me", headers=STUDENT).json()
    assert {c["status"] for c in mine} == {"issued"}
    assert {c["term_label"] for c in mine} == {"الفصل الدراسي الأول 2026-2027"}
    assert set(fake_emblems) == {CLUB_ID, OTHER_CLUB_ID}


def test_issuing_the_same_term_again_updates_and_keeps_ids(client):
    attend(STUDENT_ID, VOLUNTEER)
    body = term_body()
    first = client.post(TERM, headers=ADMIN, json=body).json()["certificates"][0]
    # later check-in data for the same term: hours at another college's club
    attend(STUDENT_ID, VOLUNTEER_OTHER_CLUB, OTHER_CLUB_ID)
    again = client.post(TERM, headers=ADMIN, json={**body, "term_label": "Fall 2026"}).json()
    assert again["created"] == 1 and again["updated"] == 1
    by_college = {c["college_name"]: c for c in again["certificates"]}
    same = by_college["College of Computing"]
    assert same["certificate_uid"] == first["certificate_uid"]  # same ID, refreshed
    assert same["volunteer_hours"] == 3 and same["term_label"] == "Fall 2026"
    assert by_college["College of Engineering"]["volunteer_hours"] == 2
    with db.session() as session:
        assert session.query(TermCertificate).count() == 2


def test_term_certificates_only_after_the_term_ends(client):
    attend(STUDENT_ID, VOLUNTEER)
    response = client.post(
        TERM, headers=ADMIN, json=term_body(end_time=(now() + timedelta(days=1)).isoformat())
    )
    assert response.status_code == 400 and response.json()["reason"] == "term_not_ended"
    backwards = term_body(
        start_time=now().isoformat(), end_time=(now() - timedelta(days=1)).isoformat()
    )
    assert client.post(TERM, headers=ADMIN, json=backwards).status_code == 400
    assert client.post(TERM, headers=LEADER, json=term_body()).status_code == 403
    assert client.get(TERM, headers=LEADER).status_code == 403


def test_owner_downloads_term_pdf_and_anyone_can_verify(client):
    attend(STUDENT_ID, VOLUNTEER)
    issued = client.post(TERM, headers=ADMIN, json=term_body()).json()["certificates"]
    client.post(
        "/api/v1/certificates/term/publish",
        headers=ADMIN,
        json={"certificate_uids": [c["certificate_uid"] for c in issued]},
    )
    [mine] = client.get("/api/v1/certificates/term/me", headers=STUDENT).json()
    uid = mine["certificate_uid"]

    pdf = client.get(f"/api/v1/certificates/{uid}/download", headers=STUDENT)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert client.get(f"/api/v1/certificates/{uid}/download", headers=STUDENT2).status_code == 404
    assert client.get("/api/v1/certificates/term/me", headers=STUDENT2).json() == []

    # public verification: no login, no contact details
    verified = client.get(f"/api/v1/certificates/verify/{uid.lower()}").json()
    assert verified["valid"] and verified["kind"] == "term"
    assert verified["student_name"] == f"Student {STUDENT_ID}"
    assert verified["volunteer_hours"] == 3 and verified["club_names"] == ["Computer Science Club"]
    assert "email" not in verified and "national_id" not in str(verified)

    listed = client.get(TERM, headers=ADMIN, params={"start_time": mine["period_start"]}).json()
    assert [c["certificate_uid"] for c in listed] == [uid]


def test_verify_attendance_certificates_and_unknown_ids(client):
    open_check_in(client)
    scan(client, "AAAA-AAAA-AAAA")
    publish_all()
    [mine] = client.get("/api/v1/certificates/me", headers=STUDENT).json()
    verified = client.get(f"/api/v1/certificates/verify/{mine['certificate_uid']}").json()
    assert verified["kind"] == "attendance" and verified["title"] == mine["event_title"]
    assert verified["college_name_ar"] == "كلية الحوسبة"
    unknown = client.get("/api/v1/certificates/verify/CEMF-2026-XXXX-YYYY")
    assert unknown.status_code == 404 and unknown.json()["reason"] == "certificate_not_found"


# ---------------------------------------------------------------- terms & export names


def test_terms_list_prepared_terms_for_the_report_picker(client):
    from urllib.parse import quote

    attend(STUDENT_ID, VOLUNTEER)
    attend(STUDENT2_ID, VOLUNTEER)
    assert client.get("/api/v1/volunteering/terms", headers=ADMIN).json() == []
    body = term_body()
    uids = [
        c["certificate_uid"]
        for c in client.post(TERM, headers=ADMIN, json=body).json()["certificates"]
    ]
    client.post(
        "/api/v1/certificates/term/publish", headers=ADMIN, json={"certificate_uids": uids[:1]}
    )
    response = client.get("/api/v1/volunteering/terms", headers=ADMIN)
    assert response.status_code == 200
    [term] = response.json()
    assert term["term_label"] == body["term_label"]
    assert term["certificates"] == 2 and term["published"] == 1
    assert client.get("/api/v1/volunteering/terms", headers=LEADER).status_code == 403

    # the export is named after the term (UTF-8 name, ASCII fallback) or its dates
    params = {"start_time": term["start_time"], "end_time": term["end_time"], "format": "xlsx"}
    named = client.get(
        "/api/v1/volunteering/export",
        headers=ADMIN,
        params={**params, "term_label": body["term_label"]},
    )
    disposition = named.headers["content-disposition"]
    assert (
        "filename*=UTF-8''" + quote(f"Volunteer hours - {body['term_label']} - All clubs.xlsx")
        in disposition
    )
    assert 'filename="Volunteer hours - 2026-2027 - All clubs.xlsx"' in disposition
    # the report's Term + Academic year selectors name the file the same way
    picked = client.get(
        "/api/v1/volunteering/export",
        headers=ADMIN,
        params={**params, "semester": "first", "academic_year": "26-27"},
    )
    assert picked.status_code == 200
    assert quote("Volunteer hours - الفصل الدراسي الأول 2026-2027 - All clubs.xlsx") in (
        picked.headers["content-disposition"]
    )
    for bad in (
        {"semester": "first"},
        {"academic_year": "2026-2027"},
        {"semester": "first", "academic_year": "2026-2028"},
    ):
        response = client.get(
            "/api/v1/volunteering/export", headers=ADMIN, params={**params, **bad}
        )
        assert response.status_code == 400, bad
    dated = client.get(
        "/api/v1/volunteering/export",
        headers=ADMIN,
        params={**params, "club_id": CLUB_ID, "format": "csv"},
    ).headers["content-disposition"]
    first = design.local_time(now() - timedelta(days=30)).date().isoformat()
    last = design.local_time(now() - timedelta(minutes=1)).date().isoformat()
    assert f'filename="Volunteer hours - {first} to {last} - Computer Science Club.csv"' in dated


# ---------------------------------------------------------------- term + academic year


def test_term_and_academic_year_build_a_consistent_label(client):
    from services.attendance_service.schemas.attendance import normalize_academic_year

    for given in ("2026-2027", "26-27", "2026/27", " 26 - 27 ", "27", "2027", "2026–2027"):
        assert normalize_academic_year(given) == "2026-2027", given
    attend(STUDENT_ID, VOLUNTEER)
    body = term_body()
    del body["term_label"]
    first = client.post(
        TERM, headers=ADMIN, json={**body, "semester": "first", "academic_year": "26-27"}
    )
    assert first.status_code == 200, first.text
    assert first.json()["certificates"][0]["term_label"] == "الفصل الدراسي الأول 2026-2027"
    # the same term again with the year written differently: same label, same certificate
    second = client.post(
        TERM, headers=ADMIN, json={**body, "semester": "second", "academic_year": "2026-2027"}
    ).json()
    assert second["created"] == 0 and second["updated"] == 1
    assert second["certificates"][0]["term_label"] == "الفصل الدراسي الثاني 2026-2027"
    [term] = client.get("/api/v1/volunteering/terms", headers=ADMIN).json()
    assert term["term_label"] == "الفصل الدراسي الثاني 2026-2027"


def test_term_selection_needs_both_parts_and_a_real_academic_year(client):
    body = term_body()
    del body["term_label"]
    for extra in (
        {},
        {"semester": "first"},
        {"academic_year": "2026-2027"},
        {"semester": "first", "academic_year": "2026-2028"},
        {"semester": "first", "academic_year": "next year"},
        {"semester": "third", "academic_year": "2026-2027"},
    ):
        response = client.post(TERM, headers=ADMIN, json={**body, **extra})
        assert response.status_code == 400, (extra, response.text)
