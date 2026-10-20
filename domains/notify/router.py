"""Public email routes. One-click unsubscribe: the link in an optional email carries a signed
token naming the customer and the category, so no sign-in is needed (and mail clients that POST
it for the "unsubscribe" button cannot sign in anyway)."""

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.errors import AppError
from core.rate_limit import limit
from domains.customers import service as customers_service
from domains.notify import unsubscribe

router = APIRouter(prefix="/email", tags=["email"])


@router.post("/unsubscribe", response_model=dict)
@limit("default")
async def unsubscribe_from_link(
    request: Request, token: str, db: AsyncSession = Depends(get_db)
) -> dict:
    """Stop one category of optional email. Only ever switches off; safe to repeat. A token we
    did not sign is a 400 that says nothing about why."""
    _ = request
    named = unsubscribe.read_token(token)
    if named is None:
        raise AppError(
            status.HTTP_400_BAD_REQUEST, "invalid_unsubscribe_link", "This link is not valid"
        )
    customer_id, category = named
    await customers_service.unsubscribe(db, customer_id, category)
    return {"unsubscribed": category}
