"""The teacher's classes (read only), so a quiz or tour can be linked to one."""

from core.auth import Teacher
from core.supabase import UserDb


async def list_classes(db: UserDb) -> list[dict]:
    return await db.select("classes", "id,name,course,target_level,target_band", order="name.asc")


def about_me(teacher: Teacher) -> dict:
    return {
        "username": teacher.username,
        "name": teacher.display_name,
        "role": teacher.role,
        "organization_id": teacher.organization_id,
        "signed_in_through": teacher.client_id,
    }
