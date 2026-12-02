"""宾客名册领域服务：状态流转 + 候补宾客在有新空位时续办。

确认包把超额宾客转为候补时会保留原邀请记录（同一行、原邀请状态、候补顺位）。
场地后续释放出更多座位时，可在这里按顺位续办，不需要重新发邀请。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.review import CapacityReviewService, _layout_capacity, _version_for_slot
from app.store import store


class GuestListService(BaseModuleService):
    MODULE = "guest_list"
    ENTITY = "宾客信息"
    OPERATION_TERM = "安排席位"
    ACTION_HOLD = None
    LIST_FIELDS = ["宾客姓名", "关系分类", "席位安排", "邀请状态", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["宾客姓名", "关系分类", "席位安排"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "安排席位": "已确认",
        "提交确认": "待确认",
        "撤回记录": "已撤回",
        "续办候补": "已确认",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

    def run_action(self, entry_id: int, action: str,
                   values: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str]:
        # 续办候补要同时改宾客行和确认包的邀请记录，放进同一个写事务。
        with store.edit_many(self.MODULE, "capacity_review"):
            return self._run_action(entry_id, action, values or {})

    def _run_action(self, entry_id: int, action: str,
                    values: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str]:
        if action == "续办候补":
            return self._resume(entry_id, values or {})
        return super()._run_action(entry_id, action, values or {})

    def _resume(self, entry_id: int,
                values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """有空位时续办：把该确认包最早顺位的候补宾客转为入席。"""
        guest = store.find(self.MODULE, entry_id)
        if guest is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if guest.get("邀请状态") != "候补":
            return None, "该宾客当前不是候补状态，无需续办"
        package_id = int(str(values.get("确认包ID") or guest.get("关联确认包ID") or 0))
        if package_id <= 0:
            guest["关联确认包ID"] = None
            return None, "缺少确认包ID，无法核验空位"
        review = CapacityReviewService()
        package = review.get_entry(package_id)
        if package is None:
            return None, f"确认包 {package_id} 不存在或已归档"
        ok, reason = review.consumable(
            package_id, consumer="guest_list",
            venue_id=int(package.get("场地记录ID") or 0),
            slot=str(package.get("档期") or ""), require_hold=True)
        if not ok:
            return None, f"确认包不可兑现：{reason}"
        package = store.find("capacity_review", package_id)
        if package is None:
            return None, f"确认包 {package_id} 不存在或已归档"
        venue = store.find("venue", int(package.get("场地记录ID")))
        if venue is None:
            return None, "确认包引用的场地记录不存在，无法核验空位"
        version = _version_for_slot(venue, str(package.get("档期")))
        if version is None:
            return None, "场地当前版本不覆盖确认包档期"
        capacity = _layout_capacity(version, str(package.get("布置方式")))
        seated = int(package.get("入席人数") or 0)
        spare = capacity - seated
        if spare <= 0:
            return None, f"本轮没有空位：容量 {capacity} 人，已入席 {seated} 人"
        guest["邀请状态"] = "已入席"
        guest["席位安排"] = "已入席"
        guest["待续办"] = False
        guest["候补顺位"] = None
        guest["关联确认包ID"] = package_id
        # 同步确认包里的邀请记录：原邀请记录保留，本轮状态改为入席。
        for record in package.get("邀请记录") or []:
            if int(record.get("宾客记录ID") or 0) == entry_id:
                record["本轮状态"] = "入席"
                break
        else:
            (package.setdefault("邀请记录", [])).append(
                {"宾客记录ID": entry_id, "原邀请状态": "已邀请", "本轮状态": "入席"})
        package["入席人数"] = seated + 1
        waitlisted = int(package.get("候补人数") or 0)
        package["候补人数"] = max(0, waitlisted - 1)
        package["未入席人数"] = max(0, int(package.get("承诺人数") or 0) - (seated + 1))
        guest["续办结果"] = f"已按原邀请记录续办，{package.get('档期')} 入席"
        return guest, (f"宾客已续办入席：容量 {capacity} 人，剩余空位 "
                       f"{spare - 1} 个")
