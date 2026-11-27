"""Tests for the club application form: questions, profile prefill, answers and review."""

from services.club_service.application_questions import APPLICATION_QUESTIONS
from services.club_service.models import ClubRole, College, GlobalRole, MembershipStatus
from services.club_service.tests.conftest import auth

ANSWERS = {q.key: f"Answer to {q.key}" for q in APPLICATION_QUESTIONS}


def _form(client, user, club_id):
    return client.get(f"/api/v1/clubs/{club_id}/application-form", headers=auth(user))


def _apply(client, user, club_id, body):
    return client.post(f"/api/v1/clubs/{club_id}/applications", headers=auth(user), json=body)


def _college(session, name="College of Engineering", name_ar="كلية الهندسة"):
    college = College(name=name, short_name=name.split()[-1], name_ar=name_ar)
    session.add(college)
    session.commit()
    return college


def _student_with_profile(make_user, session, college):
    student = make_user(full_name="Noura")
    student.university_id = "2210001234"
    student.major = "Software Engineering"
    student.college_id = college.id
    student.department = "Computer Engineering"
    session.commit()
    return student


# ---------------------------------------------------------------- form


def test_form_has_four_bilingual_questions_and_profile_prefill(
    client, make_user, make_club, session
):
    college = _college(session)
    student = _student_with_profile(make_user, session, college)
    club = make_club(name="Robotics Club")

    response = _form(client, student, club.id)
    assert response.status_code == 200
    form = response.json()
    assert form["club_name"] == "Robotics Club"
    assert len(form["questions"]) == 4
    assert all(q["en"] and q["ar"] for q in form["questions"])
    assert [q["required"] for q in form["questions"]] == [True, True, True, False]
    assert form["questions"][0] == {
        "key": "why_this_club",
        "en": "Why did you choose this club?",
        "ar": "لماذا اخترت هذا النادي؟",
        "required": True,
        "max_length": 1000,
    }
    assert form["applicant"] == {
        "full_name": "Noura",
        "email": student.email,
        "university_id": "2210001234",
        "major": "Software Engineering",
        "college_id": college.id,
        "department": "Computer Engineering",
    }
    assert form["can_apply"] is True
    assert form["blocked_reason"] is None


def test_form_says_why_student_cannot_apply(client, make_user, make_club, add_member):
    pending, member, admin = make_user(), make_user(), make_user(role=GlobalRole.ADMIN)
    club = make_club()
    add_member(pending, club, status=MembershipStatus.PENDING)
    add_member(member, club)
    assert _form(client, pending, club.id).json()["blocked_reason"] == "pending"
    assert _form(client, member, club.id).json()["blocked_reason"] == "member"
    assert _form(client, admin, club.id).json()["blocked_reason"] == "not_student"


def test_form_of_inactive_club_is_hidden_from_students(client, make_user, make_club):
    club = make_club(is_active=False)
    assert _form(client, make_user(), club.id).status_code == 404
    admin = make_user(role=GlobalRole.ADMIN)
    assert _form(client, admin, club.id).json()["blocked_reason"] == "not_student"


# ---------------------------------------------------------------- applying


def test_application_stores_answers_with_questions_and_profile_details(
    client, make_user, make_club, add_member, session
):
    college = _college(session)
    student = _student_with_profile(make_user, session, college)
    president = make_user()
    club = make_club()
    add_member(president, club, ClubRole.PRESIDENT)
    answers = {**ANSWERS, "why_this_club": "أحب الروبوتات وأرغب في المشاركة"}

    response = _apply(client, student, club.id, {"answers": answers})
    assert response.status_code == 201, response.text

    reviewed = client.get(f"/api/v1/clubs/{club.id}/applications", headers=auth(president)).json()
    [application] = reviewed
    assert [a["key"] for a in application["answers"]] == [q.key for q in APPLICATION_QUESTIONS]
    first = application["answers"][0]
    assert first["answer"] == "أحب الروبوتات وأرغب في المشاركة"
    assert first["question_en"] == APPLICATION_QUESTIONS[0].en
    assert first["question_ar"] == APPLICATION_QUESTIONS[0].ar
    assert application["applicant_details"] == {
        "university_id": "2210001234",
        "major": "Software Engineering",
        "college_id": college.id,
        "college_name": "College of Engineering",
        "college_name_ar": "كلية الهندسة",
        "department": "Computer Engineering",
    }


def test_every_question_must_be_answered(client, make_user, make_club):
    student, club = make_user(), make_club()
    answers = {**ANSWERS, "contribution": "   "}
    response = _apply(client, student, club.id, {"answers": answers, "major": "Law"})
    assert response.status_code == 400
    assert response.json()["reason"] == "answers_required"

    del answers["contribution"]
    response = _apply(client, student, club.id, {"answers": answers, "major": "Law"})
    assert response.status_code == 400


def test_optional_question_can_be_left_out(client, make_user, make_club):
    student, club = make_user(), make_club()
    answers = {k: v for k, v in ANSWERS.items() if k != "about_you"}
    response = _apply(client, student, club.id, {"answers": answers, "major": "Law"})
    assert response.status_code == 201, response.text
    assert [a["key"] for a in response.json()["answers"]] == [
        "why_this_club",
        "contribution",
        "event_idea",
    ]

    other = make_club()
    blank = {**answers, "about_you": "  "}
    response = _apply(client, student, other.id, {"answers": blank, "major": "Law"})
    assert response.status_code == 201
    assert len(response.json()["answers"]) == 3


def test_unknown_question_is_rejected(client, make_user, make_club):
    student, club = make_user(), make_club()
    body = {"answers": {**ANSWERS, "favourite_colour": "purple"}, "major": "Law"}
    response = _apply(client, student, club.id, body)
    assert response.status_code == 400
    assert response.json()["reason"] == "unknown_question"


def test_too_long_answer_is_rejected(client, make_user, make_club):
    student, club = make_user(), make_club()
    body = {"answers": {**ANSWERS, "why_this_club": "x" * 1001}, "major": "Law"}
    assert _apply(client, student, club.id, body).status_code == 400


def test_major_is_required_from_profile_or_form(client, make_user, make_club):
    student, club = make_user(), make_club()  # empty profile
    response = _apply(client, student, club.id, {"answers": ANSWERS})
    assert response.status_code == 400
    assert response.json()["reason"] == "major_required"
    assert _apply(client, student, club.id, {"answers": ANSWERS, "major": "Law"}).status_code == 201


def test_form_corrections_are_saved_to_profile_only_when_asked(
    client, make_user, make_club, session
):
    college = _college(session)
    other = _college(session, "College of Business", "كلية إدارة الأعمال")
    student = _student_with_profile(make_user, session, college)
    first, second = make_club(), make_club()

    body = {"answers": ANSWERS, "major": "Finance", "college_id": other.id}
    created = _apply(client, student, first.id, body).json()
    assert created["applicant_details"]["major"] == "Finance"
    assert created["applicant_details"]["college_name"] == "College of Business"
    session.refresh(student)
    assert student.major == "Software Engineering"  # profile unchanged

    body = {**body, "department": "Accounting", "save_to_profile": True}
    assert _apply(client, student, second.id, body).status_code == 201
    session.refresh(student)
    assert (student.major, student.college_id, student.department) == (
        "Finance",
        other.id,
        "Accounting",
    )


def test_unknown_college_is_rejected(client, make_user, make_club):
    student, club = make_user(), make_club()
    body = {"answers": ANSWERS, "major": "Law", "college_id": 999999}
    response = _apply(client, student, club.id, body)
    assert response.status_code == 400
    assert response.json()["reason"] == "unknown_college"


def test_applicant_sees_answers_in_own_applications(client, make_user, make_club):
    student, club = make_user(), make_club()
    _apply(client, student, club.id, {"answers": ANSWERS, "major": "Law"})
    [mine] = client.get("/api/v1/memberships/me", headers=auth(student)).json()
    assert {a["key"]: a["answer"] for a in mine["answers"]} == ANSWERS
    assert mine["decided_by"] is None


def test_access_reports_who_can_review(client, make_user, make_club, add_member):
    leader, member = make_user(), make_user()
    club = make_club()
    add_member(leader, club, ClubRole.COMMITTEE_LEADER)
    add_member(member, club)
    url = f"/api/v1/clubs/{club.id}/access"
    assert client.get(url, headers=auth(leader)).json()["can_review_applications"] is True
    assert client.get(url, headers=auth(member)).json()["can_review_applications"] is False
