"""创建管理员账户（生产部署初始化使用，不依赖演示种子数据）。

用法（在 backend 目录下，或容器内通过 docker compose exec api 执行）：

    python -m scripts.create_admin --student-no admin --name 张老师 --password '<强口令>'
    python -m scripts.create_admin --student-no admin2 --name 李老师

- 角色固定为「自习室管理员」（R-02）；系统管理员（R-04）本版无业务操作权限。
- 不创建演示账号、不写入任何演示数据；生产库禁止运行 scripts.seed。
- 未提供 --password 时交互式输入（不回显）；口令至少 8 位且不能全为空白。
"""

from __future__ import annotations

import argparse
import getpass
import sys

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models.enums import Role
from app.models.user import User


def create_admin(db: Session, *, student_no: str, name: str, password: str) -> User:
    """在校验通过后写入一名自习室管理员并返回。"""
    student_no = student_no.strip()
    name = name.strip()
    if not student_no or not name:
        raise ValueError("学号/账号与姓名不能为空")
    if len(password) < 8 or not password.strip():
        raise ValueError("口令至少 8 位且不能全为空白")
    exists = db.scalar(select(User).where(User.student_no == student_no))
    if exists is not None:
        raise ValueError(f"学号/账号已存在：{student_no}")
    user = User(
        name=name,
        student_no=student_no,
        password_hash=hash_password(password),
        role=Role.ADMIN.value,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="创建自习室管理员账户（R-02）")
    parser.add_argument("--student-no", required=True, help="登录账号 / 工号")
    parser.add_argument("--name", required=True, help="显示姓名")
    parser.add_argument("--password", help="初始口令（≥8 位）；省略则交互式输入")
    args = parser.parse_args(argv)

    password = args.password
    if not password:
        password = getpass.getpass("请输入初始口令（≥8 位）：")
        confirm = getpass.getpass("请再次输入确认：")
        if password != confirm:
            print("两次输入的口令不一致，已取消。", file=sys.stderr)
            return 1

    with SessionLocal() as db:
        try:
            user = create_admin(
                db, student_no=args.student_no, name=args.name, password=password
            )
        except ValueError as exc:
            print(f"创建失败：{exc}", file=sys.stderr)
            return 1
    print(f"管理员已创建：id={user.id} 账号={user.student_no} 姓名={user.name}")
    print("请妥善保管初始口令，并在首次登录后修改。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
