"""Customers and saved addresses (Shopify: customer, customeraddress refs)."""

from fastapi import APIRouter

router = APIRouter(prefix="/customers", tags=["customers"])
