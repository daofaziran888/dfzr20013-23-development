"""人数容量联审接口：确认包查询、送审/复核、场地更正与消费核验。

除通用资源动作之外，这里补几个需要带业务参数的专用入口，方便送审页与服务
端在同一份确认包上操作；所有领域判断仍在 app/services/review.py。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.schemas import ActionResult
from app.services import service_for
from app.services import review as review_service

router = APIRouter(prefix="/api/capacity_review", tags=["人数容量联审"])


def _service():
    service = service_for(review_service.MODULE)
    if service is None:
        raise HTTPException(status_code=404, detail="人数容量联审模块未注册")
    return service


@router.get("/packages", response_model=list[dict])
def list_packages(
    status: str | None = Query(default=None),
    venue_id: int | None = Query(default=None),
) -> list[dict[str, Any]]:
    """确认包列表；刷新或重新进入送审页时从这里恢复原确认包。"""
    service = _service()
    rows, _ = service.list_entries(page=1, size=10_000, status=status)
    if venue_id is not None:
        rows = [row for row in rows if int(row.get("场地记录ID") or 0) == venue_id]
    return rows


@router.get("/packages/{package_id}", response_model=dict)
def get_package(package_id: int) -> dict[str, Any]:
    service = _service()
    entry = service.get_entry(package_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"确认包 {package_id} 不存在或已归档")
    return entry


@router.post("/packages", response_model=ActionResult)
def open_package(values: dict[str, Any]) -> ActionResult:
    """送审建档：把新人方案确认稿和场地有效座量一起写入同一个确认包。"""
    service = _service()
    package, missing = service.create_entry(values)
    if package is None:
        return ActionResult(ok=False, message=f"缺少必填字段：{'、'.join(missing)}")
    return ActionResult(ok=True, message="确认包已建档，等待提交联审", entry=package)


@router.post("/packages/{package_id}/submit", response_model=ActionResult)
def submit_package(package_id: int) -> ActionResult:
    package, message = _service().run_action(package_id, "提交联审")
    return ActionResult(ok=package is not None, message=message, entry=package)


@router.post("/packages/{package_id}/review", response_model=ActionResult)
def review_package(package_id: int, values: dict[str, Any]) -> ActionResult:
    """执行复核：在代办授权内选定档期与布置，形成实际有效的确认包。"""
    package, message = _service().run_action(package_id, "执行复核", values)
    return ActionResult(ok=package is not None, message=message, entry=package)


@router.post("/venue/{venue_id}/revision", response_model=ActionResult)
def revise_venue(venue_id: int, values: dict[str, Any]) -> ActionResult:
    """场地更正：一次写入同一版本的多个布置容量（如原布景 108 / 简版 122）。"""
    raw = values.get("容量")
    if isinstance(raw, dict):
        capacities = raw
    elif values.get("布置方式") and raw not in (None, ""):
        capacities = {str(values["布置方式"]): raw}
    else:
        capacities = {}
    if not capacities:
        return ActionResult(ok=False, message="缺少容量：请给出 布置方式→人数")
    try:
        parsed = {str(name): int(value) for name, value in capacities.items()}
    except (TypeError, ValueError):
        return ActionResult(ok=False, message="容量必须是整数人数")
    venue, message = review_service.revise_venue_capacities(
        venue_id, parsed, slot=values.get("档期"), reason=values.get("原因") or "场地更正")
    return ActionResult(ok=venue is not None, message=message, entry=venue)


@router.post("/packages/{package_id}/capacity", response_model=ActionResult)
def approve_capacity(package_id: int, values: dict[str, Any]) -> ActionResult:
    """同一次复核里另行核准某布置的容量（例如简版布景 122 人）。"""
    venue_id = int(values.get("场地记录ID") or 0)
    layout = str(values.get("布置方式") or "").strip()
    if venue_id <= 0 or not layout or values.get("容量") in (None, ""):
        return ActionResult(ok=False, message="缺少场地记录ID、布置方式或容量")
    venue, message = review_service.revise_slot_capacity(
        venue_id, package_id, layout=layout, capacity=int(values["容量"]))
    return ActionResult(ok=venue is not None, message=message, entry=venue)


@router.get("/packages/{package_id}/check", response_model=dict)
def check_package(package_id: int, venue_id: int, slot: str, layout: str | None = None,
                  require_hold: bool = True) -> dict[str, Any]:
    """消费前的可兑现性核验：供场地面审与搭建预约共用。"""
    ok, reason = review_service.CapacityReviewService().consumable(
        package_id, consumer="check", venue_id=venue_id, slot=slot, layout=layout,
        require_hold=require_hold)
    return {"ok": ok, "message": reason}
