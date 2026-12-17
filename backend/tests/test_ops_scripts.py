"""运维脚本单测：管理员初始化脚本 create_admin 的校验与创建逻辑。"""

from __future__ import annotations

import pytest

from app.models.enums import Role
from app.models.user import User
from scripts.create_admin import create_admin


def test_create_admin_success(db) -> None:
    user = create_admin(db, student_no="ADM9001", name="张老师", password="StrongPass123")
    saved = db.get(User, user.id)
    assert saved is not None
    assert saved.role == Role.ADMIN.value
    assert saved.student_no == "ADM9001"
    assert saved.name == "张老师"
    assert saved.password_hash != "StrongPass123"


def test_create_admin_rejects_duplicate_student_no(db) -> None:
    create_admin(db, student_no="ADM9002", name="李老师", password="StrongPass123")
    with pytest.raises(ValueError, match="已存在"):
        create_admin(db, student_no="ADM9002", name="李老师", password="StrongPass123")


@pytest.mark.parametrize("password", ["short", "        "])
def test_create_admin_rejects_weak_or_blank_password(db, password: str) -> None:
    with pytest.raises(ValueError, match="口令"):
        create_admin(db, student_no="ADM9003", name="王老师", password=password)


@pytest.mark.parametrize(("student_no", "name"), [("", "张老师"), ("ADM9004", "   ")])
def test_create_admin_rejects_empty_identity(db, student_no: str, name: str) -> None:
    with pytest.raises(ValueError, match="不能为空"):
        create_admin(db, student_no=student_no, name=name, password="StrongPass123")
