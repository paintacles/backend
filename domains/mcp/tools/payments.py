"""Delegated payment authorization MCP tools for Paintacles."""

from typing import Any
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from core.errors import AppError
from domains.billing import service as billing_service
from domains.billing.errors import CardNotFoundError
from domains.customers.models import AgentToken
from domains.mcp.deps import AgentContext
from domains.mcp.errors import InsufficientScopeError
from domains.mcp.schemas import McpApprovalLinkResponse, McpPaymentResponse
from domains.orders import service as orders_service
from domains.orders.errors import (
    IllegalOrderTransitionError,
    OrderNotFoundError,
    UnsupportedCurrencyError,
)
from domains.orders.models import OrderStatus
from domains.payments import service as payments_service
from domains.payments.errors import (
    OrderNotPayableError,
    PaymentInProgressError,
    PaymentProviderUnavailableError,
    PaymentUnderReviewError,
    TooManyAttemptsError,
)
from domains.payments.models import PaymentStatus
from domains.promotions.errors import PromotionHoldLapsedError


async def pay_with_saved_card(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Authorize order payment using customer's saved tokenized card subject to spending caps."""
    if context.customer_id is None:
        raise InsufficientScopeError("checkout:pay")

    # 1. Resolve and Validate Order
    raw_order_id = arguments.get("order_id")
    if not raw_order_id:
        raise AppError(400, "invalid_parameter", "order_id is required")

    try:
        order_id = UUID(str(raw_order_id).strip())
    except ValueError:
        raise AppError(400, "invalid_parameter", "order_id must be a valid UUID") from None

    try:
        order = await orders_service.get_order(db, context.customer_id, order_id)
    except OrderNotFoundError:
        raise AppError(404, "order_not_found", f"Order '{order_id}' not found") from None

    if order.status != OrderStatus.PENDING_PAYMENT:
        raise AppError(
            409,
            "order_not_payable",
            f"Order '{order.order_number}' is not payable (status: {order.status.value})",
        )

    # 2. Enforce Dual Spending Caps (Per-Order and Lifetime in USD Minor Units)
    charge_minor = order.total_usd_minor if order.total_usd_minor is not None else order.total_minor

    if (
        context.max_spend_per_order_minor is not None
        and charge_minor > context.max_spend_per_order_minor
    ):
        raise AppError(
            403,
            "spend_cap_exceeded",
            (
                f"Order total {charge_minor} USD minor units exceeds agent per-order "
                f"spending limit of {context.max_spend_per_order_minor} minor units"
            ),
            meta={
                "order_total_minor": order.total_minor,
                "charge_minor": charge_minor,
                "max_spend_per_order_minor": context.max_spend_per_order_minor,
            },
        )

    spend_reserved = False
    if context.token_id is not None and context.max_lifetime_spend_minor is not None:
        # Atomically check and reserve lifetime budget in database to prevent concurrent double-spend
        res = await db.execute(
            update(AgentToken)
            .where(
                AgentToken.id == context.token_id,
                (AgentToken.spent_so_far_minor + charge_minor)
                <= AgentToken.max_lifetime_spend_minor,
            )
            .values(spent_so_far_minor=AgentToken.spent_so_far_minor + charge_minor)
        )
        if res.rowcount == 0:
            raise AppError(
                403,
                "lifetime_spend_cap_exceeded",
                (
                    f"Order total {charge_minor} USD minor units exceeds agent remaining lifetime "
                    f"spending budget ({context.spent_so_far_minor}/{context.max_lifetime_spend_minor} minor units)"
                ),
                meta={
                    "order_total_minor": order.total_minor,
                    "charge_minor": charge_minor,
                    "spent_so_far_minor": context.spent_so_far_minor,
                    "max_lifetime_spend_minor": context.max_lifetime_spend_minor,
                },
            )
        spend_reserved = True
        context.spent_so_far_minor += charge_minor

    # 3. Resolve Usable Saved Card
    async def _compensate_spend() -> None:
        if spend_reserved and context.token_id is not None:
            await db.execute(
                update(AgentToken)
                .where(AgentToken.id == context.token_id)
                .values(spent_so_far_minor=AgentToken.spent_so_far_minor - charge_minor)
            )
            context.spent_so_far_minor -= charge_minor

    raw_card_id = arguments.get("saved_card_id")
    card_uuid: UUID | None = None
    if raw_card_id:
        try:
            card_uuid = UUID(str(raw_card_id).strip())
        except ValueError:
            await _compensate_spend()
            raise AppError(400, "invalid_parameter", "saved_card_id must be a valid UUID") from None
    else:
        # Default to first active saved card
        cards, _ = await billing_service.list_cards(db, context.customer_id, 1, 10)
        if not cards:
            await _compensate_spend()
            raise AppError(
                404,
                "card_not_found",
                "No saved payment cards found on customer account. Use get_payment_approval_link instead.",
            )
        card_uuid = cards[0].id

    # 4. Initiate Charge Attempt
    try:
        payment = await payments_service.initiate(
            db=db,
            customer_id=context.customer_id,
            order_id=order.id,
            actor=f"customer:{context.customer_id}",
            saved_card_id=card_uuid,
        )
    except CardNotFoundError:
        await _compensate_spend()
        raise AppError(
            404, "card_not_found", f"Saved card '{card_uuid}' not found or unusable"
        ) from None
    except OrderNotPayableError as exc:
        await _compensate_spend()
        raise AppError(409, "order_not_payable", str(exc)) from exc
    except PromotionHoldLapsedError:
        await _compensate_spend()
        raise AppError(
            409,
            "promotion_hold_lapsed",
            "The promotional offer on this order has expired. Cancel the order and re-quote.",
        ) from None
    except (IllegalOrderTransitionError, PaymentInProgressError) as exc:
        await _compensate_spend()
        raise AppError(409, "payment_in_progress", str(exc)) from exc
    except PaymentUnderReviewError:
        await _compensate_spend()
        raise AppError(
            409,
            "payment_under_review",
            "This payment requires manual operator verification before proceeding.",
        ) from None
    except TooManyAttemptsError as exc:
        await _compensate_spend()
        raise AppError(409, "too_many_attempts", str(exc)) from exc
    except PaymentProviderUnavailableError as exc:
        # Ambiguous provider outcome: do not compensate spend reservation immediately
        # to prevent double-spending while webhook/reconciliation resolves charge.
        raise AppError(503, "payment_provider_unavailable", str(exc)) from exc
    except UnsupportedCurrencyError as exc:
        await _compensate_spend()
        raise AppError(422, "unsupported_currency", str(exc)) from exc
    except Exception:
        await _compensate_spend()
        raise

    # 5. Handle Outcome: Confirmed vs 3DS Requires Action
    if payment.status == PaymentStatus.CONFIRMED:
        # If lifetime cap was not present, increment spent_so_far_minor now
        if not spend_reserved and context.token_id is not None:
            await db.execute(
                update(AgentToken)
                .where(AgentToken.id == context.token_id)
                .values(spent_so_far_minor=AgentToken.spent_so_far_minor + charge_minor)
            )
            context.spent_so_far_minor += charge_minor

        summary = McpPaymentResponse(
            order_id=order.id,
            order_number=order.order_number,
            status="paid",
            total_minor=payment.amount_minor,
            currency=payment.currency,
            message=f"Payment for order {order.order_number} confirmed successfully.",
        )
        return {
            "content": [
                {
                    "type": "text",
                    "text": f"Payment confirmed! Order {order.order_number} is now marked as paid ({payment.amount_minor} {payment.currency}).",
                }
            ],
            "payment": summary.model_dump(mode="json"),
            "isError": False,
        }

    if payment.status != PaymentStatus.REQUIRES_ACTION:
        await _compensate_spend()

    if payment.status == PaymentStatus.REQUIRES_ACTION:
        auth_url = None
        if payment.next_action and isinstance(payment.next_action, dict):
            auth_url = payment.next_action.get("url") or payment.next_action.get("redirect_url")

        summary = McpPaymentResponse(
            order_id=order.id,
            order_number=order.order_number,
            status="requires_action",
            total_minor=payment.amount_minor,
            currency=payment.currency,
            auth_url=auth_url,
            message="Bank 3D Secure verification required. Please direct customer to auth_url to complete authorization.",
        )
        return {
            "content": [
                {
                    "type": "text",
                    "text": (
                        f"Bank 3D Secure verification is required for order {order.order_number}. "
                        f"Customer must open this authorization link to complete payment: {auth_url}"
                    ),
                }
            ],
            "payment": summary.model_dump(mode="json"),
            "isError": False,
        }

    summary = McpPaymentResponse(
        order_id=order.id,
        order_number=order.order_number,
        status=payment.status.value,
        total_minor=payment.amount_minor,
        currency=payment.currency,
        message=f"Payment status: {payment.status.value}",
    )
    return {
        "content": [
            {
                "type": "text",
                "text": f"Payment status for order {order.order_number}: {payment.status.value.upper()}.",
            }
        ],
        "payment": summary.model_dump(mode="json"),
        "isError": True,
    }


async def get_payment_approval_link(
    arguments: dict[str, Any], context: AgentContext, db: AsyncSession
) -> dict[str, Any]:
    """Generate a customer checkout link to manually review and pay for an order."""
    if context.customer_id is None:
        raise InsufficientScopeError("checkout:create")

    raw_order_id = arguments.get("order_id")
    if not raw_order_id:
        raise AppError(400, "invalid_parameter", "order_id is required")

    try:
        order_id = UUID(str(raw_order_id).strip())
    except ValueError:
        raise AppError(400, "invalid_parameter", "order_id must be a valid UUID") from None

    try:
        order = await orders_service.get_order(db, context.customer_id, order_id)
    except OrderNotFoundError:
        raise AppError(404, "order_not_found", f"Order '{order_id}' not found") from None

    checkout_url = f"/checkout/pay?order_id={order.id}"
    summary = McpApprovalLinkResponse(
        order_id=order.id,
        order_number=order.order_number,
        checkout_url=checkout_url,
        total_minor=order.total_minor,
        currency=order.currency,
        status=order.status.value,
    )

    return {
        "content": [
            {
                "type": "text",
                "text": (
                    f"Customer checkout link for order {order.order_number} "
                    f"({order.total_minor} {order.currency}): {checkout_url}"
                ),
            }
        ],
        "approval": summary.model_dump(mode="json"),
        "isError": False,
    }
