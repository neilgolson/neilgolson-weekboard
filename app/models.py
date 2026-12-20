"""Data model. Spec section 4.

Nothing resort-specific lives here. Every resort-level fact is a row.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, ForeignKey, Integer, Numeric, String,
    Text, UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


HOLDERS = ("owner", "hoa", "hoa_ar", "hoa_foreclosed_pending")
STATUSES = (
    "owner_use", "owner_rental", "for_rent", "partly_rented", "rented", "hold_unconfirmed",
    "exchange", "maintenance", "back_up_for_rent", "not_answered", "for_sale", "transferred",
)
EVENT_SOURCES = ("seed", "scrape", "npu_upload", "cgl_email", "manual", "cgl_flag")
CHANNELS = ("heritage_direct", "airbnb", "vrbo", "booking", "expedia", "google", "phone", "other")
TIERS = ("value", "shoulder", "peak", "event")


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


# --- 4.1 Tenancy -----------------------------------------------------------

class Org(Base):
    __tablename__ = "org"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    resorts: Mapped[list[Resort]] = relationship(back_populates="org")


class Resort(Base):
    __tablename__ = "resort"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("org.id"))
    name: Mapped[str] = mapped_column(String(200))
    short_name: Mapped[str] = mapped_column(String(100))
    slug: Mapped[str] = mapped_column(String(100), unique=True)
    timezone: Mapped[str] = mapped_column(String(64))
    checkin_weekday: Mapped[int] = mapped_column(Integer)  # Monday = 0, Friday = 4
    org: Mapped[Org] = relationship(back_populates="resorts")
    units: Mapped[list[Unit]] = relationship(back_populates="resort", order_by="Unit.sort_order")


class ResortYear(Base):
    __tablename__ = "resort_year"
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort.id"), primary_key=True)
    year: Mapped[int] = mapped_column(Integer, primary_key=True)
    week1_start: Mapped[date | None] = mapped_column(Date)
    hoa_weeks_carried: Mapped[int | None] = mapped_column(Integer)
    dues_forgiven: Mapped[float | None] = mapped_column(Numeric(12, 2))
    rental_budget: Mapped[float | None] = mapped_column(Numeric(12, 2))
    # The weeks Neil asked CGL about, for the masthead headline ("15 of the 27 spring weeks").
    flag_first_week: Mapped[int | None] = mapped_column(Integer)
    flag_last_week: Mapped[int | None] = mapped_column(Integer)
    flag_label: Mapped[str | None] = mapped_column(String(40))


class Unit(Base):
    __tablename__ = "unit"
    __table_args__ = (UniqueConstraint("resort_id", "code"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort.id"))
    code: Mapped[str] = mapped_column(String(20))
    sort_order: Mapped[int] = mapped_column(Integer)
    airbnb_id: Mapped[str | None] = mapped_column(String(40))
    heritage_id: Mapped[str | None] = mapped_column(String(40))
    resort: Mapped[Resort] = relationship(back_populates="units")


class ResortWeek(Base):
    __tablename__ = "resort_week"
    __table_args__ = (
        UniqueConstraint("resort_id", "year", "week_number"),
        CheckConstraint("week_number BETWEEN 1 AND 53", name="week_number_range"),
        CheckConstraint(_in("tier", TIERS), name="tier_valid"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort.id"))
    year: Mapped[int] = mapped_column(Integer)
    week_number: Mapped[int] = mapped_column(Integer)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    tier: Mapped[str | None] = mapped_column(String(20))
    label: Mapped[str | None] = mapped_column(String(60))
    # Reference nightly rate for the week (lowest Friday-to-Friday rate seen) and where it came from.
    rate: Mapped[float | None] = mapped_column(Numeric(10, 2))
    rate_source: Mapped[str | None] = mapped_column(String(60))


# --- 4.2 The cell ----------------------------------------------------------

class UnitWeek(Base):
    __tablename__ = "unit_week"
    __table_args__ = (
        UniqueConstraint("unit_id", "resort_week_id"),
        CheckConstraint(_in("holder", HOLDERS), name="holder_valid"),
        CheckConstraint(f"status IS NULL OR {_in('status', STATUSES)}", name="status_valid"),
        CheckConstraint("open_nights IS NULL OR open_nights BETWEEN 0 AND 7", name="open_nights_range"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("unit.id"), index=True)
    resort_week_id: Mapped[int] = mapped_column(ForeignKey("resort_week.id"), index=True)
    holder: Mapped[str] = mapped_column(String(30))
    # Observed layer: what the public sees.
    listed: Mapped[bool | None] = mapped_column(Boolean)
    open_nights: Mapped[int | None] = mapped_column(Integer)
    observed_rate: Mapped[float | None] = mapped_column(Numeric(10, 2))
    observed_at: Mapped[date | None] = mapped_column(Date)
    observed_source: Mapped[str | None] = mapped_column(String(60))
    # Confirmed layer: what CGL says.
    status: Mapped[str | None] = mapped_column(String(30))
    status_source: Mapped[str | None] = mapped_column(String(60))
    status_as_of: Mapped[date | None] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(Text)

    unit: Mapped[Unit] = relationship()
    week: Mapped[ResortWeek] = relationship()


# --- 4.3 History -----------------------------------------------------------

class User(Base):
    __tablename__ = "app_user"  # "user" is reserved in Postgres
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    name: Mapped[str | None] = mapped_column(String(200))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)


class Batch(Base):
    __tablename__ = "batch"
    id: Mapped[int] = mapped_column(primary_key=True)
    resort_id: Mapped[int | None] = mapped_column(ForeignKey("resort.id"))
    source: Mapped[str] = mapped_column(String(30))
    description: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    rows_read: Mapped[int] = mapped_column(Integer, default=0)
    rows_changed: Mapped[int] = mapped_column(Integer, default=0)
    reverted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Event(Base):
    __tablename__ = "event"
    __table_args__ = (CheckConstraint(_in("source", EVENT_SOURCES), name="event_source_valid"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    unit_week_id: Mapped[int] = mapped_column(ForeignKey("unit_week.id"), index=True)
    field: Mapped[str] = mapped_column(String(40))
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20))
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("batch.id"), index=True)


# --- 4.4 Bookings (table now, data later) ----------------------------------

class Booking(Base):
    __tablename__ = "booking"
    __table_args__ = (CheckConstraint(_in("channel", CHANNELS), name="channel_valid"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    unit_week_id: Mapped[int | None] = mapped_column(ForeignKey("unit_week.id"))
    unit_id: Mapped[int] = mapped_column(ForeignKey("unit.id"))
    check_in: Mapped[date] = mapped_column(Date)
    check_out: Mapped[date] = mapped_column(Date)
    nights: Mapped[int] = mapped_column(Integer)
    gross_revenue: Mapped[float | None] = mapped_column(Numeric(12, 2))
    channel: Mapped[str] = mapped_column(String(30))
    source_batch_id: Mapped[int | None] = mapped_column(ForeignKey("batch.id"))


# --- 4.5 People ------------------------------------------------------------

class Membership(Base):
    __tablename__ = "membership"
    __table_args__ = (CheckConstraint("role IN ('manager', 'board')", name="role_valid"),)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"), primary_key=True)
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(20))


class Flag(Base):
    __tablename__ = "flag"
    __table_args__ = (CheckConstraint("state IN ('open', 'accepted', 'dismissed')", name="flag_state_valid"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    unit_week_id: Mapped[int] = mapped_column(ForeignKey("unit_week.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    note: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(20), default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BoardMeeting(Base):
    __tablename__ = "board_meeting"
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort.id"), primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)


# Audit comp-set rows land here in M4; created now so the schema is stable.
class Observation(Base):
    __tablename__ = "observation"
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("batch.id"))
    run_date: Mapped[date] = mapped_column(Date)
    window_start: Mapped[date] = mapped_column(Date)
    window_end: Mapped[date] = mapped_column(Date)
    nights: Mapped[int | None] = mapped_column(Integer)
    arrival_day: Mapped[str | None] = mapped_column(String(12))
    channel: Mapped[str | None] = mapped_column(String(30))
    resort_name: Mapped[str] = mapped_column(String(200))
    unit_code: Mapped[str | None] = mapped_column(String(20))
    count: Mapped[int | None] = mapped_column(Integer)
    nightly_rate: Mapped[float | None] = mapped_column(Numeric(10, 2))
    total: Mapped[float | None] = mapped_column(Numeric(12, 2))
    url: Mapped[str | None] = mapped_column(Text)


class ResortTier(Base):
    """Per-tier notes for the peak calendar, such as the proposed minimum stay."""
    __tablename__ = "resort_tier"
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort.id"), primary_key=True)
    tier: Mapped[str] = mapped_column(String(20), primary_key=True)
    minimum_stay: Mapped[str | None] = mapped_column(Text)


# --- Auth (M2) -------------------------------------------------------------

class LoginToken(Base):
    """A one-time magic link. Only the SHA-256 of the token is stored."""
    __tablename__ = "login_token"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserSession(Base):
    """A signed-in browser. The cookie holds the token; only its hash is stored."""
    __tablename__ = "user_session"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LoginAttempt(Base):
    """Login requests, for rate limiting by IP and by email."""
    __tablename__ = "login_attempt"
    id: Mapped[int] = mapped_column(primary_key=True)
    ip: Mapped[str | None] = mapped_column(String(64), index=True)
    email: Mapped[str] = mapped_column(String(320), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
