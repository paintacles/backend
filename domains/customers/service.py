"""Customer logic: registration, credentials, owned addresses.

Fail-closed notes: login never reveals whether the email exists (same error
both ways); email changes re-check uniqueness excluding self; the default
address switch clears siblings in the same unit as the write.
"""

from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.security import Role, ahash_password, averify_password, issue_token
from domains.customers import repository
from domains.customers.errors import AddressNotFoundError, EmailTakenError, InvalidCredentialsError
from domains.customers.models import Address, Customer
from domains.customers.schemas import (
    AddressCreate,
    AddressUpdate,
    CustomerUpdate,
    PasswordChange,
    RegisterRequest,
)


async def register(db: AsyncSession, data: RegisterRequest) -> tuple[Customer, str]:
    if await repository.email_taken(db, data.email):
        raise EmailTakenError(data.email)
    customer = Customer(
        email=data.email,
        password_hash=await ahash_password(data.password),
        first_name=data.first_name,
        last_name=data.last_name,
    )
    try:
        await repository.save(db, customer)
    except IntegrityError as exc:
        await db.rollback()
        raise EmailTakenError(data.email) from exc
    return customer, issue_token(customer.id, Role.CUSTOMER)


async def login(db: AsyncSession, email: str, password: str) -> tuple[Customer, str]:
    customer = await repository.get_by_email(db, email)
    if customer is None or not await averify_password(customer.password_hash, password):
        raise InvalidCredentialsError()
    return customer, issue_token(customer.id, Role.CUSTOMER)


async def get_profile(db: AsyncSession, customer_id: UUID) -> Customer:
    customer = await repository.get_customer(db, customer_id)
    if customer is None:
        raise InvalidCredentialsError()  # token valid but account gone: deny, don't leak
    return customer


async def update_profile(db: AsyncSession, customer_id: UUID, data: CustomerUpdate) -> Customer:
    customer = await get_profile(db, customer_id)
    if data.email is not None and data.email != customer.email:
        if await repository.email_taken(db, data.email, except_id=customer.id):
            raise EmailTakenError(data.email)
        customer.email = data.email
    if data.first_name is not None:
        customer.first_name = data.first_name
    if data.last_name is not None:
        customer.last_name = data.last_name
    if data.phone is not None:
        customer.phone = data.phone
    await repository.save(db, customer)
    return customer


async def change_password(db: AsyncSession, customer_id: UUID, data: PasswordChange) -> None:
    customer = await repository.get_customer(db, customer_id)
    if customer is None or not await averify_password(
        customer.password_hash, data.current_password
    ):
        raise InvalidCredentialsError()
    customer.password_hash = await ahash_password(data.new_password)
    await repository.save(db, customer)


async def create_address(db: AsyncSession, customer_id: UUID, data: AddressCreate) -> Address:
    if data.is_default:
        await repository.clear_default(db, customer_id)
    address = Address(customer_id=customer_id, **data.model_dump())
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
