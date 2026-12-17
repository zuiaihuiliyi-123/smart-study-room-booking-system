"""MySQL 集成/并发测试基座（线 C）。

- 默认 ``pytest`` 不收集本目录（SQLite 快速套件不依赖本机 MySQL，也不增加 skipped 计数）；
- 设置 ``MYSQL_TEST_DATABASE_URL`` 后启用，例如：

  ```bash
  MYSQL_TEST_DATABASE_URL="mysql+pymysql://study_app:pass@127.0.0.1:3306/ssr_test?charset=utf8mb4" \
      pytest -m mysql
  ```

  CI 的 ``backend-mysql`` 任务用 MySQL 8.4 service 自动执行这一档。
- 每个用例 drop_all + create_all 重建全部表，保证并发用例之间完全隔离；
  ``MYSQL_TEST_DATABASE_URL`` 指向的必须是专用测试库（会被清空表结构）。
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401  确保全部 ORM 模型注册到 Base.metadata
from app.core.database import Base

MYSQL_TEST_DATABASE_URL = os.getenv("MYSQL_TEST_DATABASE_URL")

if not MYSQL_TEST_DATABASE_URL:
    collect_ignore_glob = ["*.py"]
else:

    # SQLAlchemy 默认连接池上限为 pool_size(5) + max_overflow(10) = 15；
    # 并发用例中 20 个线程会各自持有连接等待屏障，池子不够会相互阻塞直至超时。
    POOL_SIZE = 25
    MAX_OVERFLOW = 5

    @pytest.fixture()
    def mysql_engine():
        """真实 MySQL 引擎：每个用例重建全部表。"""
        engine = create_engine(
            MYSQL_TEST_DATABASE_URL,
            pool_pre_ping=True,
            pool_size=POOL_SIZE,
            max_overflow=MAX_OVERFLOW,
        )
        Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
        try:
            yield engine
        finally:
            engine.dispose()

    @pytest.fixture()
    def mysql_session_factory(mysql_engine):
        """每线程独立 Session 的会话工厂（并发用例不能用共享 Session）。"""
        return sessionmaker(bind=mysql_engine, autoflush=False, expire_on_commit=False)
