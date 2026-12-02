"""Marking writing (Tikmark): the teacher's own assistant marks typed essays and saves
them as a CLASS SET, exactly where the app keeps writing marked from a scan
(/class-sets). The teacher then sees each student's feedback, corrections and levels,
and the scores go into the student's history, as with any class set.

Tables: class_sets and class_set_pages (supabase/schema.sql). The feedback is saved in
the same shape the app's own marker returns (FeedbackSchema in
supabase/functions/assess-writing/assess.ts), so the app shows it without changes.

The marking itself is done by the teacher's assistant (on the teacher's own plan), so
it costs nothing here. For now: General English classes only (IELTS comes later).
"""

from contextlib import suppress
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from core.config import APP_URL
from core.errors import BadInput
from core.supabase import UserDb

# ===========================================================================
# Settings
# ===========================================================================

#: Most essays saved in one call (a class).
MAX_ESSAYS_PER_CALL = 30
#: Longest essay, in characters (about 1,500 words).
MAX_ESSAY_LENGTH = 10_000
#: Most corrections per essay (the app's MAX_TEACHER_CORRECTIONS).
MAX_CORRECTIONS = 30

# ===========================================================================

MARKING_GUIDE = (Path(__file__).parent / "marking_guide.md").read_text(encoding="utf-8")

Level = Literal["A1", "A2", "B1", "B2", "C1", "C2"]
CefrLevel = Literal["Pre-A1", "A1", "A2", "B1", "B2", "C1", "C2"]
AreaLevel = Literal["Pre-A1", "A1", "A1+", "A2", "A2+", "B1", "B1+", "B2", "B2+", "C1", "C2"]
AREAS = ("Content", "Organisation", "Grammar", "Vocabulary")


class Correction(BaseModel):
    original: str = Field(min_length=1, max_length=200, description="Copied exactly from the student's text.")
    corrected: str = Field(max_length=200)
    explanation: str = Field(min_length=1, max_length=300)
    type: Literal["grammar", "vocabulary", "spelling", "punctuation", "word order", "style"]


class Criterion(BaseModel):
    criterion: Literal["Content", "Organisation", "Grammar", "Vocabulary"]
    level: AreaLevel
    comment: str = Field(min_length=1, max_length=600)


class FocusGrammar(BaseModel):
    used_well: list[str]
    to_improve: list[str]
    comment: str


class Paragraphing(BaseModel):
    comment: str
    new_paragraph_before: list[str] = Field(description="The first 3-6 words of each sentence that should start a paragraph.")


class Feedback(BaseModel):
    """The same fields as the app's own marker (see get_marking_guide)."""

    cefr_level: CefrLevel
    confidence: Literal["low", "medium", "high"]
    level_explanation: str = Field(max_length=600)
    summary: str = Field(max_length=1000)
    strengths: list[str] = Field(min_length=1, max_length=5)
    criteria: list[Criterion] = Field(min_length=4, max_length=4,
                                      description="Exactly Content, Organisation, Grammar, Vocabulary, in that order.")
    corrections: list[Correction] = Field(max_length=MAX_CORRECTIONS)
    focus_grammar: FocusGrammar | None = None
    paragraphing: Paragraphing
    next_steps: list[str] = Field(min_length=1, max_length=5)

    @model_validator(mode="after")
    def four_areas_in_order(self) -> "Feedback":
        if tuple(c.criterion for c in self.criteria) != AREAS:
            raise ValueError("criteria must be Content, Organisation, Grammar, Vocabulary, in that order")
        return self


class MarkedEssay(BaseModel):
    student_name: str = Field(min_length=1, max_length=80, description='e.g. "Sofia Rossi"')
    text: str = Field(min_length=1, max_length=MAX_ESSAY_LENGTH, description="The student's writing, exactly as written.")
    feedback: Feedback


class NewMarkedSet(BaseModel):
    class_id: str = Field(description="One of the teacher's classes (see list_classes).")
    title: str = Field(min_length=1, max_length=80, description='e.g. "Email to a friend, 30 Nov"')
    level: Level = Field(description="The level the class studies at (comments are written for it).")
    task: str = Field(default="", max_length=600, description="What the students were asked to write.")
    grammar_focus: str = Field(default="", max_length=200)
    essays: list[MarkedEssay] = Field(min_length=1, max_length=MAX_ESSAYS_PER_CALL)


def _plain(text: str) -> str:
    """Curly quotes count as straight ones (as in the app's matching)."""
    return text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')


def check_essay(essay: MarkedEssay) -> MarkedEssay:
    """Every correction must point at real words in the text, or the app can't underline it."""
    text = _plain(essay.text)
    missing = [c.original for c in essay.feedback.corrections if _plain(c.original) not in text]
    if missing:
        quoted = "; ".join(f'"{m}"' for m in missing[:5])
        raise BadInput(f"{essay.student_name}: these corrections aren't copied exactly from the text: {quoted}. "
                       "Copy the 'original' character for character.")
    # A paragraph start that isn't found is just left out.
    para = essay.feedback.paragraphing
    para.new_paragraph_before = [p for p in para.new_paragraph_before if _plain(p) in text]
    return essay


def student_key(name: str) -> str:
    """Same as studentKey in src/lib/class-sets.ts: the key for a student's progress."""
    return " ".join(name.split()).lower()


def class_set_link(set_id: str) -> str:
    """The class set's page in the app (each student's feedback, corrections and levels)."""
    return f"{APP_URL}/class-sets/{set_id}"


async def list_class_sets(db: UserDb, class_id: str | None = None) -> list[dict]:
    filters = {"class_id": f"eq.{class_id}"} if class_id else {}
    rows = await db.select("class_sets", "id,title,class_id,class_name,course,level,task,page_count,created_at",
                           filters, order="created_at.desc")
    for row in rows:
        row["link"] = class_set_link(row["id"])
    return rows


async def get_class_set(db: UserDb, set_id: str) -> dict:
    marked_set = await db.select_one("class_sets", "id,title,class_id,class_name,course,level,task,grammar_focus,created_at",
                                     {"id": f"eq.{set_id}"}, "class set")
    pages = await db.select("class_set_pages", "page_number,student_name,status,cefr_level,band,area_levels,feedback,continues_page",
                            {"set_id": f"eq.{set_id}"}, order="page_number.asc")
    marked_set["students"] = [
        {
            "student_name": p["student_name"],
            "status": p["status"],
            "level": p.get("cefr_level") or p.get("band"),
            "area_levels": p["area_levels"],
            "summary": (p["feedback"] or {}).get("summary"),
            "corrections": len((p["feedback"] or {}).get("corrections") or []),
        }
        for p in pages if p.get("continues_page") is None
    ]
    marked_set["link"] = class_set_link(set_id)
    return marked_set


async def create_marked_set(db: UserDb, new: NewMarkedSet) -> dict:
    essays = [check_essay(e) for e in new.essays]
    the_class = await _general_english_class(db, new.class_id)
    [marked_set] = await db.insert("class_sets", {
        "class_id": new.class_id, "course": "general", "title": new.title.strip(),
        "class_name": the_class["name"], "level": new.level, "task": new.task.strip(),
        "grammar_focus": new.grammar_focus.strip(), "file_name": "", "page_count": len(essays),
    })
    try:
        await _save_pages(db, marked_set, the_class, essays, first_page=1)
    except Exception:
        with suppress(Exception):  # no half-made sets
            await db.delete("class_sets", {"id": f"eq.{marked_set['id']}"}, "class set")
        raise
    return await get_class_set(db, marked_set["id"])


async def add_marked_essays(db: UserDb, set_id: str, essays: list[MarkedEssay]) -> dict:
    if not essays or len(essays) > MAX_ESSAYS_PER_CALL:
        raise BadInput(f"Add 1-{MAX_ESSAYS_PER_CALL} essays at a time.")
    essays = [check_essay(e) for e in essays]
    marked_set = await db.select_one("class_sets", "id,class_id,class_name,course,task,grammar_focus,page_count",
                                     {"id": f"eq.{set_id}"}, "class set")
    if marked_set["course"] != "general" or not marked_set["class_id"]:
        raise BadInput("Essays can only be added to a General English class set that belongs to a class.")
    the_class = await _general_english_class(db, marked_set["class_id"])
    pages = await db.select("class_set_pages", "page_number", {"set_id": f"eq.{set_id}"})
    first = max((p["page_number"] for p in pages), default=0) + 1
    await _save_pages(db, marked_set, the_class, essays, first_page=first)
    await db.update("class_sets", {"id": f"eq.{set_id}"}, {"page_count": first - 1 + len(essays)}, "class set")
    return await get_class_set(db, set_id)


async def _general_english_class(db: UserDb, class_id: str) -> dict:
    the_class = await db.select_one("classes", "id,name,course", {"id": f"eq.{class_id}"}, "class")
    if the_class.get("course") == "ielts":
        raise BadInput("This is an IELTS class. Saving IELTS marking from an assistant isn't ready yet.")
    return the_class


async def _save_pages(db: UserDb, marked_set: dict, the_class: dict, essays: list[MarkedEssay], first_page: int) -> None:
    # Link each essay to the student in the class list when the name matches exactly.
    students = await db.select("class_students", "id,student_key", {"class_id": f"eq.{the_class['id']}"})
    by_key = {s["student_key"]: s["id"] for s in students}
    today = date.today().isoformat()
    rows = []
    for n, essay in enumerate(essays, start=first_page):
        name = " ".join(essay.student_name.split())
        feedback = essay.feedback.model_dump()
        rows.append({
            "set_id": marked_set["id"],
            "page_number": n,
            "student_name": name,
            "student_key": student_key(name),
            "student_id": by_key.get(student_key(name)),
            "photo_path": "",
            "status": "done",
            "transcript": essay.text.strip(),
            # Looks like a sheet with a name on it, so the app treats it as a first page.
            "sheet": {
                "student_name": name, "class_name": the_class["name"], "sheet_date": today,
                "task": marked_set.get("task", ""), "grammar_focus": marked_set.get("grammar_focus", ""),
                "guessed_words": [], "legibility": "typed", "note": "Typed in and marked by your AI assistant.",
            },
            "feedback": feedback,
            "cefr_level": feedback["cefr_level"],
            "area_levels": {c["criterion"]: c["level"] for c in feedback["criteria"]},
            "reading_checked": True,
        })
    await db.insert("class_set_pages", rows)
