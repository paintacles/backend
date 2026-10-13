"""Carts, checkout, orders, refunds, discounts (Shopify: order, draftorder,
abandoned_checkouts, refund, discountcode, giftcard, order_risk refs).
Money is repriced server-side; checkout is idempotent."""

from fastapi import APIRouter

router = APIRouter(prefix="/orders", tags=["orders"])
