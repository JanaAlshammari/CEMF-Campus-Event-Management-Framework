"""The About Us page: linked from the top navigation bar for everyone, with the platform's
description, vision and mission in both English and Arabic."""

import re
from html.parser import HTMLParser
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


class _LangText(HTMLParser):
    """Collects the text of every element marked lang="ar" / lang="en" (with its section)."""

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[str | None] = []
        self.text: dict[str, list[str]] = {"ar": [], "en": []}

    def handle_starttag(self, tag, attrs):
        if tag in {"meta", "link", "img", "br", "input", "source"}:
            return
        lang = dict(attrs).get("lang")
        self.stack.append(lang if lang in self.text else (self.stack[-1] if self.stack else None))

    def handle_endtag(self, tag):
        if self.stack and tag not in {"meta", "link", "img", "br", "input", "source"}:
            self.stack.pop()

    def handle_data(self, data):
        if self.stack and self.stack[-1] in self.text:
            self.text[self.stack[-1]].append(" ".join(data.split()))


def _page_text() -> dict[str, str]:
    parser = _LangText()
    parser.feed((FRONTEND / "pages" / "about.html").read_text(encoding="utf-8"))
    return {lang: " ".join(parts) for lang, parts in parser.text.items()}


def test_about_us_is_in_the_top_bar_for_everyone():
    auth = (FRONTEND / "js" / "auth.js").read_text(encoding="utf-8")
    header = re.search(r"function renderHeader\(\) \{(.*?)\n\}", auth, re.S).group(1)
    # the first item, before Clubs, set before the logged-in / visitor branches
    assert 'let nav = link("About Us", "/pages/about.html", "about");' in header
    assert header.index('let nav = link("About Us"') < header.index("if (user) {")
    assert header.count('link("Clubs", "/index.html", "clubs")') == 2
    assert 'nav = link("Clubs"' not in header  # neither branch replaces About Us


def test_about_page_is_bilingual():
    text = _page_text()
    for heading in ("عن المنصة", "الرؤية", "الرسالة"):
        assert heading in text["ar"]
    assert "تُعد المنصة مساحة رقمية متكاملة" in text["ar"]
    assert "أن نكون المنصة الرقمية المرجعية الأولى" in text["ar"]
    assert "تمكين الأندية الطلابية من إدارة أنشطتها" in text["ar"]
    assert "An integrated digital hub designed to connect university students" in text["en"]
    assert "To be the leading central digital platform for university campus life" in text["en"]
    assert "To empower student clubs to manage their activities and events" in text["en"]
    page = (FRONTEND / "pages" / "about.html").read_text(encoding="utf-8")
    assert 'id="vision"' in page and 'id="mission"' in page  # the footer links here
    assert 'lang="ar" dir="rtl"' in page
