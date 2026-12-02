"""The MCP server: the same quiz and tour functions, offered as TOOLS an AI assistant can use.

MCP ("Model Context Protocol") in three ideas:
1. A TOOL is a Python function with a decorator, `@mcp.tool()`. Its name, its docstring
   and its type hints become a description the assistant reads to decide when and how to
   call it. Good docstrings matter: they are the assistant's instructions.
2. The assistant talks to us over HTTP at /mcp ("Streamable HTTP"). It sends
   JSON messages like {"method": "tools/call", "params": {"name": "list_tours"}} and we answer.
3. Sign-in uses OAuth: our /.well-known/oauth-protected-resource page tells the assistant
   "sign in with Supabase", the teacher taps Allow on the app's /oauth/consent page, and
   the assistant then sends that teacher's token with every call.

Each tool answers with one JSON object (lists are wrapped, e.g. {"tours": [...]}), which
the assistant reads as text.

The SDK used here is the official MCP Python SDK, version 2 (`MCPServer`; in version 1
it was called `FastMCP`).
"""

import functools
from collections.abc import Awaitable, Callable
from typing import ParamSpec, TypeVar

from mcp.server.apps import Apps
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import CallToolResult, ToolAnnotations

from core.access import signed_in_teacher
from core.auth import SupabaseTokenVerifier, Teacher
from core.config import AUTH_ISSUER_URL, PUBLIC_URL
from core.errors import ServiceError
from core.result_card import add_card_page, card_meta, with_card
from tools import classes, quizzes, tours, writing
from tools.cards import class_set_card, quiz_set_card, tour_card

# ===========================================================================
# Settings
# ===========================================================================

#: The tools' version. Add 1 whenever a tool is added, renamed or gets new inputs, or the
#: card page changes. ChatGPT keeps its own copy until "Refresh tools" is pressed; its cards
#: then say a new version is out. Shown by who_am_i and on every card.
TOOLS_VERSION = "2"

# ===========================================================================

INSTRUCTIONS = """\
Tools for an English teacher's classroom apps: grammar quizzes that the class plays live
on their phones, GPS walking tours with tasks at each stop, and marking students' writing. Everything you make goes
straight into the teacher's own account; they see it in the app's dashboard
("Grammar quizzes", "GPS tours", "Class writing").

Grammar quizzes
- Ask which levels (A1-C2) and which grammar for each level, unless the teacher said.
- Usual size: 3-5 quizzes of 8-12 questions; mix the three kinds.
- Distractors are what make a quiz work: every wrong option is a real learner mistake with
  THIS grammar at this level, looks like the right one (same verb, similar length), and is
  clearly wrong (if a teacher could accept it, replace it). No joke options.
- One right answer a teacher would agree with; short sentences, everyday words, names from
  many countries, no real people or brands. "why" = one short easy sentence.
- Show the teacher the questions before saving if they haven't seen them.

GPS tours
- Each stop needs a real place: give accurate latitude/longitude; say the places are
  approximate and that the teacher should walk the route once to check them.
- Tasks: photo, write (with word_target), audio (sound recording), talk (ask a member of the
  public; groups read a consent script first). Keep prompts at the tour's level.
- Give each stop a backup_code: a word the group can find on a sign there.

Marking writing
- When the teacher gives you students' essays (typed, pasted, or from photos you read), call
  get_marking_guide first and follow it: the school's four areas (Content, Organisation, Grammar,
  Vocabulary), every mistake, and comments the student can read.
- Copy each essay exactly as the student wrote it (don't fix it), then save the class with
  save_marked_essays. The teacher sees it under Class writing, and the levels go into each
  student's history. Ask which class if you don't know.

Links: quiz sets, tours and class sets come back with a "link" to their page in the app.
Every time you make or change one, end your reply with that link, so the teacher can open it in one tap.
Many apps also show a card under your reply with a preview and an "Open" button; still give the link.

Before deleting anything, check with the teacher.
"""

# Result cards (MCP Apps): tools marked @apps.tool show a preview card under the reply.
apps = Apps()
add_card_page(apps, TOOLS_VERSION)


def shows_card(annotations: ToolAnnotations, working: str, done: str):
    """Register a tool that answers with a result card (see core/result_card.py)."""
    return mcp.tool(annotations=annotations, meta=card_meta(working, done))


mcp = MCPServer(
    name="Classroom tools",
    version=TOOLS_VERSION,
    instructions=INSTRUCTIONS,
    extensions=[apps],
    # Sign-in: we are a "resource server"; Supabase Auth is the "authorization server".
    token_verifier=SupabaseTokenVerifier(),
    auth=AuthSettings(
        issuer_url=AUTH_ISSUER_URL,
        resource_server_url=f"{PUBLIC_URL}/mcp",
        # Supabase tokens are made for "authenticated", not for this address, so we
        # check them ourselves (SupabaseTokenVerifier asks Supabase).
        validate_token_resource=False,
    ),
)

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
ADD = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
CHANGE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
DELETE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False)


async def _teacher(is_change: bool) -> Teacher:
    """The signed-in teacher for this MCP call (the SDK put their token in a context variable)."""
    access = get_access_token()
    return await signed_in_teacher(access.token if access else None, is_change=is_change)


P = ParamSpec("P")
R = TypeVar("R")


def friendly(fn: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
    """Our ServiceErrors become ToolErrors, so the assistant sees the plain message."""

    @functools.wraps(fn)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return await fn(*args, **kwargs)
        except ServiceError as error:
            raise ToolError(error.message) from error

    return wrapper


# ---- You and your classes ------------------------------------------------------

@mcp.tool(annotations=READ)
@friendly
async def who_am_i() -> dict:
    """The signed-in teacher's name and role, and the tools' version. Call this first if unsure the sign-in works."""
    return {**classes.about_me(await _teacher(False)), "tools_version": TOOLS_VERSION}


@mcp.tool(annotations=READ)
@friendly
async def list_classes() -> dict:
    """The teacher's classes (id, name, target level). Use a class id to link a quiz set or tour to a class."""
    return {"classes": await classes.list_classes((await _teacher(False)).db())}


# ---- Grammar quizzes -------------------------------------------------------------

@mcp.tool(annotations=READ)
@friendly
async def list_quiz_sets(class_id: str | None = None) -> dict:
    """The teacher's grammar quiz sets, newest first (without the questions). Optionally only one class's."""
    return {"quiz_sets": await quizzes.list_quiz_sets((await _teacher(False)).db(), class_id)}


@shows_card(READ, "Opening the quiz set…", "Quiz set")
@friendly
async def get_quiz_set(set_id: str) -> CallToolResult:
    """One quiz set with all its quizzes and questions (each question has an id for changing it)."""
    quiz_set = await quizzes.get_quiz_set((await _teacher(False)).db(), set_id)
    return with_card(quiz_set, quiz_set_card(quiz_set), TOOLS_VERSION)


@shows_card(ADD, "Saving the quizzes…", "Quizzes saved")
@friendly
async def create_quiz_set(quiz_set: quizzes.NewQuizSet) -> CallToolResult:
    """Save a new week of grammar quizzes that you have written. Returns the saved set.
    The teacher then plays it from "Grammar quizzes" on their dashboard."""
    saved = await quizzes.create_quiz_set((await _teacher(True)).db(), quiz_set)
    return with_card(saved, quiz_set_card(saved), TOOLS_VERSION)


@shows_card(ADD, "Adding the questions…", "Questions added")
@friendly
async def add_quiz_questions(set_id: str, quiz: int, questions: list[quizzes.QuestionIn]) -> CallToolResult:
    """Add questions to the end of quiz number `quiz` in a set. Use quiz = (number of quizzes + 1)
    to start a new quiz."""
    saved = await quizzes.add_questions((await _teacher(True)).db(), set_id, quiz, questions)
    return with_card(saved, quiz_set_card(saved), TOOLS_VERSION)


@shows_card(CHANGE, "Changing the question…", "Question changed")
@friendly
async def change_quiz_question(question_id: str, change: quizzes.QuestionChange) -> CallToolResult:
    """Change parts of one question (only the fields you send). The whole question must still be valid."""
    db = (await _teacher(True)).db()
    changed = await quizzes.change_question(db, question_id, change)
    quiz_set = await quizzes.get_quiz_set(db, changed["set_id"])
    return with_card(changed, quiz_set_card(quiz_set, changed_question=changed), TOOLS_VERSION)


@mcp.tool(annotations=DELETE)
@friendly
async def remove_quiz_question(question_id: str) -> str:
    """Remove one question."""
    await quizzes.remove_question((await _teacher(True)).db(), question_id)
    return "Removed."


@mcp.tool(annotations=DELETE)
@friendly
async def delete_quiz_set(set_id: str) -> str:
    """Delete a whole quiz set and its questions. Ask the teacher first: this can't be undone."""
    await quizzes.delete_quiz_set((await _teacher(True)).db(), set_id)
    return "Deleted."


# ---- GPS tours ---------------------------------------------------------------------

@mcp.tool(annotations=READ)
@friendly
async def list_tours() -> dict:
    """The teacher's GPS tours, newest first (with how many stops each has)."""
    return {"tours": await tours.list_tours((await _teacher(False)).db())}


@shows_card(READ, "Opening the tour…", "Tour")
@friendly
async def get_tour(tour_id: str) -> CallToolResult:
    """One tour with all its stops and tasks (each stop has an id)."""
    tour = await tours.get_tour((await _teacher(False)).db(), tour_id)
    return with_card(tour, tour_card(tour), TOOLS_VERSION)


@shows_card(ADD, "Saving the tour…", "Tour saved")
@friendly
async def create_tour(tour: tours.NewTour) -> CallToolResult:
    """Save a new GPS walking tour. Groups choose their own stops and try to visit `aim` of them;
    a stop's tasks open when the group is within radius_m metres (or types its backup_code)."""
    tour = await tours.create_tour((await _teacher(True)).db(), tour)
    return with_card(tour, tour_card(tour), TOOLS_VERSION)


@shows_card(CHANGE, "Changing the tour…", "Tour changed")
@friendly
async def change_tour(tour_id: str, change: tours.TourChange) -> CallToolResult:
    """Change a tour's details. If you send `stops`, they replace ALL its stops."""
    tour = await tours.change_tour((await _teacher(True)).db(), tour_id, change)
    return with_card(tour, tour_card(tour), TOOLS_VERSION)


@shows_card(ADD, "Adding the stop…", "Stop added")
@friendly
async def add_tour_stop(tour_id: str, stop: tours.StopIn) -> CallToolResult:
    """Add one stop at the end of a tour."""
    tour = await tours.add_stop((await _teacher(True)).db(), tour_id, stop)
    return with_card(tour, tour_card(tour), TOOLS_VERSION)


@shows_card(DELETE, "Removing the stop…", "Stop removed")
@friendly
async def remove_tour_stop(tour_id: str, stop_id: str) -> CallToolResult:
    """Remove one stop from a tour (stop ids are in get_tour)."""
    tour = await tours.remove_stop((await _teacher(True)).db(), tour_id, stop_id)
    return with_card(tour, tour_card(tour), TOOLS_VERSION)


@mcp.tool(annotations=DELETE)
@friendly
async def delete_tour(tour_id: str) -> str:
    """Delete a whole tour. Ask the teacher first: this can't be undone."""
    await tours.delete_tour((await _teacher(True)).db(), tour_id)
    return "Deleted."


# ---- Marking writing (Tikmark) -------------------------------------------------------

@mcp.tool(annotations=READ)
@friendly
async def get_marking_guide() -> dict:
    """The school's rules for marking General English writing. Read this before marking essays."""
    await _teacher(False)
    return {"guide": writing.MARKING_GUIDE}


@mcp.tool(annotations=READ)
@friendly
async def list_class_sets(class_id: str | None = None) -> dict:
    """The teacher's class sets of marked writing, newest first. Optionally only one class's."""
    return {"class_sets": await writing.list_class_sets((await _teacher(False)).db(), class_id)}


@shows_card(READ, "Opening the class set…", "Class set")
@friendly
async def get_class_set(set_id: str) -> CallToolResult:
    """One class set: each student's level, area levels, summary and number of corrections."""
    marked_set = await writing.get_class_set((await _teacher(False)).db(), set_id)
    return with_card(marked_set, class_set_card(marked_set), TOOLS_VERSION)


@shows_card(ADD, "Saving the marked writing…", "Marked writing saved")
@friendly
async def save_marked_essays(marked_set: writing.NewMarkedSet) -> CallToolResult:
    """Save essays you have marked (following get_marking_guide) as a new class set for one of the
    teacher's General English classes. Each essay's text must be exactly what the student wrote, and
    every correction's "original" must be copied exactly from it."""
    marked_set = await writing.create_marked_set((await _teacher(True)).db(), marked_set)
    return with_card(marked_set, class_set_card(marked_set), TOOLS_VERSION)


@shows_card(ADD, "Adding the essays…", "Essays added")
@friendly
async def add_marked_essays(set_id: str, essays: list[writing.MarkedEssay]) -> CallToolResult:
    """Add more marked essays (for example students who handed in late) to an existing class set."""
    marked_set = await writing.add_marked_essays((await _teacher(True)).db(), set_id, essays)
    return with_card(marked_set, class_set_card(marked_set), TOOLS_VERSION)
