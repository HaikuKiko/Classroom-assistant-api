"""GPS tours (Keytrails): read, make and change a teacher's tours.

A tour is a set of STOPS (places) with TASKS at each one. Groups choose their own
stops ("aim" = how many to visit) and a stop's tasks open only when the group is within
its radius (or types its code word). Table: tours (supabase/updates/2026-11-30-assistant-api.sql).

`stops` is saved in the same shape as the app's `TourStop` type (src/lib/tours.ts), so
the app can use a saved tour without converting it. That's why the saved names are
camelCase (radiusM, backupCode) while the Python names are snake_case.
"""

import re
from typing import Literal

from pydantic import BaseModel, Field

from core.config import APP_URL
from core.errors import BadInput
from core.supabase import UserDb

# ===========================================================================
# Settings
# ===========================================================================

#: The app's DEFAULT_RADIUS_M (src/core/place/geo.ts): how close a group must be.
DEFAULT_RADIUS_M = 40
#: Smallest and biggest radius: GPS in a city is often 10-30 m out.
MIN_RADIUS_M = 15
MAX_RADIUS_M = 500
MAX_STOPS = 30
MAX_TASKS_PER_STOP = 6

# ===========================================================================

Level = Literal["A1", "A2", "B1", "B2", "C1", "C2"]
#: "video" is not ready in the app yet, so it can't be chosen here.
TaskKind = Literal["photo", "write", "audio", "talk"]


class Place(BaseModel):
    lat: float = Field(ge=-90, le=90, description="Latitude, e.g. 50.8229")
    lng: float = Field(ge=-180, le=180, description="Longitude, e.g. -0.1363")


class MeetingPoint(Place):
    name: str = Field(min_length=1, max_length=80, description='e.g. "The Level (by the café)"')


class TaskIn(BaseModel):
    kind: TaskKind = Field(description="photo, write, audio (a sound recording) or talk (interview a person, "
                                       "recorded; under-18 groups only with an adult near).")
    prompt: str = Field(min_length=1, max_length=300, description="What the group does, in easy English for the level.")
    word_target: int | None = Field(default=None, ge=5, le=300, description="Writing only: about how many words.")


class StopIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    area: str = Field(default="", max_length=60, description='A part of the route, shown as a heading, e.g. "North Laine".')
    at: Place
    radius_m: int = Field(default=DEFAULT_RADIUS_M, ge=MIN_RADIUS_M, le=MAX_RADIUS_M,
                          description="How close (metres) a group must be for the tasks to open.")
    clue: str = Field(min_length=1, max_length=300, description="How to find the place.")
    backup_code: str | None = Field(default=None, max_length=30,
                                    description="A word on a sign at the stop: typing it opens the stop when GPS is poor.")
    tasks: list[TaskIn] = Field(min_length=1, max_length=MAX_TASKS_PER_STOP)


class NewTour(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=300, description="One line for the teacher: where and what.")
    level: Level
    meeting_point: MeetingPoint
    aim: int = Field(ge=1, le=MAX_STOPS, description="How many stops each group should try to visit.")
    stops: list[StopIn] = Field(min_length=1, max_length=MAX_STOPS)
    class_id: str | None = None


class TourChange(BaseModel):
    """Only the parts to change. `stops`, if given, replaces the whole list."""

    title: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=300)
    level: Level | None = None
    meeting_point: MeetingPoint | None = None
    aim: int | None = Field(default=None, ge=1, le=MAX_STOPS)
    stops: list[StopIn] | None = Field(default=None, min_length=1, max_length=MAX_STOPS)
    class_id: str | None = None


TOUR_COLUMNS = "id,title,description,level,meeting_point,aim,stops,class_id,created_at,updated_at"


def stops_for_app(stops: list[StopIn], keep_ids: list[str] | None = None) -> list[dict]:
    """Our stops in the app's TourStop shape, each with a short unique id."""
    used: set[str] = set(keep_ids or [])
    result = []
    for stop in stops:
        stop_id = _unique_id(_slug(stop.name), used)
        used.add(stop_id)
        tasks, task_ids = [], set()
        for task in stop.tasks:
            task_id = _unique_id(task.kind, task_ids)
            task_ids.add(task_id)
            app_task = {"id": task_id, "kind": task.kind, "prompt": task.prompt}
            if task.word_target and task.kind == "write":
                app_task["wordTarget"] = task.word_target
            tasks.append(app_task)
        app_stop = {
            "id": stop_id, "name": stop.name, "area": stop.area,
            "at": {"lat": stop.at.lat, "lng": stop.at.lng},
            "radiusM": stop.radius_m, "clue": stop.clue, "tasks": tasks,
        }
        if stop.backup_code:
            app_stop["backupCode"] = stop.backup_code.strip().lower()
        result.append(app_stop)
    return result


def tour_link(tour_id: str) -> str:
    """The app's tour page with this tour already chosen, ready to start."""
    return f"{APP_URL}/tour?tour={tour_id}"


def _linked(row: dict) -> dict:
    row["link"] = tour_link(row["id"])
    return row


async def list_tours(db: UserDb) -> list[dict]:
    rows = await db.select("tours", TOUR_COLUMNS, order="created_at.desc")
    for row in rows:
        row["stop_count"] = len(row.pop("stops") or [])
        _linked(row)
    return rows


async def get_tour(db: UserDb, tour_id: str) -> dict:
    return _linked(await db.select_one("tours", TOUR_COLUMNS, {"id": f"eq.{tour_id}"}, "tour"))


async def create_tour(db: UserDb, new: NewTour) -> dict:
    _check_aim(new.aim, len(new.stops))
    [row] = await db.insert("tours", {
        "title": new.title.strip(),
        "description": new.description.strip(),
        "level": new.level,
        "meeting_point": new.meeting_point.model_dump(),
        "aim": new.aim,
        "stops": stops_for_app(new.stops),
        "class_id": new.class_id,
    })
    return _linked(row)


async def change_tour(db: UserDb, tour_id: str, change: TourChange) -> dict:
    values = change.model_dump(exclude_none=True, exclude={"stops"})
    current = await get_tour(db, tour_id)
    stop_count = len(current["stops"])
    if change.stops is not None:
        values["stops"] = stops_for_app(change.stops)
        stop_count = len(change.stops)
    _check_aim(values.get("aim", current["aim"]), stop_count)
    if not values:
        return current
    return _linked(await db.update("tours", {"id": f"eq.{tour_id}"}, values, "tour"))


async def add_stop(db: UserDb, tour_id: str, stop: StopIn) -> dict:
    current = await get_tour(db, tour_id)
    if len(current["stops"]) >= MAX_STOPS:
        raise BadInput(f"A tour can have at most {MAX_STOPS} stops.")
    [new_stop] = stops_for_app([stop], keep_ids=[s["id"] for s in current["stops"]])
    return _linked(await db.update("tours", {"id": f"eq.{tour_id}"},
                                   {"stops": [*current["stops"], new_stop]}, "tour"))


async def remove_stop(db: UserDb, tour_id: str, stop_id: str) -> dict:
    current = await get_tour(db, tour_id)
    stops = [s for s in current["stops"] if s["id"] != stop_id]
    if len(stops) == len(current["stops"]):
        raise BadInput(f'This tour has no stop with the id "{stop_id}". '
                       f"Its stops are: {', '.join(s['id'] for s in current['stops'])}.")
    if not stops:
        raise BadInput("A tour needs at least one stop. Delete the whole tour instead.")
    return _linked(await db.update("tours", {"id": f"eq.{tour_id}"},
                                   {"stops": stops, "aim": min(current["aim"], len(stops))}, "tour"))


async def delete_tour(db: UserDb, tour_id: str) -> None:
    await db.delete("tours", {"id": f"eq.{tour_id}"}, "tour")


def _check_aim(aim: int, stop_count: int) -> None:
    if aim > stop_count:
        raise BadInput(f"The aim ({aim} stops) is more than the tour has ({stop_count}).")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "stop"


def _unique_id(base: str, used: set[str]) -> str:
    candidate, n = base, 2
    while candidate in used:
        candidate, n = f"{base}-{n}", n + 1
    return candidate
