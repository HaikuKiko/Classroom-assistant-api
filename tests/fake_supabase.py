"""A tiny pretend Supabase for tests: no internet, no real accounts, no costs.

It understands just enough of Supabase's web API for our code, and copies the important
row-level security rules: each teacher only sees their own quiz sets, questions, tours
and classes; people without a teacher row see nothing.
"""

import json
import uuid
from collections import defaultdict
from urllib.parse import parse_qsl

import httpx

# token → (user id, teacher row or None)
USERS = {
    "tok-ana": ("u-ana", {"username": "ana", "display_name": "Ana", "role": "teacher", "organization_id": None}),
    "tok-ali": ("u-ali", {"username": "ali", "display_name": "Ali", "role": "guest_teacher", "organization_id": None}),
    "tok-student": ("u-student", {"username": "kim", "display_name": "Kim", "role": "student", "organization_id": None}),
    "tok-nobody": ("u-nobody", None),
}

OWNER_COLUMN = {"quiz_sets": "host_id", "tours": "host_id", "classes": "created_by", "class_sets": "created_by",
                "class_students": "created_by", "class_set_pages": "created_by"}


class FakeSupabase:
    def __init__(self) -> None:
        self.tables: dict[str, list[dict]] = defaultdict(list)
        self.auth_calls = 0
        self.tables["classes"].append({"id": "class-2a", "created_by": "u-ana", "name": "2A", "target_level": "A1",
                                       "course": "general"})
        self.tables["classes"].append({"id": "class-ielts", "created_by": "u-ana", "name": "IELTS", "target_level": "B2",
                                       "course": "ielts"})
        self.tables["class_students"].append({"id": "stu-ana", "created_by": "u-ana", "class_id": "class-2a",
                                              "name": "Sofia Rossi", "student_key": "sofia rossi"})

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    # ---- helpers ------------------------------------------------------------
    def _user(self, request: httpx.Request) -> tuple[str, dict | None] | None:
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        return USERS.get(token)

    def _is_teacher(self, teacher: dict | None) -> bool:
        return bool(teacher) and teacher["role"] in ("admin", "teacher", "guest_teacher")

    def _visible(self, table: str, user_id: str, teacher: dict | None) -> list[dict]:
        if table == "teachers":
            return [{"user_id": user_id, **teacher}] if teacher else []
        if not self._is_teacher(teacher):
            return []
        if table == "quiz_questions":
            mine = {s["id"] for s in self.tables["quiz_sets"] if s["host_id"] == user_id}
            return [q for q in self.tables["quiz_questions"] if q["set_id"] in mine]
        return [r for r in self.tables[table] if r[OWNER_COLUMN[table]] == user_id]

    @staticmethod
    def _filters(params: list[tuple[str, str]]) -> dict[str, str]:
        return {k: v.removeprefix("eq.") for k, v in params if k not in ("select", "order")}

    @staticmethod
    def _matches(row: dict, filters: dict[str, str]) -> bool:
        return all(str(row.get(k)) == v for k, v in filters.items())

    def _shape(self, table: str, row: dict, select: str) -> dict:
        out = dict(row)
        if "quiz_questions(count)" in select:
            out["quiz_questions"] = [{"count": sum(1 for q in self.tables["quiz_questions"] if q["set_id"] == row["id"])}]
        return out

    # ---- the pretend web API ----------------------------------------------------
    def handle(self, request: httpx.Request) -> httpx.Response:
        user = self._user(request)
        path = request.url.path
        if path == "/auth/v1/user":
            self.auth_calls += 1
            return httpx.Response(200, json={"id": user[0]}) if user else httpx.Response(401, json={"msg": "bad jwt"})
        if not user:
            return httpx.Response(401, json={"code": "PGRST301", "message": "JWT expired"})
        user_id, teacher = user
        table = path.removeprefix("/rest/v1/")
        params = parse_qsl(request.url.query.decode())
        filters = self._filters(params)
        select = dict(params).get("select", "*")
        visible = self._visible(table, user_id, teacher)
        body = json.loads(request.content) if request.content else None

        if request.method == "GET":
            rows = [self._shape(table, r, select) for r in visible if self._matches(r, filters)]
            if table == "quiz_questions":
                rows.sort(key=lambda r: (r["quiz"], r["position"]))
            return httpx.Response(200, json=rows)

        if request.method == "POST":
            if not self._is_teacher(teacher):
                return httpx.Response(403, json={"code": "42501", "message": "new row violates row-level security policy"})
            rows = body if isinstance(body, list) else [body]
            saved = []
            for row in rows:
                row = {"id": str(uuid.uuid4()), **row}
                if table in OWNER_COLUMN:
                    row[OWNER_COLUMN[table]] = user_id
                if table == "quiz_questions":
                    mine = {s["id"] for s in visible} | {s["id"] for s in self._visible("quiz_sets", user_id, teacher)}
                    if row["set_id"] not in mine:
                        return httpx.Response(403, json={"code": "42501", "message": "row-level security"})
                self.tables[table].append(row)
                saved.append(row)
            return httpx.Response(201, json=saved)

        if request.method == "PATCH":
            hits = [r for r in visible if self._matches(r, filters)]
            for r in hits:
                r.update(body)
            return httpx.Response(200, json=hits)

        if request.method == "DELETE":
            hits = [r for r in visible if self._matches(r, filters)]
            for r in hits:
                self.tables[table].remove(r)
                if table == "quiz_sets":  # on delete cascade
                    self.tables["quiz_questions"] = [q for q in self.tables["quiz_questions"] if q["set_id"] != r["id"]]
            return httpx.Response(200, json=hits)

        return httpx.Response(405)
