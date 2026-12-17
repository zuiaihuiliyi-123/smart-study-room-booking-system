from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """应用配置：可通过 backend/.env 覆盖。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "智慧自习室预约与管理系统"
    api_v1_prefix: str = "/api/v1"
    debug: bool = False
    # 生产环境标识：APP_ENV=production 时关闭 /docs、/openapi.json、/redoc。
    app_env: str = "development"
    # 接口限流（按 IP、60 秒固定窗口）；多 worker 部署下由数据库计数共享。
    login_rate_limit_per_minute: int = 10
    register_rate_limit_per_minute: int = 5
    # 统一业务时间口径：数据库存 Asia/Shanghai 的 naive datetime（MySQL DATETIME），
    # 前端按本地时间展示；禁止混用服务器本地时区与 UTC。
    app_timezone: str = "Asia/Shanghai"

    database_url: str = (
        "mysql+pymysql://root:password@127.0.0.1:3306/smart_study_room?charset=utf8mb4"
    )
    # 连接池显式配置：避免默认池在考试周高并发下不可控。
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_timeout: int = 30
    db_pool_recycle_seconds: int = 3600
    # MySQL 死锁/锁等待重试（SQLite 测试库的 database is locked 也复用该策略）。
    db_retry_attempts: int = 3
    db_retry_base_delay_ms: int = 50

    jwt_secret_key: str = "change-me-in-env"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 120

    cors_origins: list[str] = [
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ]

    # ---- 业务参数（需求规格说明书 BR-001～BR-009，均待业务确认） ----
    # 2026-11-07 业务确认：预约粒度由 30 分钟调整为 5 分钟。
    reservation_granularity_minutes: int = 5
    # 看板占用率仍按 30 分钟统计块展示，与预约粒度解耦，避免改变既有统计口径。
    dashboard_block_minutes: int = 30
    advance_booking_days: int = 7
    max_reservation_hours: int = 4
    daily_reservation_limit: int = 2
    checkin_early_minutes: int = 15
    checkin_late_minutes: int = 15
    cancel_before_minutes: int = 30
    violation_threshold: int = 3
    restriction_days: int = 7
    dashboard_refresh_seconds: int = 10
    # 看板服务端短缓存：10 秒轮询时把同一窗口内的并发查询合并，降低考试周 QPS。
    dashboard_cache_seconds: int = 10
    # APScheduler：错过触发后的宽限、任务失败重试与退避。
    scheduler_misfire_grace_seconds: int = 60
    scheduler_task_retries: int = 2
    scheduler_retry_delay_seconds: int = 5
    # ST-063：已处理投诉超过该天数未关闭则自动关闭（候选 7 天，BR-014 相关，待确认）
    complaint_close_days: int = 7
    # ---- 候补排队 MVP（v0.2.0 工作线 B） ----
    #: 功能开关：默认关闭；关闭时候补接口不可用，预约 / 取消 / 选座保持基线行为。
    #: 优先资格时长与每人活跃候补上限读取系统规则参数
    #: ``waitlist_offer_minutes`` / ``waitlist_max_active``（见 core/policy.py，默认 10 分钟 / 2 条）。
    waitlist_enabled: bool = False
    # ---- 注册策略（A2） ----
    #: 是否开放学生自助注册；关闭后由管理员批量开户（课程演示默认开放）。
    registration_enabled: bool = True
    #: 可选学籍白名单：逗号 / 分号分隔的学号；留空表示不限制。
    registration_whitelist: str = ""
    # ---- 登录失败锁定（B5） ----
    #: 窗口内允许的连续失败次数，达到即锁定。
    login_max_failures: int = 5
    #: 失败计数窗口（分钟）；窗口外的失败重新计数。
    login_failure_window_minutes: int = 15
    #: 锁定时长（分钟）。
    login_lock_minutes: int = 15
    #: 登录失败计数的保留天数；超期由定时任务清理，防止随机学号撑大表（Q4-02）。
    login_attempt_retention_days: int = 30
    # 测试环境通过环境变量关闭定时任务，避免后台任务连接真实数据库
    scheduler_enabled: bool = True
    # 独立调度进程在 MySQL 上持有的单实例咨询锁名（SELECT GET_LOCK）。
    scheduler_lock_name: str = "ssr_scheduler"

    # ---- 可观测性与健康检查（线 C） ----
    #: 应用日志级别（DEBUG/INFO/WARNING/ERROR）；uvicorn 自身日志级别由启动参数决定。
    log_level: str = "INFO"
    #: true 时应用日志输出单行 JSON（容器/生产环境）；默认文本格式便于本地开发与 pytest。
    log_json: bool = False
    #: 慢请求告警阈值（毫秒），超过时访问日志记为 WARNING。
    slow_request_threshold_ms: int = 200
    #: /health/ready 是否把调度心跳作为就绪条件（Web 与调度分进程部署时设为 true）。
    health_require_scheduler: bool = False
    #: 调度心跳允许的最大间隔（秒）；超过视为调度器停摆。
    scheduler_heartbeat_timeout_seconds: int = 300

    # ---- X1 规则参数中心（system_configs 覆盖值） ----
    #: 进程内缓存规则参数覆盖值的有效秒数；写入后本进程立即失效，API 与 scheduler 两进程 ≤ 该值收敛。
    system_config_cache_seconds: int = 10
    #: 以下为 v0.2.0 新增规则（候补递补 / 违约申诉）的默认值，仅作默认回落；运行时可被系统管理员覆盖。
    waitlist_offer_minutes: int = 10
    waitlist_max_active: int = 2
    appeal_window_days: int = 7

    #: JWT 密钥的安全占位符：出现在配置中即视为未替换，启动校验会拒绝。
    JWT_SECRET_PLACEHOLDER: str = "change-me-in-env"
    #: HMAC-SHA256 推荐密钥长度（RFC 7518 §3.2）。
    JWT_SECRET_MIN_BYTES: int = 32

    def validate_security(self) -> None:
        """启动期安全校验：JWT 密钥不得为公开占位符且长度需达标（§2.1 不得绕过认证）。

        缺失 ``.env`` 或密钥仍为默认占位符时，应用直接拒绝启动，
        避免任何人用该公开常量伪造任意用户（含管理员）的令牌。
        """
        key = self.jwt_secret_key or ""
        if not key or key == self.JWT_SECRET_PLACEHOLDER:
            raise RuntimeError(
                "JWT_SECRET_KEY 未配置或仍为默认占位符，拒绝启动。"
                "请在 backend/.env 中设置一个足够长的随机字符串"
                "（建议 openssl rand -hex 32）。"
            )
        if len(key.encode("utf-8")) < self.JWT_SECRET_MIN_BYTES:
            raise RuntimeError(
                f"JWT_SECRET_KEY 长度不足 {self.JWT_SECRET_MIN_BYTES} 字节，"
                "不满足 HMAC-SHA256 的安全要求（RFC 7518 §3.2）。"
            )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
