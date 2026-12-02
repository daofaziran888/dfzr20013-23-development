"""人数容量联审领域服务（模块 key：capacity_review）。

婚礼方案只登记"要请多少人"，场地面审只登记"场地能放多少人"。本模块把新人
方案确认稿与场地有效座量放到同一次复核里，产出一份可兑现的"新人确认包"：

- 送审：引用方案与场地，记录本轮用于决定的档期，以及完整可兑现的容量候选
  （人数 + 场地 + 档期 + 布置方式 + 容量五者同源），写入确认包草稿。
- 复核：由系统在新人预先签署的代办授权内，对每个候选给出改版后的实际结果
  （原样入席 / 差额转候补 / 超出作废），选定目标档期后形成实际有效的确认包，
  并在场地侧保留独占档位。同一档位只接受一组已确认的确认包。
- 场地改版：已明确确认的旧包冻结为"当时实际达成的人数与布置"，未确认的回到
  可继续办理；被改版影响的旧包需要重新复核。
- 消费：场地面审、搭建预约分别校验确认包引用、档位、布局与可兑现性，过期或被
  回收的包不再放行。

所有跨模块读写都在一个 store.edit_many 事务里完成，避免把两个版本的值拼成包。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store

MODULE = "capacity_review"
PROPOSAL = "proposal"
VENUE = "venue"
GUEST = "guest_list"
DECORATION = "decoration"

# 确认包状态
DRAFT = "待送审"
SUBMITTED = "已送审"
CONFIRMED = "已确认"
NEEDS_REVIEW = "待重审"
REJECTED = "不通过"
WITHDRAWN = "已撤回"

# 场地档位状态
SLOT_FREE = "可用"
SLOT_HELD = "已保留"
SLOT_RELEASED = "已释放"

# 宾客名册行状态（一行代表一张邀请记录）
GUEST_INVITED = "已邀请"
GUEST_SEATED = "已入席"
GUEST_WAITLIST = "候补"
GUEST_CANCELLED = "已取消"

# 确认包可兑现性
READY = "可兑现"
VOID = "已失效"

NORMAL = "原布景"
SIMPLE = "简版布景"


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _text(value: Any) -> str:
    return str(value or "").strip()


def _venue_by_id(venue_id: int) -> dict[str, Any] | None:
    return next((row for row in store.rows(VENUE) if int(row.get("id", 0)) == venue_id), None)


def _venue_versions(venue: dict[str, Any]) -> list[dict[str, Any]]:
    """一个场地记录的每次"生效版本"就是一次场地改版。

    容量统一写成 {布置方式: 人数}，0 表示该布置在该版本下不可用。
    """
    versions = venue.get("版本历史")
    if isinstance(versions, list) and versions:
        return versions
    slot = _text(venue.get("可用档期"))
    capacity = _int(venue.get("容纳人数"))
    if not slot or not capacity:
        return []
    return [{
        "版本": 1,
        "档期": slot,
        "存量档期": slot,
        "布局": NORMAL,
        "容量": {NORMAL: capacity},
        "在用": True,
    }]


def _version_for_slot(venue: dict[str, Any], slot: str) -> dict[str, Any] | None:
    """场地当前生效、且确实覆盖该档期的版本。"""
    for version in _venue_versions(venue):
        if not version.get("在用"):
            continue
        if _text(version.get("档期")) != slot:
            continue
        return version
    return None


def _capacities(version: dict[str, Any]) -> dict[str, int]:
    raw = version.get("容量")
    if isinstance(raw, dict):
        return {str(name): _int(value) for name, value in raw.items()}
    if isinstance(raw, list):
        return {
            str(item.get("布置方式")): _int(item.get("容量"))
            for item in raw if isinstance(item, dict)
        }
    return {NORMAL: _int(raw)}


def _layout_capacity(version: dict[str, Any], layout: str) -> int:
    return _capacities(version).get(layout, 0)


def _layouts(version: dict[str, Any]) -> list[str]:
    return [name for name, value in _capacities(version).items() if value > 0]


def _slot_state(venue: dict[str, Any], slot: str) -> dict[str, Any] | None:
    slots = venue.get("档位")
    if not isinstance(slots, list):
        return None
    return next((item for item in slots if _text(item.get("档期")) == slot), None)


def _proposal_by_id(proposal_id: int) -> dict[str, Any] | None:
    return next((row for row in store.rows(PROPOSAL)
                 if int(row.get("id", 0)) == proposal_id), None)


def _proposal_count(proposal: dict[str, Any]) -> int:
    return _int(proposal.get("宾客规模"))


def _proposal_slot(proposal: dict[str, Any]) -> str:
    return _text(proposal.get("锁定档期")) or _text(proposal.get("可用档期"))


def _package(package_id: int) -> dict[str, Any] | None:
    return store.find(MODULE, package_id)


def _candidates(package: dict[str, Any]) -> list[dict[str, Any]]:
    value = package.get("容量候选")
    return value if isinstance(value, list) else []


def _grants(package: dict[str, Any]) -> list[dict[str, Any]]:
    value = package.get("代办授权")
    if not isinstance(value, list):
        return []
    return [item if isinstance(item, dict) else {"布置方式": item} for item in value]


def _authorized(package: dict[str, Any], layout: str, slot: str | None = None) -> bool:
    """新人预签的代办授权：可限定布置方式，也可限定档期（例如只指定晚宴档）。"""
    for grant in _grants(package):
        layout_name = _text(grant.get("布置方式"))
        if layout_name not in (layout, "全部"):
            continue
        if grant.get("可改版", True) is False:
            continue
        grant_slot = _text(grant.get("档期"))
        if grant_slot and slot and grant_slot != slot:
            continue
        return True
    return False


def _confirmed_owner(slot: str, exclude_id: int | None = None) -> dict[str, Any] | None:
    """该独占档位上已经确认的确认包；同一档位只接受一组已确认的包。"""
    for row in store.rows(MODULE):
        if int(row.get("id", 0)) == exclude_id:
            continue
        if row.get("status") != CONFIRMED:
            continue
        if _text(row.get("档期")) != slot:
            continue
        if row.get("占位") != SLOT_HELD:
            continue
        return row
    return None


def slot_owner(slot: str, venue_id: int | None = None) -> dict[str, Any] | None:
    """该档位当前保留的已确认确认包；供场地面审/搭建预约在未显式指定时回查。"""
    for row in store.rows(MODULE):
        if row.get("status") != CONFIRMED or row.get("占位") != SLOT_HELD:
            continue
        if _text(row.get("档期")) != slot:
            continue
        if venue_id is not None and _int(row.get("场地记录ID")) != venue_id:
            continue
        return row
    return None


def _hold_slot(venue: dict[str, Any], slot: str, package: dict[str, Any]) -> None:
    slots = venue.setdefault("档位", [])
    if not isinstance(slots, list):
        slots = []
        venue["档位"] = slots
    item = _slot_state(venue, slot)
    if item is None:
        item = {"档期": slot, "状态": SLOT_FREE, "确认包ID": None}
        slots.append(item)
    item["状态"] = SLOT_HELD
    item["确认包ID"] = package["id"]
    item["保留人数"] = package.get("承诺人数")
    item["布置方式"] = package.get("布置方式")
    item["登记编号"] = package.get("登记编号")


def _release_slot(venue: dict[str, Any], slot: str, package_id: int) -> None:
    item = _slot_state(venue, slot)
    if item is None:
        return
    if item.get("确认包ID") not in (None, package_id):
        return
    item["状态"] = SLOT_RELEASED
    item["确认包ID"] = None
    item["原确认包ID"] = package_id
    item.pop("保留人数", None)
    item.pop("布置方式", None)


def _candidate_rows(proposal: dict[str, Any], venue: dict[str, Any],
                    slot: str) -> list[dict[str, Any]]:
    """人数、场地、档期、布置、容量放在同一条候选里，可兑现性整条算。"""
    count = _proposal_count(proposal)
    version = _version_for_slot(venue, slot)
    if version is None:
        return []
    rows = []
    for layout in _layouts(version):
        capacity = _layout_capacity(version, layout)
        seated = min(count, capacity)
        rows.append({
            "布置方式": layout,
            "档期": slot,
            "场地记录ID": int(venue["id"]),
            "场地名称": _text(venue.get("场地名称")),
            "场地版本号": version.get("版本"),
            "容量": capacity,
            "方案人数": count,
            "可容纳": count <= capacity,
            "入席人数": seated,
            "候补人数": max(0, count - capacity),
            "结果": "原样入席" if count <= capacity else "差额转候补",
        })
    return [row for row in rows if row["容量"] > 0]


def _verify(package: dict[str, Any]) -> tuple[bool, str]:
    """确认包当前是否可兑现：人数、场地、档期、布置容量要同时成立。"""
    if package.get("status") not in (SUBMITTED, CONFIRMED, NEEDS_REVIEW):
        return False, f"确认包状态为{package.get('status')}，不能办理"
    if package.get("可兑现") != READY:
        return False, "确认包已失效，需要重新复核后再办理"
    venue = _venue_by_id(_int(package.get("场地记录ID")))
    if venue is None:
        return False, "确认包引用的场地记录不存在或已归档"
    slot = _text(package.get("档期"))
    version = _version_for_slot(venue, slot)
    if version is None:
        return False, "场地当前生效版本已不覆盖该档期"
    if version.get("版本") != package.get("场地版本号"):
        return False, "场地已改版，确认包需要重新复核"
    layout = _text(package.get("布置方式"))
    capacity = _layout_capacity(version, layout)
    committed = _int(package.get("承诺人数"))
    seated = _int(package.get("入席人数"))
    if capacity <= 0:
        return False, f"场地当前版本不支持「{layout}」"
    if committed <= 0 or seated <= 0:
        return False, "确认包没有实际达成的人数"
    if seated > capacity:
        return False, "实际入席人数超过场地该布置下的可布置容量"
    if committed < seated:
        return False, "承诺人数少于实际入席人数"
    return True, "确认包可兑现"


def _mark_void(package: dict[str, Any], reason: str) -> None:
    package["status"] = NEEDS_REVIEW
    package["可兑现"] = VOID
    package["占位"] = SLOT_RELEASED
    package["pending"] = True
    package["abnormal"] = True
    package["重审原因"] = reason


def _guest_records(package: dict[str, Any]) -> list[dict[str, Any]]:
    value = package.get("邀请记录")
    return value if isinstance(value, list) else []


def _seat_guests(package: dict[str, Any], seat_count: int,
                 waitlist_start: int | None = None) -> None:
    """按确认包席位数落位：前 seat_count 张邀请入席，其余保留邀请记录转候补。"""
    guest_rows = store.rows(GUEST)
    guest_by_id = {int(row["id"]): row for row in guest_rows}
    records = _guest_records(package)
    if not records:
        for row in guest_rows:
            if _int(row.get("关联方案ID")) == _int(package.get("方案ID")):
                records.append({"宾客记录ID": int(row["id"]),
                                "原邀请状态": row.get("邀请状态") or GUEST_INVITED})
        package["邀请记录"] = records
    seated = waitlisted = 0
    for order, item in enumerate(records):
        guest = guest_by_id.get(_int(item.get("宾客记录ID")))
        if guest is None:
            continue
        item.setdefault("原邀请状态", guest.get("邀请状态") or GUEST_INVITED)
        guest["关联确认包ID"] = package["id"]
        if order < seat_count:
            guest["邀请状态"] = GUEST_SEATED
            guest["席位安排"] = "已入席"
            guest["待续办"] = False
            guest["候补顺位"] = None
            item["本轮状态"] = "入席"
            seated += 1
        else:
            guest["邀请状态"] = GUEST_WAITLIST
            guest["席位安排"] = "候补席位"
            guest["待续办"] = True
            guest["候补顺位"] = order - seat_count + 1
            item["本轮状态"] = "候补"
            if not item.get("原邀请记录"):
                # 转候补不销毁原邀请：保留同一行与原始邀请状态，可续办。
                item["原邀请记录"] = dict(guest)
            waitlisted += 1
    package["入席人数"] = seated
    package["候补人数"] = waitlisted


def _snapshot(package: dict[str, Any], version: dict[str, Any], capacity: int,
              layout: str, slot: str, venue: dict[str, Any]) -> None:
    """把本次复核实际达成的五要素（人数/场地/档期/布置/容量）一起写入确认包。"""
    package["场地版本号"] = version.get("版本")
    package["档期"] = slot
    package["布置方式"] = layout
    package["实际容量"] = capacity
    package["场地名称"] = _text(venue.get("场地名称"))
    package["场地有效座量"] = {
        "场地记录ID": int(venue["id"]),
        "场地名称": _text(venue.get("场地名称")),
        "档期": slot,
        "版本": version.get("版本"),
        "容量": dict(_capacities(version)),
    }
    package["冻结快照"] = {
        "人数": package.get("承诺人数"),
        "场地名称": _text(venue.get("场地名称")),
        "档期": slot,
        "布置方式": layout,
        "容量": capacity,
        "场地版本号": version.get("版本"),
    }


def _view(row: dict[str, Any]) -> dict[str, Any]:
    view = dict(row)
    view["可兑现性"] = view.get("可兑现")
    view["容量候选"] = _candidates(row)
    return view


def _latest_version(venue: dict[str, Any], slot: str) -> dict[str, Any] | None:
    """该档期上最近写入的版本（不论是否仍在用），用于容量表续写。"""
    matches = [v for v in _venue_versions(venue) if _text(v.get("档期")) == slot]
    if not matches:
        return None
    return max(matches, key=lambda v: _int(v.get("版本")))


def _apply_version(venue: dict[str, Any], slot: str, capacities: dict[str, int],
                   reason: str) -> dict[str, Any]:
    """在一次场地改版里追加一个"在用"版本。

    capacities 形如 {布置方式: 人数}；0 表示该布置在改版后不可用。新版本继承该
    档期上一版本的容量表，因此同一档期的多个布置是同一个版本，不能跨版本拼包。
    """
    number = max((_int(v.get("版本")) for v in _venue_versions(venue)), default=0) + 1
    versions = venue.setdefault("版本历史", [])
    if not isinstance(versions, list):
        versions = []
        venue["版本历史"] = versions
    previous = _latest_version(venue, slot)
    merged = dict(_capacities(previous)) if previous else {}
    merged.update({str(name): _int(value) for name, value in capacities.items()})
    version = {
        "版本": number,
        "档期": slot,
        "存量档期": _text(previous.get("存量档期")) if previous else slot,
        "布局": next((name for name, value in capacities.items() if value), NORMAL),
        "容量": merged,
        "在用": True,
        "说明": reason,
    }
    for old in versions:
        old["在用"] = False
    versions.append(version)
    venue["生效版本"] = f"v{number}"
    venue["可用档期"] = slot
    venue["容纳人数"] = _layout_capacity(version, NORMAL) or max(_capacities(version).values())
    if _slot_state(venue, slot) is None:
        venue.setdefault("档位", []).append({"档期": slot, "状态": SLOT_FREE, "确认包ID": None,
                                            "版本": number})
    else:
        item = _slot_state(venue, slot)
        item["版本"] = number
        if item.get("状态") == SLOT_RELEASED:
            # 档位重新可用；曾经的确认包记录仍留在原确认包里可查。
            item["状态"] = SLOT_FREE
    return version


def revise_venue(venue_id: int, *, layout: str, capacity: int, slot: str | None = None,
                 reason: str = "场地更正") -> tuple[dict[str, Any] | None, str]:
    """单布置的场地更正（内部复用多布置入口）。"""
    return revise_venue_capacities(venue_id, {layout: capacity}, slot=slot, reason=reason)


def _sync_packages(venue: dict[str, Any]) -> None:
    """场地改版后同步依赖包。

    - 已明确确认的旧包：仍显示当时实际达成的人数与布置（冻结快照不变）；新版本
      还能兑现就继续有效，兑现不了就释放档位、标记失效但仍保留确认记录。
    - 未确认的包：回到可继续办理的状态，场地版本对齐到新版本。
    """
    venue_id = int(venue["id"])
    slot_now = _text(venue.get("可用档期"))
    for row in store.rows(MODULE):
        if _int(row.get("场地记录ID")) != venue_id:
            continue
        slot = _text(row.get("档期"))
        version = _version_for_slot(venue, slot)
        if row.get("status") == CONFIRMED:
            committed = _int(row.get("承诺人数"))
            achieved = _int(row.get("入席人数")) or committed
            layout = _text(row.get("布置方式"))
            capacity = _layout_capacity(version, layout) if version else 0
            if version is not None and capacity >= achieved:
                # 新版本仍能兑现：保留原占位，快照保持确认当时的人数与布置。
                row["场地版本号"] = version.get("版本")
                row["可兑现"] = READY
                row["占位"] = SLOT_HELD
                continue
            # 场地改版后兑现不了：释放档位，但保留"当时实际达成"的记录。
            _release_slot(venue, slot, int(row["id"]))
            row["可兑现"] = VOID
            row["占位"] = SLOT_RELEASED
            row["失效原因"] = (
                f"场地更正为 {slot_now}，原 {slot} / {layout} 已无法兑现；"
                "历史确认记录保留当时达成结果"
            )
            row["abnormal"] = True
            row["pending"] = True
            continue
        if row.get("status") in (DRAFT, SUBMITTED):
            if version is None:
                _mark_void(row, f"场地当前版本已不覆盖档期 {slot}")
                continue
            row["场地版本号"] = version.get("版本")
            row["场地有效座量"] = {
                "场地记录ID": venue_id,
                "场地名称": _text(venue.get("场地名称")),
                "档期": slot,
                "版本": version.get("版本"),
                "容量": dict(_capacities(version)),
            }
            proposal = _proposal_by_id(_int(row.get("方案ID")))
            if proposal is not None:
                row["容量候选"] = _candidate_rows(proposal, venue, slot)
            row["场地改版提示"] = f"场地已更正为 {slot_now}，请按新版本复核"
            row["可兑现"] = None
            row["pending"] = True
            row["abnormal"] = False


def revise_venue_capacities(
    venue_id: int, capacities: dict[str, int], *, slot: str | None = None,
    reason: str = "场地更正",
) -> tuple[dict[str, Any] | None, str]:
    """同一次场地复核写入多个布置的容量（例如原布景 108 / 简版布景 122）。

    这些容量属于同一个场地版本，确认包只能取这一整个版本，不能跨版本拼值。
    """
    with store.edit_many(VENUE, MODULE, GUEST):
        venue = next((row for row in store.rows(VENUE)
                      if int(row.get("id", 0)) == int(venue_id)), None)
        if venue is None:
            return None, f"场地记录 {venue_id} 不存在或已归档"
        target_slot = _text(slot) or _text(venue.get("可用档期"))
        if not target_slot:
            return None, "场地记录没有可用档期，无法更正"
        if not capacities:
            return None, "未指定任何布置容量"
        version = _apply_version(venue, target_slot, capacities, reason)
        _sync_packages(venue)
        return _view({
            "id": int(venue["id"]),
            "status": venue.get("status"),
            "场地名称": _text(venue.get("场地名称")),
            "档期": target_slot,
            "版本": version,
            "档位": list(venue.get("档位") or []),
            "可兑现性": None,
        }), (
            f"场地已更正为 {target_slot} / "
            + "、".join(f"{name} {value} 人" for name, value in capacities.items())
        )


def revise_slot_capacity(venue_id: int, package_id: int, *, layout: str,
                         capacity: int) -> tuple[dict[str, Any] | None, str]:
    """复核之后单独核准的容量档（例如同一次复核里的简版布景）。

    写入同一场地版本的容量表，并同步依赖包：本轮已确认的包保持本轮布局。
    """
    return revise_venue_capacities(
        venue_id, {layout: capacity}, reason=f"确认包 {package_id} 复核核准")


class CapacityReviewService(BaseModuleService):
    MODULE = MODULE
    ENTITY = "确认包"
    OPERATION_TERM = "提交联审"
    LIST_FIELDS = ["方案ID", "场地记录ID", "档期", "承诺人数", "布置方式", "可兑现", "占位", "备注说明"]
    REQUIRED_FIELDS = []
    STATUS_ORDER = [DRAFT, SUBMITTED, CONFIRMED, NEEDS_REVIEW, REJECTED, WITHDRAWN]
    ACTION_RULES = {
        "提交联审": SUBMITTED,
        "执行复核": CONFIRMED,
        "标记不通过": REJECTED,
        "撤回确认包": WITHDRAWN,
    }
    NEGATIVE_ACTIONS = ["标记不通过", "撤回确认包"]

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        row = _package(entry_id)
        return _view(row) if row else None

    def list_entries(self, **kwargs):
        rows, total = super().list_entries(**kwargs)
        return [_view(row) for row in rows], total

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        """登记 = 送审：保存新人确认包（草稿），候选已经与场地座量同源。"""
        with store.edit_many(MODULE, PROPOSAL, VENUE, GUEST):
            return self._create_entry(values)

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [field for field in ("方案ID", "场地记录ID")
                   if _int(values.get(field)) <= 0]
        if missing:
            return None, missing
        proposal = _proposal_by_id(_int(values["方案ID"]))
        if proposal is None or proposal.get("status") not in ("已确认", "待确认"):
            return None, ["方案ID"]
        venue = _venue_by_id(_int(values["场地记录ID"]))
        if venue is None or venue.get("status") not in ("已确认", "待确认"):
            return None, ["场地记录ID"]
        slot = (_text(values.get("档期"))
                or _proposal_slot(proposal)
                or _text(venue.get("可用档期")))
        version = _version_for_slot(venue, slot)
        if version is None:
            return None, ["档期"]
        count = _proposal_count(proposal)
        if count <= 0:
            return None, ["方案ID"]
        rows = store.rows(MODULE)
        package_id = max((_int(row.get("id")) for row in rows), default=0) + 1
        package: dict[str, Any] = {
            "id": package_id,
            "status": DRAFT,
            "pending": True,
            "abnormal": False,
            "方案ID": int(proposal["id"]),
            "场地记录ID": int(venue["id"]),
            "场地名称": _text(venue.get("场地名称")),
            "决定档期": slot,
            "档期": slot,
            "承诺人数": count,
            "场地版本号": version.get("版本"),
            "布置方式": None,
            "可兑现": None,
            "占位": SLOT_FREE,
            "登记编号": _text(values.get("登记编号")) or f"CAPA-{package_id:04d}",
            "负责人": _text(values.get("负责人")) or "策划师",
            "备注说明": _text(values.get("备注说明")),
            "方案确认稿": {
                "方案ID": int(proposal["id"]),
                "婚礼主题": _text(proposal.get("婚礼主题")),
                "宾客规模": count,
                "确认状态": _text(proposal.get("status")),
            },
            "场地有效座量": {
                "场地记录ID": int(venue["id"]),
                "场地名称": _text(venue.get("场地名称")),
                "档期": slot,
                "版本": version.get("版本"),
                "容量": dict(_capacities(version)),
            },
            "容量候选": _candidate_rows(proposal, venue, slot),
            "选择布置": _text(values.get("选择布置")),
            "代办授权": [
                item if isinstance(item, dict) else {"布置方式": _text(item), "可改版": True}
                for item in (values.get("代办授权") or [])
            ],
            "授权状态": "已签署" if values.get("代办授权") else "未提供",
            "邀请记录": [],
            "入席人数": None,
            "候补人数": None,
            "重审原因": None,
            "冻结快照": None,
        }
        rows.append(package)
        return _view(package), []

    def run_action(self, entry_id: int, action: str,
                   values: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str]:
        with store.edit_many(MODULE, PROPOSAL, VENUE, GUEST, DECORATION):
            return self._run_action(entry_id, action, values or {})

    def _run_action(self, entry_id: int, action: str,
                    values: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str]:
        row = _package(entry_id)
        if row is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        values = values or {}
        handler = {
            "提交联审": self._submit,
            "执行复核": self._review,
            "标记不通过": self._reject,
            "撤回确认包": self._withdraw,
        }.get(action)
        if handler is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        return handler(row, values)  # type: ignore[return-value]

    def _submit(self, package: dict[str, Any], values: dict[str, Any]) -> tuple[dict[str, Any], str]:
        """送审：原确认包保留，按场地同步后的真实档位刷新候选。"""
        if package.get("status") not in (DRAFT, NEEDS_REVIEW):
            return None, f"确认包状态为{package.get('status')}，不能重复送审"
        venue = _venue_by_id(_int(package.get("场地记录ID")))
        if venue is None:
            return None, "场地记录不存在，无法送审"
        slot = _text(values.get("档期")) or _text(package.get("决定档期")) or _text(package.get("档期"))
        version = _version_for_slot(venue, slot)
        if version is None:
            return None, f"场地当前版本不覆盖档期 {slot}，原确认包保留待改期"
        owner = _confirmed_owner(slot, exclude_id=int(package["id"]))
        if owner is not None:
            return None, (f"档期 {slot} 已由确认包 {owner.get('登记编号')} 独占；"
                          "本次送审未创建占位，已有占位仍可查")
        proposal = _proposal_by_id(_int(package.get("方案ID")))
        if proposal is None:
            return None, "方案记录不存在，无法送审"
        package["方案确认稿"] = {
            "方案ID": int(proposal["id"]),
            "婚礼主题": _text(proposal.get("婚礼主题")),
            "宾客规模": _proposal_count(proposal),
            "确认状态": _text(proposal.get("status")),
        }
        package["承诺人数"] = _proposal_count(proposal)
        package["决定档期"] = slot
        package["容量候选"] = _candidate_rows(proposal, venue, slot)
        package["场地有效座量"] = {
            "场地记录ID": int(venue["id"]),
            "场地名称": _text(venue.get("场地名称")),
            "档期": slot,
            "版本": version.get("版本"),
            "容量": dict(_capacities(version)),
        }
        package["场地版本号"] = version.get("版本")
        package["status"] = SUBMITTED
        package["pending"] = True
        package["abnormal"] = False
        package["可兑现"] = None
        package["重审原因"] = None
        return package, f"已送审：{len(_candidates(package))} 个候选按场地当前版本复核"

    def _review(self, package: dict[str, Any], values: dict[str, Any]) -> tuple[dict[str, Any], str]:
        """复核：在代办授权内选定布置，形成实际有效的确认包并保留档位。"""
        if package.get("status") not in (DRAFT, SUBMITTED, NEEDS_REVIEW):
            return None, f"确认包状态为{package.get('status')}，不能复核"
        venue = _venue_by_id(_int(package.get("场地记录ID")))
        if venue is None:
            return None, "场地记录不存在，无法复核"
        slot = _text(values.get("档期")) or _text(package.get("决定档期")) or _text(package.get("档期"))
        version = _version_for_slot(venue, slot)
        if version is None:
            return None, f"场地当前版本不覆盖档期 {slot}，请改期后重新送审"
        proposal = _proposal_by_id(_int(package.get("方案ID")))
        if proposal is None:
            return None, "方案记录不存在，无法复核"
        count = _proposal_count(proposal)
        candidates = _candidate_rows(proposal, venue, slot)
        chosen = _text(values.get("布置方式")) or _text(package.get("选择布置"))
        if not chosen:
            chosen = _text(package.get("布置方式"))
        if not chosen:
            feasible = [item for item in candidates if item.get("可容纳")]
            chosen = feasible[0]["布置方式"] if feasible else ""
        capacity = _layout_capacity(version, chosen)
        owner = _confirmed_owner(slot, exclude_id=int(package["id"]))
        if owner is not None:
            return None, (f"档期 {slot} 已由确认包 {owner.get('登记编号')} 独占；"
                          "本次复核未创建占位，重复提交失败时已有占位仍可查")
        if capacity <= 0:
            return None, f"场地当前版本不支持「{chosen}」布置，未形成确认包"
        if count > capacity and not _authorized(package, chosen, slot):
            return None, (f"「{chosen}」容量 {capacity} 人低于方案 {count} 人，"
                          "且新人未就此改版签署代办授权")
        package["授权使用"] = {
            "布置方式": chosen,
            "授权依据": next((g for g in _grants(package)
                              if _text(g.get("布置方式")) in (chosen, "全部")), None),
            "超出原方案人数": max(0, count - capacity),
        }
        # 形成确认包：人数、场地、档期、布置、容量同源，不拼两个版本的值。
        package["方案确认稿"] = {
            "方案ID": int(proposal["id"]),
            "婚礼主题": _text(proposal.get("婚礼主题")),
            "宾客规模": count,
            "确认状态": _text(proposal.get("status")),
        }
        package["承诺人数"] = count
        package["容量候选"] = candidates
        package["可兑现"] = READY
        package["占位"] = SLOT_HELD
        package["决定档期"] = slot
        package["status"] = CONFIRMED
        package["pending"] = False
        package["abnormal"] = False
        package["重审原因"] = None
        package["失效原因"] = None
        _snapshot(package, version, capacity, chosen, slot, venue)
        _seat_guests(package, min(count, capacity))
        package["获准人数"] = min(count, capacity)
        package["未入席人数"] = max(0, count - capacity)
        _hold_slot(venue, slot, package)
        return package, (
            f"复核完成：{count} 人 / {slot} / {chosen}（容量 {capacity}）；"
            f"入席 {package['入席人数']} 人、候补 {package['候补人数']} 人"
        )

    def _reject(self, package: dict[str, Any], values: dict[str, Any]) -> tuple[dict[str, Any], str]:
        if package.get("status") == CONFIRMED:
            return None, "已确认的确认包不能直接标记不通过"
        package["status"] = REJECTED
        package["pending"] = True
        package["abnormal"] = True
        package["可兑现"] = VOID
        return package, "确认包已标记不通过，方案保留可继续办理"

    def _withdraw(self, package: dict[str, Any], values: dict[str, Any]) -> tuple[dict[str, Any], str]:
        if package.get("status") == CONFIRMED:
            venue = _venue_by_id(_int(package.get("场地记录ID")))
            if venue is not None:
                _release_slot(venue, _text(package.get("档期")), int(package["id"]))
        package["占位"] = SLOT_RELEASED
        package["status"] = WITHDRAWN
        package["pending"] = False
        package["abnormal"] = True
        package["可兑现"] = VOID
        return package, "确认包已撤回，档位已释放"

    # ---- 供场地面审、搭建预约消费 ----
    def consumable(self, package_id: int, *, consumer: str, venue_id: int | None = None,                   slot: str | None = None, layout: str | None = None,
                   require_hold: bool = False) -> tuple[bool, str]:
        package = _package(package_id)
        if package is None:
            return False, f"确认包 {package_id} 不存在"
        if venue_id is not None and _int(package.get("场地记录ID")) != venue_id:
            return False, "确认包引用的不是本场地记录"
        if slot is not None and _text(package.get("档期")) != slot:
            return False, "确认包锁定的是其他档期"
        if layout is not None and _text(package.get("布置方式")) != layout:
            return False, f"确认包本轮布局为「{package.get('布置方式')}」，不能按「{layout}」办理"
        if require_hold and package.get("占位") != SLOT_HELD:
            return False, "确认包未在本场地保留档位"
        return _verify(package)

    def candidates_for(self, package_id: int, layout: str) -> dict[str, Any] | None:
        """复核后的候选：供搭建预约试办原布景 / 简版布景。"""
        package = _package(package_id)
        if package is None:
            return None
        venue = _venue_by_id(_int(package.get("场地记录ID")))
        if venue is None:
            return None
        slot = _text(package.get("档期"))
        version = _version_for_slot(venue, slot)
        if version is None:
            return None
        capacity = _layout_capacity(version, layout)
        committed = _int(package.get("承诺人数"))
        achieved = _int(package.get("入席人数")) or _int(package.get("获准人数")) or committed
        return {
            "确认包ID": int(package_id),
            "档期": slot,
            "布置方式": layout,
            "容量": capacity,
            "承诺人数": committed,
            "实际达成人数": _int(package.get("入席人数")),
            "可容纳": capacity >= achieved,
            "可兑现": package.get("可兑现") == READY,
            "当前布局": package.get("布置方式"),
            "本轮布局": layout == _text(package.get("布置方式")),
        }
