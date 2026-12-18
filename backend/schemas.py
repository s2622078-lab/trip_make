"""Pydantic v2 schemas for API requests and responses."""

from __future__ import annotations

import datetime as dt
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, model_validator


WishCategory = Literal["場所", "食", "体験", "宿"]
BudgetTier = Literal["無料", "安い", "高め"]
BookingType = Literal["飛行機", "新幹線", "宿", "食事", "その他"]
RegionSource = Literal["exif", "manual"]
CollageTemplate = Literal["poster", "gradient", "newspaper", "black_grid"]
CollageBorderSize = Literal["thin", "medium", "thick"]
TripStatus = Literal["計画中", "旅行中", "完了済み"]
MemberRole = Literal["幹事", "メンバー"]


# --- Trips ---


class TripBase(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    origin: str = Field(default="", max_length=100)
    destination: str = Field(default="", max_length=100)
    start_window: dt.date
    end_window: dt.date
    nights: int = Field(ge=1, le=60)
    must_include_date: Optional[dt.date] = None
    confirmed_start_date: Optional[dt.date] = None
    budget: int = Field(default=0, ge=0)
    status: TripStatus = "計画中"

    @model_validator(mode="after")
    def validate_dates(self) -> "TripBase":
        if self.end_window < self.start_window:
            raise ValueError("end_window must be on or after start_window")
        if self.must_include_date is not None and not (
            self.start_window <= self.must_include_date <= self.end_window
        ):
            raise ValueError("must_include_date must fall within start_window and end_window")
        return self


class TripCreate(TripBase):
    pass


class TripUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    origin: Optional[str] = Field(default=None, max_length=100)
    destination: Optional[str] = Field(default=None, max_length=100)
    start_window: Optional[dt.date] = None
    end_window: Optional[dt.date] = None
    nights: Optional[int] = Field(default=None, ge=1, le=60)
    must_include_date: Optional[dt.date] = None
    confirmed_start_date: Optional[dt.date] = None
    budget: Optional[int] = Field(default=None, ge=0)
    status: Optional[TripStatus] = None
    header_photo_id: Optional[int] = Field(default=None, ge=1)
    estimated_flight_price: Optional[int] = Field(default=None, ge=0)
    clear_must_include_date: bool = False
    clear_confirmed_start_date: bool = False
    clear_header_photo: bool = False


class TripResponse(BaseModel):
    id: int
    share_code: str = ""
    share_id: str = ""
    title: str
    origin: str
    destination: str
    start_window: str
    end_window: str
    nights: int
    must_include_date: Optional[str]
    confirmed_start_date: Optional[str]
    budget: int
    status: str = "計画中"
    header_photo_id: Optional[int] = None
    header_image_url: Optional[str] = None
    estimated_flight_price: Optional[int] = None
    flight_search_results: Optional[dict[str, Any]] = None
    flight_searched_at: Optional[str] = None
    created_at: str

    @model_validator(mode="after")
    def sync_share_fields(self) -> "TripResponse":
        code = (self.share_code or self.share_id or "").strip()
        self.share_code = code
        self.share_id = (self.share_id or code).strip()
        return self


# --- Date Search & Candidates ---


class DateCandidateUpsert(BaseModel):
    start_date: dt.date
    end_date: dt.date
    transport_cost: Optional[int] = Field(default=None, ge=0)
    lodging_cost: Optional[int] = Field(default=None, ge=0)
    memo: str = Field(default="", max_length=500)


class DateCandidateResponse(BaseModel):
    id: int
    trip_id: int
    start_date: str
    end_date: str
    transport_cost: Optional[int]
    lodging_cost: Optional[int]
    memo: str


class DatePatternResponse(BaseModel):
    start_date: str
    end_date: str
    nights: int
    transport_cost: Optional[int] = None
    lodging_cost: Optional[int] = None
    total_cost: Optional[int] = None
    has_price: bool = False
    memo: str = ""
    is_confirmed: bool = False
    search_urls: dict[str, str]


# --- Wish Items ---


class WishItemCreate(BaseModel):
    category: WishCategory = "場所"
    name: str = Field(min_length=1, max_length=200)
    area: str = Field(default="", max_length=100)
    budget_tier: BudgetTier = "安い"
    url: str = Field(default="", max_length=2000)
    estimated_cost: int = Field(default=0, ge=0)
    assigned_day: Optional[int] = Field(default=None, ge=1, le=61)
    memo: str = Field(default="", max_length=2500)


class WishItemUpdate(BaseModel):
    category: Optional[WishCategory] = None
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    area: Optional[str] = Field(default=None, max_length=100)
    budget_tier: Optional[BudgetTier] = None
    url: Optional[str] = Field(default=None, max_length=2000)
    estimated_cost: Optional[int] = Field(default=None, ge=0)
    assigned_day: Optional[int] = Field(default=None, ge=1, le=61)
    clear_assigned_day: bool = False
    memo: Optional[str] = Field(default=None, max_length=2500)


class WishItemResponse(BaseModel):
    id: int
    trip_id: int
    category: str
    name: str
    area: str
    budget_tier: str
    url: str
    estimated_cost: int
    assigned_day: Optional[int]
    memo: str
    created_at: str


class WishUrlParseRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2200)


class WishUrlParseResponse(BaseModel):
    name: str
    url: str
    area: str
    address: str = ""
    shop_name: str = ""
    post_text: str = ""
    source_platform: str = ""


# --- Bookings ---


class BookingCreate(BaseModel):
    type: BookingType = "その他"
    title: str = Field(min_length=1, max_length=200)
    cost: int = Field(default=0, ge=0)
    booking_url: str = Field(default="", max_length=2000)
    memo: str = Field(default="", max_length=2500)
    date: Optional[dt.date] = None
    day_number: Optional[int] = Field(default=None, ge=1, le=61)


class BookingUpdate(BaseModel):
    type: Optional[BookingType] = None
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    cost: Optional[int] = Field(default=None, ge=0)
    booking_url: Optional[str] = Field(default=None, max_length=2000)
    memo: Optional[str] = Field(default=None, max_length=2500)
    date: Optional[dt.date] = None
    day_number: Optional[int] = Field(default=None, ge=1, le=61)
    clear_date: bool = False
    clear_day_number: bool = False


class BookingResponse(BaseModel):
    id: int
    trip_id: int
    type: str
    title: str
    cost: int
    booking_url: str
    memo: str
    date: Optional[str]
    day_number: Optional[int]
    created_at: str


class BookingParseRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20000)


class BookingParseResponse(BaseModel):
    type: BookingType
    title: str
    cost: Optional[int] = None
    booking_url: str = ""
    date: Optional[str] = None
    memo: str = ""


# --- Photos & Collage ---


class VisitedRegionInfo(BaseModel):
    region_code: str
    region_name: str
    source: RegionSource


class PhotoResponse(BaseModel):
    id: int
    trip_id: int
    day_number: Optional[int]
    file_path: str
    image_url: str
    original_filename: str
    latitude: Optional[float]
    longitude: Optional[float]
    taken_at: Optional[str]
    detected_region_code: Optional[str]
    detected_region_name: Optional[str] = None
    created_at: str
    auto_marked_region: Optional[VisitedRegionInfo] = None


class CollageRequest(BaseModel):
    photo_ids: list[int] = Field(default_factory=list)
    template: CollageTemplate = "poster"
    date_text: str = Field(default="", max_length=60)
    headline: str = Field(default="", max_length=120)
    article_body: str = Field(default="", max_length=1200)
    photo_captions: list[str] = Field(default_factory=list)
    footer_memo: str = Field(default="", max_length=200)
    border_size: CollageBorderSize = "medium"
    theme: str = Field(default="", max_length=40)
    title: str = Field(default="", max_length=100)
    subtitle: str = Field(default="", max_length=150)


class CollageResponse(BaseModel):
    id: int
    trip_id: int
    title: str
    subtitle: str
    template: str
    theme: str
    file_path: str
    image_url: str
    created_at: str


# --- Regions ---


class PrefectureResponse(BaseModel):
    code: str
    name: str
    region_group: str
    lat: float
    lon: float


class VisitedRegionCreate(BaseModel):
    region_code: str = Field(min_length=1, max_length=16)
    trip_id: Optional[int] = None


class VisitedRegionResponse(BaseModel):
    id: int
    user_id: str
    region_code: str
    region_name: str
    trip_id: Optional[int]
    source: str
    created_at: str


# --- Budget Summary ---


class DaySummary(BaseModel):
    day_number: int
    date: Optional[str] = None
    bookings_cost: int
    wish_cost: int
    subtotal: int
    areas: list[str]
    area_warning: bool


class BudgetSummaryResponse(BaseModel):
    trip_id: int
    budget: int
    bookings_total: int
    planned_wish_total: int
    unassigned_wish_total: int
    total_estimated: int
    remaining: int
    days: list[DaySummary]


# --- Recommendations ---


class TransportRecommendation(BaseModel):
    mode: str
    booking_type: BookingType
    suggested_title: str
    estimated_cost: int
    min_cost: int
    max_cost: int
    duration_hint: str
    reason: str
    search_url: str
    search_label: str
    is_cheapest: bool


class LodgingRecommendation(BaseModel):
    style: str
    source: Literal["estimate", "wishlist"]
    suggested_title: str
    per_night_cost: int
    total_cost: int
    min_total_cost: int
    max_total_cost: int
    reason: str
    search_urls: dict[str, str]
    is_cheapest: bool


class TripRecommendationResponse(BaseModel):
    trip_id: int
    origin_prefecture: Optional[str] = None
    destination_prefecture: Optional[str] = None
    distance_km: Optional[float] = None
    recommended_start_date: str
    recommended_end_date: str
    date_reason: str
    cheapest_combo_total: int
    budget: int
    remaining_after_combo: int
    within_budget: bool
    transport_options: list[TransportRecommendation]
    lodging_options: list[LodgingRecommendation]
    disclaimer: str


# --- Collaboration & Sharing ---


class TripMemberCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    role: MemberRole = "メンバー"


class TripMemberUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=60)
    role: Optional[MemberRole] = None


class TripMemberResponse(BaseModel):
    id: int
    trip_id: int
    name: str
    role: str
    joined_at: str

    origin: Optional[str] = None
    budget: Optional[int] = None
    estimated_flight_price: Optional[int] = None
    flight_search_results: Optional[dict[str, Any]] = None
    flight_searched_at: Optional[str] = None


class TripMemberPlanUpdate(BaseModel):
    origin: Optional[str] = Field(default=None, max_length=100)
    budget: Optional[int] = Field(default=None, ge=0)
    estimated_flight_price: Optional[int] = Field(default=None, ge=0)
    flight_search_results: Optional[dict[str, Any]] = None
    flight_searched_at: Optional[str] = None

class TripJoinRequest(BaseModel):
    share_code: str = Field(min_length=1, max_length=32)
    member_name: str = Field(min_length=1, max_length=60)
    role: MemberRole = "メンバー"


class TripJoinResponse(BaseModel):
    trip: TripResponse
    member: TripMemberResponse


class TripLeaveRequest(BaseModel):
    member_name: str = Field(default="", max_length=60)


class TripCommentCreate(BaseModel):
    author_name: str = Field(min_length=1, max_length=60)
    body: str = Field(min_length=1, max_length=1000)


class TripCommentResponse(BaseModel):
    id: int
    trip_id: int
    author_name: str
    body: str
    created_at: str


class TripShareInfoResponse(BaseModel):
    trip_id: int
    title: str
    share_code: str
    member_count: int
    members: list[TripMemberResponse]
    share_summary_text: str


# --- Cloud Sync ---


class SyncSummaryResponse(BaseModel):
    synced_trips: int
    synced_wish_items: int
    synced_bookings: int
    synced_candidates: int
    synced_photos: int
    synced_regions: int
    share_ids: list[str]


# --- Authentication ---


class AuthUserResponse(BaseModel):
    id: int | str
    username: str
    display_name: str
    created_at: str = ""


class AuthRegisterRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    display_name: str = Field(default="", max_length=60)
    claim_share_codes: list[str] = Field(default_factory=list)


class AuthLoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    claim_share_codes: list[str] = Field(default_factory=list)


class AuthClaimTripsRequest(BaseModel):
    share_codes: list[str] = Field(default_factory=list)


class AuthDeleteAccountRequest(BaseModel):
    password: str = Field(min_length=1, max_length=256)


class AuthSessionResponse(BaseModel):
    token: str
    user: AuthUserResponse
    share_codes: list[str] = Field(default_factory=list)


class AuthMeResponse(BaseModel):
    user: AuthUserResponse
    share_codes: list[str] = Field(default_factory=list)


# --- Flight Search (SerpApi) ---


class FlightSearchRequest(BaseModel):
    departure_id: str = Field(default="HND", min_length=3, max_length=3)
    arrival_id: str = Field(default="CTS", min_length=3, max_length=3)
    start_date: dt.date
    end_date: dt.date
    nights: int = Field(default=3, ge=1, le=14)
    adults: int = Field(default=1, ge=1, le=9)
    flexible_nights: bool = False
    max_candidates: int = Field(default=5, ge=1, le=7)
    force_refresh: bool = False
    # Flight & multi-modal transit options
    search_flights: bool = True
    transit_origin: str = ""
    transit_destination: str = ""
    transport_modes: list[str] = Field(
        default_factory=lambda: ["飛行機", "新幹線", "電車", "路線バス"]
    )
    transport_sort_by: Literal["cheapest", "fastest", "priority"] = "cheapest"
    preferred_transport: Optional[str] = None
    nonstop_only: bool = False
    stops: Optional[int] = Field(default=None, ge=0, le=3)
    carry_on_bags: bool = False
    travel_class: int = Field(default=1, ge=1, le=4)
    flight_max_price: Optional[int] = Field(default=None, ge=0)
    # Hotel options
    search_hotels: bool = True
    hotel_query: str = ""
    hotel_free_cancellation: bool = False
    hotel_smoke_free: bool = False
    hotel_amenities: list[int] = Field(default_factory=list)
    hotel_max_price: Optional[int] = Field(default=None, ge=0)
    hotel_min_rating: Optional[int] = Field(default=None, ge=7, le=9)
    hotel_class: Optional[str] = None
    hotel_sort_by: int = Field(default=3)


class FlightCandidateResponse(BaseModel):
    outbound_date: str
    return_date: str
    nights: int
    lowest_price: int
    price_level: Optional[str] = None
    typical_price_range: Optional[list[int]] = None
    airline: str = ""
    outbound_departure_time: str = ""
    outbound_arrival_time: str = ""
    return_departure_time: str = ""
    return_arrival_time: str = ""
    google_flights_url: str


class HotelCandidateResponse(BaseModel):
    name: str
    rate_per_night: Optional[int] = None
    total_rate: Optional[int] = None
    overall_rating: Optional[float] = None
    reviews: Optional[int] = None
    hotel_class: Optional[int] = None
    free_cancellation: bool = False
    amenities: list[str] = Field(default_factory=list)
    link: str = ""


class HotelSearchResponse(BaseModel):
    query: str
    check_in_date: str
    check_out_date: str
    adults: int
    properties: list[HotelCandidateResponse] = Field(default_factory=list)
    cheapest: Optional[HotelCandidateResponse] = None
    searched_at: str
    fallback_url: str
    error: Optional[str] = None


class TransitRouteResponse(BaseModel):
    priority_rank: int
    mode: str
    booking_type: str
    route_summary: str
    outbound_date: str
    return_date: str
    nights: int
    duration_minutes: int
    duration_label: str
    estimated_cost: int
    is_live_price: bool = False
    url: str = ""
    note: str = ""


class FlightSearchResponse(BaseModel):
    departure_id: str
    arrival_id: str
    transit_origin: str = ""
    transit_destination: str = ""
    adults: int
    total_patterns: int
    compared_patterns: int
    candidates: list[FlightCandidateResponse]
    cheapest: Optional[FlightCandidateResponse] = None
    transit_routes: list[TransitRouteResponse] = Field(default_factory=list)
    best_transit_route: Optional[TransitRouteResponse] = None
    transport_sort_by: str = "cheapest"
    preferred_transport: Optional[str] = None
    hotel_search: Optional[HotelSearchResponse] = None
    searched_at: str
    fallback_url: str
    error: Optional[str] = None
