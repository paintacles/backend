"""Payments: charge initiation, verification, refunds (Shopify: transaction,
refund refs). No fulfillment routing before payment confirmation."""

from fastapi import APIRouter

router = APIRouter(prefix="/payments", tags=["payments"])
