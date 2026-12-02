"""布置工程领域服务：布置方案状态流转 + 搭建员进场预约。

搭建预约以场地面审消费过的新人确认包为前提：
- 只有确认包可兑现时，才给予后续搭建员进场预约。
- 本轮占位通过后，预约只能按本轮确认的布局办理。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services import review as review_service
from app.services.review import CapacityReviewService
from app.store import store

VENUE = "venue"


class DecorationService(BaseModuleService):
    MODULE = "decoration"
    ENTITY = "布置方案"
    OPERATION_TERM = "确认搭建"
    ACTION_HOLD = None
    LIST_FIELDS = ["设计效果", "材料清单", "搭建日期", "验收情况", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["设计效果", "材料清单", "搭建日期"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "确认搭建": "已确认",
        "提交确认": "待确认",
        "撤回记录": "已撤回",
        "搭建预约": "已确认",
        "试办预约": "待确认",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _run_action(self, entry_id: int, action: str,
                    values: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        if action == "搭建预约":
            return self._book(entry_id, values)
        if action == "试办预约":
            return self._trial(entry_id, values)
        return super()._run_action(entry_id, action, values)

    def _package_context(self, values: dict[str, Any]):
        """读取场地面审已消费的确认包；返回 (venue, package, layout, error)。"""
        venue_id = int(str(values.get("场地记录ID") or 0).strip() or 0)
        if venue_id <= 0:
            return None, None, "", "缺少场地记录ID，无法办理搭建预约"
        venue = store.find(VENUE, venue_id)
        if venue is None:
            return None, None, "", f"场地记录 {venue_id} 不存在或已归档"
        package_id = int(str(values.get("确认包ID") or venue.get("已消费确认包ID") or 0))
        if package_id <= 0:
            return venue, None, "", "该场地没有已消费的确认包，暂不给予搭建预约"
        if venue.get("已消费确认包ID") not in (None, package_id):
            # 场地面审消费后可能被同步更新，按档位回查当前独占包。
            owner = review_service.slot_owner(
                str(values.get("档期") or venue.get("保留档期") or venue.get("可用档期") or "").strip(),
                int(venue["id"]))
            if owner is None or int(owner["id"]) != package_id:
                return venue, None, "", "该场地已消费的是另一份确认包，不能按此预约"
        review = CapacityReviewService()
        package = review.get_entry(package_id)
        if package is None:
            return venue, None, "", f"确认包 {package_id} 不存在"
        ok, reason = review.consumable(
            package_id, consumer="decoration", venue_id=venue_id,
            slot=str(values.get("档期") or "").strip() or None, require_hold=True)
        if not ok:
            return venue, package, "", f"确认包不可兑现：{reason}"
        return venue, package, str(package.get("布置方式") or ""), ""

    def _book(self, entry_id: int,
              values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        venue, package, layout, error = self._package_context(values)
        if error:
            return None, error
        requested = str(values.get("布置方式") or "").strip()
        if requested and requested != layout:
            return None, (f"本轮确认的布局为「{layout}」，搭建预约只能按本轮布局办理，"
                          f"不能按「{requested}」")
        entry["场地记录ID"] = int(venue["id"])
        entry["确认包ID"] = int(package["id"])
        entry["确认包登记编号"] = package.get("登记编号")
        entry["档期"] = package.get("档期")
        entry["搭建布局"] = layout
        entry["进场人数上限"] = package.get("入席人数")
        entry["搭建预约状态"] = "已预约"
        entry["预约依据"] = f"确认包 {package.get('登记编号')} 本轮 {layout}"
        entry["status"] = "已确认"
        entry["pending"] = False
        entry["abnormal"] = False
        return entry, (f"搭建预约成功：{package.get('档期')} / {layout}，"
                       f"进场人数上限 {package.get('入席人数')} 人")

    def _trial(self, entry_id: int,
               values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """试办：不落预约，只按本轮确认包试算某布局是否可办理。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        venue, package, layout, error = self._package_context(values)
        if error:
            return None, error
        review = CapacityReviewService()
        trial_layout = str(values.get("布置方式") or entry.get("设计效果") or "").strip()
        candidate = review.candidates_for(int(package["id"]), trial_layout)
        if candidate is None:
            return None, "确认包引用的场地版本不存在，无法试办"
        if candidate.get("容量", 0) <= 0:
            return None, f"场地当前版本不支持「{trial_layout}」布置"
        if not candidate.get("可兑现"):
            return None, "确认包已失效，无法试办搭建预约"
        if not candidate.get("可容纳"):
            return None, (f"「{trial_layout}」容量 {candidate['容量']} 人"
                          f"低于确认包实际达成 {candidate['实际达成人数']} 人")
        entry["试办布局"] = trial_layout
        entry["试办结果"] = (
            f"可办理：容量 {candidate['容量']} 人，承诺 {candidate['承诺人数']} 人；"
            f"本轮确认布局为「{candidate.get('当前布局')}」"
        )
        entry["试办容量"] = candidate.get("容量")
        return entry, (f"试办通过：{trial_layout} 可容纳 {candidate['容量']} 人；"
                       f"实际预约仍需按本轮布局「{candidate.get('当前布局')}」办理")
