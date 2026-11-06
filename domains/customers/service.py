"""Customer logic: registration, credentials, owned addresses.

Fail-closed notes: login never reveals whether the email exists (same error
both ways); email changes re-check uniqueness excluding self; the default
address switch clears siblings in the same unit as the write.
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.security import (
    SCOPE_DEPENDENCIES,
    SCOPE_REGISTRY,
    AgentScope,
    ahash_password,
    expand_scopes,
)
from domains.customers import account_service, repository
from domains.customers.errors import (
    AccountLockedError,
    AddressInvalidError,
    AddressNotFoundError,
    AgentTokenNotFoundError,
    BirthdayLockedError,
    EmailTakenError,
    InvalidCredentialsError,
)
from domains.customers.models import Address, AgentToken, Customer
from domains.customers.schemas import (
    AddressCreate,
    AddressUpdate,
    AgentTokenCreate,
    AgentTokenUpdate,
    CustomerUpdate,
    EmailPreferencesUpdate,
    OnboardingRequest,
    OnboardingStatus,
    PasswordChange,
    PreferencesUpdate,
    RegisterRequest,
    ScopeDescriptor,
)
from domains.notify import service as notify_service
from domains.notify.registry import (
    ACCOUNT_SECURITY,
    MARKETING,
    ORDER_MONEY,
    ORDER_UPDATES,
    REVIEWS,
    WISHLIST_ALERTS,
)
from shared import geo

# What a customer cannot switch off, for the preferences screen to say so.
ALWAYS_SENT = (ORDER_MONEY, ACCOUNT_SECURITY)


async def register(
    db: AsyncSession, data: RegisterRequest, client: account_service.ClientInfo | None = None
) -> tuple[Customer, account_service.Tokens]:
    if await repository.email_taken(db, data.email):
        raise EmailTakenError(data.email)
    customer = Customer(
        email=data.email,
        password_hash=await ahash_password(data.password),
        first_name=data.first_name,
        last_name=data.last_name,
        phone=data.phone,
        preferred_currency=data.preferred_currency,
        marketing_emails=data.marketing_emails,
        marketing_consent_at=datetime.now(UTC) if data.marketing_emails else None,
    )
    try:
        await repository.save(db, customer)
    except IntegrityError as exc:
        await db.rollback()
        raise EmailTakenError(data.email) from exc
    # One email does both jobs: it welcomes the customer and carries the confirmation link.
    await account_service.send_email_verification(db, customer, welcome=True)
    return customer, await account_service.start_session(db, customer.id, client)


async def login(
    db: AsyncSession,
    email: str,
    password: str,
    client: account_service.ClientInfo | None = None,
) -> tuple[Customer, account_service.Tokens]:
    customer = await repository.get_by_email(db, email)
    if customer is None:
        await account_service.burn_password_check(password)
        raise InvalidCredentialsError()
    try:
        await account_service.check_password(db, customer, password)
    except AccountLockedError:
        raise InvalidCredentialsError() from None  # sign-in never says which accounts exist
    return customer, await account_service.start_session(db, customer.id, client)


async def get_profile(db: AsyncSession, customer_id: UUID) -> Customer:
    customer = await repository.get_customer(db, customer_id)
    if customer is None:
        raise InvalidCredentialsError()  # token valid but account gone: deny, don't leak
    return customer


async def onboarding_status(db: AsyncSession, customer: Customer) -> OnboardingStatus:
    has_address = await repository.count_addresses(db, customer.id) > 0
    verified = customer.email_verified_at is not None
    return OnboardingStatus(
        has_address=has_address, email_verified=verified, complete=has_address and verified
    )


async def complete_onboarding(
    db: AsyncSession, customer_id: UUID, data: OnboardingRequest
) -> Customer:
    """The first (default) address; replaying it updates that address instead of adding
    another."""
    customer = await get_profile(db, customer_id)
    payload = data.address.model_dump()
    payload["is_default"] = True
    existing = await repository.get_default_address(db, customer_id)
    if existing is None:
        await create_address(db, customer_id, AddressCreate(**payload))
    else:
        await repository.clear_default(db, customer_id)
        for field, value in payload.items():
            setattr(existing, field, value)
        if not existing.phone:
            existing.phone = customer.phone
        await repository.save(db, existing)
    return customer


async def update_profile(db: AsyncSession, customer_id: UUID, data: CustomerUpdate) -> Customer:
    customer = await get_profile(db, customer_id)
    if data.first_name is not None:
        customer.first_name = data.first_name
    if data.last_name is not None:
        customer.last_name = data.last_name
    if data.phone is not None:
        customer.phone = data.phone
    await repository.save(db, customer)
    return customer


async def update_preferences(
    db: AsyncSession, customer_id: UUID, data: PreferencesUpdate
) -> Customer:
    customer = await get_profile(db, customer_id)
    if data.preferred_currency is not None:
        customer.preferred_currency = data.preferred_currency
    if data.marketing_emails is not None:
        _set_marketing(customer, data.marketing_emails)
    if "birthday_month" in data.model_fields_set:
        _set_birthday(customer, data.birthday_month)
    await repository.save(db, customer)
    return customer


BIRTHDAY_LOCK = timedelta(days=365)


def birthday_can_change_after(customer: Customer) -> datetime | None:
    """When the birthday month may next be changed, or None if it can be now."""
    if customer.birthday_set_at is None:
        return None
    unlocked = _aware(customer.birthday_set_at) + BIRTHDAY_LOCK
    return unlocked if unlocked > datetime.now(UTC) else None


def _aware(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment


def _set_birthday(customer: Customer, month: int | None) -> None:
    """Clearing is always allowed and keeps the time it was last set, so clearing and setting
    again does not get around the once-a-year limit. Setting the same month is a no-op."""
    if month is None:
        customer.birthday_month = None
        return
    if month == customer.birthday_month:
        return
    locked_until = birthday_can_change_after(customer)
    if locked_until is not None:
        raise BirthdayLockedError(locked_until)
    customer.birthday_month = month
    customer.birthday_set_at = datetime.now(UTC)


def _set_marketing(customer: Customer, enabled: bool) -> None:
    """The one place marketing consent changes, so its timestamp can never disagree with it."""
    if enabled != customer.marketing_emails:
        customer.marketing_emails = enabled
        customer.marketing_consent_at = datetime.now(UTC) if enabled else None


async def get_email_preferences(db: AsyncSession, customer_id: UUID) -> dict:
    await get_profile(db, customer_id)  # unknown or deleted accounts read as gone
    return await _email_preferences(db, customer_id)


async def _email_preferences(db: AsyncSession, customer_id: UUID) -> dict:
    choices = await notify_service.customer_preferences(db, customer_id)
    return {**choices, "always_sent": list(ALWAYS_SENT)}


async def update_email_preferences(
    db: AsyncSession, customer_id: UUID, data: EmailPreferencesUpdate
) -> dict:
    customer = await get_profile(db, customer_id)
    if data.marketing is not None:
        _set_marketing(customer, data.marketing)
        await repository.save(db, customer)
    for category in (ORDER_UPDATES, REVIEWS, WISHLIST_ALERTS):
        choice = getattr(data, category)
        if choice is not None:
            await notify_service.set_category(db, customer_id, category, choice)
    return await _email_preferences(db, customer_id)


async def unsubscribe(db: AsyncSession, customer_id: UUID, category: str) -> None:
    """Switch one optional category off, from a signed link. Never switches anything on, and an
    account that is gone is a quiet success (the link is signed, so there is nothing to probe)."""
    customer = await repository.get_customer(db, customer_id)
    if customer is None:
        return
    if category == MARKETING:
        _set_marketing(customer, False)
        await repository.save(db, customer)
    else:
        await notify_service.set_category(db, customer_id, category, False)


async def change_password(
    db: AsyncSession, customer_id: UUID, data: PasswordChange, keep_session: UUID | None
) -> None:
    """Every other session ends; the one that made the change stays signed in."""
    customer = await repository.get_customer(db, customer_id)
    if customer is None:
        raise InvalidCredentialsError()
    await account_service.check_password(db, customer, data.current_password)
    customer.password_hash = await ahash_password(data.new_password)
    await repository.save(db, customer)
    await account_service.end_other_sessions(db, customer.id, keep_session, "password_change")
    await account_service.send_password_changed_notice(db, customer)


async def create_address(db: AsyncSession, customer_id: UUID, data: AddressCreate) -> Address:
    values = data.model_dump()
    if not values["phone"]:
        # One phone, saved once: an address without its own number uses the account's.
        values["phone"] = (await get_profile(db, customer_id)).phone
    if data.is_default:
        await repository.clear_default(db, customer_id)
    address = Address(customer_id=customer_id, **values)
    await repository.save(db, address)
    return address


async def list_addresses(
    db: AsyncSession, customer_id: UUID, page: int, page_size: int
) -> tuple[list[Address], int]:
    return await repository.list_addresses(db, customer_id, page_size, (page - 1) * page_size)


async def update_address(
    db: AsyncSession, customer_id: UUID, address_id: UUID, data: AddressUpdate
) -> Address:
    address = await repository.get_address(db, customer_id, address_id)
    if address is None:
        raise AddressNotFoundError(address_id)
    patch = data.model_dump(exclude_unset=True)
    make_default = patch.pop("is_default", None)
    for field, value in patch.items():
        if value is not None:
            setattr(address, field, value)
    _check_country_rules(address)
    if make_default:
        await repository.clear_default(db, customer_id)
        address.is_default = True
    elif make_default is False:
        address.is_default = False
    await repository.save(db, address)
    return address


async def delete_address(db: AsyncSession, customer_id: UUID, address_id: UUID) -> None:
    address = await repository.get_address(db, customer_id, address_id)
    if address is None:
        raise AddressNotFoundError(address_id)
    await repository.delete(db, address)


def _check_country_rules(address: Address) -> None:
    """The merged address must satisfy its country's rules: a PATCH of only the country can
    leave an old postal code or province invalid, and the schema cannot see stored values."""
    try:
        address.postal_code = geo.validate_postal(address.country, address.postal_code)
    except ValueError as exc:
        raise AddressInvalidError("postal_code", str(exc)) from None
    try:
        address.province = geo.validate_province(address.country, address.province)
    except ValueError as exc:
        raise AddressInvalidError("province", str(exc)) from None


async def create_agent_token(
    db: AsyncSession, customer_id: UUID, data: AgentTokenCreate
) -> tuple[AgentToken, str]:
    """Issue a scoped Personal Access Token for an AI agent.

    Returns the persisted AgentToken model and the raw plaintext token.
    The plaintext token is shown only once and cannot be recovered from the database.
    """
    raw_secret = secrets.token_hex(24)
    plaintext_token = f"pnt_agent_{raw_secret}"
    token_hash = hashlib.sha256(plaintext_token.encode("utf-8")).hexdigest()
    token_prefix = f"pnt_{raw_secret[:6]}"

    expanded_scopes = sorted(expand_scopes(data.scopes))
    expires_at = (
        datetime.now(UTC) + timedelta(days=data.expires_in_days) if data.expires_in_days else None
    )

    token = AgentToken(
        customer_id=customer_id,
        name=data.name,
        token_prefix=token_prefix,
        token_hash=token_hash,
        scopes=expanded_scopes,
        max_spend_per_order_minor=data.max_spend_per_order_minor,
        max_lifetime_spend_minor=data.max_lifetime_spend_minor,
        spent_so_far_minor=0,
        expires_at=expires_at,
    )
    await repository.save(db, token)
    return token, plaintext_token


async def list_agent_tokens(db: AsyncSession, customer_id: UUID) -> list[AgentToken]:
    return await repository.list_agent_tokens(db, customer_id)


async def revoke_agent_token(db: AsyncSession, customer_id: UUID, token_id: UUID) -> None:
    now = datetime.now(UTC)
    success = await repository.revoke_agent_token(db, customer_id, token_id, now)
    if not success:
        raise AgentTokenNotFoundError(token_id)


async def update_agent_token(
    db: AsyncSession, customer_id: UUID, token_id: UUID, data: AgentTokenUpdate
) -> AgentToken:
    """Selectively update metadata, scopes, and spend limits on an active agent token.

    Token credentials (hash, prefix, creation date) remain immutable.
    """
    token = await repository.get_agent_token(db, customer_id, token_id)
    now = datetime.now(UTC)
    expires_at = (
        token.expires_at.replace(tzinfo=UTC)
        if token is not None and token.expires_at is not None and token.expires_at.tzinfo is None
        else (token.expires_at if token is not None else None)
    )
    if (
        token is None
        or token.revoked_at is not None
        or (expires_at is not None and expires_at <= now)
    ):
        raise AgentTokenNotFoundError(token_id)

    if data.name is not None:
        token.name = data.name

    if data.scopes is not None:
        token.scopes = sorted(expand_scopes(data.scopes))

    new_per_order = (
        data.max_spend_per_order_minor
        if data.max_spend_per_order_minor is not None
        else token.max_spend_per_order_minor
    )
    new_lifetime = (
        data.max_lifetime_spend_minor
        if data.max_lifetime_spend_minor is not None
        else token.max_lifetime_spend_minor
    )

    if new_per_order is not None and new_lifetime is not None and new_per_order > new_lifetime:
        raise ValueError("max_spend_per_order_minor cannot exceed max_lifetime_spend_minor")

    if data.max_spend_per_order_minor is not None:
        token.max_spend_per_order_minor = data.max_spend_per_order_minor

    if data.max_lifetime_spend_minor is not None:
        token.max_lifetime_spend_minor = data.max_lifetime_spend_minor

    await repository.save(db, token)
    return token


def list_available_scopes() -> list[ScopeDescriptor]:
    """Return all available agent scopes with their names, descriptions, and dependency trees."""
    descriptors: list[ScopeDescriptor] = []
    for scope_enum in AgentScope:
        meta = SCOPE_REGISTRY.get(scope_enum)
        if meta is None:
            continue
        implies = [dep.value for dep in SCOPE_DEPENDENCIES.get(scope_enum, set())]
        descriptors.append(
            ScopeDescriptor(
                scope=scope_enum.value,
                name=meta.name,
                description=meta.description,
                category=meta.category,
                implies=sorted(implies),
            )
        )
    return descriptors
