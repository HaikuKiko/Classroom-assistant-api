"""Grammar quizzes: read, make and change a teacher's quiz sets.

A quiz SET is one week (e.g. "Week of 30 Nov") and holds several QUIZZES (1, 2, 3 ...),
each a list of QUESTIONS. The app plays them live (/quiz on the dashboard). The tables
are quiz_sets and quiz_questions (supabase/schema.sql).

The question rules below match the quiz maker (supabase/functions/make-quiz/index.ts)
and docs/grammar-quiz-writing-rules.md, so a quiz made by an assistant plays exactly like
one made in the app.
"""

from contextlib import suppress
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from core.config import APP_URL
from core.errors import BadInput
from core.supabase import UserDb

# ===========================================================================
# Settings
# ===========================================================================

#: Most quizzes in one set (the database allows 1-10).
MAX_QUIZZES_PER_SET = 10
#: Most questions added in one call.
MAX_QUESTIONS_PER_CALL = 60
#: Most questions in one quiz.
MAX_QUESTIONS_PER_QUIZ = 20
#: Longest question and option (same as the quiz maker asks Claude for).
MAX_PROMPT_LENGTH = 300
MAX_OPTION_LENGTH = 60
MAX_WHY_LENGTH = 300
#: Longest grammar description per level (must match MAX_GRAMMAR_LENGTH in the app).
MAX_GRAMMAR_LENGTH = 4000

# ===========================================================================

Level = Literal["A1", "A2", "B1", "B2", "C1", "C2"]
Kind = Literal["choose", "right-wrong", "find-mistake"]

KIND_HELP = (
    '"choose": a sentence with a gap ( ___ ) and 3-4 options, one right. '
    '"right-wrong": one sentence in double quotes, options exactly ["Right", "Wrong"]. '
    '"find-mistake": a sentence with one mistake; options are 3-4 short parts copied from the '
    "sentence in order, and the answer is the wrong part."
)


class QuestionIn(BaseModel):
    """One question, as the teacher (or their assistant) writes it."""

    level: Level = Field(description="The CEFR level this question is for.")
    kind: Kind = Field(description=KIND_HELP)
    prompt: str = Field(min_length=1, max_length=MAX_PROMPT_LENGTH, description="The sentence or question.")
    options: list[str] = Field(min_length=2, max_length=4, description="2 to 4 answers to choose from.")
    answer: int = Field(ge=0, le=3, description="Which option is right (0 = the first).")
    why: str = Field(default="", max_length=MAX_WHY_LENGTH,
                     description="One short sentence in easy English explaining the answer.")

    @model_validator(mode="after")
    def check_shape(self) -> "QuestionIn":
        if self.answer >= len(self.options):
            raise ValueError(f"answer is {self.answer} but there are only {len(self.options)} options")
        if any(not o.strip() or len(o) > MAX_OPTION_LENGTH for o in self.options):
            raise ValueError(f"every option needs 1-{MAX_OPTION_LENGTH} characters")
        if len({o.strip().lower() for o in self.options}) != len(self.options):
            raise ValueError("two options are the same")
        if self.kind == "right-wrong" and self.options != ["Right", "Wrong"]:
            raise ValueError('a "right-wrong" question has the options ["Right", "Wrong"]')
        if self.kind == "choose" and "___" not in self.prompt:
            raise ValueError('a "choose" question needs a gap written as ___ in the prompt')
        if self.kind == "find-mistake" and any(o not in self.prompt for o in self.options):
            raise ValueError('in a "find-mistake" question every option must be copied exactly from the prompt')
        return self


class QuestionChange(BaseModel):
    """Only the parts to change; the rest stays as it is."""

    level: Level | None = None
    kind: Kind | None = None
    prompt: str | None = Field(default=None, max_length=MAX_PROMPT_LENGTH)
    options: list[str] | None = Field(default=None, min_length=2, max_length=4)
    answer: int | None = Field(default=None, ge=0, le=3)
    why: str | None = Field(default=None, max_length=MAX_WHY_LENGTH)


class NewQuizSet(BaseModel):
    name: str = Field(min_length=1, max_length=80, description='e.g. "Week of 30 Nov"')
    grammar: dict[Level, str] = Field(
        min_length=1,
        description='The grammar for each level, e.g. {"A1": "present simple", "A2": "past simple vs past continuous"}.',
    )
    quizzes: list[list[QuestionIn]] = Field(
        min_length=1, max_length=MAX_QUIZZES_PER_SET,
        description="The quizzes in order; each is a list of questions (8-12 is usual).",
    )
    class_id: str | None = Field(default=None, description="Optional: one of the teacher's classes (see list_classes).")

    @model_validator(mode="after")
    def check_sizes(self) -> "NewQuizSet":
        if any(len(text) > MAX_GRAMMAR_LENGTH for text in self.grammar.values()):
            raise ValueError(f"keep each level's grammar under {MAX_GRAMMAR_LENGTH} characters")
        if any(not quiz or len(quiz) > MAX_QUESTIONS_PER_QUIZ for quiz in self.quizzes):
            raise ValueError(f"each quiz needs 1-{MAX_QUESTIONS_PER_QUIZ} questions")
        if sum(len(q) for q in self.quizzes) > MAX_QUESTIONS_PER_CALL:
            raise ValueError(f"at most {MAX_QUESTIONS_PER_CALL} questions at once")
        return self


QUESTION_COLUMNS = "id,quiz,position,level,kind,prompt,options,answer,why"
SET_COLUMNS = "id,name,levels,grammar,quiz_count,class_id,created_at"


def quiz_set_link(set_id: str) -> str:
    """The page in the app where the teacher checks and plays this quiz set."""
    return f"{APP_URL}/quiz/{set_id}"


async def list_quiz_sets(db: UserDb, class_id: str | None = None) -> list[dict]:
    filters = {"class_id": f"eq.{class_id}"} if class_id else {}
    # quiz_questions(count) asks PostgREST to add how many questions each set has.
    rows = await db.select("quiz_sets", f"{SET_COLUMNS},quiz_questions(count)", filters, order="created_at.desc")
    for row in rows:
        row["question_count"] = (row.pop("quiz_questions") or [{"count": 0}])[0]["count"]
        row.pop("grammar", None)
        row["link"] = quiz_set_link(row["id"])
    return rows


async def get_quiz_set(db: UserDb, set_id: str) -> dict:
    quiz_set = await db.select_one("quiz_sets", SET_COLUMNS, {"id": f"eq.{set_id}"}, "quiz set")
    questions = await db.select("quiz_questions", QUESTION_COLUMNS, {"set_id": f"eq.{set_id}"},
                                order="quiz.asc,position.asc")
    quiz_set["quizzes"] = [
        {"quiz": n, "questions": [q for q in questions if q["quiz"] == n]}
        for n in range(1, quiz_set["quiz_count"] + 1)
    ]
    quiz_set["link"] = quiz_set_link(set_id)
    return quiz_set


async def create_quiz_set(db: UserDb, new: NewQuizSet) -> dict:
    levels = sorted(new.grammar)
    _check_levels(new.quizzes, levels)
    [quiz_set] = await db.insert("quiz_sets", {
        "name": new.name.strip(),
        "levels": levels,
        "grammar": new.grammar,
        "quiz_count": len(new.quizzes),
        "class_id": new.class_id,
    })
    rows = [
        _question_row(quiz_set["id"], quiz_number, position, question)
        for quiz_number, quiz in enumerate(new.quizzes, start=1)
        for position, question in enumerate(quiz, start=1)
    ]
    try:
        await db.insert("quiz_questions", rows)
    except Exception:
        # No half-made sets: remove the empty set again, then report the problem.
        with suppress(Exception):
            await db.delete("quiz_sets", {"id": f"eq.{quiz_set['id']}"}, "quiz set")
        raise
    return await get_quiz_set(db, quiz_set["id"])


async def add_questions(db: UserDb, set_id: str, quiz: int, questions: list[QuestionIn]) -> dict:
    """Add questions to the end of a quiz. quiz = quiz_count + 1 starts a new quiz."""
    if not questions or len(questions) > MAX_QUESTIONS_PER_CALL:
        raise BadInput(f"Add 1-{MAX_QUESTIONS_PER_CALL} questions at a time.")
    quiz_set = await db.select_one("quiz_sets", "id,levels,quiz_count", {"id": f"eq.{set_id}"}, "quiz set")
    if not 1 <= quiz <= min(quiz_set["quiz_count"] + 1, MAX_QUIZZES_PER_SET):
        raise BadInput(f"This set has {quiz_set['quiz_count']} quizzes: use a quiz number from 1 to "
                       f"{min(quiz_set['quiz_count'] + 1, MAX_QUIZZES_PER_SET)}.")
    _check_levels([questions], quiz_set["levels"])
    existing = await db.select("quiz_questions", "position", {"set_id": f"eq.{set_id}", "quiz": f"eq.{quiz}"})
    if len(existing) + len(questions) > MAX_QUESTIONS_PER_QUIZ:
        raise BadInput(f"A quiz can have at most {MAX_QUESTIONS_PER_QUIZ} questions.")
    start = max((row["position"] for row in existing), default=0) + 1
    await db.insert("quiz_questions", [
        _question_row(set_id, quiz, start + i, q) for i, q in enumerate(questions)
    ])
    if quiz > quiz_set["quiz_count"]:
        await db.update("quiz_sets", {"id": f"eq.{set_id}"}, {"quiz_count": quiz}, "quiz set")
    return await get_quiz_set(db, set_id)


async def change_question(db: UserDb, question_id: str, change: QuestionChange) -> dict:
    current = await db.select_one("quiz_questions", f"{QUESTION_COLUMNS},set_id", {"id": f"eq.{question_id}"},
                                  "question")
    merged = {**{k: current[k] for k in ("level", "kind", "prompt", "options", "answer", "why")},
              **change.model_dump(exclude_none=True)}
    try:
        checked = QuestionIn(**merged)  # the whole question must still make sense
    except ValueError as error:
        raise BadInput(f"That change would break the question: {error}") from error
    changed = await db.update("quiz_questions", {"id": f"eq.{question_id}"},
                              checked.model_dump(), "question")
    changed["set_id"] = current["set_id"]
    changed["link"] = quiz_set_link(current["set_id"])
    return changed


async def remove_question(db: UserDb, question_id: str) -> None:
    await db.delete("quiz_questions", {"id": f"eq.{question_id}"}, "question")


async def delete_quiz_set(db: UserDb, set_id: str) -> None:
    # Its questions go too (the database removes them "on delete cascade").
    await db.delete("quiz_sets", {"id": f"eq.{set_id}"}, "quiz set")


def _question_row(set_id: str, quiz: int, position: int, q: QuestionIn) -> dict:
    return {"set_id": set_id, "quiz": quiz, "position": position, **q.model_dump()}


def _check_levels(quizzes: list[list[QuestionIn]], levels: list[str]) -> None:
    wrong = sorted({q.level for quiz in quizzes for q in quiz} - set(levels))
    if wrong:
        raise BadInput(f"Some questions are for {', '.join(wrong)}, but this set only has {', '.join(levels)}.")
