"""Inbound webhooks (Printify, Printful, payments) and outbound event fan-out
(Shopify: webhook, event refs). Handlers verify signatures, dedupe by
provider event id, and process idempotently."""

from fastapi import APIRouter

router = APIRouter(prefix="/webhooks", tags=["webhooks"])
