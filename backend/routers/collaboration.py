"""Trip sharing, invite code joining, member management, and group comments (SQLite + Supabase)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, status

from backend.repository import get_repository
from backend.routers.auth import get_optional_current_user
from backend.schemas import (
    TripCommentCreate,
    TripCommentResponse,
    TripJoinRequest,
    TripJoinResponse,
    TripLeaveRequest,
    TripMemberCreate,
    TripMemberResponse,
    TripMemberUpdate,
    TripMemberPlanUpdate,
    TripShareInfoResponse,
)

router = APIRouter(prefix="/api/trips", tags=["collaboration"])


def _get_trip_or_404(repo, trip_id: int) -> dict:
    trip = repo.get_trip(trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    return trip


def _build_share_summary_text(
    trip: dict,
    share_code: str,
    members: list[dict],
    wish_items: list[dict],
    bookings: list[dict],
) -> str:
    route_txt = f"{trip['origin'] or '出発地未定'} -> {trip['destination'] or '目的地未定'}"
    nights = int(trip["nights"])
    if trip.get("confirmed_start_date"):
        c_start = date.fromisoformat(trip["confirmed_start_date"])
        c_end = c_start + timedelta(days=nights)
        date_txt = f"{c_start.isoformat()} 〜 {c_end.isoformat()}（{nights}泊{nights + 1}日・確定）"
    else:
        date_txt = f"{trip['start_window']} 〜 {trip['end_window']}（{nights}泊{nights + 1}日・未確定）"

    bookings_total = sum(int(b["cost"]) for b in bookings)
    planned_wish_total = sum(
        int(w["estimated_cost"]) for w in wish_items if w.get("assigned_day") is not None
    )
    total_est = bookings_total + planned_wish_total

    lines = [
        f"【旅行計画】{trip['title']}（{trip.get('status') or '計画中'}）",
        f"ルート: {route_txt}",
        f"日程: {date_txt}",
        f"総予算: ¥{int(trip['budget']):,} / 現在概算: ¥{total_est:,}",
    ]
    if members:
        member_names = ", ".join(f"{m['name']}({m['role']})" for m in members)
        lines.append(f"参加メンバー ({len(members)}名): {member_names}")
        if len(members) >= 2:
            per_person = round(total_est / len(members))
            lines.append(f"1人あたり概算目安: ¥{per_person:,}")

    total_days = nights + 1
    day_lines: list[str] = []
    for d_num in range(1, total_days + 1):
        d_bookings = [b["title"] for b in bookings if b.get("day_number") == d_num]
        d_wishes = [w["name"] for w in wish_items if w.get("assigned_day") == d_num]
        items = d_bookings + d_wishes
        if items:
            day_lines.append(f"  {d_num}日目: " + " / ".join(items))
    if day_lines:
        lines.append("予定:")
        lines.extend(day_lines)

    lines.append(f"参加コード: {share_code}")
    return "\n".join(lines)


@router.post("/join", response_model=TripJoinResponse)
def join_trip(
    payload: TripJoinRequest,
    current_user: Optional[dict[str, Any]] = Depends(get_optional_current_user),
):
    code = payload.share_code.strip().upper()
    member_name = payload.member_name.strip()
    if not code or not member_name:
        raise HTTPException(status_code=422, detail="参加コードと名前を入力してください。")

    repo = get_repository()
    trip = repo.get_trip_by_share_id(code)
    if not trip:
        raise HTTPException(status_code=404, detail="参加コードが見つかりません。")

    member = repo.add_member(
        trip["id"], member_name, payload.role, ignore_existing=True
    )
    if current_user is not None:
        trip_code = (trip.get("share_code") or trip.get("share_id") or "").strip().upper()
        if trip_code:
            repo.add_user_share_codes(current_user["id"], [trip_code])
    return {"trip": trip, "member": member}


@router.post("/{trip_id}/leave", status_code=status.HTTP_204_NO_CONTENT)
def leave_trip(
    trip_id: int,
    payload: TripLeaveRequest | None = None,
    current_user: Optional[dict[str, Any]] = Depends(get_optional_current_user),
):
    repo = get_repository()
    trip = _get_trip_or_404(repo, trip_id)

    if current_user is not None:
        trip_code = (trip.get("share_code") or trip.get("share_id") or "").strip().upper()
        if trip_code:
            repo.remove_user_share_code(current_user["id"], trip_code)

    req_name = (payload.member_name.strip() if payload else "") or (
        (current_user.get("display_name") or "").strip() if current_user else ""
    )
    if req_name:
        existing_member = repo.get_member_by_name(trip_id, req_name)
        if existing_member is not None:
            repo.delete_member(existing_member["id"])


@router.get("/{trip_id}/share", response_model=TripShareInfoResponse)
def get_trip_share(trip_id: int):
    repo = get_repository()
    trip = _get_trip_or_404(repo, trip_id)
    share_code = repo.ensure_share_code(trip_id)
    members = repo.list_members(trip_id)
    wish_items = repo.list_wish_items(trip_id)
    bookings = repo.list_bookings(trip_id)
    summary_text = _build_share_summary_text(
        trip=trip,
        share_code=share_code,
        members=members,
        wish_items=wish_items,
        bookings=bookings,
    )
    return TripShareInfoResponse(
        trip_id=trip_id,
        title=trip["title"],
        share_code=share_code,
        member_count=len(members),
        members=members,
        share_summary_text=summary_text,
    )


@router.get("/{trip_id}/members", response_model=list[TripMemberResponse])
def list_members(trip_id: int):
    repo = get_repository()
    _get_trip_or_404(repo, trip_id)
    return repo.list_members(trip_id)


@router.post(
    "/{trip_id}/members",
    response_model=TripMemberResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_member(trip_id: int, payload: TripMemberCreate):
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="メンバー名を入力してください。")

    repo = get_repository()
    _get_trip_or_404(repo, trip_id)
    if repo.get_member_by_name(trip_id, name):
        raise HTTPException(
            status_code=409, detail="同じ名前のメンバーが既に参加しています。"
        )
    return repo.add_member(trip_id, name, payload.role)


@router.patch(
    "/{trip_id}/members/{member_id}",
    response_model=TripMemberResponse,
)
def update_member(trip_id: int, member_id: int, payload: TripMemberUpdate):
    repo = get_repository()
    _get_trip_or_404(repo, trip_id)
    existing = repo.get_member(trip_id, member_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Member not found")

    new_name = payload.name.strip() if payload.name is not None else existing["name"]
    if not new_name:
        raise HTTPException(status_code=422, detail="メンバー名を入力してください。")
    new_role = payload.role if payload.role is not None else existing["role"]

    if new_name != existing["name"]:
        dup = repo.get_member_by_name(trip_id, new_name)
        if dup and dup["id"] != member_id:
            raise HTTPException(
                status_code=409, detail="同じ名前のメンバーが既に参加しています。"
            )
    return repo.update_member(member_id, new_name, new_role)


@router.patch(
    "/{trip_id}/members/{member_id}/plan",
    response_model=TripMemberResponse,
)
def update_member_plan(trip_id: int, member_id: int, payload: TripMemberPlanUpdate):
    repo = get_repository()
    _get_trip_or_404(repo, trip_id)
    if not repo.get_member(trip_id, member_id):
        raise HTTPException(status_code=404, detail="Member not found")
    updated = repo.update_member_plan(
        member_id, payload.model_dump(exclude_unset=True)
    )
    raw = updated.get("flight_search_results")
    if isinstance(raw, str):
        import json
        try:
            updated["flight_search_results"] = json.loads(raw)
        except Exception:
            updated["flight_search_results"] = None
    return updated


@router.delete(
    "/{trip_id}/members/{member_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_member(trip_id: int, member_id: int):
    repo = get_repository()
    _get_trip_or_404(repo, trip_id)
    if not repo.get_member(trip_id, member_id):
        raise HTTPException(status_code=404, detail="Member not found")
    repo.delete_member(member_id)


@router.get("/{trip_id}/comments", response_model=list[TripCommentResponse])
def list_comments(trip_id: int):
    repo = get_repository()
    _get_trip_or_404(repo, trip_id)
    return repo.list_comments(trip_id)


@router.post(
    "/{trip_id}/comments",
    response_model=TripCommentResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_comment(trip_id: int, payload: TripCommentCreate):
    author = payload.author_name.strip()
    body = payload.body.strip()
    if not author or not body:
        raise HTTPException(status_code=422, detail="名前とメモ内容を入力してください。")

    repo = get_repository()
    _get_trip_or_404(repo, trip_id)
    return repo.add_comment(trip_id, author, body)


@router.delete(
    "/{trip_id}/comments/{comment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_comment(trip_id: int, comment_id: int):
    repo = get_repository()
    _get_trip_or_404(repo, trip_id)
    if not repo.get_comment(trip_id, comment_id):
        raise HTTPException(status_code=404, detail="Comment not found")
    repo.delete_comment(comment_id)
