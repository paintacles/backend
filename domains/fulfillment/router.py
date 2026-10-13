"""Fulfillment routing and status (Shopify: fulfillment, fulfillmentorder,
locationsformove, cancellationrequest refs). Provider specifics live in
adapters/ behind the shared.providers.ProviderAdapter protocol."""

from fastapi import APIRouter

router = APIRouter(prefix="/fulfillment", tags=["fulfillment"])
