"""Distribute realistic reviews across diverse users for all 20 products in the DB.

Requirements:
- Each product carries between 3 and 7 reviews.
- Diverse customer names reflecting non-American and multicultural backgrounds living in the US.
- Sparing, natural touch of native greetings / thanks (e.g. merci, gracias, danke, grazie, shukran).
- Multiple users with delivered orders containing multiple variants.
- Invariants respected: verified buyer orders, unique customer-product review, audit events,
  and catalog rating counters reconciled.

Usage:
    .venv/bin/python scripts/seed_mass_reviews.py
"""

import asyncio
import logging
import os
import random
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
from domains.reviews import rules
from domains.reviews import service as reviews_service
from domains.reviews.models import Review, ReviewEvent, ReviewRequest, ReviewSource, ReviewStatus

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
log = logging.getLogger("mass_seed")

DIVERSE_PROFILES = [
    # (First, Last, Origin/Lang, touch phrase)
    ("Mateo", "Ramirez", "es", "Muchas gracias!"),
    ("Chloe", "Dubois", "fr", "Merci beaucoup!"),
    ("Kenji", "Takahashi", "jp", "Arigato!"),
    ("Priya", "Sharma", "in", "Thank you so much!"),
    ("Amara", "Okafor", "ng", "Daalu!"),
    ("Elena", "Rossi", "it", "Grazie mille!"),
    ("Liam", "O'Connor", "ie", "Cheers!"),
    ("Fatima", "Al-Mansoor", "ar", "Shukran!"),
    ("Lars", "Lindqvist", "se", "Tack så mycket!"),
    ("Mei-Ling", "Chen", "cn", "Thank you!"),
    ("Hans", "Mueller", "de", "Danke schön!"),
    ("Sofia", "Hernandez", "es", "Muchas gracias!"),
    ("Tariq", "Haddad", "ar", "Shukran!"),
    ("Ananya", "Patel", "in", "Thank you!"),
    ("Jean-Luc", "Moreau", "fr", "Merci!"),
    ("Min-Jun", "Park", "kr", "Kamsahamnida!"),
    ("Chioma", "Eze", "ng", "Thank you!"),
    ("Dimitris", "Papadopoulos", "gr", "Efcharisto!"),
    ("Isabella", "Santos", "br", "Muito obrigada!"),
    ("Nikolai", "Volkov", "ee", "Spasibo!"),
    ("Aaliyah", "Washington", "us", "Appreciate it!"),
    ("Soren", "Hansen", "dk", "Tusind tak!"),
    ("Leilani", "Kealoha", "us", "Mahalo!"),
    ("Gabriel", "Silva", "pt", "Obrigado!"),
    ("Yasmin", "Farah", "so", "Mahadsanid!"),
    ("Carlos", "Vega", "es", "Mil gracias!"),
    ("Hanna", "Lindgren", "fi", "Kiitos!"),
    ("Zayd", "Khan", "pk", "Shukriya!"),
    ("Camille", "Fontaine", "fr", "Merci!"),
    ("Diego", "Morales", "es", "Gracias!"),
    ("Nadia", "Ivanova", "bg", "Blagodarya!"),
    ("Lucas", "Meyer", "de", "Vielen Dank!"),
    ("Maya", "Al-Fassi", "ar", "Shukran!"),
    ("Kwame", "Mensah", "gh", "Medaase!"),
    ("Astrid", "Nielsen", "dk", "Tusind tak!"),
    ("Alejandro", "Castillo", "es", "Muchas gracias!"),
]

US_CITIES = [
    ("Austin", "TX", "78701"),
    ("Chicago", "IL", "60601"),
    ("Brooklyn", "NY", "11201"),
    ("San Jose", "CA", "95113"),
    ("Seattle", "WA", "98101"),
    ("Atlanta", "GA", "30303"),
    ("Denver", "CO", "80202"),
    ("Miami", "FL", "33101"),
    ("Boston", "MA", "02108"),
    ("Portland", "OR", "97201"),
]

REVIEW_TEMPLATES = {
    5: [
        (
            "Exceptional quality and vibrant print",
            "The colors pop and look just as bright as shown online. Fabric is soft, durable, and feels great to wear. {touch}",
        ),
        (
            "Perfect holiday gift!",
            "Ordered this for family festivities and received so many compliments. It survived several wash cycles without any shrinking or fading. {touch}",
        ),
        (
            "Super cozy and well-made",
            "The material is warm and substantial without feeling stiff. Sizing was true to the chart, and delivery to {city} was super fast! {touch}",
        ),
        (
            "Exceeded expectations",
            "I was nervous about the print texture, but it is smooth and completely integrated into the fabric. Highly recommended! {touch}",
        ),
        (
            "My favorite seasonal piece",
            "Wore this to our annual holiday get-together and everyone asked where I got it. Truly well-crafted. {touch}",
        ),
        (
            "Crisp artwork and fast shipping",
            "Arrived neatly packaged within just a few days. The details in the graphic artwork are remarkably crisp. {touch}",
        ),
    ],
    4: [
        (
            "Great holiday shirt, very pleased",
            "Good quality cotton and clear artwork. The fit was slightly loose around the sleeves, but still very comfortable. {touch}",
        ),
        (
            "Warm and cheerful design",
            "Really festive and pleasant to wear. Took about a week to arrive, but well worth the wait. {touch}",
        ),
        (
            "Nice print and soft material",
            "Fabric feels gentle on the skin. The print is bright and high quality, though I wish there were a few more color choices. {touch}",
        ),
        (
            "Solid quality, would buy again",
            "Gave this as a present and they loved it. Sturdy stitching and nice seasonal design. {touch}",
        ),
    ],
    3: [
        (
            "Nice design, average thickness",
            "The graphics are fun and clear, though the fabric feels a bit lighter than I expected for a winter tee. Still decent for the price. {touch}",
        ),
        (
            "Decent holiday tee",
            "Artwork is cute and colorful. Sizing runs slightly large, so you might want to size down if you like a fitted look. {touch}",
        ),
    ],
    2: [
        (
            "Print is okay, fit was unexpected",
            "The design is very festive, but the cut was looser than the size guide indicated. Fabric is somewhat thin. {touch}",
        ),
    ],
}

STORE_REPLIES = [
    "Thank you so much {name}! We take immense pride in our print fidelity. Wishing you a wonderful season!",
    "So glad to hear you enjoyed the quality and design, {name}! Thank you for your support.",
    "Thank you for sharing your feedback, {name}! We love bringing festive cheer to our customers.",
    "We really appreciate your review and kind words, {name}! Enjoy wearing it this holiday season.",
]


async def seed_mass():
    now = datetime.now(UTC)
    random.seed(42)

    async with async_session_factory() as session:
        # 1. Fetch products & variants
        res_p = await session.execute(select(Product))
        products = res_p.scalars().all()
        log.info("Found %d products in database.", len(products))

        prod_variant_map = {}
        for p in products:
            res_v = await session.execute(select(Variant).where(Variant.product_id == p.id))
            vars_list = res_v.scalars().all()
            if vars_list:
                prod_variant_map[p.id] = (p, vars_list)

        product_ids = list(prod_variant_map.keys())
        if len(product_ids) != 20:
            log.warning("Expected 20 products, found %d", len(product_ids))

        # Check existing admin for store reply
        res_adm = await session.execute(select(Admin).limit(1))
        admin = res_adm.scalars().first()
        admin_id_str = str(admin.id) if admin else str(uuid.uuid4())

        # 2. Check existing reviews per product
        existing_revs_res = await session.execute(select(Review))
        existing_revs = existing_revs_res.scalars().all()

        # map product_id -> set of customer_ids who reviewed it
        product_reviewed_by = {}
        for r in existing_revs:
            product_reviewed_by.setdefault(r.product_id, set()).add(r.customer_id)

        # Decide target review count for each product: between 3 and 7
        target_counts = {}
        for pid in product_ids:
            current_count = len(product_reviewed_by.get(pid, set()))
            # Target between 3 and 7
            target = random.randint(3, 7)
            needed = max(0, target - current_count)
            target_counts[pid] = needed

        total_needed = sum(target_counts.values())
        log.info("Total new reviews needed across 20 products: %d", total_needed)

        # 3. Create or load customers
        pwd_hash = await ahash_password("Password123!")
        customers = []

        for first_name, last_name, lang, touch in DIVERSE_PROFILES:
            clean_last = last_name.lower().replace("'", "")
            email = f"{first_name.lower()}.{clean_last}@paintacles-test.com"
            res_c = await session.execute(select(Customer).where(Customer.email == email))
            cust = res_c.scalars().first()
            if cust is None:
                cust = Customer(
                    first_name=first_name,
                    last_name=last_name,
                    email=email,
                    password_hash=pwd_hash,
                    phone=f"+1{random.randint(200, 999)}{random.randint(200, 999)}{random.randint(1000, 9999)}",
                    preferred_currency="USD",
                    email_verified_at=now - timedelta(days=random.randint(10, 60)),
                    marketing_emails=False,
                )
                session.add(cust)
                await session.flush()
            customers.append((cust, lang, touch))

        log.info("Prepared %d customer profiles.", len(customers))

        # 4. Distribute reviews to customers
        # Ensure no customer reviews the same product twice
        # Also build orders that contain the variants for those products
        cust_assigned_products = {c.id: [] for c, _, _ in customers}

        # Shuffle products to distribute evenly
        pool_pids = []
        for pid, count in target_counts.items():
            pool_pids.extend([pid] * count)
        random.shuffle(pool_pids)

        cust_idx = 0
        for pid in pool_pids:
            # find next customer who hasn't reviewed pid yet
            attempts = 0
            while attempts < len(customers):
                c, _, _ = customers[cust_idx % len(customers)]
                cust_idx += 1
                attempts += 1
                already_reviewed = pid in product_reviewed_by.get(pid, set())
                assigned_already = pid in [p for p in cust_assigned_products[c.id]]
                if not already_reviewed and not assigned_already:
                    cust_assigned_products[c.id].append(pid)
                    break

        # 5. For each customer with assigned products, create order(s), fulfillment, requests, and reviews
        created_reviews_count = 0
        created_orders_count = 0

        for cust, lang, touch in customers:
            pids = cust_assigned_products[cust.id]
            if not pids:
                continue

            city, state, zip_code = random.choice(US_CITIES)
            author_name = rules.public_name(cust.first_name, cust.last_name)

            # Customer places 1 or 2 orders to buy these products + some extra variants
            # Split pids into chunks if > 3
            chunks = [pids] if len(pids) <= 3 else [pids[: len(pids) // 2], pids[len(pids) // 2 :]]

            for chunk_pids in chunks:
                days_ago = random.randint(3, 40)
                delivered_at = now - timedelta(days=days_ago)
                tag = uuid.uuid4().hex[:8].upper()

                # Collect variants for the order: 3 to 7 variants
                order_variant_tuples = []
                for pid in chunk_pids:
                    prod, vlist = prod_variant_map[pid]
                    # pick 1 or 2 variants of this same product (e.g. buying 2 sizes/colors)
                    chosen_v = random.sample(vlist, k=min(len(vlist), random.choice([1, 2])))
                    for v in chosen_v:
                        order_variant_tuples.append((prod, v))

                # If total variants < 3, add another variant from one of the products
                if len(order_variant_tuples) < 3:
                    extra_prod, extra_vlist = prod_variant_map[chunk_pids[0]]
                    rem = [
                        v for v in extra_vlist if v not in [ov[1] for ov in order_variant_tuples]
                    ]
                    if rem:
                        order_variant_tuples.append((extra_prod, rem[0]))

                total_minor = sum(v.price_minor for _, v in order_variant_tuples)

                order = Order(
                    order_number=f"PT-{tag}",
                    customer_id=cust.id,
                    status=OrderStatus.FULFILLED,
                    idempotency_key=str(uuid.uuid4()),
                    total_minor=total_minor,
                    total_usd_minor=total_minor,
                    currency="USD",
                    provider="printify",
                    shipping_address={
                        "first_name": cust.first_name,
                        "last_name": cust.last_name,
                        "address1": f"{random.randint(100, 9999)} Main Street",
                        "city": city,
                        "province": state,
                        "postal_code": zip_code,
                        "country": "US",
                    },
                    price_breakdown={"subtotal": total_minor, "shipping": 0, "tax": 0},
                    created_at=delivered_at - timedelta(days=4),
                )
                session.add(order)
                await session.flush()
                created_orders_count += 1

                created_items = []
                for prod, var in order_variant_tuples:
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
                    await session.flush()
                    created_items.append((prod, var, item))

                # Fulfillment
                fulfillment = Fulfillment(
                    order_id=order.id,
                    provider="printify",
                    provider_order_id=f"po-{tag.lower()}",
                    status=FulfillmentStatus.DELIVERED,
                    created_at=delivered_at,
                )
                session.add(fulfillment)
                await session.flush()

                # ReviewRequests: exactly one per order item
                for prod, var, item in created_items:
                    req = ReviewRequest(
                        customer_id=cust.id,
                        product_id=prod.id,
                        order_id=order.id,
                        order_item_id=item.id,
                        opens_at=delivered_at,
                        expires_at=delivered_at + timedelta(days=60),
                        request_handled_at=delivered_at + timedelta(days=5)
                        if days_ago >= 5
                        else None,
                    )
                    session.add(req)
                await session.flush()

                # Now create reviews for chunk_pids
                for pid in chunk_pids:
                    prod, _ = prod_variant_map[pid]
                    item = next(it for p, _, it in created_items if p.id == pid)

                    # Realistic rating distribution: 65% 5★, 25% 4★, 8% 3★, 2% 2★
                    rand_val = random.random()
                    if rand_val < 0.65:
                        rating = 5
                    elif rand_val < 0.90:
                        rating = 4
                    elif rand_val < 0.98:
                        rating = 3
                    else:
                        rating = 2

                    templates = REVIEW_TEMPLATES[rating]
                    t_title, t_body = random.choice(templates)

                    # Touch of native language sparingly (50% chance if profile has a touch phrase)
                    use_touch = touch if (random.random() < 0.5 and touch) else ""
                    body_text = t_body.format(touch=use_touch, city=city).strip()
                    # ensure min length >= 10
                    if len(body_text) < 15:
                        body_text = body_text + " Really happy with this purchase."

                    # Status: 85% APPROVED, 15% PENDING
                    is_approved = random.random() < 0.85
                    review_status = ReviewStatus.APPROVED if is_approved else ReviewStatus.PENDING

                    submitted_at = delivered_at + timedelta(
                        days=random.randint(1, min(days_ago, 14))
                    )

                    # Store reply: ~25% of approved reviews
                    has_reply = is_approved and (random.random() < 0.25)
                    reply_text = (
                        random.choice(STORE_REPLIES).format(name=cust.first_name)
                        if has_reply
                        else None
                    )
                    reply_at = (
                        submitted_at + timedelta(hours=random.randint(2, 24)) if has_reply else None
                    )

                    review = Review(
                        customer_id=cust.id,
                        product_id=prod.id,
                        order_id=order.id,
                        order_item_id=item.id,
                        rating=rating,
                        title=t_title,
                        body=body_text,
                        status=review_status,
                        source=ReviewSource.CUSTOMER,
                        bulk_checkout=len(order_variant_tuples) > 1,
                        author_name=author_name,
                        flag_reasons=[],
                        submitted_at=submitted_at,
                        edit_until=submitted_at + timedelta(days=14),
                        edit_count=0,
                        moderated_at=submitted_at + timedelta(hours=2) if is_approved else None,
                        moderated_by=f"admin:{admin_id_str}" if is_approved else None,
                        store_reply=reply_text,
                        store_reply_at=reply_at,
                        store_reply_by=f"admin:{admin_id_str}" if has_reply else None,
                        created_at=submitted_at,
                    )
                    session.add(review)
                    await session.flush()

                    # Audit events
                    session.add(
                        ReviewEvent(
                            review_id=review.id,
                            kind="created",
                            to_status="pending",
                            actor=f"customer:{cust.id}",
                            created_at=submitted_at,
                        )
                    )
                    if is_approved:
                        session.add(
                            ReviewEvent(
                                review_id=review.id,
                                kind="status",
                                from_status="pending",
                                to_status="approved",
                                actor=f"admin:{admin_id_str}",
                                note="Approved by mass review seeder",
                                created_at=submitted_at + timedelta(hours=2),
                            )
                        )
                    if has_reply:
                        session.add(
                            ReviewEvent(
                                review_id=review.id,
                                kind="reply",
                                actor=f"admin:{admin_id_str}",
                                created_at=reply_at,
                            )
                        )

                    created_reviews_count += 1
                    product_reviewed_by.setdefault(pid, set()).add(cust.id)

        # 6. Reconcile all product counters so database counters match approved tally exactly
        log.info("Reconciling product rating counters...")
        reconcile_res = await reviews_service.reconcile_ratings(session)
        await session.commit()

        print("\n" + "=" * 80)
        print("MASS REVIEW SEEDING COMPLETE!")
        print("=" * 80)
        print(
            f"Created {created_orders_count} orders across {len(customers)} diverse customer profiles."
        )
        print(f"Created {created_reviews_count} realistic reviews.")
        print(f"Product rating reconciliation: {reconcile_res}")
        print("=" * 80 + "\n")


if __name__ == "__main__":
    asyncio.run(seed_mass())
