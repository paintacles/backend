"""Guarded checkout and order placement MCP tools for Paintacles."""

import uuid
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import AppError
from domains.customers import repository as customers_repo
from domains.customers.errors import AddressNotFoundError, EmailNotVerifiedError
from domains.customers.schemas import AddressCreate
from domains.fulfillment.errors import (
    DestinationNotServedError,
    ShippingUnavailableError,
)
from domains.mcp.deps import AgentContext
from domains.mcp.errors import InsufficientScopeError
from domains.mcp.schemas import McpOrderSummary
from domains.orders import repository as orders_repo
from domains.orders import service as orders_service
from domains.orders.errors import (
    CartConvertedError,
    CartEmptyError,
    CartNotFoundError,
    PriceChangedError,
    UnsupportedCurrencyError,
    VariantUnavailableError,
)
from domains.orders.schemas import CheckoutRequest


async def place_order(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Commit customer cart to a pending order with strict price guard and idempotency."""
    if context.customer_id is None:
        raise InsufficientScopeError("checkout:create")

    # 1. Price Guard (Mandatory)
    raw_expected = arguments.get("expected_total_minor")
    if raw_expected is None:
        raise AppError(
            400,
            "expected_total_minor_required",
            "expected_total_minor is required to prevent checkout on price shifts",
        )
    try:
        expected_total_minor = int(raw_expected)
        if expected_total_minor < 0:
            raise ValueError
    except ValueError, TypeError:
        raise AppError(
            400, "invalid_parameter", "expected_total_minor must be a non-negative integer"
        ) from None

    if (
        context.max_spend_per_order_minor is not None
        and expected_total_minor > context.max_spend_per_order_minor
    ):
        raise AppError(
            403,
            "spend_cap_exceeded",
            (
                f"Expected order total {expected_total_minor} exceeds agent per-order "
                f"spending limit of {context.max_spend_per_order_minor} minor units"
            ),
            meta={
                "expected_total_minor": expected_total_minor,
                "max_spend_per_order_minor": context.max_spend_per_order_minor,
            },
        )

    if (
        context.max_lifetime_spend_minor is not None
        and (context.spent_so_far_minor + expected_total_minor) > context.max_lifetime_spend_minor
    ):
        raise AppError(
            403,
            "lifetime_spend_cap_exceeded",
            (
                f"Expected order total {expected_total_minor} exceeds agent remaining lifetime "
                f"spending budget ({context.spent_so_far_minor}/{context.max_lifetime_spend_minor} minor units)"
            ),
            meta={
                "expected_total_minor": expected_total_minor,
                "spent_so_far_minor": context.spent_so_far_minor,
                "max_lifetime_spend_minor": context.max_lifetime_spend_minor,
            },
        )

    # 2. Idempotency Key
    raw_key = arguments.get("idempotency_key")
    if raw_key is not None:
        idempotency_key = str(raw_key).strip()
        if not idempotency_key or len(idempotency_key) > 128:
            raise AppError(
                400,
                "invalid_parameter",
                "idempotency_key must be between 1 and 128 characters",
            )
    else:
        idempotency_key = str(uuid.uuid4())

    existing_order = await orders_repo.get_order_by_key(db, context.customer_id, idempotency_key)
    if existing_order is not None:
        item_count = sum(item.quantity for item in existing_order.items)
        checkout_url = f"/checkout/pay?order_id={existing_order.id}"
        summary = McpOrderSummary(
            order_id=existing_order.id,
            order_number=existing_order.order_number,
            status=existing_order.status.value,
            total_minor=existing_order.total_minor,
            currency=existing_order.currency,
            item_count=item_count,
            is_gift=existing_order.is_gift,
            created=False,
            checkout_url=checkout_url,
        )
        return {
            "content": [
                {
                    "type": "text",
                    "text": (
                        f"Order {existing_order.order_number} replayed from existing checkout! "
                        f"Status: {existing_order.status.value.upper()}, Total: {existing_order.total_minor} {existing_order.currency}. "
                        f"Customer checkout link: {checkout_url}"
                    ),
                }
            ],
            "order": summary.model_dump(mode="json"),
            "isError": False,
        }

    # 3. Resolve Destination
    raw_addr_id = arguments.get("address_id")
    raw_shipping_addr = arguments.get("shipping_address")
    address_id: UUID | None = None
    shipping_addr_obj: AddressCreate | None = None

    if raw_addr_id:
        try:
            address_id = UUID(str(raw_addr_id).strip())
        except ValueError:
            raise AppError(400, "invalid_parameter", "address_id must be a valid UUID") from None
    elif raw_shipping_addr and isinstance(raw_shipping_addr, dict):
        try:
            shipping_addr_obj = AddressCreate(**raw_shipping_addr)
        except ValidationError as exc:
            raise AppError(400, "invalid_shipping_address", str(exc)) from exc
    else:
        # Fallback to customer's default address
        default_addr = await customers_repo.get_default_address(db, context.customer_id)
        if default_addr is not None:
            address_id = default_addr.id
        else:
            raise AppError(
                400,
                "destination_required",
                "Either address_id or shipping_address is required for order fulfillment",
            )

    # 4. Resolve Cart
    raw_cart_id = arguments.get("cart_id")
    if raw_cart_id:
        try:
            cart_id = UUID(str(raw_cart_id).strip())
            cart = await orders_service.get_cart(db, context.customer_id, cart_id)
        except ValueError:
            raise AppError(400, "invalid_parameter", "cart_id must be a valid UUID") from None
        except CartNotFoundError:
            raise AppError(404, "cart_not_found", f"Cart '{cart_id}' not found") from None
    else:
        try:
            cart = await orders_service.get_active_cart(db, context.customer_id)
        except CartNotFoundError:
            raise AppError(
                400, "cart_empty", "Cannot place order: customer has no active cart"
            ) from None

    req_currency = arguments.get("currency")
    actor = f"customer:{context.customer_id}"

    try:
        checkout_data = CheckoutRequest(
            cart_id=cart.id,
            address_id=address_id,
            shipping_address=shipping_addr_obj,
            currency=req_currency,
            expected_total_minor=expected_total_minor,
        )
    except (ValueError, ValidationError) as exc:
        raise AppError(400, "invalid_checkout_request", str(exc)) from exc

    try:
        order, created = await orders_service.checkout(
            db=db,
            customer_id=context.customer_id,
            data=checkout_data,
            idempotency_key=idempotency_key,
            actor=actor,
        )
    except PriceChangedError as exc:
        quote_summary = None
        if exc.quote is not None:
            b = exc.quote.breakdown
            quote_summary = {
                "total_minor": b.total_minor,
                "currency": exc.currency,
                "subtotal_minor": b.subtotal_minor,
                "shipping_minor": b.shipping_minor,
                "tax_minor": b.tax_minor,
                "discount_minor": b.discount_minor,
            }
        return {
            "content": [
                {
                    "type": "text",
                    "text": (
                        f"Price guard refusal: The total changed since quoting. "
                        f"Expected {expected_total_minor} {exc.currency}, but current total is {exc.total_minor} {exc.currency}. "
                        f"Please review the updated quote with the customer."
                    ),
                }
            ],
            "error_code": "price_changed",
            "expected_total_minor": expected_total_minor,
            "current_total_minor": exc.total_minor,
            "currency": exc.currency,
            "updated_quote": quote_summary,
            "isError": True,
        }
    except EmailNotVerifiedError:
        raise AppError(
            403, "email_not_verified", "Customer email must be verified before placing an order"
        ) from None
    except CartEmptyError:
        raise AppError(
            400, "cart_empty", "Cannot place an order with an empty shopping cart"
        ) from None
    except CartConvertedError:
        raise AppError(
            409, "cart_converted", "This cart has already been converted into an order"
        ) from None
    except CartNotFoundError:
        raise AppError(404, "cart_not_found", "Active cart not found") from None
    except AddressNotFoundError:
        raise AppError(404, "address_not_found", f"Address '{address_id}' not found") from None
    except VariantUnavailableError as exc:
        raise AppError(
            400,
            "item_unavailable",
            f"Variant '{exc.variant_id}' is unavailable ({exc.reason}) and cannot be ordered",
        ) from exc
    except (ShippingUnavailableError, DestinationNotServedError) as exc:
        raise AppError(
            422,
            "shipping_unavailable",
            f"Shipping destination cannot be served: {exc}",
        ) from exc
    except UnsupportedCurrencyError as exc:
        raise AppError(
            400, "unsupported_currency", f"Unsupported currency: {exc.currency}"
        ) from exc

    item_count = sum(item.quantity for item in order.items)
    checkout_url = f"/checkout/pay?order_id={order.id}"

    summary = McpOrderSummary(
        order_id=order.id,
        order_number=order.order_number,
        status=order.status.value,
        total_minor=order.total_minor,
        currency=order.currency,
        item_count=item_count,
        is_gift=order.is_gift,
        created=created,
        checkout_url=checkout_url,
    )

    return {
        "content": [
            {
                "type": "text",
                "text": (
                    f"Order {order.order_number} {'placed successfully' if created else 'replayed from existing checkout'}! "
                    f"Status: {order.status.value.upper()}, Total: {order.total_minor} {order.currency}. "
                    f"Customer checkout link: {checkout_url}"
                ),
            }
        ],
        "order": summary.model_dump(mode="json"),
        "isError": False,
    }
