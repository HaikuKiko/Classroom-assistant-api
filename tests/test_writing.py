"""Marking writing: saving essays an assistant marked as a class set."""

from tests.conftest import auth

TEXT = "Hi Sara, last weekend i go to the beach with my sister. It was very fun we swim in the sea."


def feedback(**changes):
    f = {
        "cefr_level": "A2", "confidence": "medium", "level_explanation": "Short simple sentences.",
        "summary": "A nice email about your weekend.", "strengths": ["'It was very fun'"],
        "criteria": [
            {"criterion": "Content", "level": "A2", "comment": "You tell me about your weekend."},
            {"criterion": "Organisation", "level": "A1+", "comment": "Use more paragraphs."},
            {"criterion": "Grammar", "level": "A1+", "comment": "Use the past."},
            {"criterion": "Vocabulary", "level": "A2", "comment": "Good words."},
        ],
        "corrections": [
            {"original": "i go", "corrected": "I went", "explanation": "Past. 'I' is big.", "type": "grammar"},
            {"original": "fun we", "corrected": "fun. We", "explanation": "Full stop.", "type": "punctuation"},
        ],
        "focus_grammar": None,
        "paragraphing": {"comment": "Start a new line after 'Hi Sara,'.",
                         "new_paragraph_before": ["last weekend i go", "words not in the text"]},
        "next_steps": ["Practise the past simple."],
    }
    f.update(changes)
    return f


NEW = {"class_id": "class-2a", "title": "Weekend email", "level": "A2", "task": "Write to a friend.",
       "essays": [{"student_name": "Sofia  Rossi", "text": TEXT, "feedback": feedback()}]}


async def test_save_marked_essays(client, supabase):
    made = await client.post("/api/v1/class-sets", json=NEW, headers=auth("tok-ana"))
    assert made.status_code == 201, made.text
    body = made.json()
    assert body["class_name"] == "2A" and body["course"] == "general"
    assert body["link"].endswith(f"/class-sets/{body['id']}")
    assert body["students"][0]["level"] == "A2" and body["students"][0]["corrections"] == 2

    page = supabase.tables["class_set_pages"][0]
    assert page["status"] == "done" and page["transcript"] == TEXT
    assert page["student_name"] == "Sofia Rossi" and page["student_id"] == "stu-ana"  # matched to the class list
    assert page["area_levels"] == {"Content": "A2", "Organisation": "A1+", "Grammar": "A1+", "Vocabulary": "A2"}
    assert page["sheet"]["student_name"] == "Sofia Rossi"  # counts as a first page in the app
    assert page["feedback"]["paragraphing"]["new_paragraph_before"] == ["last weekend i go"]

    late = {"student_name": "Ali", "text": TEXT, "feedback": feedback()}
    added = await client.post(f"/api/v1/class-sets/{body['id']}/essays", json=[late], headers=auth("tok-ana"))
    assert [s["student_name"] for s in added.json()["students"]] == ["Sofia Rossi", "Ali"]
    assert supabase.tables["class_sets"][0]["page_count"] == 2


async def test_corrections_must_be_copied_from_the_text(client):
    bad = feedback(corrections=[{"original": "I go", "corrected": "I went", "explanation": "x", "type": "grammar"}])
    response = await client.post("/api/v1/class-sets", json={**NEW, "essays": [{**NEW["essays"][0], "feedback": bad}]},
                                 headers=auth("tok-ana"))
    assert response.status_code == 422 and "copied exactly" in response.json()["error"]


async def test_four_areas_in_order(client):
    bad = feedback(criteria=list(reversed(feedback()["criteria"])))
    response = await client.post("/api/v1/class-sets", json={**NEW, "essays": [{**NEW["essays"][0], "feedback": bad}]},
                                 headers=auth("tok-ana"))
    assert response.status_code == 422


async def test_ielts_classes_and_other_teachers(client):
    assert (await client.post("/api/v1/class-sets", json={**NEW, "class_id": "class-ielts"},
                              headers=auth("tok-ana"))).status_code == 422
    # Ali can't save into Ana's class (he can't see it).
    assert (await client.post("/api/v1/class-sets", json=NEW, headers=auth("tok-ali"))).status_code == 404


async def test_marking_guide(client):
    guide = (await client.get("/api/v1/marking-guide", headers=auth("tok-ana"))).json()["guide"]
    assert "Content" in guide and "every mistake" in guide
