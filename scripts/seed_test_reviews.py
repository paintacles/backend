"""Seed realistic reviews, customer, orders, and fulfillments using existing DB products.

Usage:
    .venv/bin/python scripts/seed_test_reviews.py
"""

import asyncio
import logging
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta

# Ensure root backend dir is in sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import select

from core.db import async_session_factory
from core.security import ahash_password
from domains.admin.models import Admin
from domains.catalog.models import Product, Variant
from domains.customers.models import Customer
from domains.fulfillment.models import Fulfillment, FulfillmentStatus
from domains.orders.models import Order, OrderItem, OrderStatus
from domains.reviews import repository as reviews_repo
from domains.reviews.models import Review, ReviewEvent, ReviewRequest, ReviewSource, ReviewStatus

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
log = logging.getLogger("seed")


async def seed():
    now = datetime.now(UTC)

    async with async_session_factory() as session:
        # 1. Fetch available products with their variants
        res_p = await session.execute(select(Product).order_by(Product.created_at.asc()).limit(10))
        products = res_p.scalars().all()
        if len(products) < 6:
            log.error("Need at least 6 products in DB to seed. Found %d", len(products))
            return

        # Map product -> list of variants
        product_variants = {}
        for p in products:
            res_v = await session.execute(
                select(Variant).where(Variant.product_id == p.id).order_by(Variant.created_at.asc())
            )
            vars_list = res_v.scalars().all()
            if vars_list:
                product_variants[p.id] = (p, vars_list)

        available_product_ids = list(product_variants.keys())
        if len(available_product_ids) < 6:
            log.error("Not enough products with variants. Found %d", len(available_product_ids))
            return

        # Check existing admin for store reply
        res_adm = await session.execute(select(Admin).limit(1))
        admin = res_adm.scalars().first()
        admin_id_str = str(admin.id) if admin else str(uuid.uuid4())

        # 2. Create Test Customer
        test_email = "clara.oswald@paintacles-test.com"
        res_c = await session.execute(select(Customer).where(Customer.email == test_email))
        customer = res_c.scalars().first()
        if customer is None:
            pwd_hash = await ahash_password("Password123!")
            customer = Customer(
                first_name="Clara",
                last_name="Oswald",
                email=test_email,
                password_hash=pwd_hash,
                phone="+12025550192",
                preferred_currency="USD",
                email_verified_at=now,
                marketing_emails=False,
            )
            session.add(customer)
            await session.flush()
            log.info("Created test customer: %s (%s)", customer.email, customer.id)
        else:
            log.info("Using existing test customer: %s (%s)", customer.email, customer.id)

        author_name = f"{customer.first_name} {customer.last_name[0]}."

        # Assign products to orders
        # Order 1: 4 variants (Product 0: 2 variants, Product 1: 2 variants)
        # Order 2: 5 variants (Product 2: 3 variants, Product 3: 1 variant, Product 4: 1 variant)
        # Order 3: 6 variants (Product 5: 2 variants, Product 0: 2 variants, Product 2: 2 variants)
        p0, v0 = product_variants[available_product_ids[0]]
        p1, v1 = product_variants[available_product_ids[1]]
        p2, v2 = product_variants[available_product_ids[2]]
        p3, v3 = product_variants[available_product_ids[3]]
        p4, v4 = product_variants[available_product_ids[4]]
        p5, v5 = product_variants[available_product_ids[5]]

        orders_plan = [
            {
                "days_ago": 12,
                "variants": [
                    (p0, v0[0 % len(v0)]),
                    (p0, v0[1 % len(v0)]),
                    (p1, v1[0 % len(v1)]),
                    (p1, v1[1 % len(v1)]),
                ],
                "reviews_to_create": [
                    {
                        "product": p0,
                        "rating": 5,
                        "title": "Vibrant colors and super soft fabric",
                        "body": "The print quality is outstanding! Washed it twice and the colors have not faded at all. Sizing was true to chart.",
                        "status": ReviewStatus.APPROVED,
                        "reply": "Thank you so much Clara! We take great care in our printing process. Happy holidays!",
                    }
                ],
            },
            {
                "days_ago": 6,
                "variants": [
                    (p2, v2[0 % len(v2)]),
                    (p2, v2[1 % len(v2)]),
                    (p2, v2[2 % len(v2)]),
                    (p3, v3[0 % len(v3)]),
                    (p4, v4[0 % len(v4)]),
                ],
                "reviews_to_create": [
                    {
                        "product": p2,
                        "rating": 4,
                        "title": "Cozy holiday sweatshirt, perfect for family gifts",
                        "body": "Bought three of these for holiday family photos. Super warm fleece inside! One size ran slightly roomy, but great overall.",
                        "status": ReviewStatus.APPROVED,
                        "reply": None,
                    },
                    {
                        "product": p3,
                        "rating": 5,
                        "title": "Arrived right on time for our holiday party",
                        "body": "Fantastic festive tee! Everyone at the party asked where I bought it. Crisp print lines.",
                        "status": ReviewStatus.PENDING,
                        "reply": None,
                    },
                ],
            },
            {
                "days_ago": 2,
                "variants": [
                    (p5, v5[0 % len(v5)]),
                    (p5, v5[1 % len(v5)]),
                    (p1, v1[2 % len(v1)]),
                    (p1, v1[3 % len(v1)]),
                    (p4, v4[1 % len(v4)]),
                    (p4, v4[2 % len(v4)]),
                ],
                "reviews_to_create": [
                    {
                        "product": p5,
                        "rating": 3,
                        "title": "Fun artwork, but shirt feels a bit lightweight",
                        "body": "The graphic print is super detailed and fun, but the cotton fabric is lighter than expected. Still cute for casual wear.",
                        "status": ReviewStatus.PENDING,
                        "reply": None,
                    }
                ],
            },
        ]

        created_orders = []
        created_reviews = []

        for idx, plan in enumerate(orders_plan, 1):
            tag = uuid.uuid4().hex[:8].upper()
            order_num = f"PT-{tag}"
            delivered_at = now - timedelta(days=plan["days_ago"])

            # Compute total
            total_minor = sum(v.price_minor for _, v in plan["variants"])

            order = Order(
                order_number=order_num,
                customer_id=customer.id,
                status=OrderStatus.FULFILLED,
                idempotency_key=str(uuid.uuid4()),
                total_minor=total_minor,
                total_usd_minor=total_minor,
                currency="USD",
                provider="printify",
                shipping_address={
                    "first_name": customer.first_name,
                    "last_name": customer.last_name,
                    "address1": "742 Evergreen Terrace",
                    "city": "Springfield",
                    "province": "OR",
                    "postal_code": "97477",
                    "country": "US",
                },
                price_breakdown={"subtotal": total_minor, "shipping": 0, "tax": 0},
                created_at=delivered_at - timedelta(days=4),
            )
            session.add(order)
            await session.flush()

            # Add OrderItems
            order_items = []
            for prod, var in plan["variants"]:
                item = OrderItem(
                    order_id=order.id,
                    variant_id=var.id,
                    sku=var.sku,
                    title=f"{prod.title} - {var.title}",
                    quantity=1,
                    unit_minor=var.price_minor,
                    created_at=order.created_at,
                )
                session.add(item)
                order_items.append((prod, var, item))
            await session.flush()

            # Add Fulfillment (DELIVERED)
            fulfillment = Fulfillment(
                order_id=order.id,
                provider="printify",
                provider_order_id=f"po-{tag.lower()}",
                status=FulfillmentStatus.DELIVERED,
                created_at=delivered_at,
            )
            session.add(fulfillment)
            await session.flush()

            # Add ReviewRequests for every item
            item_requests = {}
            for prod, _, item in order_items:
                # One review request per item
                req = ReviewRequest(
                    customer_id=customer.id,
                    product_id=prod.id,
                    order_id=order.id,
                    order_item_id=item.id,
                    opens_at=delivered_at,
                    expires_at=delivered_at + timedelta(days=60),
                    request_handled_at=delivered_at + timedelta(days=5)
                    if plan["days_ago"] >= 5
                    else None,
                )
                session.add(req)
                item_requests[prod.id] = (item, req)
            await session.flush()

            created_orders.append((order, len(plan["variants"]), len(plan["reviews_to_create"])))

            # Create seeded reviews for planned products
            for rev_spec in plan["reviews_to_create"]:
                prod = rev_spec["product"]
                item, req = item_requests[prod.id]
                submitted_at = delivered_at + timedelta(days=1)

                # Check if customer already reviewed this product in DB
                existing_rev = await session.execute(
                    select(Review).where(
                        Review.customer_id == customer.id,
                        Review.product_id == prod.id,
                    )
                )
                if existing_rev.scalars().first() is not None:
                    log.warning(
                        "Review already exists for product %s and customer %s. Skipping.",
                        prod.title,
                        customer.id,
                    )
                    continue

                is_approved = rev_spec["status"] == ReviewStatus.APPROVED
                rev = Review(
                    customer_id=customer.id,
                    product_id=prod.id,
                    order_id=order.id,
                    order_item_id=item.id,
                    rating=rev_spec["rating"],
                    title=rev_spec["title"],
                    body=rev_spec["body"],
                    status=rev_spec["status"],
                    source=ReviewSource.CUSTOMER,
                    bulk_checkout=len(plan["variants"]) > 1,
                    author_name=author_name,
                    flag_reasons=[],
                    submitted_at=submitted_at,
                    edit_until=submitted_at + timedelta(days=14),
                    edit_count=0,
                    moderated_at=submitted_at + timedelta(hours=2) if is_approved else None,
                    moderated_by=f"admin:{admin_id_str}" if is_approved else None,
                    store_reply=rev_spec["reply"],
                    store_reply_at=submitted_at + timedelta(hours=3) if rev_spec["reply"] else None,
                    store_reply_by=f"admin:{admin_id_str}" if rev_spec["reply"] else None,
                    created_at=submitted_at,
                )
                session.add(rev)
                await session.flush()

                # Audit event: created
                session.add(
                    ReviewEvent(
                        review_id=rev.id,
                        kind="created",
                        to_status="pending",
                        actor=f"customer:{customer.id}",
                        created_at=submitted_at,
                    )
                )

                if is_approved:
                    session.add(
                        ReviewEvent(
                            review_id=rev.id,
                            kind="status",
                            from_status="pending",
                            to_status="approved",
                            actor=f"admin:{admin_id_str}",
                            note="Approved by review seeder",
                            created_at=submitted_at + timedelta(hours=2),
                        )
                    )
                    # Bump rating counter on product
                    await reviews_repo.bump_rating(session, prod.id, rev.rating, +1)

                if rev_spec["reply"]:
                    session.add(
                        ReviewEvent(
                            review_id=rev.id,
                            kind="reply",
                            actor=f"admin:{admin_id_str}",
                            created_at=submitted_at + timedelta(hours=3),
                        )
                    )

                created_reviews.append((rev, prod))

        await session.commit()

        print("\n" + "=" * 70)
        print("SEEDING COMPLETE!")
        print("=" * 70)
        print(f"Customer: {customer.first_name} {customer.last_name}")
        print(f"Email:    {customer.email}")
        print("Password: Password123!")
        print(f"Customer ID: {customer.id}")
        print("-" * 70)
        print("Orders created:")
        for o, var_count, rev_count in created_orders:
            print(
                f"  • Order #{o.order_number}: {var_count} variants across products ({rev_count} reviewed, rest open)"
            )
        print("-" * 70)
        print("Reviews created:")
        for r, p in created_reviews:
            reply_tag = " [Store Replied]" if r.store_reply else ""
            print(f"  • [{r.status.value.upper()}] {r.rating}★ for '{p.title}'{reply_tag}")
            print(f'    Title: "{r.title}"')
        print("=" * 70 + "\n")


if __name__ == "__main__":
    asyncio.run(seed())
