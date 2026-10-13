"""Inventory per provider-location (Shopify: inventoryitem, inventorylevel,
location refs). Each POD provider is one location; levels reconcile via
webhooks plus bounded polling."""

from fastapi import APIRouter

router = APIRouter(prefix="/inventory", tags=["inventory"])
