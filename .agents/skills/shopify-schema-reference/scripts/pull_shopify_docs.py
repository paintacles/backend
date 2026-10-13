#!/usr/bin/env python3
"""
pull_shopify_docs.py

Downloads Shopify Admin REST API resource documentation (as Markdown) into a
local `references/` folder, for use as a schema/convention reference when
building a custom API (e.g. Paintacles).

Usage:
    python pull_shopify_docs.py                # pulls the default shortlist
    python pull_shopify_docs.py --all           # pulls every known resource
    python pull_shopify_docs.py foo bar baz     # pulls only these resource slugs
    python pull_shopify_docs.py --list          # print available resource slugs and exit
    python pull_shopify_docs.py --out mydir      # change output folder (default: references)
    python pull_shopify_docs.py --version 2026-07  # pin a specific API version instead of "latest"

Notes:
    - Shopify's docs support a `.md` suffix on resource pages, returning clean
      markdown (frontmatter + endpoints + schema + JSON examples) instead of
      rendered HTML. That's what this script fetches.
    - Be a reasonable citizen: this script sleeps briefly between requests and
      uses a descriptive User-Agent. Don't crank concurrency against a docs site.
    - Requires only `requests` (pip install requests).
"""

import argparse
import pathlib
import sys
import time
from typing import Dict, List

import requests

BASE = "https://shopify.dev/docs/api/admin-rest/{version}/resources/{slug}.md"
USER_AGENT = "paintacles-docs-fetcher/1.0 (personal reference tool)"
REQUEST_DELAY_SECONDS = 0.75  # be polite

# Curated shortlist: what actually matters for a print-on-demand store
# (product catalog, inventory/fulfillment sync, orders, customers).
# Grouped by priority tier -- see --all for the full known resource list.
CORE_RESOURCES: Dict[str, str] = {
    "product": "Base catalog object",
    "variant": "Size/color/material variants",
    "inventoryitem": "SKU-level physical-good record",
    "inventorylevel": "Quantity per location -- Printify/Printful sync anchor",
    "location": "Model each fulfiller (Printify/Printful) as a location",
    "order": "Order lifecycle",
    "fulfillment": "Fulfillment records, tracking numbers",
    "fulfillmentorder": "Granular multi-provider fulfillment routing",
    "customer": "Buyer records",
    "image": "Product images",
}

SUPPORTING_RESOURCES: Dict[str, str] = {
    "customcollection": "Manual product grouping (folklore themes, drops)",
    "smartcollection": "Rule-based product grouping",
    "metafield": "Extensible custom fields (print specs: DPI, canvas size...)",
    "webhook": "Event/webhook structure to mirror for your own events",
    "refund": "Refund records",
    "transaction": "Payment/money movement records",
}

# Everything else Shopify exposes, for completeness with --all.
# Mostly not relevant to Paintacles (POS, Payments, billing, CMS, etc.)
# but included so you can grab anything you change your mind about.
OTHER_RESOURCES: Dict[str, str] = {
    "abandoned_checkouts": "Abandoned checkout listing",
    "applicationcharge": "Billing: one-time app charge",
    "applicationcredit": "Billing: app credit (deprecated path)",
    "article": "Blog article (CMS)",
    "asset": "Theme asset (CMS)",
    "balance": "Shopify Payments balance",
    "blog": "Blog (CMS)",
    "cancellationrequest": "Fulfillment service cancellation request",
    "carriershippingrateprovider": "Custom carrier shipping rates",
    "checkout": "Legacy checkout resource",
    "collect": "Product-to-collection join (legacy)",
    "collectionlisting": "Collections published to a sales channel",
    "comment": "Blog comment (CMS)",
    "country": "Shipping country/zone config",
    "currency": "Enabled currencies",
    "customeraddress": "Customer address book",
    "customercreditcard": "Vaulted card (legacy multipass-era)",
    "customersavedsearch": "Saved customer search",
    "deprecation": "API usage deprecation reporting",
    "discountcode": "Discount code resource (legacy)",
    "dispute": "Shopify Payments dispute",
    "draftorder": "Draft/manual orders",
    "event": "Shop event log",
    "gdpr": "GDPR mandatory webhooks",
    "giftcard": "Gift card resource",
    "locationsformove": "Where a fulfillment order can move to",
    "marketingevent": "Marketing event tracking",
    "multipass": "Legacy customer SSO",
    "order_risk": "Order fraud risk analysis",
    "page": "Static page (CMS)",
    "payout": "Shopify Payments payout",
    "policy": "Shop policies (refund, privacy, ToS)",
    "product_resource_feedback": "App feedback on a product",
    "productlisting": "Products published to a sales channel",
    "province": "Shipping province/zone config",
    "recurringapplicationcharge": "Billing: subscription app charge",
    "redirect": "301 redirect management",
    "reporturl": "Marketing event report URL",
    "resourcefeedback": "Shop-level app feedback",
    "script_tag": "Injected storefront script tag",
    "shippingzone": "Shipping zone config",
    "shop": "Shop settings/info",
    "smscampaign": "SMS marketing campaign",
    "storefrontaccesstoken": "Storefront API access token",
    "tender_transaction": "POS tender transaction",
    "theme": "Theme management (CMS)",
    "usagecharge": "Billing: metered usage charge",
    "user": "Staff account (Shopify Plus)",
}

ALL_RESOURCES: Dict[str, str] = {**CORE_RESOURCES, **SUPPORTING_RESOURCES, **OTHER_RESOURCES}

# Shopify has renamed/reorganized some resource URLs over time. Keys here are
# our canonical slug (used as the local filename, matching SKILL.md's resource
# map); values are the slug actually live at shopify.dev today. Verified by
# probing candidate slugs with curl on 2026-09-02.
SLUG_OVERRIDES: Dict[str, str] = {
    "variant": "product-variant",
    "image": "product-image",
    "giftcard": "gift-card",
    "abandoned_checkouts": "abandoned-checkouts",
    "order_risk": "order-risk",
    "deprecation": "deprecated-api-calls",
    "customeraddress": "customer-address",
    "payout": "payouts",
}

# Resources confirmed removed from the current Admin REST docs entirely (no
# working slug found under any reasonable naming variant) -- Shopify has been
# sunsetting large parts of REST in favor of GraphQL. Kept in ALL_RESOURCES
# for --list visibility, but fetch_resource will skip these without probing.
KNOWN_GONE = {
    "carriershippingrateprovider",
    "checkout",
    "customercreditcard",
    "customersavedsearch",
    "gdpr",
    "multipass",
    "product_resource_feedback",
    "reporturl",
    "script_tag",
    "shippingzone",
    "smscampaign",
    "tender_transaction",
}


def fetch_resource(slug: str, version: str, out_dir: pathlib.Path, session: requests.Session) -> bool:
    if slug in KNOWN_GONE:
        print(f"  [gone] {slug}: removed from current Admin REST docs (no live slug found)")
        return False
    url_slug = SLUG_OVERRIDES.get(slug, slug)
    url = BASE.format(version=version, slug=url_slug)
    dest = out_dir / f"{slug}.md"
    try:
        resp = session.get(url, timeout=20)
        if resp.status_code == 404:
            print(f"  [skip] {slug}: 404 not found ({url})")
            return False
        resp.raise_for_status()
        dest.write_text(resp.text, encoding="utf-8")
        label = slug if url_slug == slug else f"{slug} (-> {url_slug})"
        print(f"  [ok]   {label} -> {dest}")
        return True
    except requests.RequestException as e:
        print(f"  [fail] {slug}: {e}")
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Pull Shopify Admin REST resource docs as markdown.")
    parser.add_argument("slugs", nargs="*", help="Specific resource slugs to fetch (default: curated shortlist)")
    parser.add_argument("--all", action="store_true", help="Fetch every known resource, not just the shortlist")
    parser.add_argument("--supporting", action="store_true", help="Also include the supporting-tier resources")
    parser.add_argument("--list", action="store_true", help="List available resource slugs and exit")
    parser.add_argument("--out", default="references", help="Output folder (default: references)")
    parser.add_argument("--version", default="latest", help="API version, e.g. 2026-07 (default: latest)")
    args = parser.parse_args()

    if args.list:
        for tier_name, tier in [("CORE", CORE_RESOURCES), ("SUPPORTING", SUPPORTING_RESOURCES), ("OTHER", OTHER_RESOURCES)]:
            print(f"\n# {tier_name}")
            for slug, desc in tier.items():
                print(f"  {slug:<28} {desc}")
        return 0

    if args.slugs:
        targets = {s: ALL_RESOURCES.get(s, "") for s in args.slugs}
    elif args.all:
        targets = ALL_RESOURCES
    elif args.supporting:
        targets = {**CORE_RESOURCES, **SUPPORTING_RESOURCES}
    else:
        targets = CORE_RESOURCES

    out_dir = pathlib.Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"Fetching {len(targets)} resource doc(s) at version '{args.version}' into ./{out_dir}/\n")

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})

    ok_count = 0
    for i, slug in enumerate(targets):
        if fetch_resource(slug, args.version, out_dir, session):
            ok_count += 1
        if i < len(targets) - 1:
            time.sleep(REQUEST_DELAY_SECONDS)

    print(f"\nDone: {ok_count}/{len(targets)} fetched successfully.")
    return 0 if ok_count == len(targets) else 1


if __name__ == "__main__":
    sys.exit(main())
