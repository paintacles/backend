"""Catalog routes: HTTP translation only — no queries, no business rules.

Every write requires the admin role. Reads are public but role-aware: admins
see every product in full; everyone else sees only active products, in the
storefront view (no provider ids, cost, safety raw, or sync internals).
"""

from typing import Literal, NamedTuple
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile, status
from fastapi.encoders import jsonable_encoder
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import SUPPORTED_CURRENCIES, image_max_source_bytes
from core.db import get_db
from core.dependencies import admin_session_is_live, require_admin
from core.errors import AppError
from core.pagination import PaginatedResponse, PaginationParams, pagination
from core.rate_limit import limit
from core.security import Role, TokenPayload, verify_token
from domains.admin import audit
from domains.admin.deps import current_admin
from domains.admin.models import Admin
from domains.catalog import artwork_service, category_service, repository, search_service, service
from domains.catalog.artwork_schemas import (
    ProductArtworkResponse,
    UploadGrantRequest,
    UploadGrantResponse,
)
from domains.catalog.errors import (
    BelowCostError,
    CategoryInUseError,
    CategoryNotFoundError,
    CategoryOrderMismatchError,
    CategoryProtectedError,
    CollectionChangeUnconfirmedError,
    CollectionHasNoRuleError,
    CollectionNotFoundError,
    ExclusionNotFoundError,
    GrantExpiredError,
    GrantNotFoundError,
    GrantRejectedError,
    IllegalStatusTransitionError,
    ImageVariantMismatchError,
    InvalidCategoryWordsError,
    InvalidVariantError,
    MemberNotFoundError,
    MemberOrderMismatchError,
    PositionConflictError,
    PriceChangeUnconfirmedError,
    ProductArchivedError,
    ProductImageNotFoundError,
    ProductInHighlightsError,
    ProductIsExcludedError,
    ProductIsPinnedError,
    ProductNotFoundError,
    ProductNotSellableError,
    ProviderOwnedFieldError,
    SkuConflictError,
    UploadMissingError,
    VariantNotDeletableError,
    VariantNotFoundError,
    VariantOrderMismatchError,
)
from domains.catalog.models import ProductStatus
from domains.catalog.product_types import canonical_option_name
from domains.catalog.schemas import (
    INT4_MAX,
    ArchiveRequest,
    AvailableWord,
    BulkChannelUpdateReport,
    BulkChannelUpdateRequest,
    BulkPublishReport,
    BulkPublishRequest,
    CategoriesPageResponse,
    CategoryCreate,
    CategoryOrder,
    CategoryPublishReport,
    CategoryPublishRequest,
    CategoryResponse,
    CategoryUpdate,
    CollectionCreate,
    CollectionExclusionAdd,
    CollectionExclusionResponse,
    CollectionImageSet,
    CollectionMemberAdd,
    CollectionMemberOrder,
    CollectionMemberResponse,
    CollectionResponse,
    CollectionUpdate,
    ExplainResponse,
    ImageCreate,
    ImageResponse,
    ImageUpdate,
    PriceChangeResponse,
    ProductCreate,
    ProductResponse,
    ProductUpdate,
    PublicCategoryResponse,
    PublicProductResponse,
    ReclassifyReport,
    SearchInsightsResponse,
    SearchResponse,
    SuggestResponse,
    VariantAdd,
    VariantOrder,
    VariantResponse,
    VariantUpdate,
)
from domains.catalog.search_repository import InvalidFilterError, SearchFilters
from shared import handles, images
from shared.colour_family import FAMILIES as COLOUR_FAMILIES
from shared.fx import FxRate
from shared.storage import r2
from shared.storage.errors import StorageError, StorageUnavailableError

router = APIRouter(prefix="/catalog", tags=["catalog"])

# What a product's print file may weigh when it is posted to the API itself (the body is read
# into memory). core.middleware.ARTWORK_BODY_LIMIT is this plus multipart framing.
MAX_INLINE_ARTWORK_BYTES = 10 * 1024 * 1024


def _error(status_code: int, code: str, message: str) -> AppError:
    return AppError(status_code=status_code, code=code, message=message)


async def _read_image_upload(file: UploadFile) -> bytes:
    max_bytes = image_max_source_bytes()
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "file_too_large",
            f"file too large: max {max_bytes} bytes",
        )
    return data


def _handle_image_error(exc: Exception) -> AppError:
    if isinstance(exc, images.ImageRejected):
        return _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "image_rejected", str(exc))
    if isinstance(exc, (r2.StorageUnavailableError, StorageUnavailableError)):
        return _error(status.HTTP_503_SERVICE_UNAVAILABLE, "storage_unavailable", str(exc))
    if isinstance(exc, (r2.StorageError, StorageError)):
        return _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "image_rejected", str(exc))
    if isinstance(exc, ValueError):
        return _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "validation_error", str(exc))
    raise exc


async def _optional_admin(request: Request, db: AsyncSession) -> TokenPayload | None:
    """Best-effort admin identity for role-aware reads. Never raises:
    missing/invalid tokens, and admin tokens whose session ended, read as public."""
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    try:
        payload = verify_token(token)
    except Exception:  # noqa: BLE001 — any token problem reads as public
        return None
    if payload.role != Role.ADMIN or not await admin_session_is_live(db, payload):
        return None
    return payload


class _Fx(NamedTuple):
    currency: str
    rate: FxRate | None


async def storefront_currency(currency: str = "USD", db: AsyncSession = Depends(get_db)) -> _Fx:
    """`?currency=` for storefront reads: validated, with its rate loaded (None for USD).
    A supported currency without a rate is not an error: the page renders with every
    variant unavailable (`currency_unavailable`), so the UI can say so."""
    code = currency.strip().upper()
    if code not in SUPPORTED_CURRENCIES:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "unsupported_currency",
            f"unsupported currency: {currency[:8]}",
            field="currency",
        )
    return _Fx(code, None if code == "USD" else await repository.get_rate(db, code))


def _view(product, is_admin: bool, fx: _Fx | None = None):
    """Admins see the full product; everyone else gets the storefront view
    (no provider ids, cost, safety raw, or sync internals)."""
    if is_admin:
        return product
    from domains.catalog import printify_sync

    fx = fx or _Fx("USD", None)
    return printify_sync.present_public(product, fx.rate, fx.currency)


def _require_visible(product, is_admin: bool, ref: object) -> None:
    """Drafts and archived products do not exist for the public: 404, the same
    answer as an unknown id, so nothing about unpublished work leaks."""
    if not is_admin and product.status != ProductStatus.ACTIVE:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", f"product not found: {ref}")


@router.post("/products", response_model=ProductResponse, status_code=201)
@limit("default")
async def create_product(
    request: Request,
    body: ProductCreate,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> ProductResponse:
    _ = request
    try:
        product = await service.create(db, body)
    except (SkuConflictError, PositionConflictError) as exc:
        raise _error(status.HTTP_409_CONFLICT, "variant_conflict", str(exc)) from exc
    await audit.record(db, admin, "product_created", "product", product.id, slug=product.slug)
    return product


@router.get("/products", response_model=PaginatedResponse[ProductResponse | PublicProductResponse])
@limit("default")
async def list_products(
    request: Request,
    params: PaginationParams = Depends(pagination),
    artwork: Literal["present", "missing"] | None = None,
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
):
    """`artwork=missing|present` (admin only) filters by whether the product has
    any print file."""
    # Resolved once: _optional_admin verifies a JWT, and the public view must
    # also exclude non-active products from the items AND the total.
    is_admin = await _optional_admin(request, db) is not None
    if artwork is not None and not is_admin:
        raise _error(status.HTTP_403_FORBIDDEN, "admin_required", "artwork filter is admin only")
    items, total = await service.list_products(
        db,
        params.page,
        params.page_size,
        None if is_admin else ProductStatus.ACTIVE,
        None if artwork is None else artwork == "present",
    )
    return PaginatedResponse.build([_view(p, is_admin, fx) for p in items], total, params)


@router.post("/products/bulk-publish", response_model=BulkPublishReport)
@limit("default")
async def bulk_publish_products(
    request: Request,
    body: BulkPublishRequest | None = None,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> BulkPublishReport:
    """Take multiple draft products live (or all drafts if product_ids is omitted or empty).
    Each product passes through the same publish checks as publishing one by one.
    Updates and commits each product individually so valid products go live even if
    some fail."""
    _ = request
    req = body or BulkPublishRequest()
    report = await service.bulk_publish(db, req.product_ids or None, dry_run=req.dry_run)
    if not req.dry_run:
        await audit.record(
            db,
            admin,
            "products_bulk_published",
            "product",
            None,
            published=report["published"],
            skipped=len(report["skipped"]),
        )
    return BulkPublishReport(**report)


@router.post("/products/bulk/channels", response_model=BulkChannelUpdateReport)
@limit("default")
async def bulk_set_channel_publishing(
    request: Request,
    body: BulkChannelUpdateRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> BulkChannelUpdateReport:
    """Set external channel publishing flag across multiple products."""
    _ = request
    report = await service.bulk_set_channel(db, body.product_ids, body.channel, body.enabled)
    await audit.record(
        db,
        admin,
        "products_channel_updated",
        "product",
        None,
        channel=body.channel,
        enabled=body.enabled,
        updated=report["updated"],
        skipped=len(report["skipped"]),
    )
    return BulkChannelUpdateReport(**report)


MAX_SEARCH_TAGS = 4
MAX_SEARCH_OPTIONS = 3
MAX_SEARCH_COLOURS = 4
# The id no category has, for a `type` filter that names nothing.
NO_CATEGORY = UUID(int=0)


def _search_filters(
    tag: list[str],
    option: list[str],
    min_price: int | None,
    max_price: int | None,
    on_sale: bool | None,
    available: bool | None,
    status_filter: ProductStatus | None,
    min_rating: float | None = None,
    category_id: UUID | None = None,
    colour: list[str] | None = None,
    collection_id: UUID | None = None,
    collection_clause=None,
) -> SearchFilters:
    def bad(message: str) -> AppError:
        return _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_search_filter", message)

    if len(tag) > MAX_SEARCH_TAGS:
        raise bad(f"at most {MAX_SEARCH_TAGS} tag filters")
    if len(option) > MAX_SEARCH_OPTIONS:
        raise bad(f"at most {MAX_SEARCH_OPTIONS} option filters")
    pairs = []
    for raw in option:
        name, sep, value = raw.partition(":")
        if not sep or not name.strip() or not value.strip():
            raise bad("option filters look like Size:Large")
        # Links made before names were canonical may say Colors:Red; they still filter.
        pairs.append((canonical_option_name(name), value.strip()))
    families = tuple(dict.fromkeys(c.strip().lower() for c in colour or []))
    if len(families) > MAX_SEARCH_COLOURS:
        raise bad(f"at most {MAX_SEARCH_COLOURS} colour filters")
    unknown = [c for c in families if c not in COLOUR_FAMILIES]
    if unknown:
        raise bad(f"unknown colour {unknown[0]!r}; one of {', '.join(COLOUR_FAMILIES)}")
    if min_price is not None and max_price is not None and min_price > max_price:
        raise bad("min_price is above max_price")
    return SearchFilters(
        tags=tuple(t.strip() for t in tag),
        options=tuple(pairs),
        min_price=min_price,
        max_price=max_price,
        on_sale=on_sale,
        available=available,
        status=status_filter,
        min_rating=min_rating,
        category_id=category_id,
        colour_families=families,
        collection_id=collection_id,
        collection_clause=collection_clause,
    )


@router.get("/search", response_model=SearchResponse)
@limit("default")
async def search_products(
    request: Request,
    params: PaginationParams = Depends(pagination),
    q: str | None = Query(None, max_length=200),
    tag: list[str] = Query([]),
    option: list[str] = Query([]),
    min_price: int | None = Query(None, ge=0, le=INT4_MAX),
    max_price: int | None = Query(None, ge=0, le=INT4_MAX),
    on_sale: bool | None = None,
    available: bool | None = None,
    min_rating: float | None = Query(None, ge=1, le=5),
    category_ref: str | None = Query(None, alias="type", max_length=120),
    colour: list[str] = Query([]),
    collection: UUID | None = None,
    sort: Literal["relevance", "newest", "price_asc", "price_desc", "rating"] = "relevance",
    facets: bool = False,
    product_status: ProductStatus | None = Query(None, alias="status"),
    count: bool = True,
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
):
    """Search products by words, with filters, sorting and optional facet counts.

    Words are stemmed and accent insensitive, `"quotes"` match a phrase, `-word` excludes,
    `or` widens, the last word also matches as a prefix, and common synonyms (tee, t-shirt)
    are searched together. If nothing matches exactly the close matches are returned with
    `fuzzy: true` and, when clear, a corrected `suggestion`. Price filters are in the
    `currency` asked for, in minor units, on the cheapest buyable variant. `min_rating` keeps products
    whose average of approved reviews is at least that (only products with enough reviews count),
    and `sort=rating` ranks by that average. The public sees live products only; `status` is admin only.

    `type` keeps one category: its handle (`mugs-k3x9q2m7`; the uid decides) or its slug. A value
    that names no category matches nothing. `colour` (repeatable, up to 4) keeps products with a buyable
    variant in any of those colour families. `collection` searches within one collection, in the
    collection's own order when there are no words and `sort=relevance`.

    Each first-page public search adds one to an anonymous (day, term) count. `count=false` skips
    it: a client sets it when it re-runs the same words with another filter, sort or refresh, so
    one shopper's refinements are not counted as separate searches. It only ever lowers the count.
    """
    is_admin = await _optional_admin(request, db) is not None
    if product_status is not None and not is_admin:
        raise _error(status.HTTP_403_FORBIDDEN, "admin_required", "status filter is admin only")
    category_id = None
    if category_ref:
        found = await category_service.resolve_filter(db, category_ref)
        # An unknown category matches nothing (a saved shop link is not an error).
        category_id = found.id if found else NO_CATEGORY
    collection_clause = None
    if collection is not None:
        try:
            collection_clause = await service.collection_scope(db, collection)
        except CollectionNotFoundError as exc:
            raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    try:
        filters = _search_filters(
            tag,
            option,
            min_price,
            max_price,
            on_sale,
            available,
            product_status if is_admin else ProductStatus.ACTIVE,
            min_rating,
            category_id,
            colour,
            collection,
            collection_clause,
        )
        result = await search_service.search(
            db,
            q,
            filters,
            sort,
            params.page,
            params.page_size,
            count_it=count and not is_admin,
            with_facets=facets,
            currency=fx.currency,
            rate=fx.rate,
        )
    except search_service.CurrencyUnavailableError as exc:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "currency_unavailable", str(exc)
        ) from exc
    except InvalidFilterError as exc:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_search_filter", str(exc)
        ) from exc
    page = PaginatedResponse.build(
        [_view(p, is_admin, fx) for p in result.products], result.total, params
    )
    return SearchResponse(
        **page.model_dump(),
        query=result.query,
        sort=sort,
        fuzzy=result.fuzzy,
        suggestion=result.suggestion,
        facets=result.facets,
    )


@router.get("/suggest", response_model=SuggestResponse)
@limit("default")
async def suggest_products(
    request: Request,
    q: str = Query("", max_length=200),
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
):
    """As-you-type suggestions: live products whose title or tags contain the text, with their
    first picture and "from" price in `currency`, and popular searches that start with it. With
    no text, the most searched terms (and no products). Nothing is counted or remembered."""
    _ = request
    return await search_service.suggest(db, q, fx.currency, fx.rate)


@router.get("/search/insights", response_model=SearchInsightsResponse)
@limit("default")
async def search_insights(
    request: Request,
    days: int = Query(30, ge=1, le=730),
    limit_: int = Query(50, alias="limit", ge=1, le=200),
    min_count: int = Query(2, ge=1, le=1000),
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """What shoppers search for and what finds nothing, over the last `days` (admin). The data
    is per-day term counts with no identity; terms searched fewer than `min_count` times are
    not shown."""
    _ = request
    _ = payload
    return await search_service.insights(db, days, limit_, min_count)


RELATED_ON_MISS = 8


async def _unresolved(db: AsyncSession, fx: _Fx, code: str, handle: str) -> AppError:
    """404 for a handle that points at nothing, with what the visitor probably wanted.

    `meta.search_query` is the handle's words without its uid (the text to put in the search
    box) and `meta.related` is the first page of that search: live products only, priced for
    the display currency, as in a normal search. The storefront shows "that page does not
    exist, but here are related products". The lookup is not counted as a search.
    """
    query = handles.search_query(handle)
    related: list = []
    if query:
        result = await search_service.search(
            db,
            query,
            _search_filters([], [], None, None, None, None, ProductStatus.ACTIVE),
            "relevance",
            1,
            RELATED_ON_MISS,
            count_it=False,
            with_facets=False,
            currency=fx.currency,
            rate=fx.rate,
        )
        related = [_view(p, False, fx) for p in result.products]
    return AppError(
        status_code=status.HTTP_404_NOT_FOUND,
        code=code,
        message=f"not found: {handle}",
        meta={"search_query": query, "related": jsonable_encoder(related)},
    )


# NOTE: handle route precedes the UUID route — Starlette skips non-matching
# converters, but explicit order removes all doubt.
@router.get("/products/handle/{handle}", response_model=ProductResponse | PublicProductResponse)
@limit("default")
async def get_product_by_handle(
    request: Request,
    handle: str,
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
):
    is_admin = await _optional_admin(request, db) is not None
    try:
        product = await service.get_by_handle(db, handle)
    except ProductNotFoundError as exc:
        raise await _unresolved(db, fx, "product_not_found", handle) from exc
    if not is_admin and product.status != ProductStatus.ACTIVE:
        raise await _unresolved(db, fx, "product_not_found", handle)
    return _view(product, is_admin, fx)


@router.get("/products/handle/{handle}/storefront", response_model=PublicProductResponse)
@limit("default")
async def get_product_storefront(
    request: Request,
    handle: str,
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
) -> dict:
    """Customer-safe view: options/size_guide/variants/images only.

    Provider ids, cost, safety raw, and sync internals never leave the
    server here (see printify_sync.present_public). Non-active products 404.
    """
    _ = request
    from domains.catalog import printify_sync

    try:
        product = await service.get_by_handle(db, handle)
    except ProductNotFoundError as exc:
        raise await _unresolved(db, fx, "product_not_found", handle) from exc
    if product.status != ProductStatus.ACTIVE:
        raise await _unresolved(db, fx, "product_not_found", handle)
    return printify_sync.present_public(product, fx.rate, fx.currency)


@router.get("/products/{product_id}", response_model=ProductResponse | PublicProductResponse)
@limit("default")
async def get_product(
    request: Request,
    product_id: UUID,
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
):
    is_admin = await _optional_admin(request, db) is not None
    try:
        product = await service.get_by_id(db, product_id)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    _require_visible(product, is_admin, product_id)
    return _view(product, is_admin, fx)


@router.patch("/products/{product_id}", response_model=ProductResponse)
@limit("default")
async def update_product(
    request: Request,
    product_id: UUID,
    body: ProductUpdate,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> ProductResponse:
    _ = request
    try:
        product = await service.update(db, product_id, body)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except CategoryNotFoundError as exc:
        raise _category_missing(exc) from exc
    await audit.record(
        db, admin, "product_updated", "product", product_id, fields=sorted(body.model_fields_set)
    )
    return product


@router.post("/products/{product_id}/publish", response_model=ProductResponse)
@limit("default")
async def publish_product(
    request: Request,
    product_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> ProductResponse:
    _ = request
    try:
        product = await service.transition(db, product_id, ProductStatus.ACTIVE)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except IllegalStatusTransitionError as exc:
        raise _error(status.HTTP_409_CONFLICT, "illegal_transition", str(exc)) from exc
    except ProductNotSellableError as exc:
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="product_not_sellable",
            message=str(exc),
            meta={"reasons": exc.reasons},
        ) from exc
    await audit.record(db, admin, "product_published", "product", product_id)
    return product


@router.post("/products/{product_id}/archive", response_model=ProductResponse)
@limit("default")
async def archive_product(
    request: Request,
    product_id: UUID,
    body: ArchiveRequest | None = None,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> ProductResponse:
    """Archive a product (terminal). A store highlight is refused with 409
    `product_in_highlights` (`meta.position` says where) so the UI can ask the admin; repeat
    with `{"remove_from_highlights": true}` to take it off the highlights and archive it."""
    _ = request
    try:
        product, removed_from = await service.transition_with_highlights(
            db,
            product_id,
            ProductStatus.ARCHIVED,
            remove_from_highlights=bool(body and body.remove_from_highlights),
        )
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except IllegalStatusTransitionError as exc:
        raise _error(status.HTTP_409_CONFLICT, "illegal_transition", str(exc)) from exc
    except ProductInHighlightsError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "product_in_highlights",
            str(exc),
            meta={"position": exc.position},
        ) from exc
    await audit.record(
        db,
        admin,
        "product_archived",
        "product",
        product_id,
        removed_from_highlights=True if removed_from is not None else None,
        highlight_position=removed_from,
    )
    return product


@router.delete("/products/{product_id}", status_code=204)
@limit("default")
async def delete_product(
    request: Request,
    product_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    _ = request
    try:
        await service.delete_draft(db, product_id)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except IllegalStatusTransitionError as exc:
        raise _error(status.HTTP_409_CONFLICT, "illegal_transition", str(exc)) from exc
    await audit.record(db, admin, "product_deleted", "product", product_id)


@router.post("/products/{product_id}/images", response_model=ImageResponse, status_code=201)
@limit("default")
async def add_image(
    request: Request,
    product_id: UUID,
    body: ImageCreate,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> ImageResponse:
    _ = request
    try:
        image = await service.add_image(db, product_id, body)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except ImageVariantMismatchError as exc:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "image_variant_mismatch", str(exc)
        ) from exc
    await audit.record(
        db,
        admin,
        "product_image_added",
        "product",
        product_id,
        image_id=str(image.id),
        url=image.url,
    )
    return image


@router.post("/products/{product_id}/images/upload", response_model=ImageResponse, status_code=201)
@limit("default")
async def upload_product_image(
    request: Request,
    product_id: UUID,
    file: UploadFile = File(...),
    alt: str | None = Form(None),
    position: int = Form(0, ge=0, le=INT4_MAX),
    variant_id: UUID | None = Form(None),
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> ImageResponse:
    """Upload a raw photo/mockup directly to a product's gallery.
    Validates untrusted bytes, deposits the original in R2, and kicks background
    WebP rendition generation."""
    _ = request
    data = await _read_image_upload(file)
    cleaned_alt = (alt.strip() or None) if alt is not None else None
    if cleaned_alt and len(cleaned_alt) > 255:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "validation_error",
            "alt text cannot exceed 255 characters",
        )
    try:
        image = await service.upload_product_image(
            db, product_id, data, cleaned_alt, position, variant_id
        )
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except ImageVariantMismatchError as exc:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "image_variant_mismatch", str(exc)
        ) from exc
    except Exception as exc:
        raise _handle_image_error(exc) from exc
    await audit.record(
        db,
        admin,
        "product_image_uploaded",
        "product",
        product_id,
        image_id=str(image.id),
        url=image.url,
        bytes=len(data),
    )
    return image


@router.patch("/products/{product_id}/images/{image_id}", response_model=ImageResponse)
@limit("default")
async def update_product_image(
    request: Request,
    product_id: UUID,
    image_id: UUID,
    body: ImageUpdate,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> ImageResponse:
    """Update a product image's alt text, display position, or linked variant."""
    _ = request
    try:
        image = await service.update_image(db, product_id, image_id, body)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except ProductImageNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_image_not_found", str(exc)) from exc
    except ImageVariantMismatchError as exc:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "image_variant_mismatch", str(exc)
        ) from exc
    await audit.record(
        db,
        admin,
        "product_image_updated",
        "product",
        product_id,
        image_id=str(image.id),
        alt=image.alt,
        position=image.position,
        variant_id=str(image.variant_id) if image.variant_id else None,
    )
    return image


@router.post("/products/{product_id}/images/renditions", status_code=202)
@limit("default")
async def rebuild_renditions(
    request: Request,
    product_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Rebuild the resized copies of every image of a product (for example after changing the
    configured widths, or to retry images that failed)."""
    _ = request
    try:
        queued = await service.requeue_renditions(db, product_id)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    await audit.record(db, admin, "image_renditions_rebuilt", "product", product_id, queued=queued)
    return {"queued": queued}


@router.post("/products/{product_id}/variants", response_model=VariantResponse, status_code=201)
@limit("default")
async def add_variant(
    request: Request,
    product_id: UUID,
    body: VariantAdd,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> VariantResponse:
    _ = request
    try:
        variant = await service.add_variant(db, product_id, body)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except ProductArchivedError as exc:
        raise _error(status.HTTP_409_CONFLICT, "product_archived", str(exc)) from exc
    except (SkuConflictError, PositionConflictError) as exc:
        raise _error(status.HTTP_409_CONFLICT, "variant_conflict", str(exc)) from exc
    await audit.record(
        db,
        admin,
        "variant_added",
        "variant",
        variant.id,
        product_id=str(product_id),
        sku=variant.sku,
    )
    return variant


@router.put("/products/{product_id}/variants/order", response_model=list[VariantResponse])
@limit("default")
async def reorder_variants(
    request: Request,
    product_id: UUID,
    body: VariantOrder,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> list[VariantResponse]:
    """Set the complete display order. `variant_ids` must list every variant once."""
    _ = request
    try:
        variants = await service.reorder_variants(db, product_id, body.variant_ids)
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except ProductArchivedError as exc:
        raise _error(status.HTTP_409_CONFLICT, "product_archived", str(exc)) from exc
    except VariantOrderMismatchError as exc:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "variant_order_mismatch", str(exc)
        ) from exc
    await audit.record(db, admin, "variants_reordered", "product", product_id)
    return variants


@router.patch("/variants/{variant_id}", response_model=VariantResponse)
@limit("default")
async def update_variant(
    request: Request,
    variant_id: UUID,
    body: VariantUpdate,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> VariantResponse:
    _ = request
    try:
        variant, removed_from = await service.update_variant_with_highlights(
            db, variant_id, body, actor=f"admin:{admin.id}"
        )
    except VariantNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "variant_not_found", str(exc)) from exc
    except ProductArchivedError as exc:
        raise _error(status.HTTP_409_CONFLICT, "product_archived", str(exc)) from exc
    except PositionConflictError as exc:
        raise _error(status.HTTP_409_CONFLICT, "variant_conflict", str(exc)) from exc
    except ProviderOwnedFieldError as exc:
        raise AppError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="provider_owned_field",
            message=str(exc),
            field=exc.field,
        ) from exc
    except PriceChangeUnconfirmedError as exc:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "unconfirmed", str(exc)) from exc
    except BelowCostError as exc:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "below_cost", str(exc)) from exc
    except ProductNotSellableError as exc:
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="product_not_sellable",
            message=str(exc),
            meta={"reasons": exc.reasons},
        ) from exc
    except InvalidVariantError as exc:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_variant", str(exc)) from exc
    except ProductInHighlightsError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "product_in_highlights",
            str(exc),
            meta={"position": exc.position},
        ) from exc
    changed = sorted(
        body.model_fields_set
        - {"reason", "confirmed", "allow_below_cost", "remove_from_highlights"}
    )
    if changed:
        await audit.record(
            db,
            admin,
            "variant_updated",
            "variant",
            variant_id,
            fields=changed,
            reason=body.reason,
            removed_from_highlights=True if removed_from is not None else None,
            highlight_position=removed_from,
        )
    return variant


@router.delete("/variants/{variant_id}", status_code=204)
@limit("default")
async def delete_variant(
    request: Request,
    variant_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    _ = request
    try:
        await service.delete_variant(db, variant_id)
    except VariantNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "variant_not_found", str(exc)) from exc
    except VariantNotDeletableError as exc:
        raise _error(status.HTTP_409_CONFLICT, "variant_not_deletable", str(exc)) from exc
    await audit.record(db, admin, "variant_deleted", "variant", variant_id)


@router.get(
    "/variants/{variant_id}/price-history", response_model=PaginatedResponse[PriceChangeResponse]
)
@limit("default")
async def variant_price_history(
    request: Request,
    variant_id: UUID,
    params: PaginationParams = Depends(pagination),
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[PriceChangeResponse]:
    """Who changed this variant's price, when, why, and from what to what."""
    _ = request
    _ = payload
    try:
        items, total = await service.price_history(db, variant_id, params.page, params.page_size)
    except VariantNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "variant_not_found", str(exc)) from exc
    return PaginatedResponse.build(items, total, params)


@router.post(
    "/products/{product_id}/artwork",
    response_model=ProductArtworkResponse,
    status_code=201,
)
@limit("default")
async def upload_product_artwork(
    request: Request,
    product_id: UUID,
    placement: str = Query(..., pattern=artwork_service.PLACEMENT_PATTERN),
    file: UploadFile = File(...),
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> ProductArtworkResponse:
    """Set the print file for one position (front, back, ...) of a product. The
    newest upload is the current file and is never replaced by a Printify sync."""
    _ = request
    data = await file.read(MAX_INLINE_ARTWORK_BYTES + 1)
    if len(data) > MAX_INLINE_ARTWORK_BYTES:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "artwork_rejected",
            f"file too large for a direct upload: max {MAX_INLINE_ARTWORK_BYTES} bytes; "
            "use POST /catalog/media/upload-grant for larger files",
        )
    content_type = file.content_type or "application/octet-stream"
    try:
        result = await artwork_service.upload_product_artwork(
            db, product_id, placement, data, content_type
        )
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except r2.StorageUnavailableError as exc:
        raise _error(status.HTTP_503_SERVICE_UNAVAILABLE, "storage_unavailable", str(exc)) from exc
    except r2.StorageError as exc:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "artwork_rejected", str(exc)) from exc
    await audit.record(
        db,
        admin,
        "product_artwork_uploaded",
        "product",
        product_id,
        placement=placement,
        content_type=content_type,
        bytes=len(data),
    )
    return result


@router.post("/collections", response_model=CollectionResponse, status_code=201)
@limit("default")
async def create_collection(
    request: Request,
    body: CollectionCreate,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> CollectionResponse:
    _ = request
    collection = await service.create_collection(db, body)
    await audit.record(
        db, admin, "collection_created", "collection", collection.id, slug=collection.slug
    )
    return collection


@router.get("/collections", response_model=PaginatedResponse[CollectionResponse])
@limit("default")
async def list_collections(
    request: Request,
    params: PaginationParams = Depends(pagination),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[CollectionResponse]:
    is_admin = await _optional_admin(request, db) is not None
    items, total = await service.list_collections(
        db, params.page, params.page_size, public=not is_admin
    )
    return PaginatedResponse.build(items, total, params)


@router.get("/collections/handle/{handle}", response_model=CollectionResponse)
@limit("default")
async def get_collection_by_handle(
    request: Request,
    handle: str,
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
) -> CollectionResponse:
    is_admin = await _optional_admin(request, db) is not None
    try:
        return await service.get_collection_by_handle(db, handle, public=not is_admin)
    except CollectionNotFoundError as exc:
        raise await _unresolved(db, fx, "collection_not_found", handle) from exc


@router.get("/collections/{collection_id}", response_model=CollectionResponse)
@limit("default")
async def get_collection(
    request: Request, collection_id: UUID, db: AsyncSession = Depends(get_db)
) -> CollectionResponse:
    is_admin = await _optional_admin(request, db) is not None
    try:
        return await service.get_collection(db, collection_id, public=not is_admin)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc


@router.get(
    "/collections/{collection_id}/products",
    response_model=PaginatedResponse[ProductResponse | PublicProductResponse],
)
@limit("default")
async def list_collection_products(
    request: Request,
    collection_id: UUID,
    params: PaginationParams = Depends(pagination),
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
):
    """The collection's products. Like every product read: admins see all of them
    in full, everyone else only active products in the storefront view."""
    is_admin = await _optional_admin(request, db) is not None
    try:
        collection = await service.require_collection(db, collection_id)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    items, total = await service.collection_products(
        db, collection, params.page, params.page_size, None if is_admin else ProductStatus.ACTIVE
    )
    if not is_admin and total == 0:
        # To the public a collection with no active product does not exist, here as in the list
        # and the detail reads. The total is what they would count, so no second query.
        raise _error(
            status.HTTP_404_NOT_FOUND,
            "collection_not_found",
            str(CollectionNotFoundError(collection_id)),
        )
    return PaginatedResponse.build([_view(p, is_admin, fx) for p in items], total, params)


@router.post(
    "/collections/{collection_id}/products",
    response_model=CollectionMemberResponse,
    status_code=201,
    responses={
        200: {
            "model": CollectionMemberResponse,
            "description": "The product was already pinned to the collection.",
        }
    },
)
@limit("default")
async def add_collection_product(
    request: Request,
    response: Response,
    collection_id: UUID,
    body: CollectionMemberAdd,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> CollectionMemberResponse:
    """Pin a product to a collection (a rule-driven one becomes a hybrid). 201 when added,
    200 if it was already in. Without `position` it goes after the last member."""
    _ = request
    try:
        member, created = await service.add_member(
            db, collection_id, body.product_id, body.position
        )
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except ProductIsExcludedError as exc:
        raise _error(status.HTTP_409_CONFLICT, "product_is_excluded", str(exc)) from exc
    if created:
        await audit.record(
            db,
            admin,
            "collection_product_added",
            "collection",
            collection_id,
            product_id=str(body.product_id),
        )
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return member


@router.delete("/collections/{collection_id}/products/{product_id}", status_code=204)
@limit("default")
async def remove_collection_product(
    request: Request,
    collection_id: UUID,
    product_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    _ = request
    try:
        await service.remove_member(db, collection_id, product_id)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    except MemberNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "member_not_found", str(exc)) from exc
    await audit.record(
        db,
        admin,
        "collection_product_removed",
        "collection",
        collection_id,
        product_id=str(product_id),
    )


@router.put(
    "/collections/{collection_id}/products/order", response_model=list[CollectionMemberResponse]
)
@limit("default")
async def reorder_collection_products(
    request: Request,
    collection_id: UUID,
    body: CollectionMemberOrder,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> list[CollectionMemberResponse]:
    """Set the complete order of the pinned members. `product_ids` must list every pinned
    member once; products a rule adds are not members and follow the pinned ones."""
    _ = request
    try:
        members = await service.reorder_members(db, collection_id, body.product_ids)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    except MemberOrderMismatchError as exc:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "member_order_mismatch", str(exc)
        ) from exc
    await audit.record(
        db, admin, "collection_products_reordered", "collection", collection_id, count=len(members)
    )
    return members


@router.post(
    "/collections/{collection_id}/exclusions",
    response_model=CollectionExclusionResponse,
    status_code=201,
    responses={
        200: {
            "model": CollectionExclusionResponse,
            "description": "The product was already excluded from the collection.",
        }
    },
)
@limit("default")
async def exclude_collection_product(
    request: Request,
    response: Response,
    collection_id: UUID,
    body: CollectionExclusionAdd,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> CollectionExclusionResponse:
    """Never show a product in a rule-driven collection, whatever its rule matches. 201 when
    added, 200 if it was already excluded. Pinned products must be unpinned first."""
    _ = request
    try:
        exclusion, product, created = await service.exclude_product(
            db, collection_id, body.product_id
        )
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except CollectionHasNoRuleError as exc:
        raise _error(status.HTTP_409_CONFLICT, "collection_has_no_rule", str(exc)) from exc
    except ProductIsPinnedError as exc:
        raise _error(status.HTTP_409_CONFLICT, "product_is_pinned", str(exc)) from exc
    if created:
        await audit.record(
            db,
            admin,
            "collection_product_excluded",
            "collection",
            collection_id,
            product_id=str(body.product_id),
        )
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return CollectionExclusionResponse(
        collection_id=exclusion.collection_id,
        product_id=product.id,
        slug=product.slug,
        title=product.title,
    )


@router.get(
    "/collections/{collection_id}/exclusions",
    response_model=PaginatedResponse[CollectionExclusionResponse],
)
@limit("default")
async def list_collection_exclusions(
    request: Request,
    collection_id: UUID,
    params: PaginationParams = Depends(pagination),
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[CollectionExclusionResponse]:
    """The products this collection's rule is told never to show (admin)."""
    _ = request
    _ = payload
    try:
        rows, total = await service.list_exclusions(
            db, collection_id, params.page, params.page_size
        )
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    items = [
        CollectionExclusionResponse(
            collection_id=e.collection_id, product_id=p.id, slug=p.slug, title=p.title
        )
        for e, p in rows
    ]
    return PaginatedResponse.build(items, total, params)


@router.delete("/collections/{collection_id}/exclusions/{product_id}", status_code=204)
@limit("default")
async def remove_collection_exclusion(
    request: Request,
    collection_id: UUID,
    product_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Let the rule show this product again (if it matches)."""
    _ = request
    try:
        await service.remove_exclusion(db, collection_id, product_id)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    except ExclusionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "exclusion_not_found", str(exc)) from exc
    await audit.record(
        db,
        admin,
        "collection_exclusion_removed",
        "collection",
        collection_id,
        product_id=str(product_id),
    )


@router.patch("/collections/{collection_id}", response_model=CollectionResponse)
@limit("default")
async def update_collection(
    request: Request,
    collection_id: UUID,
    body: CollectionUpdate,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> CollectionResponse:
    """Rename, re-slug, or change the rule (null removes it). A rule change that would add or
    drop live products answers 409 `collection_change_unconfirmed` with the counts in `meta`;
    repeat it with `confirm: true` to apply. Links keep working: the uid in the handle is what identifies it."""
    _ = request
    try:
        collection = await service.update_collection(db, collection_id, body)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    except CollectionChangeUnconfirmedError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT, "collection_change_unconfirmed", str(exc), meta=exc.meta
        ) from exc
    await audit.record(
        db,
        admin,
        "collection_updated",
        "collection",
        collection.id,
        changed=sorted(body.model_fields_set - {"confirm", "pin_current_matches"}),
        kind=collection.kind,
        pinned_matches=body.pin_current_matches or None,
        slug=collection.slug,
    )
    return collection


@router.delete("/collections/{collection_id}", status_code=204)
@limit("default")
async def delete_collection(
    request: Request,
    collection_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete the collection and its pinned members; the products are untouched."""
    _ = request
    try:
        slug = await service.delete_collection(db, collection_id)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    await audit.record(db, admin, "collection_deleted", "collection", collection_id, slug=slug)


@router.put("/collections/{collection_id}/images/{slot}", response_model=CollectionResponse)
@limit("default")
async def set_collection_image(
    request: Request,
    collection_id: UUID,
    slot: Literal["banner", "card"],
    body: CollectionImageSet,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> CollectionResponse:
    """Set or replace the collection's `banner` (its own page) or `card` (the tile on the home
    and collections pages). `alt` is required. Resized copies fill in shortly after; until then
    clients use `url`. Answers with the whole collection."""
    _ = request
    try:
        await service.set_collection_image(db, collection_id, slot, body)
        collection = await service.get_collection(db, collection_id)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    await audit.record(
        db, admin, "collection_image_set", "collection", collection_id, slot=slot, alt=body.alt
    )
    return collection


@router.post("/collections/{collection_id}/images/{slot}/upload", response_model=CollectionResponse)
@limit("default")
async def upload_collection_image(
    request: Request,
    collection_id: UUID,
    slot: Literal["banner", "card"],
    file: UploadFile = File(...),
    alt: str = Form(...),
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> CollectionResponse:
    """Upload a raw image file directly for the collection's `banner` or `card`.
    Validates untrusted bytes, deposits the original in R2, and kicks background
    WebP rendition generation. Answers with the whole collection."""
    _ = request
    cleaned_alt = alt.strip()
    if not cleaned_alt or len(cleaned_alt) > 255:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "validation_error",
            "alt text must be between 1 and 255 characters",
        )
    data = await _read_image_upload(file)
    try:
        await service.upload_collection_image(db, collection_id, slot, data, cleaned_alt)
        collection = await service.get_collection(db, collection_id)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    except Exception as exc:
        raise _handle_image_error(exc) from exc
    await audit.record(
        db,
        admin,
        "collection_image_uploaded",
        "collection",
        collection_id,
        slot=slot,
        alt=cleaned_alt,
        bytes=len(data),
    )
    return collection


@router.delete("/collections/{collection_id}/images/{slot}", status_code=204)
@limit("default")
async def remove_collection_image(
    request: Request,
    collection_id: UUID,
    slot: Literal["banner", "card"],
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Clear a slot, so its fallback applies again (card: the first product's picture; banner:
    the card). Clearing an empty slot is fine."""
    _ = request
    try:
        removed = await service.remove_collection_image(db, collection_id, slot)
    except CollectionNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "collection_not_found", str(exc)) from exc
    if removed:
        await audit.record(
            db, admin, "collection_image_removed", "collection", collection_id, slot=slot
        )


# --- categories -----------------------------------------------------------------------------
# Fixed paths (`/categories/page`, `/categories/order`, ...) are declared before
# `/categories/{category_id}` so they are never read as an id.


def _category_missing(exc: CategoryNotFoundError) -> AppError:
    return _error(status.HTTP_404_NOT_FOUND, "category_not_found", str(exc))


def _category_rule(exc: Exception) -> AppError:
    """The owner-facing refusals every category write can meet."""
    if isinstance(exc, CategoryProtectedError):
        return _error(status.HTTP_409_CONFLICT, "category_protected", str(exc))
    if isinstance(exc, InvalidCategoryWordsError):
        return AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "invalid_category_words",
            str(exc),
            field=exc.field,
        )
    if isinstance(exc, CategoryOrderMismatchError):
        return AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "invalid_order",
            str(exc),
            meta={
                "missing": exc.missing,
                "unexpected": exc.unexpected,
                "repeated": exc.repeated,
            },
        )
    raise exc


def _public_category(category) -> dict:
    """A category as customers see it. `available` is false for one the owner hid, and for one
    with no live product to show; the page then says it is unavailable instead of listing."""
    return {
        "id": category.id,
        "uid": category.uid,
        "slug": category.slug,
        "handle": category.handle,
        "name": category.name,
        "size_label": category.size_label,
        "available": category.visible and category.product_count > 0,
        "product_count": category.product_count,
        "banner": category.banner,
        "card": category.card,
    }


@router.get(
    "/categories", response_model=PaginatedResponse[CategoryResponse | PublicCategoryResponse]
)
@limit("default")
async def list_categories(
    request: Request,
    params: PaginationParams = Depends(pagination),
    db: AsyncSession = Depends(get_db),
):
    """The categories in the owner's order. Customers get the visible ones with at least one
    live product; the owner gets every one (hidden ones and "Others" included) with every
    product counted."""
    is_admin = await _optional_admin(request, db) is not None
    items = await category_service.list_categories(db, public=not is_admin)
    start = (params.page - 1) * params.page_size
    page = items[start : start + params.page_size]
    return PaginatedResponse.build(
        page if is_admin else [_public_category(c) for c in page], len(items), params
    )


@router.get("/categories/page", response_model=CategoriesPageResponse)
@limit("default")
async def get_categories_page(
    request: Request, db: AsyncSession = Depends(get_db)
) -> CategoriesPageResponse:
    """The banner and card of the "all categories" page itself."""
    _ = request
    return await category_service.get_page(db)


@router.put("/categories/page/images/{slot}", response_model=CategoriesPageResponse)
@limit("default")
async def set_categories_page_image(
    request: Request,
    slot: Literal["banner", "card"],
    body: CollectionImageSet,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> CategoriesPageResponse:
    """Set or replace the `banner` (top of the all-categories page) or `card` (its tile).
    `alt` is required; resized copies fill in shortly after."""
    _ = request
    await category_service.set_page_image(db, slot, body)
    await audit.record(db, admin, "categories_page_image_set", "categories_page", None, slot=slot)
    return await category_service.get_page(db)


@router.post("/categories/page/images/{slot}/upload", response_model=CategoriesPageResponse)
@limit("default")
async def upload_categories_page_image(
    request: Request,
    slot: Literal["banner", "card"],
    file: UploadFile = File(...),
    alt: str = Form(...),
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> CategoriesPageResponse:
    """Upload a raw image file directly for the `banner` or `card` of the all-categories page.
    Validates untrusted bytes, deposits the original in R2, and kicks background
    WebP rendition generation."""
    _ = request
    cleaned_alt = alt.strip()
    if not cleaned_alt or len(cleaned_alt) > 255:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "validation_error",
            "alt text must be between 1 and 255 characters",
        )
    data = await _read_image_upload(file)
    try:
        await category_service.upload_page_image(db, slot, data, cleaned_alt)
    except Exception as exc:
        raise _handle_image_error(exc) from exc
    await audit.record(
        db,
        admin,
        "categories_page_image_uploaded",
        "categories_page",
        None,
        slot=slot,
        alt=cleaned_alt,
        bytes=len(data),
    )
    return await category_service.get_page(db)


@router.delete("/categories/page/images/{slot}", status_code=204)
@limit("default")
async def remove_categories_page_image(
    request: Request,
    slot: Literal["banner", "card"],
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    _ = request
    if await category_service.remove_page_image(db, slot):
        await audit.record(
            db, admin, "categories_page_image_removed", "categories_page", None, slot=slot
        )


@router.put("/categories/order", response_model=list[CategoryResponse])
@limit("default")
async def reorder_categories(
    request: Request,
    body: CategoryOrder,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Set the order of the categories (every one except "Others", which stays last). Where a
    product could belong to two, the first wins, so automatically placed products are matched
    again."""
    _ = request
    try:
        categories = await category_service.reorder_categories(db, body.category_ids)
    except CategoryOrderMismatchError as exc:
        raise _category_rule(exc) from exc
    await audit.record(db, admin, "categories_reordered", "category", None, count=len(categories))
    return categories


@router.get("/categories/words", response_model=list[AvailableWord])
@limit("default")
async def list_category_words(
    request: Request,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
):
    """The words found in the catalog's blueprint titles and tags, most common first, each with
    the category that already holds it. The list to pick a category's words from."""
    _ = (request, admin)
    return await category_service.available_words(db)


@router.get("/categories/explain", response_model=ExplainResponse)
@limit("default")
async def explain_category(
    request: Request,
    title: str = Query("", max_length=300),
    tag: list[str] = Query([], max_length=20),
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Where a blueprint title (and tags) would land, and which words matched."""
    _ = (request, admin)
    return await category_service.explain(db, title, tag)


@router.post("/categories/reclassify", response_model=ReclassifyReport)
@limit("default")
async def reclassify_categories(
    request: Request,
    dry_run: bool = False,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Match every automatically placed product again with the current words and order. With
    `dry_run` nothing is written and the report says what would move. Products the owner
    placed by hand are never touched."""
    _ = request
    report = await category_service.reclassify_auto_products(db, dry_run=dry_run)
    if not dry_run:
        await audit.record(
            db, admin, "categories_reclassified", "category", None, moved=report["moved"]
        )
    return report


@router.get("/categories/handle/{handle}", response_model=CategoryResponse | PublicCategoryResponse)
@limit("default")
async def get_category_by_handle(
    request: Request,
    handle: str,
    db: AsyncSession = Depends(get_db),
    fx: _Fx = Depends(storefront_currency),
):
    """A category by its public handle; only the uid decides, so an old slug still lands here and
    `handle` in the answer is the current one. A hidden category (or one with no live product)
    answers `available: false` with its name and pictures, for the "unavailable" card."""
    is_admin = await _optional_admin(request, db) is not None
    try:
        category = await category_service.get_category_by_handle(db, handle, public=not is_admin)
    except CategoryNotFoundError as exc:
        raise await _unresolved(db, fx, "category_not_found", handle) from exc
    return category if is_admin else _public_category(category)


@router.post("/categories", response_model=CategoryResponse, status_code=201)
@limit("default")
async def create_category(
    request: Request,
    body: CategoryCreate,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> CategoryResponse:
    _ = request
    try:
        category = await category_service.create_category(db, body)
    except InvalidCategoryWordsError as exc:
        raise _category_rule(exc) from exc
    await audit.record(db, admin, "category_created", "category", category.id, slug=category.slug)
    return category


@router.get("/categories/{category_id}", response_model=CategoryResponse)
@limit("default")
async def get_category(
    request: Request,
    category_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> CategoryResponse:
    _ = (request, admin)
    try:
        return await category_service.get_category(db, category_id)
    except CategoryNotFoundError as exc:
        raise _category_missing(exc) from exc


@router.patch("/categories/{category_id}", response_model=CategoryResponse)
@limit("default")
async def update_category(
    request: Request,
    category_id: UUID,
    body: CategoryUpdate,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> CategoryResponse:
    """Rename, re-slug (old links keep working: the uid decides), change the words, the size
    label or whether customers can open the page. Hiding a category changes nothing about its
    products or its pictures. Changing `words` matches the automatically placed products again."""
    _ = request
    try:
        category = await category_service.update_category(db, category_id, body)
    except CategoryNotFoundError as exc:
        raise _category_missing(exc) from exc
    except (CategoryProtectedError, InvalidCategoryWordsError) as exc:
        raise _category_rule(exc) from exc
    await audit.record(
        db,
        admin,
        "category_updated",
        "category",
        category.id,
        changed=sorted(body.model_fields_set),
    )
    return category


@router.delete("/categories/{category_id}", status_code=204)
@limit("default")
async def delete_category(
    request: Request,
    category_id: UUID,
    confirm: bool = False,
    move_to: UUID | None = None,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete a category and its pictures. If products belong to it the answer is 409
    `category_in_use` with their number until the request is repeated with `confirm=true`; they
    then go to `move_to`, or are matched again against the remaining categories (and land in
    "Others" if nothing matches). "Others" itself cannot be deleted."""
    _ = request
    try:
        slug, moved = await category_service.delete_category(
            db, category_id, confirm=confirm, move_to=move_to
        )
    except CategoryNotFoundError as exc:
        raise _category_missing(exc) from exc
    except CategoryProtectedError as exc:
        raise _category_rule(exc) from exc
    except CategoryInUseError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "category_in_use",
            str(exc),
            meta={"product_count": exc.product_count},
        ) from exc
    await audit.record(
        db,
        admin,
        "category_deleted",
        "category",
        category_id,
        slug=slug,
        products=moved,
        move_to=str(move_to) if move_to else None,
    )


@router.put("/categories/{category_id}/images/{slot}", response_model=CategoryResponse)
@limit("default")
async def set_category_image(
    request: Request,
    category_id: UUID,
    slot: Literal["banner", "card"],
    body: CollectionImageSet,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> CategoryResponse:
    """Set or replace the category's `banner` (its own page) or `card` (its tile). `alt` is
    required. Works the same while the category is hidden, and hiding never removes a picture.
    Answers with the whole category."""
    _ = request
    try:
        await category_service.set_category_image(db, category_id, slot, body)
        category = await category_service.get_category(db, category_id)
    except CategoryNotFoundError as exc:
        raise _category_missing(exc) from exc
    await audit.record(
        db, admin, "category_image_set", "category", category_id, slot=slot, alt=body.alt
    )
    return category


@router.post("/categories/{category_id}/images/{slot}/upload", response_model=CategoryResponse)
@limit("default")
async def upload_category_image(
    request: Request,
    category_id: UUID,
    slot: Literal["banner", "card"],
    file: UploadFile = File(...),
    alt: str = Form(...),
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> CategoryResponse:
    """Upload a raw image file directly for the category's `banner` or `card`.
    Validates untrusted bytes, deposits the original in R2, and kicks background
    WebP rendition generation. Answers with the whole category."""
    _ = request
    cleaned_alt = alt.strip()
    if not cleaned_alt or len(cleaned_alt) > 255:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "validation_error",
            "alt text must be between 1 and 255 characters",
        )
    data = await _read_image_upload(file)
    try:
        await category_service.upload_category_image(db, category_id, slot, data, cleaned_alt)
        category = await category_service.get_category(db, category_id)
    except CategoryNotFoundError as exc:
        raise _category_missing(exc) from exc
    except Exception as exc:
        raise _handle_image_error(exc) from exc
    await audit.record(
        db,
        admin,
        "category_image_uploaded",
        "category",
        category_id,
        slot=slot,
        alt=cleaned_alt,
        bytes=len(data),
    )
    return category


@router.delete("/categories/{category_id}/images/{slot}", status_code=204)
@limit("default")
async def remove_category_image(
    request: Request,
    category_id: UUID,
    slot: Literal["banner", "card"],
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Clear a slot, so its fallback applies again. Clearing an empty slot is fine."""
    _ = request
    try:
        removed = await category_service.remove_category_image(db, category_id, slot)
    except CategoryNotFoundError as exc:
        raise _category_missing(exc) from exc
    if removed:
        await audit.record(db, admin, "category_image_removed", "category", category_id, slot=slot)


@router.post("/categories/{category_id}/products/publish", response_model=CategoryPublishReport)
@limit("default")
async def publish_category_drafts(
    request: Request,
    category_id: UUID,
    body: CategoryPublishRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Take the category's draft products live, each through the same checks as publishing one
    product (a product that fails them is skipped, with its reasons). `dry_run` only reports.
    This is separate from whether the category itself is visible."""
    _ = request
    try:
        report = await category_service.publish_drafts(db, category_id, dry_run=body.dry_run)
    except CategoryNotFoundError as exc:
        raise _category_missing(exc) from exc
    if not body.dry_run:
        await audit.record(
            db,
            admin,
            "category_products_published",
            "category",
            category_id,
            published=report["published"],
            skipped=len(report["skipped"]),
        )
    return report


@router.post("/media/upload-grant", response_model=UploadGrantResponse)
@limit("default")
async def upload_grant(
    request: Request,
    body: UploadGrantRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> UploadGrantResponse:
    """Signed PUT URL so a browser can send a large print file straight to storage, for one
    print position (`placement`) of a product (`product_id`).

    The object is not artwork until `POST /media/upload-grant/{id}/finalize`
    inspects it. The client must send the same Content-Type it asked for.
    """
    _ = request
    try:
        grant, url = await artwork_service.create_grant(
            db, body.product_id, body.placement, body.content_type, actor=f"admin:{admin.id}"
        )
    except ProductNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "product_not_found", str(exc)) from exc
    except r2.StorageUnavailableError as exc:
        raise _error(status.HTTP_503_SERVICE_UNAVAILABLE, "storage_unavailable", str(exc)) from exc
    except r2.StorageError as exc:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "artwork_rejected", str(exc)) from exc
    await audit.record(
        db,
        admin,
        "artwork_upload_granted",
        "product",
        body.product_id,
        grant_id=str(grant.id),
        content_type=body.content_type,
        placement=body.placement,
    )
    return UploadGrantResponse(
        grant_id=grant.id,
        product_id=body.product_id,
        placement=body.placement,
        storage_key=grant.storage_key,
        upload_url=url,
        expires_at=grant.expires_at,
        max_bytes=r2.MAX_BYTES,
    )


@router.post(
    "/media/upload-grant/{grant_id}/finalize",
    response_model=ProductArtworkResponse,
    responses={
        201: {
            "model": ProductArtworkResponse,
            "description": "A new revision of the print file was created.",
        }
    },
)
@limit("default")
async def finalize_upload(
    request: Request,
    response: Response,
    grant_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> ProductArtworkResponse:
    """Inspect an uploaded object and register it as the product's newest file at the grant's
    print position.

    201 when a revision was created, 200 when the grant was already finalized or
    the bytes are already that position's current file.
    """
    _ = request
    try:
        asset, created = await artwork_service.finalize_grant(db, grant_id)
    except GrantNotFoundError as exc:
        raise _error(status.HTTP_404_NOT_FOUND, "grant_not_found", str(exc)) from exc
    except GrantExpiredError as exc:
        raise _error(status.HTTP_410_GONE, "grant_expired", str(exc)) from exc
    except GrantRejectedError as exc:
        raise _error(status.HTTP_409_CONFLICT, "grant_rejected", str(exc)) from exc
    except UploadMissingError as exc:
        raise _error(status.HTTP_409_CONFLICT, "upload_missing", str(exc)) from exc
    except r2.StorageUnavailableError as exc:
        raise _error(status.HTTP_503_SERVICE_UNAVAILABLE, "storage_unavailable", str(exc)) from exc
    except r2.StorageError as exc:
        raise _error(status.HTTP_422_UNPROCESSABLE_CONTENT, "artwork_rejected", str(exc)) from exc
    await audit.record(
        db,
        admin,
        "artwork_upload_finalized",
        "product",
        asset.owner_id,
        asset_id=str(asset.id),
        placement=asset.placement,
        created=created,
    )
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return asset
