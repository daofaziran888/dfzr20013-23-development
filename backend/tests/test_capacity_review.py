"""人数容量联审关键场景的回归测试（pytest 未安装时可直接 python 运行）。

运行：cd backend && PYTHONPATH=. .venv/bin/python tests/test_capacity_review.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_tmp = tempfile.mkdtemp()
os.environ["WORKBENCH_DB"] = os.path.join(_tmp, "workbench.sqlite3")

from app.seed import SEED_ROWS  # noqa: E402
from app.services import service_for  # noqa: E402
from app.services import review as review  # noqa: E402
from app.store import store  # noqa: E402

SLOT = "2026-10-03 晚宴"
GRANTS = [
    {"布置方式": "原布景", "可改版": True},
    {"布置方式": "简版布景", "可改版": True},
]


def fresh() -> None:
    """每个场景从同一份种子数据开始。"""
    with store.connect() as db, db:
        db.execute("DELETE FROM modules")
        db.executemany(
            "INSERT INTO modules VALUES (?,?)",
            [(name, json.dumps(rows, ensure_ascii=False))
             for name, rows in SEED_ROWS.items()],
        )


def open_package(proposal_id=4, venue_id=4, no="CAPA-T", grants=None):
    svc = service_for("capacity_review")
    package, missing = svc.create_entry({
        "方案ID": proposal_id, "场地记录ID": venue_id,
        "登记编号": no, "代办授权": GRANTS if grants is None else grants,
    })
    assert package is not None, missing
    return svc, package


def test_confirm_normal_layout_puts_twelve_guests_on_waitlist():
    fresh()
    svc, package = open_package()
    assert package["承诺人数"] == 120
    svc.run_action(package["id"], "提交联审")
    review.revise_venue_capacities(4, {"原布景": 108, "简版布景": 122})
    _, message = svc.run_action(package["id"], "执行复核", {"布置方式": "原布景"})
    confirmed = svc.get_entry(package["id"])
    assert confirmed["布置方式"] == "原布景", message
    assert confirmed["实际容量"] == 108
    assert confirmed["入席人数"] == 108
    assert confirmed["候补人数"] == 12
    assert confirmed["可兑现"] == "可兑现"
    assert confirmed["占位"] == "已保留"
    waitlisted = [row for row in store.rows("guest_list")
                  if row.get("关联方案ID") == 4 and row["邀请状态"] == "候补"]
    assert len(waitlisted) == 12
    assert all(row["待续办"] for row in waitlisted)
    assert all(row.get("邀请记录状态") == "已邀请" for row in waitlisted)


def test_simple_layout_seats_all_120():
    fresh()
    svc, package = open_package()
    svc.run_action(package["id"], "提交联审")
    review.revise_venue_capacities(4, {"原布景": 108, "简版布景": 122})
    svc.run_action(package["id"], "执行复核", {"布置方式": "简版布景"})
    confirmed = svc.get_entry(package["id"])
    assert confirmed["入席人数"] == 120
    assert confirmed["候补人数"] == 0
    assert confirmed["实际容量"] == 122


def test_same_slot_accepts_only_one_confirmed_package():
    fresh()
    svc, first = open_package(no="CAPA-A")
    svc.run_action(first["id"], "提交联审")
    review.revise_venue_capacities(4, {"原布景": 108, "简版布景": 122})
    svc.run_action(first["id"], "执行复核", {"布置方式": "原布景"})
    _, second = open_package(no="CAPA-B")
    package, message = svc.run_action(second["id"], "提交联审")
    assert package is None, message
    assert "独占" in message
    owner = svc.get_entry(first["id"])
    assert owner["占位"] == "已保留"
    assert owner["登记编号"] == "CAPA-A"


def test_confirmed_package_can_be_consumed_and_booked():
    fresh()
    svc, package = open_package()
    svc.run_action(package["id"], "提交联审")
    review.revise_venue_capacities(4, {"原布景": 108, "简版布景": 122})
    svc.run_action(package["id"], "执行复核", {"布置方式": "原布景"})
    venue = service_for("venue")
    decoration = service_for("decoration")
    entry, message = venue.run_action(4, "消费确认包", {"确认包ID": package["id"]})
    assert entry is not None, message
    assert entry["允入人数"] == 108
    assert entry["保留档期"] == SLOT
    booked, message = decoration.run_action(2, "搭建预约", {"场地记录ID": 4})
    assert booked is not None, message
    assert booked["搭建布局"] == "原布景"
    assert booked["进场人数上限"] == 108
    rejected, message = decoration.run_action(
        2, "搭建预约", {"场地记录ID": 4, "布置方式": "简版布景"})
    assert rejected is None, message
    assert "本轮确认的布局" in message


def test_unredeemable_package_blocks_decoration_booking():
    fresh()
    svc, package = open_package()
    svc.run_action(package["id"], "提交联审")
    _, message = svc.run_action(package["id"], "执行复核", {"布置方式": "简版布景"})
    assert "不支持" in message
    decoration = service_for("decoration")
    booked, message = decoration.run_action(2, "搭建预约", {"场地记录ID": 4})
    assert booked is None
    assert "暂不给予" in message


def test_venue_revision_syncs_confirmed_and_draft_packages():
    fresh()
    svc, confirmed_pkg = open_package(no="CAPA-C")
    svc.run_action(confirmed_pkg["id"], "提交联审")
    review.revise_venue_capacities(4, {"原布景": 108, "简版布景": 122})
    svc.run_action(confirmed_pkg["id"], "执行复核", {"布置方式": "原布景"})
    before = svc.get_entry(confirmed_pkg["id"])
    _, draft = open_package(no="CAPA-D")
    review.revise_venue_capacities(4, {"原布景": 110, "简版布景": 130})
    after = svc.get_entry(confirmed_pkg["id"])
    assert after["布置方式"] == "原布景"
    assert after["入席人数"] == before["入席人数"]
    assert after["承诺人数"] == before["承诺人数"]
    assert after["冻结快照"]["容量"] == 108
    draft_after = svc.get_entry(draft["id"])
    assert draft_after["status"] == "待送审"
    assert draft_after["场地版本号"] == 3
    assert {c["布置方式"] for c in draft_after["容量候选"]} == {"原布景", "简版布景"}


def test_slot_scoped_authorization_only_covers_named_slot():
    fresh()
    svc, package = open_package(grants=[
        {"布置方式": "原布景", "档期": "2027-01-09 午宴", "可改版": True},
    ])
    svc.run_action(package["id"], "提交联审")
    review.revise_venue_capacities(4, {"原布景": 108, "简版布景": 122})
    _, message = svc.run_action(package["id"], "执行复核", {"布置方式": "原布景"})
    assert "代办授权" in message, message


def test_waitlisted_guest_can_resume_when_capacity_grows():
    fresh()
    svc, package = open_package()
    svc.run_action(package["id"], "提交联审")
    review.revise_venue_capacities(4, {"原布景": 108, "简版布景": 122})
    svc.run_action(package["id"], "执行复核", {"布置方式": "原布景"})
    # 场地更正释放出更多座位后，候补宾客按原邀请记录续办。
    review.revise_venue_capacities(4, {"原布景": 125, "简版布景": 122})
    guest = next(row for row in store.rows("guest_list")
                 if row.get("关联方案ID") == 4 and row["邀请状态"] == "候补")
    guests = service_for("guest_list")
    resumed, message = guests.run_action(guest["id"], "续办候补")
    assert resumed is not None, message
    assert resumed["邀请状态"] == "已入席"
    confirmed = svc.get_entry(package["id"])
    assert confirmed["入席人数"] == 109
    assert confirmed["候补人数"] == 11


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as error:  # noqa: BLE001
                failures += 1
                print(f"FAIL {name}: {error}")
    raise SystemExit(1 if failures else 0)
