
"""Database models for user accounts, favorite stations,
journeys, journey stops, listen sessions and passport stamps."""

from datetime import datetime, UTC

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


def utcnow():
    """The current UTC time, with the timezone label removed so that
    SQLite (local) and PostgreSQL (Render) both store the same thing."""
    return datetime.now(UTC).replace(tzinfo=None)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)

    username = db.Column(
        db.String(20),
        unique=True,
        nullable=False
    )

    password_hash = db.Column(
        db.String(255),
        nullable=False
    )

    favorites = db.relationship(
        "FavoriteStation",
        backref="user",
        cascade="all, delete-orphan"
    )

    journeys = db.relationship(
        "Journey",
        backref="user",
        cascade="all, delete-orphan"
    )

    stamps = db.relationship(
        "Stamp",
        backref="user",
        cascade="all, delete-orphan"
    )

    listen_sessions = db.relationship(
        "ListenSession",
        backref="user",
        cascade="all, delete-orphan"
    )


class FavoriteStation(db.Model):
    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False
    )

    station_uuid = db.Column(db.String(36), nullable=False)
    station_name = db.Column(db.String(255), nullable=False)
    country_code = db.Column(db.String(2))
    favicon = db.Column(db.Text)
    note = db.Column(db.String(300))
    rating = db.Column(db.Integer)

    __table_args__ = (
        db.UniqueConstraint(
            "user_id",
            "station_uuid",
            name="unique_user_station"
        ),
        db.CheckConstraint(
            "rating >= 1 AND rating <= 5",
            name="valid_station_rating"
        ),
    )


class Journey(db.Model):
    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False
    )

    title = db.Column(db.String(80), nullable=False)
    description = db.Column(db.String(500))

    stops = db.relationship(
        "JourneyStop",
        backref="journey",
        cascade="all, delete-orphan",
        order_by="JourneyStop.position"
    )


class JourneyStop(db.Model):
    id = db.Column(db.Integer, primary_key=True)

    journey_id = db.Column(
        db.Integer,
        db.ForeignKey("journey.id"),
        nullable=False
    )

    station_uuid = db.Column(db.String(36), nullable=False)
    station_name = db.Column(db.String(255), nullable=False)
    country_code = db.Column(db.String(2))
    favicon = db.Column(db.Text)

    position = db.Column(
        db.Integer,
        nullable=False,
        default=1
    )


class ListenSession(db.Model):
    """Written when the player starts. The server reads started_at later
    to decide whether 30 seconds have really passed."""

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False
    )

    station_uuid = db.Column(db.String(36), nullable=False)
    station_name = db.Column(db.String(255), nullable=False)
    country_code = db.Column(db.String(2), nullable=False)
    country_name = db.Column(db.String(100), nullable=False)

    started_at = db.Column(
        db.DateTime,
        nullable=False,
        default=utcnow
    )


class Stamp(db.Model):
    """One stamp per user per country, earned after 30 seconds of listening."""

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False
    )

    country_code = db.Column(db.String(2), nullable=False)
    country_name = db.Column(db.String(100), nullable=False)
    station_name = db.Column(db.String(255), nullable=False)

    earned_at = db.Column(
        db.DateTime,
        nullable=False,
        default=utcnow
    )

    __table_args__ = (
        db.UniqueConstraint(
            "user_id",
            "country_code",
            name="unique_user_country"
        ),
    )
