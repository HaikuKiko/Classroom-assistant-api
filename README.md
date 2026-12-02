# Classroom assistant API

An **MCP server** and a **FastAPI web API** in Python that let AI assistants such as ChatGPT
and Claude work inside a teacher's own account in Kiko Learning's classroom apps: make
**GPS language tours** (Keytrails), **grammar quizzes** for live class play, and save
**marked writing** as class sets (Tikmark).

A teacher can say *"make a 6-stop A2 tour of the Lanes"* or *"make this week's grammar quizzes
for my A1 and A2 class"*, and the result is saved straight into their account and shown as a
preview card in the chat.

> **Showcase copy.** This repository shows the app-side code. It uses a private shared
> toolkit (sign-in, user-scoped database access, rate limits, result cards) that is not
> included, so it does not build or run on its own.

![ChatGPT working in a teacher's account](docs/chatgpt-to-app.png)

## What it does

- **Two front doors, one set of rules.** 21 MCP tools (`mcp_server.py`) and 21 REST routes
  (`rest.py`) call the same Python functions in `tools/`, so each rule is written once.
- **OAuth 2.1 sign-in.** Assistants sign in through Supabase Auth's OAuth server (dynamic
  client registration) and a consent page in the app. Every call then acts *as that teacher*:
  their token is passed on and Postgres row-level security decides what they can see. The
  service never holds a master key.
- **Role-based access.** Admins, teachers and guest teachers may use the tools; switched-off
  accounts and students may not.
- **Rate limits.** Per internet address (120 a minute), per teacher (60 a minute) and
  changes per day by role (2000 / 500 / 100).
- **Result cards.** Make, change and get tools answer with a small preview (MCP Apps): a quiz
  question with its answer buttons, a tour's route, a list of students and levels, and a
  button that opens it in the app.
- **Typed inputs.** Pydantic models check every quiz, tour and essay before it is saved, and
  give the assistant clear error messages it can fix.
- **Tests** run against a pretend Supabase (no network, no cost) with pytest.

![How AI assistants reach the classroom apps](docs/architecture.png)

## Tools

| Area | MCP tools |
|---|---|
| Account | `who_am_i`, `list_classes` |
| Grammar quizzes | `list_quiz_sets`, `get_quiz_set`, `create_quiz_set`, `add_quiz_questions`, `change_quiz_question`, `remove_quiz_question`, `delete_quiz_set` |
| GPS tours (Keytrails) | `list_tours`, `get_tour`, `create_tour`, `change_tour`, `add_tour_stop`, `remove_tour_stop`, `delete_tour` |
| Marked writing (Tikmark) | `get_marking_guide`, `list_class_sets`, `get_class_set`, `save_marked_essays`, `add_marked_essays` |

The writing tools don't call an AI themselves: the teacher's own assistant marks the essays
following the school's marking guide, and the service checks and saves the result.

![FastAPI docs](docs/api-docs.png)

## Files

| Path | What |
|---|---|
| `main.py` | puts the web API and the MCP server together (FastAPI app) |
| `rest.py` | the web API routes (`/api/v1`, docs at `/docs`) |
| `mcp_server.py` | the MCP tools and the instructions assistants read |
| `tools/` | quizzes, tours, writing, classes, result-card builders |
| `tests/` | tests against a pretend Supabase |

## Status

Live since November 2026 on Render (free web service) with Supabase (Postgres + Auth).
Tested end to end in ChatGPT as a custom MCP connector; it follows the MCP standard, so any
MCP assistant can connect. The classroom apps it serves are used with real classes at a top UK
English language school.

Public API docs: https://language-gym-api.onrender.com/docs (on the free plan, the first
load after a quiet spell can take about a minute).

## Security

Before this went near real classrooms I ran a pre-launch security review of the authorization model, authentication, database privileges and input handling. The write-up — method, findings, and fixes, written honestly as a developer self-review — is in [docs/security-review.md](docs/security-review.md).

## Built with

Python 3.13, FastAPI, the official MCP Python SDK, Pydantic, httpx, Supabase (Postgres, Auth,
row-level security), Render, pytest. Built by Gregory Ball with agentic coding in Claude Code.

© 2026 Gregory Ball. All rights reserved.
