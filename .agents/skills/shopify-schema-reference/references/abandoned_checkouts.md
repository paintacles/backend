---
title: Abandoned checkouts
description: >-
  Retrieve a list of incomplete checkouts. Each Checkout object includes a URL
  to the online checkout, where the customer can complete their purchase.
api_version: 2026-07
source_url:
  html: 'https://shopify.dev/docs/api/admin-rest/latest/resources/abandoned-checkouts'
  md: >-
    https://shopify.dev/docs/api/admin-rest/latest/resources/abandoned-checkouts.md
api_name: admin-rest
api_type: rest
---

The REST Admin API is a legacy API as of October 1, 2024. Starting April 1, 2025, all new public apps must be built exclusively with the [GraphQL Admin API](https://shopify.dev/docs/api/admin-graphql). For details and migration steps, visit our [migration guide](https://shopify.dev/docs/apps/build/graphql/migrate).

# Abandoned checkouts

**Requires \`orders\` access scope.:**

**Requires access to \[protected customer data]\(https://shopify.dev/apps/store/data-protection/protected-customer-data).:**

You can use the [Abandoned checkouts](https://shopify.dev/api/admin-rest/latest/resources/abandoned-checkouts#resource_object) resource to retrieve a list and a count of abandoned checkouts. A checkout is considered abandoned after the customer has added contact information, but before the customer has completed their purchase.

This resource may be helpful to complete the following actions:

* Gather marketing information on customers who have abandoned their cart.
* Use information to remarket to abandoned checkout customers.
* Understand customers’ behavior.
* Track abandoned checkouts over time.
* View abandoned checkout items.

\#

## Endpoints

* [get](https://shopify.dev/docs/api/admin-rest/latest/resources/abandoned-checkouts.md#get-checkouts?created-at-max=2013-10-12T07:05:27-02:00)

  [/admin/api/latest/checkouts.​json?created\_​at\_​max=2013-10-12T07:05:27-02:00](https://shopify.dev/docs/api/admin-rest/latest/resources/abandoned-checkouts.md#get-checkouts?created-at-max=2013-10-12T07:05:27-02:00)

  Retrieves a count of checkouts

  [abandonedCheckoutsCount](https://shopify.dev/docs/api/admin-graphql/latest/queries/abandonedCheckoutsCount?example=retrieves-a-count-of-checkouts)

* [get](https://shopify.dev/docs/api/admin-rest/latest/resources/abandoned-checkouts.md#get-checkouts?limit=1)

  [/admin/api/latest/checkouts.​json?limit=1](https://shopify.dev/docs/api/admin-rest/latest/resources/abandoned-checkouts.md#get-checkouts?limit=1)

  Retrieves a list of abandoned checkouts

  [abandonedCheckouts](https://shopify.dev/docs/api/admin-graphql/latest/queries/abandonedCheckouts?example=retrieves-a-list-of-abandoned-checkouts)

***

## The Abandoned checkouts resource

### Properties

***

abandoned\_checkout\_url

->[abandonedCheckoutUrl](https://shopify.dev/docs/api/admin-graphql/latest/objects/AbandonedCheckout#field-AbandonedCheckout.fields.abandonedCheckoutUrl)

The recovery URL that's sent to a customer so they can recover their checkout.

***

billing\_address

[](https://shopify.dev/apps/store/data-protection/protected-customer-data)

->[billingAddress](https://shopify.dev/docs/api/admin-graphql/latest/objects/AbandonedCheckout#field-AbandonedCheckout.fields.billingAddress)

The mailing address associated with the payment method. It has the following properties:

* **address1**: The street address of the billing address.
* **address2**: An optional additional field for the street address of the billing address.
* **city**: The city of the billing address.
* **company**: The company of the person associated with the billing address.
* **country**: The name of the country of the billing address.
* **country\_code**: The two-letter code ([ISO 3166-1 alpha-2 format](https://en.wikipedia.org/wiki/ISO_3166-1_alpha-2)) for the country of the billing address.
* **default**: Whether this is the default address for the customer.
* **first\_name**: The first name of the person associated with the payment method.
* **last\_name**: The last name of the person associated with the payment method.
* **latitude**: The latitude of the billing address.
* **longitude**: The longitude of the billing address.
* **name**: The full name of the person associated with the payment method.
* **phone**: The phone number at the billing address.
* **province**: The name of the state or province of the billing address.
* **province\_code**: The alphanumeric abbreviation of the state or province of the billing address.
* **zip**: The zip or postal code of the billing address.

***

buyer\_accepts\_marketing

->[emailMarketingConsent](https://shopify.dev/docs/api/admin-graphql/latest/objects/Customer#field-Customer.fields.emailMarketingConsent)

Whether the customer would like to receive email updates from the shop. This is set by the **I want to receive occasional emails about new products, promotions and other news** checkbox during checkout.

***

buyer\_accepts\_sms\_marketing

->[smsMarketingConsent](https://shopify.dev/docs/api/admin-graphql/latest/objects/Customer#field-Customer.fields.smsMarketingConsent)

Whether the customer would like to receive SMS updates from the shop. This is set by the **Text me with news and offers** checkbox during checkout.

***

cart\_token

**deprecated**

The ID for the cart that's attached to the checkout.

***

closed\_at

**deprecated**

The date and time ([ISO 8601 format](https://en.wikipedia.org/wiki/ISO_8601)) when the checkout was closed. If the checkout was not closed, then this value is `null`.

***

completed\_at

->[completedAt](https://shopify.dev/docs/api/admin-graphql/latest/objects/AbandonedCheckout#field-AbandonedCheckout.fields.completedAt)

The date and time ([ISO 8601 format](https://en.wikipedia.org/wiki/ISO_8601)) when the checkout was completed. For abandoned checkouts, this value is `null` until a customer completes the checkout using the recovery URL.

***

created\_at

->[createdAt](https://shopify.dev/docs/api/admin-graphql/latest/objects/AbandonedCheckout#field-AbandonedCheckout.fields.createdAt)

The date and time ([ISO 8601 format](https://en.wikipedia.org/wiki/ISO_8601)) when the checkout was created.

***

currency

**deprecated**

The three-letter code ([ISO 4217](https://en.wikipedia.org/wiki/ISO_4217) format) of the shop's default currency at the time of checkout. For the currency that the customer used at checkout, see `presentment_currency`.

***

customer

[](https://shopify.dev/apps/store/data-protection/protected-customer-data)

->[customer](https://shopify.dev/docs/api/admin-graphql/latest/objects/AbandonedCheckout#field-AbandonedCheckout.fields.customer)

The customer details associated with the abandoned checkout. For more information, refer to the [Customer](https://shopify.dev/api/admin-rest/latest/resources/customer) resource.

***

customer\_locale

->[locale](https://shopify.dev/docs/api/admin-graphql/latest/objects/Customer#field-Customer.fields.locale)

The two or three-letter language code, optionally followed by a region modifier. Example values: `en`, `en-CA`.

***

device\_id

**deprecated**

The ID of the Shopify POS device that created the checkout. This field is **deprecated**.

***

{}

## The Abandoned checkouts resource

```json
{
  "abandoned_checkout_url": "https://www.snowdevil.ca/14168/checkouts/0123456789abcdef0456456789abcdef/recover?key=6dacd6065bb80268bda857ee",
  "billing_address": {
    "address1": "Chestnut Street 92",
    "address2": "",
    "city": "Louisville",
    "company": null,
    "country": "United States",
    "country_code": "US",
    "default": true,
    "first_name": "Greg",
    "id": 207119551,
    "last_name": "Piotrowski",
    "name": "Greg Piotrowski",
    "phone": "555-625-1199",
    "province": "Kentucky",
    "province_code": "KY",
    "zip": "40202"
  },
  "buyer_accepts_marketing": false,
  "buyer_accepts_sms_marketing": false,
  "cart_token": "0123456789abcdef0456456789abcdef",
  "closed_at": null,
  "completed_at": null,
  "created_at": "2008-01-10T11:00:00-05:00",
  "currency": {
    "currency": "USD"
  },
  "customer": {
    "accepts_marketing": false,
    "created_at": "2012-03-13T16:09:55-04:00",
    "email": "bob.norman@mail.example.com",
    "first_name": "Bob",
    "id": 207119551,
    "last_name": "Norman",
    "note": null,
    "orders_count": "0",
    "state": null,
    "total_spent": "0.00",
    "updated_at": "2012-03-13T16:09:55-04:00",
    "tags": "tagcity"
  },
  "customer_locale": "fr",
  "device_id": 1,
  "discount_codes": [
    {
      "discount_code": {
        "id": 507328175,
        "code": "WINTERSALE20OFF",
        "usage_count": 0,
        "created_at": "2017-09-25T19:32:28-04:00",
        "updated_at": "2017-09-25T19:32:28-04:00"
      }
    }
  ],
  "email": "bob.norman@mail.example.com",
  "gateway": "authorize_net",
  "id": 450789469,
  "landing_site": "http://www.example.com?source=abc",
  "line_items": {
    "price": 214,
    "product_id": 431300801,
    "quantity": 4,
    "sku": "SKU123",
    "title": "Jib",
    "variant_id": 233402193,
    "variant_title": "Green",
    "vendor": "Ottawa Sail Shop"
  },
  "location_id": 1,
  "note": null,
  "phone": {
    "phone": "+13125551212"
  },
  "presentment_currency": {
    "presentment_currency": "USD"
  },
  "referring_site": "http://www.anexample.com",
  "shipping_address": {
    "address1": "Chestnut Street 92",
    "address2": "Apt 2",
    "city": "Louisville",
    "company": null,
    "country": "United States",
    "first_name": "Bob",
    "last_name": "Norman",
    "latitude": "45.41634",
    "longitude": "-75.6868",
    "phone": "555-625-1199",
    "province": "Kentucky",
    "zip": "40202",
    "name": "Bob Norman",
    "country_code": "US",
    "province_code": "KY"
  },
  "sms_marketing_phone": "+16135555555",
  "shipping_lines": {
    "code": "Free Shipping",
    "price": "0.00",
    "source": "shopify",
    "title": "Free Shipping"
  },
  "source_name": "web",
  "subtotal_price": "398.00",
  "tax_lines": {
    "price": "11.94",
    "rate": 0.06,
    "title": "State Tax",
    "channel_liable": true
  },
  "taxes_included": false,
  "token": "b1946ac92492d2347c6235b4d2611184",
  "total_discounts": "0.00",
  "total_duties": "105.31",
  "total_line_items_price": "398.00",
  "total_price": "409.94",
  "total_tax": "11.94",
  "total_weight": 400,
  "updated_at": "2012-08-24T14:02:15-04:00",
  "user_id": 1
}
```

***

## getRetrieves a count of checkouts

[abandonedCheckoutsCount](https://shopify.dev/docs/api/admin-graphql/latest/queries/abandonedCheckoutsCount?example=retrieves-a-count-of-checkouts)

Retrieves a count of checkouts from the past 90 days

### Parameters

***

api\_version

**string**

**required**

***

created\_at\_max

Count checkouts created before the specified date. (format: 2014-04-25T16:15:47-04:00)

***

created\_at\_min

Count checkouts created after the specified date. (format: 2014-04-25T16:15:47-04:00)

***

since\_id

Restrict results to after the specified ID.

***

status

**default open**

Count checkouts with a given status.

* **open**: Count only open abandoned checkouts.

* **closed**: Count only closed abandoned checkouts that have been archived.

***

updated\_at\_max

Count checkouts last updated before the specified date. (format: 2014-04-25T16:15:47-04:00)

***

updated\_at\_min

Count checkouts last updated after the specified date. (format: 2014-04-25T16:15:47-04:00)

***

### Examples

### Count abandoned checkouts created before date specified

### Query parameters

created\_​at\_​max=​2013-10-12T07:05:27-02:00

Count checkouts created before the specified date. (format: 2014-04-25T16:15:47-04:00)

### Count all abandoned checkouts

### Count closed abandoned checkouts

### Query parameters

status=​closed

**default open**

Count checkouts with a given status.

* **open**: Count only open abandoned checkouts.

* **closed**: Count only closed abandoned checkouts that have been archived.

get

## /admin/api/2026-07/checkouts.​json?created\_​at\_​max=​2013-10-12T07:05:27-02:00

```bash
curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/checkouts.json?created_at_max=2013-10-12T07%3A05%3A27-02%3A00" \
-H "X-Shopify-Access-Token: {access_token}"
```

{}

## Response

JSON

```json
HTTP/1.1 200 OK
{
  "checkouts": [
    {
      "id": 450789469,
      "token": "2a1ace52255252df566af0faaedfbfa7",
      "cart_token": "68778783ad298f1c80c3bafcddeea02f",
      "email": "bob.norman@mail.example.com",
      "gateway": null,
      "buyer_accepts_marketing": false,
      "created_at": "2012-10-12T07:05:27-04:00",
      "updated_at": "2012-10-12T07:05:27-04:00",
      "landing_site": null,
      "note": null,
      "note_attributes": [
        {
          "name": "custom engraving",
          "value": "Happy Birthday"
        },
        {
          "name": "colour",
          "value": "green"
        }
      ],
      "referring_site": null,
      "shipping_lines": [
        {
          "code": "Free Shipping",
          "price": "0.00",
          "original_shop_price": null,
          "original_rate_price": null,
          "original_shop_markup": null,
          "source": "shopify",
          "title": "Free Shipping",
          "presentment_title": null,
          "phone": null,
          "tax_lines": null,
          "custom_tax_lines": null,
          "markup": null,
          "delivery_category": null,
          "carrier_identifier": null,
          "carrier_service_id": null,
          "api_client_id": null,
          "requested_fulfillment_service_id": null,
          "applied_discounts": [],
          "delivery_option_group_type": null,
          "delivery_expectation_range": null,
          "delivery_expectation_type": null,
          "estimated_delivery_time_range": null,
          "id": "5da41c1738454765",
          "validation_context": null
        }
      ],
      "taxes_included": false,
      "total_weight": 400,
      "currency": "USD",
      "completed_at": null,
      "closed_at": null,
      "user_id": null,
      "location_id": null,
      "source_identifier": null,
      "source_url": null,
      "device_id": null,
      "phone": null,
      "customer_locale": "en",
      "line_items": [
        {
          "applied_discounts": [],
          "discount_allocations": [
            {
              "id": null,
              "amount": "19.90",
              "description": "TENOFF",
              "created_at": null,
              "application_type": "discount_code",
              "discount_class": "ORDER"
            }
          ],
          "key": "f32827a8d00b0a8d",
          "destination_location_id": null,
          "fulfillment_service": "manual",
          "gift_card": false,
          "grams": 200,
          "origin_location_id": null,
          "presentment_title": "IPod Nano - 8GB",
          "presentment_variant_title": "Red",
          "product_id": 632910392,
          "properties": null,
          "quantity": 1,
          "requires_shipping": true,
          "sku": "IPOD2008RED",
          "tax_lines": [],
          "taxable": true,
          "title": "IPod Nano - 8GB",
          "variant_id": 49148385,
          "variant_title": "Red",
          "variant_price": null,
          "vendor": "Apple",
          "user_id": null,
          "unit_price_measurement": null,
          "rank": null,
          "compare_at_price": null,
          "line_price": "199.00",
          "price": "199.00"
        },
        {
          "applied_discounts": [],
          "discount_allocations": [
            {
              "id": null,
              "amount": "19.90",
              "description": "TENOFF",
              "created_at": null,
              "application_type": "discount_code",
              "discount_class": "ORDER"
            }
          ],
          "key": "7e8c529027b9a00e",
          "destination_location_id": null,
          "fulfillment_service": "manual",
          "gift_card": false,
          "grams": 200,
          "origin_location_id": null,
          "presentment_title": "IPod Nano - 8GB",
          "presentment_variant_title": "Pink",
          "product_id": 632910392,
          "properties": null,
          "quantity": 1,
          "requires_shipping": true,
          "sku": "IPOD2008PINK",
          "tax_lines": [],
          "taxable": true,
          "title": "IPod Nano - 8GB",
          "variant_id": 808950810,
          "variant_title": "Pink",
          "variant_price": null,
          "vendor": "Apple",
          "user_id": null,
          "unit_price_measurement": null,
          "rank": null,
          "compare_at_price": null,
          "line_price": "199.00",
          "price": "199.00"
        }
      ],
      "name": "#450789469",
      "source": null,
      "abandoned_checkout_url": "https://checkout.local/548380009/checkouts/2a1ace52255252df566af0faaedfbfa7/recover",
      "discount_codes": [
        {
          "code": "TENOFF",
          "amount": "39.80",
          "type": "percentage"
        }
      ],
      "tax_lines": [
        {
          "price": "21.49",
          "rate": 0.06,
          "title": "State Tax",
          "channel_liable": null
        }
      ],
      "source_name": "web",
      "presentment_currency": "USD",
      "buyer_accepts_sms_marketing": false,
      "sms_marketing_phone": null,
      "total_discounts": "39.80",
      "total_line_items_price": "398.00",
      "total_price": "379.69",
      "total_tax": "21.49",
      "subtotal_price": "358.20",
      "total_duties": null,
      "reservation_token": "0123456789abcdef0123456789zjkw",
      "billing_address": {
        "first_name": "Bob",
        "address1": "Chestnut Street 92",
        "phone": "+1(502)-459-2181",
        "city": "Louisville",
        "zip": "40202",
        "province": "Kentucky",
        "country": "United States",
        "last_name": "Norman",
        "address2": "",
        "company": null,
        "latitude": 45.41634,
        "longitude": -75.6868,
        "name": "Bob Norman",
        "country_code": "US",
        "province_code": "KY"
      },
      "shipping_address": {
        "first_name": "Bob",
        "address1": "Chestnut Street 92",
        "phone": "+1(502)-459-2181",
        "city": "Louisville",
        "zip": "40202",
        "province": "Kentucky",
        "country": "United States",
        "last_name": "Norman",
        "address2": "",
        "company": null,
        "latitude": 45.41634,
        "longitude": -75.6868,
        "name": "Bob Norman",
        "country_code": "US",
        "province_code": "KY"
      },
      "customer": {
        "id": 207119551,
        "created_at": "2026-07-02T10:36:00-04:00",
        "updated_at": "2026-07-02T10:36:00-04:00",
        "first_name": "Bob",
        "last_name": "Norman",
        "state": "disabled",
        "note": null,
        "verified_email": true,
        "multipass_identifier": null,
        "tax_exempt": false,
        "email": "bob.norman@mail.example.com",
        "phone": "+16136120707",
        "currency": "USD",
        "tax_exemptions": [],
        "admin_graphql_api_id": "gid://shopify/Customer/207119551",
        "default_address": {
          "id": 207119551,
          "customer_id": 207119551,
          "first_name": null,
          "last_name": null,
          "company": null,
          "address1": "Chestnut Street 92",
          "address2": "",
          "city": "Louisville",
          "province": "Kentucky",
          "country": "United States",
          "zip": "40202",
          "phone": "555-625-1199",
          "name": "",
          "province_code": "KY",
          "country_code": "US",
          "country_name": "United States",
          "default": true
        }
      }
    }
  ]
}
```

### examples

* #### Count abandoned checkouts created before date specified

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/checkouts.json?created_at_max=2013-10-12T07%3A05%3A27-02%3A00" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

  #### response

  ```json
  HTTP/1.1 200 OK{"checkouts":[{"id":450789469,"token":"2a1ace52255252df566af0faaedfbfa7","cart_token":"68778783ad298f1c80c3bafcddeea02f","email":"bob.norman@mail.example.com","gateway":null,"buyer_accepts_marketing":false,"created_at":"2012-10-12T07:05:27-04:00","updated_at":"2012-10-12T07:05:27-04:00","landing_site":null,"note":null,"note_attributes":[{"name":"custom engraving","value":"Happy Birthday"},{"name":"colour","value":"green"}],"referring_site":null,"shipping_lines":[{"code":"Free Shipping","price":"0.00","original_shop_price":null,"original_rate_price":null,"original_shop_markup":null,"source":"shopify","title":"Free Shipping","presentment_title":null,"phone":null,"tax_lines":null,"custom_tax_lines":null,"markup":null,"delivery_category":null,"carrier_identifier":null,"carrier_service_id":null,"api_client_id":null,"requested_fulfillment_service_id":null,"applied_discounts":[],"delivery_option_group_type":null,"delivery_expectation_range":null,"delivery_expectation_type":null,"estimated_delivery_time_range":null,"id":"5da41c1738454765","validation_context":null}],"taxes_included":false,"total_weight":400,"currency":"USD","completed_at":null,"closed_at":null,"user_id":null,"location_id":null,"source_identifier":null,"source_url":null,"device_id":null,"phone":null,"customer_locale":"en","line_items":[{"applied_discounts":[],"discount_allocations":[{"id":null,"amount":"19.90","description":"TENOFF","created_at":null,"application_type":"discount_code","discount_class":"ORDER"}],"key":"f32827a8d00b0a8d","destination_location_id":null,"fulfillment_service":"manual","gift_card":false,"grams":200,"origin_location_id":null,"presentment_title":"IPod Nano - 8GB","presentment_variant_title":"Red","product_id":632910392,"properties":null,"quantity":1,"requires_shipping":true,"sku":"IPOD2008RED","tax_lines":[],"taxable":true,"title":"IPod Nano - 8GB","variant_id":49148385,"variant_title":"Red","variant_price":null,"vendor":"Apple","user_id":null,"unit_price_measurement":null,"rank":null,"compare_at_price":null,"line_price":"199.00","price":"199.00"},{"applied_discounts":[],"discount_allocations":[{"id":null,"amount":"19.90","description":"TENOFF","created_at":null,"application_type":"discount_code","discount_class":"ORDER"}],"key":"7e8c529027b9a00e","destination_location_id":null,"fulfillment_service":"manual","gift_card":false,"grams":200,"origin_location_id":null,"presentment_title":"IPod Nano - 8GB","presentment_variant_title":"Pink","product_id":632910392,"properties":null,"quantity":1,"requires_shipping":true,"sku":"IPOD2008PINK","tax_lines":[],"taxable":true,"title":"IPod Nano - 8GB","variant_id":808950810,"variant_title":"Pink","variant_price":null,"vendor":"Apple","user_id":null,"unit_price_measurement":null,"rank":null,"compare_at_price":null,"line_price":"199.00","price":"199.00"}],"name":"#450789469","source":null,"abandoned_checkout_url":"https://checkout.local/548380009/checkouts/2a1ace52255252df566af0faaedfbfa7/recover","discount_codes":[{"code":"TENOFF","amount":"39.80","type":"percentage"}],"tax_lines":[{"price":"21.49","rate":0.06,"title":"State Tax","channel_liable":null}],"source_name":"web","presentment_currency":"USD","buyer_accepts_sms_marketing":false,"sms_marketing_phone":null,"total_discounts":"39.80","total_line_items_price":"398.00","total_price":"379.69","total_tax":"21.49","subtotal_price":"358.20","total_duties":null,"reservation_token":"0123456789abcdef0123456789zjkw","billing_address":{"first_name":"Bob","address1":"Chestnut Street 92","phone":"+1(502)-459-2181","city":"Louisville","zip":"40202","province":"Kentucky","country":"United States","last_name":"Norman","address2":"","company":null,"latitude":45.41634,"longitude":-75.6868,"name":"Bob Norman","country_code":"US","province_code":"KY"},"shipping_address":{"first_name":"Bob","address1":"Chestnut Street 92","phone":"+1(502)-459-2181","city":"Louisville","zip":"40202","province":"Kentucky","country":"United States","last_name":"Norman","address2":"","company":null,"latitude":45.41634,"longitude":-75.6868,"name":"Bob Norman","country_code":"US","province_code":"KY"},"customer":{"id":207119551,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","first_name":"Bob","last_name":"Norman","state":"disabled","note":null,"verified_email":true,"multipass_identifier":null,"tax_exempt":false,"email":"bob.norman@mail.example.com","phone":"+16136120707","currency":"USD","tax_exemptions":[],"admin_graphql_api_id":"gid://shopify/Customer/207119551","default_address":{"id":207119551,"customer_id":207119551,"first_name":null,"last_name":null,"company":null,"address1":"Chestnut Street 92","address2":"","city":"Louisville","province":"Kentucky","country":"United States","zip":"40202","phone":"555-625-1199","name":"","province_code":"KY","country_code":"US","country_name":"United States","default":true}}}]}
  ```

* #### Count all abandoned checkouts

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/checkouts.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Count closed abandoned checkouts

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/checkouts.json?status=closed" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

***

## getRetrieves a list of abandoned checkouts

[abandonedCheckouts](https://shopify.dev/docs/api/admin-graphql/latest/queries/abandonedCheckouts?example=retrieves-a-list-of-abandoned-checkouts)

Retrieves a list of abandoned checkouts.

### Parameters

***

api\_version

**string**

**required**

***

created\_at\_max

Show checkouts created before the specified date. (format: 2014-04-25T16:15:47-04:00)

***

created\_at\_min

Show checkouts created after the specified date. (format: 2014-04-25T16:15:47-04:00)

***

limit

**≤ 250**

**default 50**

The maximum number of results to show.

***

since\_id

Restrict results to after the specified ID.

***

status

**default open**

Show only checkouts with a given status.

* **open**: Show only open abandoned checkouts.

* **closed**: Count only closed abandoned checkouts that have been archived.

***

updated\_at\_max

Show checkouts last updated before the specified date. (format: 2014-04-25T16:15:47-04:00)

***

updated\_at\_min

Show checkouts last updated after the specified date. (format: 2014-04-25T16:15:47-04:00)

***

### Examples

### Retrieve a limited number of abandoned checkouts

### Query parameters

limit=​1

**≤ 250**

**default 50**

The maximum number of results to show.

### Retrieve all abandoned checkouts

### Retrieve checkouts created before date specified

### Query parameters

created\_​at\_​max=​2013-10-12T07:05:27-02:00

Show checkouts created before the specified date. (format: 2014-04-25T16:15:47-04:00)

### Retrieve closed abandoned checkouts

### Query parameters

status=​closed

**default open**

Show only checkouts with a given status.

* **open**: Show only open abandoned checkouts.

* **closed**: Count only closed abandoned checkouts that have been archived.

get

## /admin/api/2026-07/checkouts.​json?limit=​1

```bash
curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/checkouts.json?limit=1" \
-H "X-Shopify-Access-Token: {access_token}"
```

{}

## Response

JSON

```json
HTTP/1.1 200 OK
{
  "checkouts": [
    {
      "id": 450789469,
      "token": "2a1ace52255252df566af0faaedfbfa7",
      "cart_token": "68778783ad298f1c80c3bafcddeea02f",
      "email": "bob.norman@mail.example.com",
      "gateway": null,
      "buyer_accepts_marketing": false,
      "created_at": "2012-10-12T07:05:27-04:00",
      "updated_at": "2012-10-12T07:05:27-04:00",
      "landing_site": null,
      "note": null,
      "note_attributes": [
        {
          "name": "custom engraving",
          "value": "Happy Birthday"
        },
        {
          "name": "colour",
          "value": "green"
        }
      ],
      "referring_site": null,
      "shipping_lines": [
        {
          "code": "Free Shipping",
          "price": "0.00",
          "original_shop_price": null,
          "original_rate_price": null,
          "original_shop_markup": null,
          "source": "shopify",
          "title": "Free Shipping",
          "presentment_title": null,
          "phone": null,
          "tax_lines": null,
          "custom_tax_lines": null,
          "markup": null,
          "delivery_category": null,
          "carrier_identifier": null,
          "carrier_service_id": null,
          "api_client_id": null,
          "requested_fulfillment_service_id": null,
          "applied_discounts": [],
          "delivery_option_group_type": null,
          "delivery_expectation_range": null,
          "delivery_expectation_type": null,
          "estimated_delivery_time_range": null,
          "id": "5da41c1738454765",
          "validation_context": null
        }
      ],
      "taxes_included": false,
      "total_weight": 400,
      "currency": "USD",
      "completed_at": null,
      "closed_at": null,
      "user_id": null,
      "location_id": null,
      "source_identifier": null,
      "source_url": null,
      "device_id": null,
      "phone": null,
      "customer_locale": "en",
      "line_items": [
        {
          "applied_discounts": [],
          "discount_allocations": [
            {
              "id": null,
              "amount": "19.90",
              "description": "TENOFF",
              "created_at": null,
              "application_type": "discount_code",
              "discount_class": "ORDER"
            }
          ],
          "key": "f32827a8d00b0a8d",
          "destination_location_id": null,
          "fulfillment_service": "manual",
          "gift_card": false,
          "grams": 200,
          "origin_location_id": null,
          "presentment_title": "IPod Nano - 8GB",
          "presentment_variant_title": "Red",
          "product_id": 632910392,
          "properties": null,
          "quantity": 1,
          "requires_shipping": true,
          "sku": "IPOD2008RED",
          "tax_lines": [],
          "taxable": true,
          "title": "IPod Nano - 8GB",
          "variant_id": 49148385,
          "variant_title": "Red",
          "variant_price": null,
          "vendor": "Apple",
          "user_id": null,
          "unit_price_measurement": null,
          "rank": null,
          "compare_at_price": null,
          "line_price": "199.00",
          "price": "199.00"
        },
        {
          "applied_discounts": [],
          "discount_allocations": [
            {
              "id": null,
              "amount": "19.90",
              "description": "TENOFF",
              "created_at": null,
              "application_type": "discount_code",
              "discount_class": "ORDER"
            }
          ],
          "key": "7e8c529027b9a00e",
          "destination_location_id": null,
          "fulfillment_service": "manual",
          "gift_card": false,
          "grams": 200,
          "origin_location_id": null,
          "presentment_title": "IPod Nano - 8GB",
          "presentment_variant_title": "Pink",
          "product_id": 632910392,
          "properties": null,
          "quantity": 1,
          "requires_shipping": true,
          "sku": "IPOD2008PINK",
          "tax_lines": [],
          "taxable": true,
          "title": "IPod Nano - 8GB",
          "variant_id": 808950810,
          "variant_title": "Pink",
          "variant_price": null,
          "vendor": "Apple",
          "user_id": null,
          "unit_price_measurement": null,
          "rank": null,
          "compare_at_price": null,
          "line_price": "199.00",
          "price": "199.00"
        }
      ],
      "name": "#450789469",
      "source": null,
      "abandoned_checkout_url": "https://checkout.local/548380009/checkouts/2a1ace52255252df566af0faaedfbfa7/recover",
      "discount_codes": [
        {
          "code": "TENOFF",
          "amount": "39.80",
          "type": "percentage"
        }
      ],
      "tax_lines": [
        {
          "price": "21.49",
          "rate": 0.06,
          "title": "State Tax",
          "channel_liable": null
        }
      ],
      "source_name": "web",
      "presentment_currency": "USD",
      "buyer_accepts_sms_marketing": false,
      "sms_marketing_phone": null,
      "total_discounts": "39.80",
      "total_line_items_price": "398.00",
      "total_price": "379.69",
      "total_tax": "21.49",
      "subtotal_price": "358.20",
      "total_duties": null,
      "reservation_token": "0123456789abcdef0123456789zjkw",
      "billing_address": {
        "first_name": "Bob",
        "address1": "Chestnut Street 92",
        "phone": "+1(502)-459-2181",
        "city": "Louisville",
        "zip": "40202",
        "province": "Kentucky",
        "country": "United States",
        "last_name": "Norman",
        "address2": "",
        "company": null,
        "latitude": 45.41634,
        "longitude": -75.6868,
        "name": "Bob Norman",
        "country_code": "US",
        "province_code": "KY"
      },
      "shipping_address": {
        "first_name": "Bob",
        "address1": "Chestnut Street 92",
        "phone": "+1(502)-459-2181",
        "city": "Louisville",
        "zip": "40202",
        "province": "Kentucky",
        "country": "United States",
        "last_name": "Norman",
        "address2": "",
        "company": null,
        "latitude": 45.41634,
        "longitude": -75.6868,
        "name": "Bob Norman",
        "country_code": "US",
        "province_code": "KY"
      },
      "customer": {
        "id": 207119551,
        "created_at": "2026-07-02T10:36:00-04:00",
        "updated_at": "2026-07-02T10:36:00-04:00",
        "first_name": "Bob",
        "last_name": "Norman",
        "state": "disabled",
        "note": null,
        "verified_email": true,
        "multipass_identifier": null,
        "tax_exempt": false,
        "email": "bob.norman@mail.example.com",
        "phone": "+16136120707",
        "currency": "USD",
        "tax_exemptions": [],
        "admin_graphql_api_id": "gid://shopify/Customer/207119551",
        "default_address": {
          "id": 207119551,
          "customer_id": 207119551,
          "first_name": null,
          "last_name": null,
          "company": null,
          "address1": "Chestnut Street 92",
          "address2": "",
          "city": "Louisville",
          "province": "Kentucky",
          "country": "United States",
          "zip": "40202",
          "phone": "555-625-1199",
          "name": "",
          "province_code": "KY",
          "country_code": "US",
          "country_name": "United States",
          "default": true
        }
      }
    }
  ]
}
```

### examples

* #### Retrieve a limited number of abandoned checkouts

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/checkouts.json?limit=1" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

  #### response

  ```json
  HTTP/1.1 200 OK{"checkouts":[{"id":450789469,"token":"2a1ace52255252df566af0faaedfbfa7","cart_token":"68778783ad298f1c80c3bafcddeea02f","email":"bob.norman@mail.example.com","gateway":null,"buyer_accepts_marketing":false,"created_at":"2012-10-12T07:05:27-04:00","updated_at":"2012-10-12T07:05:27-04:00","landing_site":null,"note":null,"note_attributes":[{"name":"custom engraving","value":"Happy Birthday"},{"name":"colour","value":"green"}],"referring_site":null,"shipping_lines":[{"code":"Free Shipping","price":"0.00","original_shop_price":null,"original_rate_price":null,"original_shop_markup":null,"source":"shopify","title":"Free Shipping","presentment_title":null,"phone":null,"tax_lines":null,"custom_tax_lines":null,"markup":null,"delivery_category":null,"carrier_identifier":null,"carrier_service_id":null,"api_client_id":null,"requested_fulfillment_service_id":null,"applied_discounts":[],"delivery_option_group_type":null,"delivery_expectation_range":null,"delivery_expectation_type":null,"estimated_delivery_time_range":null,"id":"5da41c1738454765","validation_context":null}],"taxes_included":false,"total_weight":400,"currency":"USD","completed_at":null,"closed_at":null,"user_id":null,"location_id":null,"source_identifier":null,"source_url":null,"device_id":null,"phone":null,"customer_locale":"en","line_items":[{"applied_discounts":[],"discount_allocations":[{"id":null,"amount":"19.90","description":"TENOFF","created_at":null,"application_type":"discount_code","discount_class":"ORDER"}],"key":"f32827a8d00b0a8d","destination_location_id":null,"fulfillment_service":"manual","gift_card":false,"grams":200,"origin_location_id":null,"presentment_title":"IPod Nano - 8GB","presentment_variant_title":"Red","product_id":632910392,"properties":null,"quantity":1,"requires_shipping":true,"sku":"IPOD2008RED","tax_lines":[],"taxable":true,"title":"IPod Nano - 8GB","variant_id":49148385,"variant_title":"Red","variant_price":null,"vendor":"Apple","user_id":null,"unit_price_measurement":null,"rank":null,"compare_at_price":null,"line_price":"199.00","price":"199.00"},{"applied_discounts":[],"discount_allocations":[{"id":null,"amount":"19.90","description":"TENOFF","created_at":null,"application_type":"discount_code","discount_class":"ORDER"}],"key":"7e8c529027b9a00e","destination_location_id":null,"fulfillment_service":"manual","gift_card":false,"grams":200,"origin_location_id":null,"presentment_title":"IPod Nano - 8GB","presentment_variant_title":"Pink","product_id":632910392,"properties":null,"quantity":1,"requires_shipping":true,"sku":"IPOD2008PINK","tax_lines":[],"taxable":true,"title":"IPod Nano - 8GB","variant_id":808950810,"variant_title":"Pink","variant_price":null,"vendor":"Apple","user_id":null,"unit_price_measurement":null,"rank":null,"compare_at_price":null,"line_price":"199.00","price":"199.00"}],"name":"#450789469","source":null,"abandoned_checkout_url":"https://checkout.local/548380009/checkouts/2a1ace52255252df566af0faaedfbfa7/recover","discount_codes":[{"code":"TENOFF","amount":"39.80","type":"percentage"}],"tax_lines":[{"price":"21.49","rate":0.06,"title":"State Tax","channel_liable":null}],"source_name":"web","presentment_currency":"USD","buyer_accepts_sms_marketing":false,"sms_marketing_phone":null,"total_discounts":"39.80","total_line_items_price":"398.00","total_price":"379.69","total_tax":"21.49","subtotal_price":"358.20","total_duties":null,"reservation_token":"0123456789abcdef0123456789zjkw","billing_address":{"first_name":"Bob","address1":"Chestnut Street 92","phone":"+1(502)-459-2181","city":"Louisville","zip":"40202","province":"Kentucky","country":"United States","last_name":"Norman","address2":"","company":null,"latitude":45.41634,"longitude":-75.6868,"name":"Bob Norman","country_code":"US","province_code":"KY"},"shipping_address":{"first_name":"Bob","address1":"Chestnut Street 92","phone":"+1(502)-459-2181","city":"Louisville","zip":"40202","province":"Kentucky","country":"United States","last_name":"Norman","address2":"","company":null,"latitude":45.41634,"longitude":-75.6868,"name":"Bob Norman","country_code":"US","province_code":"KY"},"customer":{"id":207119551,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","first_name":"Bob","last_name":"Norman","state":"disabled","note":null,"verified_email":true,"multipass_identifier":null,"tax_exempt":false,"email":"bob.norman@mail.example.com","phone":"+16136120707","currency":"USD","tax_exemptions":[],"admin_graphql_api_id":"gid://shopify/Customer/207119551","default_address":{"id":207119551,"customer_id":207119551,"first_name":null,"last_name":null,"company":null,"address1":"Chestnut Street 92","address2":"","city":"Louisville","province":"Kentucky","country":"United States","zip":"40202","phone":"555-625-1199","name":"","province_code":"KY","country_code":"US","country_name":"United States","default":true}}}]}
  ```

* #### Retrieve all abandoned checkouts

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/checkouts.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve checkouts created before date specified

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/checkouts.json?created_at_max=2013-10-12T07%3A05%3A27-02%3A00" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve closed abandoned checkouts

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/checkouts.json?status=closed" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```
