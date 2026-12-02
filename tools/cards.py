"""The result cards for our products (the shared card itself is core/result_card.py).

Each builder turns what a tool returns into a card: a grammar quiz set, a GPS tour,
a class set of marked writing. A new product adds one builder here.
"""

from core.result_card import card, item, question_preview, route_preview

TASK_ICONS = {"photo": "📷", "write": "✏️", "audio": "🎙️", "talk": "💬"}


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def quiz_set_card(quiz_set: dict, *, changed_question: dict | None = None) -> dict:
    """A quiz set: its first question (or the one just changed) as the class will see it."""
    quizzes = quiz_set.get("quizzes") or []
    questions = [q for quiz in quizzes for q in quiz["questions"]]
    shown = changed_question or (questions[0] if questions else None)
    preview = None
    if shown:
        where = next(((quiz["quiz"], i + 1) for quiz in quizzes for i, q in enumerate(quiz["questions"])
                      if q.get("id") == shown.get("id")), None)
        label = ("Changed: " if changed_question else "") + (
            f"Quiz {where[0]}, question {where[1]} · {shown['level']}" if where else shown["level"])
        preview = question_preview(label, shown["prompt"], shown["options"], shown["answer"], shown.get("why", ""))
    grammar = quiz_set.get("grammar") or {}
    return card(
        badge="Grammar quiz", emoji="❓", colour="purple",
        title=quiz_set["name"],
        subtitle=" · ".join(f"{level}: {text}" for level, text in grammar.items()),
        facts=[f"{len(quizzes)} quiz{'' if len(quizzes) == 1 else 'zes'}", _plural(len(questions), "question"),
               " + ".join(quiz_set.get("levels") or [])],
        preview=preview,
        items_title="Quizzes",
        items=[item(f"Quiz {quiz['quiz']}", _kinds(quiz["questions"]), _plural(len(quiz["questions"]), "question"))
               for quiz in quizzes],
        link=quiz_set["link"], link_label="Open and play",
    )


def _kinds(questions: list[dict]) -> str:
    names = {"choose": "choose the word", "right-wrong": "right or wrong", "find-mistake": "find the mistake"}
    seen = [names.get(q["kind"], q["kind"]) for q in questions]
    return ", ".join(dict.fromkeys(seen))


def tour_card(tour: dict) -> dict:
    """A GPS tour: its stops drawn as dots around the meeting point, and the list of stops."""
    stops = tour.get("stops") or []
    meeting = tour.get("meeting_point") or None
    tasks = sum(len(s.get("tasks") or []) for s in stops)
    return card(
        badge="GPS tour", emoji="🗺️", colour="green",
        title=tour["title"], subtitle=tour.get("description") or "",
        facts=[tour.get("level", ""), _plural(len(stops), "stop"), f"aim: {tour.get('aim')}", _plural(tasks, "task")],
        preview=route_preview(
            [{"lat": s["at"]["lat"], "lng": s["at"]["lng"], "label": s["name"]} for s in stops if s.get("at")],
            {"lat": meeting["lat"], "lng": meeting["lng"], "label": meeting.get("name", "")} if meeting else None,
        ),
        items_title="Stops",
        items=[item(s["name"], " ".join(TASK_ICONS.get(t["kind"], "•") for t in s.get("tasks") or []), s.get("area", ""))
               for s in stops],
        note="Places are approximate: walk the route once before the class goes.",
        link=tour["link"], link_label="Open the tour",
    )


def class_set_card(marked_set: dict) -> dict:
    """A class set of marked writing: each student with their level."""
    students = marked_set.get("students") or []
    corrections = sum(s.get("corrections") or 0 for s in students)
    return card(
        badge="Class writing", emoji="✍️", colour="blue",
        title=marked_set["title"],
        subtitle=" · ".join(x for x in (marked_set.get("class_name"), marked_set.get("task")) if x),
        facts=[_plural(len(students), "student"), _plural(corrections, "correction"), marked_set.get("level") or ""],
        items_title="Students",
        items=[item(s["student_name"], _short(s.get("summary") or ""), s.get("level") or "") for s in students],
        link=marked_set["link"], link_label="Open the class set",
    )


def _short(text: str, limit: int = 90) -> str:
    return text if len(text) <= limit else text[: limit - 1].rsplit(" ", 1)[0] + "…"
