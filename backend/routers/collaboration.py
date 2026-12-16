"""Trip sharing, invite code joining, member management, and group comments."""

from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, HTTPException, status

from backend.db import db_session, generate_share_code
from backend.schemas import (
    TripCommentCreate,
    TripCommentResponse,
    TripJoinRequest,
    TripJoinResponse,
    TripMemberCreate,
    TripMemberResponse,
    TripMemberUpdate,
    TripShareInfoResponse,
)

router = APIRouter(prefix="/api/trips", tags=["collaboration"])


def _get_trip_or_404(conn, trip_id: int) -> dict:
    row = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Trip not found")
    d = dict(row)
    if d.get("share_code") is None:
        d["share_code"] = ""
    return d


def _ensure_share_code(conn, trip: dict) -> str:
    code = (trip.get("share_code") or "").strip()
    if code:
        return code
    while True:
        candidate = generate_share_code()
        if not conn.execute(
            "SELECT 1 FROM trips WHERE share_code = ?", (candidate,)
        ).fetchone():
            conn.execute(
                "UPDATE trips SET share_code = ? WHERE id = ?",
                (candidate, trip["id"]),
            )
            return candidate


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
def join_trip(payload: TripJoinRequest):
    code = payload.share_code.strip().upper()
    member_name = payload.member_name.strip()
    if not code or not member_name:
        raise HTTPException(status_code=422, detail="参加コードと名前を入力してください。")

    with db_session() as conn:
        trip_row = conn.execute(
            "SELECT * FROM trips WHERE UPPER(share_code) = ?", (code,)
        ).fetchone()
        if not trip_row:
            raise HTTPException(status_code=404, detail="参加コードが見つかりません。")

        trip = dict(trip_row)
        trip_id = trip["id"]
        conn.execute(
            """
            INSERT OR IGNORE INTO trip_members (trip_id, name, role)
            VALUES (?, ?, ?)
            """,
            (trip_id, member_name, payload.role),
        )
        mem_row = conn.execute(
            "SELECT * FROM trip_members WHERE trip_id = ? AND name = ?",
            (trip_id, member_name),
        ).fetchone()
        return {"trip": trip, "member": dict(mem_row)}


@router.get("/{trip_id}/share", response_model=TripShareInfoResponse)
def get_trip_share(trip_id: int):
    with db_session() as conn:
        trip = _get_trip_or_404(conn, trip_id)
        share_code = _ensure_share_code(conn, trip)
        members = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM trip_members WHERE trip_id = ? ORDER BY id ASC",
                (trip_id,),
            ).fetchall()
        ]
        wish_items = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM wish_items WHERE trip_id = ? ORDER BY id ASC",
                (trip_id,),
            ).fetchall()
        ]
        bookings = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM bookings WHERE trip_id = ? ORDER BY id ASC",
                (trip_id,),
            ).fetchall()
        ]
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
    with db_session() as conn:
        _get_trip_or_404(conn, trip_id)
        rows = conn.execute(
            "SELECT * FROM trip_members WHERE trip_id = ? ORDER BY id ASC",
            (trip_id,),
        ).fetchall()
        return [dict(r) for r in rows]


@router.post(
    "/{trip_id}/members",
    response_model=TripMemberResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_member(trip_id: int, payload: TripMemberCreate):
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="メンバー名を入力してください。")

    with db_session() as conn:
        _get_trip_or_404(conn, trip_id)
        existing = conn.execute(
            "SELECT id FROM trip_members WHERE trip_id = ? AND name = ?",
            (trip_id, name),
        ).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="同じ名前のメンバーが既に参加しています。")

        cur = conn.execute(
            "INSERT INTO trip_members (trip_id, name, role) VALUES (?, ?, ?)",
            (trip_id, name, payload.role),
        )
        row = conn.execute(
            "SELECT * FROM trip_members WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
        return dict(row)


@router.patch(
    "/{trip_id}/members/{member_id}",
    response_model=TripMemberResponse,
)
def update_member(trip_id: int, member_id: int, payload: TripMemberUpdate):
    with db_session() as conn:
        _get_trip_or_404(conn, trip_id)
        row = conn.execute(
            "SELECT * FROM trip_members WHERE id = ? AND trip_id = ?",
            (member_id, trip_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Member not found")
        existing = dict(row)
        new_name = payload.name.strip() if payload.name is not None else existing["name"]
        if not new_name:
            raise HTTPException(status_code=422, detail="メンバー名を入力してください。")
        new_role = payload.role if payload.role is not None else existing["role"]
        if new_name != existing["name"]:
            dup = conn.execute(
                "SELECT id FROM trip_members WHERE trip_id = ? AND name = ? AND id != ?",
                (trip_id, new_name, member_id),
            ).fetchone()
            if dup:
                raise HTTPException(status_code=409, detail="同じ名前のメンバーが既に参加しています。")
        conn.execute(
            "UPDATE trip_members SET name = ?, role = ? WHERE id = ?",
            (new_name, new_role, member_id),
        )
        updated = conn.execute(
            "SELECT * FROM trip_members WHERE id = ?", (member_id,)
        ).fetchone()
        return dict(updated)


@router.delete(
    "/{trip_id}/members/{member_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_member(trip_id: int, member_id: int):
    with db_session() as conn:
        _get_trip_or_404(conn, trip_id)
        row = conn.execute(
            "SELECT id FROM trip_members WHERE id = ? AND trip_id = ?",
            (member_id, trip_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Member not found")
        conn.execute("DELETE FROM trip_members WHERE id = ?", (member_id,))


@router.get("/{trip_id}/comments", response_model=list[TripCommentResponse])
def list_comments(trip_id: int):
    with db_session() as conn:
        _get_trip_or_404(conn, trip_id)
        rows = conn.execute(
            "SELECT * FROM trip_comments WHERE trip_id = ? ORDER BY id ASC",
            (trip_id,),
        ).fetchall()
        return [dict(r) for r in rows]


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

    with db_session() as conn:
        _get_trip_or_404(conn, trip_id)
        cur = conn.execute(
            "INSERT INTO trip_comments (trip_id, author_name, body) VALUES (?, ?, ?)",
            (trip_id, author, body),
        )
        row = conn.execute(
            "SELECT * FROM trip_comments WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
        return dict(row)


@router.delete(
    "/{trip_id}/comments/{comment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_comment(trip_id: int, comment_id: int):
    with db_session() as conn:
        _get_trip_or_404(conn, trip_id)
        row = conn.execute(
            "SELECT id FROM trip_comments WHERE id = ? AND trip_id = ?",
            (comment_id, trip_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Comment not found")
        conn.execute("DELETE FROM trip_comments WHERE id = ?", (comment_id,))
