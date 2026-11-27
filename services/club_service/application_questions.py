"""The club application form questions (English and Arabic), the same for every club.

Change the wording here. Every new application stores the question text together with
the answer, so older applications keep showing the questions they were asked. To add or
remove a question, change the list: the API, the form page and the review page all
follow it. `key` must stay unique and must not change once applications use it.
"""

from dataclasses import dataclass

ANSWER_MAX_LENGTH = 1000


@dataclass(frozen=True)
class ApplicationQuestion:
    """One question of the club application form."""

    key: str
    en: str
    ar: str
    required: bool = True
    max_length: int = ANSWER_MAX_LENGTH


APPLICATION_QUESTIONS: tuple[ApplicationQuestion, ...] = (
    ApplicationQuestion(
        key="why_this_club",
        en="Why did you choose this club?",
        ar="لماذا اخترت هذا النادي؟",
    ),
    ApplicationQuestion(
        key="contribution",
        en="What will you add to the club?",
        ar="ماذا ستضيف للنادي؟",
    ),
    ApplicationQuestion(
        key="event_idea",
        en="Suggest an event idea the club could organize.",
        ar="فكرة فعالية ممكن يسويها النادي",
    ),
    ApplicationQuestion(
        key="about_you",
        en="Additional info about yourself (Optional)",
        ar="معلومات إضافية عن نفسك (اختياري)",
        required=False,
    ),
)
