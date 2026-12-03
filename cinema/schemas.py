from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Generic, Literal, TypeVar
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, field_validator

Username = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, pattern=r"^[a-z][a-z0-9_]{2,39}$")]
Email = Annotated[str, StringConstraints(
    strip_whitespace=True, to_lower=True, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
)]
Password = Annotated[str, StringConstraints(min_length=12, max_length=128)]
ShortName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Money = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2)]
PositiveID = Annotated[int, Field(gt=0, le=9223372036854775807)]
ReferenceID = Annotated[int, Field(gt=0, le=2147483647)]
Quality = Literal["HD", "FULLHD", "4K"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Register(Input):
    username: Username
    email: Email
    password: Password


class Login(Input):
    username: Username
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class ProfileUpdate(Input):
    email: Email


class AccountStatus(Input):
    is_active: bool


class Genre(Input):
    name: ShortName


class Movie(Input):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    release_year: Annotated[int, Field(ge=1888, le=2100)]
    duration_minutes: Annotated[int, Field(ge=1, le=600)]
    age_rating: Literal[0, 6, 12, 16, 18] = 0
    description: Annotated[str, StringConstraints(max_length=8000)] | None = None
    is_active: bool = True
    genre_ids: list[ReferenceID] = Field(default_factory=list, max_length=30)

    @field_validator("genre_ids")
    @classmethod
    def unique_genres(cls, values):
        if len(set(values)) != len(values):
            raise ValueError("Идентификаторы жанров не должны повторяться")
        return values


class Plan(Input):
    name: ShortName
    duration_days: Annotated[int, Field(ge=1, le=366)]
    max_quality: Quality
    is_active: bool = True


class PlanCreate(Plan):
    amount: Money


class PriceChange(Input):
    amount: Money
    effective_at: AwareDatetime | None = None


class Purchase(Input):
    plan_id: ReferenceID
    request_key: UUID
    renew: bool = False


class WatchStart(Input):
    movie_id: PositiveID


class Progress(Input):
    progress_minutes: Annotated[int, Field(ge=0, le=600)]


class Review(Input):
    rating: Annotated[int, Field(ge=1, le=10)]
    review_text: Annotated[str, StringConstraints(max_length=4000)] | None = None


class Token(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"


class AccountOut(BaseModel):
    user_id: int
    username: str
    email: str
    account_role: Literal["admin", "viewer"]
    is_active: bool
    registered_at: datetime


class GenreOut(BaseModel):
    genre_id: int
    name: str


class MovieSummary(BaseModel):
    movie_id: int
    title: str
    release_year: int


class MovieOut(MovieSummary):
    duration_minutes: int
    age_rating: int
    description: str | None
    is_active: bool


class MovieDetail(MovieOut):
    genre_ids: list[int]


class CatalogItem(MovieOut):
    genres: list[str]


class PlanOut(BaseModel):
    plan_id: int
    name: str
    duration_days: int
    max_quality: Quality
    is_active: bool
    amount: str | None
    price_valid_from: datetime | None
    price_valid_to: datetime | None


class PriceOut(BaseModel):
    price_version_id: int
    plan_id: int
    amount: str
    valid_from: datetime
    valid_to: datetime | None


class PurchaseOut(BaseModel):
    subscription_id: int
    plan_id: int
    start_date: date
    end_date: date
    renewed_from: int | None
    payment_id: int
    amount: str
    paid_at: datetime


class SubscriptionOut(PurchaseOut):
    plan: str
    state: Literal["cancelled", "expired", "scheduled", "active"]


class WatchOut(BaseModel):
    watch_id: int
    user_id: int
    movie_id: int
    watched_at: datetime
    duration_at_start: int
    progress_minutes: int


class WatchDetails(WatchOut):
    title: str
    is_completed: bool
    review_id: int | None
    rating: int | None
    review_text: str | None


class ReviewOut(BaseModel):
    review_id: int
    watch_id: int
    rating: int
    review_text: str | None
    created_at: datetime


class EngagedViewer(BaseModel):
    user_id: int
    username: str


class MovieScore(BaseModel):
    movie_id: int
    title: str
    reviews_count: int
    average_rating: float


class MovieRank(BaseModel):
    genre_id: int
    genre: str
    movie_id: int
    title: str
    views_count: int
    completed_count: int
    place: int


class GenreFacts(BaseModel):
    month_start: date
    genre_id: int
    genre: str
    views_count: int
    viewers_count: int
    completed_count: int
    watched_minutes: int
    completion_percent: float


class GenreMonth(GenreFacts):
    previous_views: int | None
    views_change: int | None


class RevenueMonth(BaseModel):
    month_start: date
    plan_id: int
    plan: str
    sales_count: int
    new_sales_count: int
    renewal_count: int
    renewal_percent: float
    revenue: str
    previous_revenue: str | None
    revenue_change: str | None


class Snapshot(BaseModel):
    refreshed_at: datetime
    items: list[GenreFacts]


class AuditOut(BaseModel):
    audit_id: int
    entity: str
    entity_id: int
    operation: str
    changed_at: datetime
    actor_db: str
    old_data: dict[str, Any] | None
    new_data: dict[str, Any] | None


T = TypeVar("T")


class Items(BaseModel, Generic[T]):
    items: list[T]


class Paged(BaseModel, Generic[T]):
    items: list[T]
    limit: int
    offset: int
