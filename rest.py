"""The plain web API (REST), built with FastAPI.

FastAPI in three ideas:
1. A ROUTE is a Python function with a decorator saying which address and method it
   answers, e.g. `@router.get("/quiz-sets")`.
2. Type hints are the contract: FastAPI reads them to check the incoming JSON (using
   the Pydantic models in tools/), to turn the answer into JSON, and to write the
   interactive docs at /docs automatically.
3. `Depends(...)` runs shared code before a route, here "who is signed in, and are they
   within their limits?", so no route can forget it.

Every route here calls the same functions in tools/ as the MCP tools do.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from core.access import signed_in_teacher
from core.auth import Teacher
from tools import classes, quizzes, tours, writing

# auto_error=False: we give our own friendly "please sign in" message instead.
bearer = HTTPBearer(auto_error=False, description="A Supabase sign-in token for a teacher.")
Token = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


async def reader(credentials: Token) -> Teacher:
    """For routes that only read."""
    return await signed_in_teacher(credentials.credentials if credentials else None, is_change=False)


async def changer(credentials: Token) -> Teacher:
    """For routes that add, change or remove (these count towards the daily limit)."""
    return await signed_in_teacher(credentials.credentials if credentials else None, is_change=True)


Reader = Annotated[Teacher, Depends(reader)]
Changer = Annotated[Teacher, Depends(changer)]

router = APIRouter(prefix="/api/v1")


# ---- You and your classes --------------------------------------------------

@router.get("/me", tags=["account"], summary="Who am I signed in as?")
async def me(teacher: Reader) -> dict:
    return classes.about_me(teacher)


@router.get("/classes", tags=["account"], summary="My classes")
async def my_classes(teacher: Reader) -> list[dict]:
    return await classes.list_classes(teacher.db())


# ---- Grammar quizzes ---------------------------------------------------------

@router.get("/quiz-sets", tags=["quizzes"], summary="My quiz sets (newest first)")
async def list_quiz_sets(teacher: Reader, class_id: str | None = None) -> list[dict]:
    return await quizzes.list_quiz_sets(teacher.db(), class_id)


@router.get("/quiz-sets/{set_id}", tags=["quizzes"], summary="One quiz set with all its questions")
async def get_quiz_set(set_id: str, teacher: Reader) -> dict:
    return await quizzes.get_quiz_set(teacher.db(), set_id)


@router.post("/quiz-sets", tags=["quizzes"], status_code=201, summary="Make a quiz set from my own questions")
async def create_quiz_set(new: quizzes.NewQuizSet, teacher: Changer) -> dict:
    return await quizzes.create_quiz_set(teacher.db(), new)


@router.post("/quiz-sets/{set_id}/quizzes/{quiz}/questions", tags=["quizzes"],
             summary="Add questions to a quiz (quiz = number of quizzes + 1 starts a new one)")
async def add_questions(set_id: str, quiz: int, questions: list[quizzes.QuestionIn], teacher: Changer) -> dict:
    return await quizzes.add_questions(teacher.db(), set_id, quiz, questions)


@router.patch("/questions/{question_id}", tags=["quizzes"], summary="Change a question")
async def change_question(question_id: str, change: quizzes.QuestionChange, teacher: Changer) -> dict:
    return await quizzes.change_question(teacher.db(), question_id, change)


@router.delete("/questions/{question_id}", tags=["quizzes"], status_code=204, summary="Remove a question")
async def remove_question(question_id: str, teacher: Changer) -> Response:
    await quizzes.remove_question(teacher.db(), question_id)
    return Response(status_code=204)


@router.delete("/quiz-sets/{set_id}", tags=["quizzes"], status_code=204, summary="Delete a quiz set")
async def delete_quiz_set(set_id: str, teacher: Changer) -> Response:
    await quizzes.delete_quiz_set(teacher.db(), set_id)
    return Response(status_code=204)


# ---- GPS tours ----------------------------------------------------------------

@router.get("/tours", tags=["tours"], summary="My tours (newest first)")
async def list_tours(teacher: Reader) -> list[dict]:
    return await tours.list_tours(teacher.db())


@router.get("/tours/{tour_id}", tags=["tours"], summary="One tour with all its stops")
async def get_tour(tour_id: str, teacher: Reader) -> dict:
    return await tours.get_tour(teacher.db(), tour_id)


@router.post("/tours", tags=["tours"], status_code=201, summary="Make a tour")
async def create_tour(new: tours.NewTour, teacher: Changer) -> dict:
    return await tours.create_tour(teacher.db(), new)


@router.patch("/tours/{tour_id}", tags=["tours"], summary="Change a tour (stops, if sent, replace the list)")
async def change_tour(tour_id: str, change: tours.TourChange, teacher: Changer) -> dict:
    return await tours.change_tour(teacher.db(), tour_id, change)


@router.post("/tours/{tour_id}/stops", tags=["tours"], summary="Add a stop at the end")
async def add_stop(tour_id: str, stop: tours.StopIn, teacher: Changer) -> dict:
    return await tours.add_stop(teacher.db(), tour_id, stop)


@router.delete("/tours/{tour_id}/stops/{stop_id}", tags=["tours"], summary="Remove a stop")
async def remove_stop(tour_id: str, stop_id: str, teacher: Changer) -> dict:
    return await tours.remove_stop(teacher.db(), tour_id, stop_id)


@router.delete("/tours/{tour_id}", tags=["tours"], status_code=204, summary="Delete a tour")
async def delete_tour(tour_id: str, teacher: Changer) -> Response:
    await tours.delete_tour(teacher.db(), tour_id)
    return Response(status_code=204)



# ---- Marking writing (Tikmark) -----------------------------------------------------

@router.get("/marking-guide", tags=["writing"], summary="The school's marking rules (for whoever marks)")
async def marking_guide(teacher: Reader) -> dict:
    return {"guide": writing.MARKING_GUIDE}


@router.get("/class-sets", tags=["writing"], summary="My class sets of marked writing (newest first)")
async def list_class_sets(teacher: Reader, class_id: str | None = None) -> list[dict]:
    return await writing.list_class_sets(teacher.db(), class_id)


@router.get("/class-sets/{set_id}", tags=["writing"], summary="One class set: each student's level and summary")
async def get_class_set(set_id: str, teacher: Reader) -> dict:
    return await writing.get_class_set(teacher.db(), set_id)


@router.post("/class-sets", tags=["writing"], status_code=201, summary="Save marked essays as a new class set")
async def create_marked_set(new: writing.NewMarkedSet, teacher: Changer) -> dict:
    return await writing.create_marked_set(teacher.db(), new)


@router.post("/class-sets/{set_id}/essays", tags=["writing"], summary="Add more marked essays to a class set")
async def add_marked_essays(set_id: str, essays: list[writing.MarkedEssay], teacher: Changer) -> dict:
    return await writing.add_marked_essays(teacher.db(), set_id, essays)
