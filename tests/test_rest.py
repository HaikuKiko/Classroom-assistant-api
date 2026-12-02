"""The web API, end to end against the pretend Supabase."""

import core.rate_limit
from tests.conftest import auth

QUESTION = {"level": "A1", "kind": "choose", "prompt": "She ___ to school every day.",
            "options": ["goes", "go", "going", "is go"], "answer": 0, "why": "She → goes."}
RIGHT_WRONG = {"level": "A2", "kind": "right-wrong", "prompt": '"I was walk home when it rained."',
               "options": ["Right", "Wrong"], "answer": 1, "why": "was walking"}
NEW_SET = {"name": "Week of 30 Nov", "grammar": {"A1": "present simple", "A2": "past continuous"},
           "quizzes": [[QUESTION, RIGHT_WRONG], [QUESTION]]}

TOUR = {
    "title": "Brighton seafront", "level": "B1", "aim": 1,
    "meeting_point": {"name": "Palace Pier", "lat": 50.8196, "lng": -0.1367},
    "stops": [{"name": "Palace Pier", "area": "Seafront", "at": {"lat": 50.8196, "lng": -0.1367},
               "clue": "The long pier.", "backup_code": "Pier",
               "tasks": [{"kind": "photo", "prompt": "Take a photo."},
                         {"kind": "write", "prompt": "What can you do here?", "word_target": 40}]}],
}


async def test_needs_sign_in(client):
    assert (await client.get("/api/v1/me")).status_code == 401
    assert (await client.get("/api/v1/me", headers=auth("tok-wrong"))).status_code == 401


async def test_students_and_strangers_are_refused(client):
    for token in ("tok-student", "tok-nobody"):
        response = await client.get("/api/v1/quiz-sets", headers=auth(token))
        assert response.status_code == 403
        assert "teachers" in response.json()["error"]


async def test_me(client):
    body = (await client.get("/api/v1/me", headers=auth("tok-ana"))).json()
    assert body["username"] == "ana" and body["role"] == "teacher"


async def test_make_and_change_a_quiz_set(client):
    made = await client.post("/api/v1/quiz-sets", json={**NEW_SET, "class_id": "class-2a"}, headers=auth("tok-ana"))
    assert made.status_code == 201, made.text
    quiz_set = made.json()
    assert quiz_set["levels"] == ["A1", "A2"] and quiz_set["quiz_count"] == 2
    assert [len(q["questions"]) for q in quiz_set["quizzes"]] == [2, 1]
    assert quiz_set["link"].endswith(f"/quiz/{quiz_set['id']}")  # one tap to its page in the app

    listed = (await client.get("/api/v1/quiz-sets", headers=auth("tok-ana"))).json()
    assert listed[0]["question_count"] == 3

    # A third quiz, then a change and a removal.
    added = (await client.post(f"/api/v1/quiz-sets/{quiz_set['id']}/quizzes/3/questions",
                               json=[QUESTION], headers=auth("tok-ana"))).json()
    assert added["quiz_count"] == 3
    question_id = added["quizzes"][0]["questions"][0]["id"]
    changed = await client.patch(f"/api/v1/questions/{question_id}", json={"why": "He/she/it + -s."},
                                 headers=auth("tok-ana"))
    assert changed.json()["why"] == "He/she/it + -s."
    assert changed.json()["link"] == quiz_set["link"]
    assert (await client.delete(f"/api/v1/questions/{question_id}", headers=auth("tok-ana"))).status_code == 204
    assert (await client.delete(f"/api/v1/quiz-sets/{quiz_set['id']}", headers=auth("tok-ana"))).status_code == 204
    assert (await client.get("/api/v1/quiz-sets", headers=auth("tok-ana"))).json() == []


async def test_other_teachers_cannot_see_or_change_it(client):
    quiz_set = (await client.post("/api/v1/quiz-sets", json=NEW_SET, headers=auth("tok-ana"))).json()
    assert (await client.get(f"/api/v1/quiz-sets/{quiz_set['id']}", headers=auth("tok-ali"))).status_code == 404
    assert (await client.delete(f"/api/v1/quiz-sets/{quiz_set['id']}", headers=auth("tok-ali"))).status_code == 404
    assert (await client.post(f"/api/v1/quiz-sets/{quiz_set['id']}/quizzes/1/questions",
                              json=[QUESTION], headers=auth("tok-ali"))).status_code == 404


async def test_bad_questions_are_refused(client):
    bad = [
        {**QUESTION, "answer": 3, "options": ["goes", "go"]},           # answer out of range
        {**QUESTION, "prompt": "She goes to school."},                  # choose without a gap
        {**RIGHT_WRONG, "options": ["Yes", "No"]},                      # right-wrong needs Right/Wrong
        {**QUESTION, "kind": "find-mistake", "options": ["She", "xyz"], "answer": 1},  # not from the sentence
        {**QUESTION, "level": "B1"},                                    # level not in the set
    ]
    for question in bad:
        response = await client.post("/api/v1/quiz-sets", json={**NEW_SET, "quizzes": [[question]]},
                                     headers=auth("tok-ana"))
        assert response.status_code == 422, question
    # A change that would break a question is refused too.
    quiz_set = (await client.post("/api/v1/quiz-sets", json=NEW_SET, headers=auth("tok-ana"))).json()
    question_id = quiz_set["quizzes"][0]["questions"][0]["id"]
    response = await client.patch(f"/api/v1/questions/{question_id}", json={"answer": 3, "options": ["a", "b"]},
                                  headers=auth("tok-ana"))
    assert response.status_code == 422


async def test_tours(client):
    made = await client.post("/api/v1/tours", json=TOUR, headers=auth("tok-ana"))
    assert made.status_code == 201, made.text
    tour = made.json()
    assert tour["link"].endswith(f"/tour?tour={tour['id']}")
    stop = tour["stops"][0]
    # Saved in the app's shape.
    assert stop["id"] == "palace-pier" and stop["radiusM"] == 40 and stop["backupCode"] == "pier"
    assert stop["tasks"][1] == {"id": "write", "kind": "write", "prompt": "What can you do here?", "wordTarget": 40}

    second = {**TOUR["stops"][0]}  # same name → a different id
    tour = (await client.post(f"/api/v1/tours/{tour['id']}/stops", json=second, headers=auth("tok-ana"))).json()
    assert [s["id"] for s in tour["stops"]] == ["palace-pier", "palace-pier-2"]

    tour = (await client.patch(f"/api/v1/tours/{tour['id']}", json={"aim": 2}, headers=auth("tok-ana"))).json()
    assert tour["aim"] == 2
    too_many = await client.patch(f"/api/v1/tours/{tour['id']}", json={"aim": 5}, headers=auth("tok-ana"))
    assert too_many.status_code == 422

    tour = (await client.delete(f"/api/v1/tours/{tour['id']}/stops/palace-pier", headers=auth("tok-ana"))).json()
    assert [s["id"] for s in tour["stops"]] == ["palace-pier-2"] and tour["aim"] == 1
    assert (await client.get(f"/api/v1/tours/{tour['id']}", headers=auth("tok-ali"))).status_code == 404
    assert (await client.get("/api/v1/tours", headers=auth("tok-ana"))).json()[0]["stop_count"] == 1


async def test_bad_tours_are_refused(client):
    far_away = {**TOUR, "meeting_point": {"name": "x", "lat": 200, "lng": 0}}
    no_tasks = {**TOUR, "stops": [{**TOUR["stops"][0], "tasks": []}]}
    video = {**TOUR, "stops": [{**TOUR["stops"][0], "tasks": [{"kind": "video", "prompt": "Film it."}]}]}
    for tour in (far_away, no_tasks, video, {**TOUR, "aim": 3}):
        assert (await client.post("/api/v1/tours", json=tour, headers=auth("tok-ana"))).status_code == 422


async def test_rate_limit_per_teacher_per_minute(client, monkeypatch):
    monkeypatch.setattr(core.rate_limit, "REQUESTS_PER_MINUTE_PER_TEACHER", 3)
    codes = [(await client.get("/api/v1/me", headers=auth("tok-ana"))).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    # Another teacher is not affected.
    assert (await client.get("/api/v1/me", headers=auth("tok-ali"))).status_code == 200


async def test_daily_change_limit_by_role(client, monkeypatch):
    monkeypatch.setitem(core.rate_limit.CHANGES_PER_DAY, "guest_teacher", 1)
    assert (await client.post("/api/v1/tours", json=TOUR, headers=auth("tok-ali"))).status_code == 201
    refused = await client.post("/api/v1/tours", json=TOUR, headers=auth("tok-ali"))
    assert refused.status_code == 429 and "today's limit" in refused.json()["error"]
    assert "Retry-After" in refused.headers
    # Reading still works.
    assert (await client.get("/api/v1/tours", headers=auth("tok-ali"))).status_code == 200


async def test_rate_limit_per_address(client, monkeypatch):
    monkeypatch.setattr(core.rate_limit, "REQUESTS_PER_MINUTE_PER_ADDRESS", 2)
    codes = [(await client.get("/")).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


async def test_sign_in_is_checked_once_a_minute(client, supabase):
    for _ in range(3):
        await client.get("/api/v1/me", headers=auth("tok-ana"))
    assert supabase.auth_calls == 1
