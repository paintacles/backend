"""Catalog I/O contracts. Request and response shapes are never shared;
read-only fields (ids, timestamps) appear only on responses.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"


class VariantCreate(BaseModel):
    sku: str = Field(..., min_length=1, max_length=128)
    title: str = Field(..., min_length=1, max_length=255)
    price_minor: int = Field(..., ge=0)
    compare_at_minor: int | None = Field(None, ge=0)
    attributes: dict = Field(default_factory=dict)
    position: int = Field(0, ge=0)

    model_config = ConfigDict(str_strip_whitespace=True)


class VariantUpdate(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=255)
    price_minor: int | None = Field(None, ge=0)
    compare_at_minor: int | None = Field(None, ge=0)
    attributes: dict | None = None
    position: int | None = Field(None, ge=0)


class VariantResponse(BaseModel):
    id: UUID
    product_id: UUID
    sku: str
    title: str
    price_minor: int
    compare_at_minor: int | None
    attributes: dict
    position: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ImageCreate(BaseModel):
    url: str = Field(..., min_length=1)
    alt: str | None = Field(None, max_length=255)
    variant_id: UUID | None = None
    position: int = Field(0, ge=0)


class ImageResponse(BaseModel):
    id: UUID
    product_id: UUID
    variant_id: UUID | None
    url: str
    alt: str | None
    position: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ProductCreate(BaseModel):
    slug: str = Field(..., min_length=1, max_length=255, pattern=SLUG_PATTERN)
    title: str = Field(..., min_length=1, max_length=255)
    description: str | None = None
    metafields: dict = Field(default_factory=dict)
    variants: list[VariantCreate] = Field(default_factory=list, max_length=100)

    model_config = ConfigDict(str_strip_whitespace=True)


class ProductUpdate(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None
    metafields: dict | None = None


class ProductResponse(BaseModel):
    id: UUID
    slug: str
    title: str
    description: str | None
    status: str
    metafields: dict
    variants: list[VariantResponse] = Field(default_factory=list)
    images: list[ImageResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CollectionCreate(BaseModel):
    slug: str = Field(..., min_length=1, max_length=255, pattern=SLUG_PATTERN)
    title: str = Field(..., min_length=1, max_length=255)
    rule: dict | None = None

    model_config = ConfigDict(str_strip_whitespace=True)


class CollectionResponse(BaseModel):
    id: UUID
    slug: str
    title: str
    rule: dict | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
