"""婚礼方案领域服务：方案书状态流转 + 提交新人确认包联审。

方案本身只登记"要请多少人"；送审时把方案确认稿和场地有效座量一起交给人数
容量联审，由后者形成可兑现的新人确认包。方案侧只保留引用关系，不复制容量值。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.review import CapacityReviewService
from app.store import store


class ProposalService(BaseModuleService):
    MODULE = "proposal"
    ENTITY = "方案书"
    OPERATION_TERM = "提交方案"
    ACTION_HOLD = None
    LIST_FIELDS = ["婚礼主题", "场地类型", "宾客规模", "预算总额", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["婚礼主题", "场地类型", "宾客规模"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "提交方案": "已确认",
        "提交确认": "待确认",
        "撤回记录": "已撤回",
        "提交联审": "已确认",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _run_action(self, entry_id: int, action: str,
                    values: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str]:
        if action == "提交联审":
            return self._submit_review(entry_id, values or {})
        return super()._run_action(entry_id, action, values or {})

    def _submit_review(self, entry_id: int,
                       values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """把本方案与指定场地一起送人数容量联审，生成新的确认包。"""
        values = dict(values)
        values["方案ID"] = entry_id
        review = CapacityReviewService()
        package, missing = review.create_entry(values)
        if package is None:
            return None, f"联审送审缺少：{'、'.join(missing)}"
        proposal = store.find(self.MODULE, entry_id)
        assert proposal is not None
        proposal["联审确认包ID"] = package["id"]
        proposal["联审登记编号"] = package["登记编号"]
        proposal["联审状态"] = package["status"]
        package_id = int(package["id"])
        message = (f"方案已送人数容量联审，确认包 {package['登记编号']} 已生成"
                   f"（{package['承诺人数']} 人 / {package['档期']}）")
        entry = dict(proposal)
        entry["确认包"] = review.get_entry(package_id)
        return entry, message
