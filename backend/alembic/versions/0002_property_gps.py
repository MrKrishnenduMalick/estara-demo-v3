"""Add synthetic demo GPS metadata to properties.

Revision ID: 0002_property_gps
Revises: 0001
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_property_gps"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("properties", sa.Column("latitude", sa.Numeric(10, 7), nullable=True))
    op.add_column("properties", sa.Column("longitude", sa.Numeric(10, 7), nullable=True))
    op.add_column("properties", sa.Column("location_source", sa.String(length=32), nullable=True))
    op.add_column("properties", sa.Column("location_verified", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_index(
        "ix_properties_location_coordinates",
        "properties",
        ["latitude", "longitude"],
        postgresql_where=sa.text("latitude IS NOT NULL AND longitude IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_properties_location_coordinates", table_name="properties")
    op.drop_column("properties", "location_verified")
    op.drop_column("properties", "location_source")
    op.drop_column("properties", "longitude")
    op.drop_column("properties", "latitude")
