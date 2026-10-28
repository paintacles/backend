"""Shared pagination contract. All list endpoints paginate."""

from math import ceil
from typing import Self

from fastapi import Query
from pydantic import BaseModel, Field


class PaginationParams(BaseModel):
    page: int = Field(1, ge=1)
    page_size: int = Field(20, ge=1, le=100)


def pagination(
    page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)
) -> PaginationParams:
    """Route dependency: bad page/page_size is a 422 envelope, not a server error."""
    return PaginationParams(page=page, page_size=page_size)


class PaginatedResponse[T](BaseModel):
    items: list[T]
    total: int
    page: int
    page_size: int
    pages: int

    @classmethod
    def build(cls, items: list[T], total: int, params: PaginationParams) -> Self:
        """Construct a paginated envelope from items, total count, and pagination params.

        :param items: Items belonging to the current page.
        :return: Populated page envelope.
        """
        return cls(
            items=items,
            total=total,
            page=params.page,
            page_size=params.page_size,
            pages=ceil(total / params.page_size) if params.page_size else 0,
        )
