"""场地面审领域服务：场地记录状态流转 + 消费新人确认包保留档位。

普通登记/状态动作仍由基类骨架处理；下面两个动作需要跨模块读取确认包：
- 消费确认包：校验确认包可兑现且占着本场地档位，把档位保留到本场地面审。
- 核验允入人数：对已被占用的档位给出实际允入人数与本轮允许的搭建布局。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services import review as review_service
from app.services.review import CapacityReviewService
from app.store import store


class VenueService(BaseModuleService):
    MODULE = "venue"
    ENTITY = "场地记录"
    OPERATION_TERM = "确认场地"
    ACTION_HOLD = None
    LIST_FIELDS = ["场地名称", "可用档期", "容纳人数", "设施清单", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["场地名称", "可用档期", "容纳人数"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "确认场地": "已确认",
        "提交确认": "待确认",
        "撤回记录": "已撤回",
        "消费确认包": "已确认",
        "核验允入人数": "已确认",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _run_action(self, entry_id: int, action: str,
                    values: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        if action == "消费确认包":
            return self._consume(entry_id, values)
        if action == "核验允入人数":
            return self._inspect(entry_id, values)
        return super()._run_action(entry_id, action, values)

    def _consume(self, entry_id: int,
                 values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        venue = store.find(self.MODULE, entry_id)
        if venue is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        package_id = int(str(values.get("确认包ID") or 0).strip() or 0)
        if package_id <= 0:
            # 未显式指定时，按本场地当前独占档位回查已确认的确认包。
            owner = review_service.slot_owner(
                str(values.get("档期") or venue.get("可用档期") or "").strip(), entry_id)
            if owner is not None:
                package_id = int(owner["id"])
        if package_id <= 0:
            return None, "缺少确认包ID，无法消费"
        slot = str(values.get("档期") or venue.get("可用档期") or "").strip()
        review = CapacityReviewService()
        ok, reason = review.consumable(
            package_id, consumer="venue", venue_id=entry_id, slot=slot, require_hold=True)
        if not ok:
            # 消费失败不改变档位：原有占位仍可查。
            return None, f"确认包不可消费：{reason}"
        package = review.get_entry(package_id) or {}
        venue["已消费确认包ID"] = package_id
        venue["确认包登记编号"] = package.get("登记编号")
        venue["保留档期"] = slot
        venue["保留档位"] = "已保留"
        venue["允入人数"] = package.get("入席人数")
        venue["本轮布局"] = package.get("布置方式")
        venue["确认包人数"] = package.get("承诺人数")
        venue["status"] = "已确认"
        venue["pending"] = False
        venue["abnormal"] = False
        return venue, (f"已消费确认包 {package.get('登记编号')}，保留 {slot}，"
                       f"允入 {package.get('入席人数')} 人")

    def _inspect(self, entry_id: int,
                 values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        venue = store.find(self.MODULE, entry_id)
        if venue is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        slot = str(values.get("档期") or venue.get("可用档期") or "").strip()
        package_id = int(str(values.get("确认包ID") or venue.get("已消费确认包ID") or 0))
        if package_id <= 0:
            owner = review_service.slot_owner(
                str(values.get("档期") or venue.get("可用档期") or "").strip(), entry_id)
            if owner is not None:
                package_id = int(owner["id"])
        if package_id <= 0:
            return None, "该档位没有已消费的确认包，无法核验允入人数"
        review = CapacityReviewService()
        ok, reason = review.consumable(
            package_id, consumer="venue", venue_id=entry_id, slot=slot, require_hold=True)
        if not ok:
            return None, f"确认包不可兑现：{reason}"
        package = review.get_entry(package_id) or {}
        venue["核验档期"] = slot
        venue["允入人数"] = package.get("入席人数")
        venue["本轮布局"] = package.get("布置方式")
        venue["搭建预约资格"] = "可预约"
        return venue, (f"档期 {slot} 已由确认包 {package.get('登记编号')} 占用，"
                       f"允入 {package.get('入席人数')} 人，本轮布局「{package.get('布置方式')}」")
