"""Catalog: products, variants, images, collections (Shopify: product,
variant, image, metafield, customcollection/smartcollection refs)."""

from fastapi import APIRouter

router = APIRouter(prefix="/catalog", tags=["catalog"])
