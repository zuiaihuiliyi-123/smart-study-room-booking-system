"""领域事件订阅者集中注册模块（X2 扩展点）。

新增订阅者：在本模块（或本模块导入的独立模块）用 ``@subscribe("事件名")`` 装饰一个
处理函数，随后在 API 进程（``app.main.create_app``）与独立调度进程
（``app.tasks.run_scheduler.run``）启动时调用 ``register_subscribers()`` 即生效——
核心业务路径不需要改动。

v0.2.0 事件目录：
- ``reservation.slots_released``：唯一释放入口 ``reservation_command_service.release_slots``
  发布，覆盖用户取消 / 管理员强取消 / 违约 / 场地关闭批量取消 / 到期自动结束 5 条路径；
- ``violation.recorded`` / ``violation.revoked``；
- ``waitlist.offered`` / ``waitlist.confirmed`` / ``waitlist.expired``。

线 B 的候补自动递补订阅者（监听 ``reservation.slots_released``）在实现线 B 时接入本模块；
当前仅提供注册入口与扩展契约，不注册任何业务订阅者。
"""

from __future__ import annotations

_REGISTERED = False


def register_subscribers() -> None:
    """注册全部领域事件订阅者；可重复调用（幂等）。

    新增订阅者时在此处导入对应模块（模块级 ``@subscribe`` 在导入时完成注册），
    并按需更新上面的事件目录。
    """
    global _REGISTERED
    if _REGISTERED:
        return
    _REGISTERED = True
