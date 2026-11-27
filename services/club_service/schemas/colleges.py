"""College schemas (the Clubs page tabs)."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

CollegeName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=150)]
ShortName = Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)]
ArabicName = Annotated[str, StringConstraints(strip_whitespace=True, max_length=150)]
SortOrder = Annotated[int, Field(ge=0, le=1000)]


class CollegeCreate(BaseModel):
    """Admin adds a college."""

    name: CollegeName = Field(examples=["College of Computer Science and Information Technology"])
    short_name: ShortName = Field(default="", examples=["Computer Science"])
    name_ar: ArabicName = Field(default="", examples=["كلية علوم الحاسب وتقنية المعلومات"])
    sort_order: SortOrder = 0


class CollegeUpdate(BaseModel):
    """Admin edits a college; only provided fields change."""

    name: CollegeName | None = None
    short_name: ShortName | None = None
    name_ar: ArabicName | None = None
    sort_order: SortOrder | None = None


class CollegeOut(BaseModel):
    """A college with the number of active clubs in it (for the tab labels)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    short_name: str
    name_ar: str
    sort_order: int
    club_count: int = 0
