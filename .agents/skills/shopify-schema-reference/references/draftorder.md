---
title: DraftOrder
description: >-
  Allow merchants to manually create orders on behalf of customers. The order is
  saved as a draft in the Shopify admin until it's marked as completed.
api_version: 2026-07
source_url:
  html: 'https://shopify.dev/docs/api/admin-rest/latest/resources/draftorder'
  md: 'https://shopify.dev/docs/api/admin-rest/latest/resources/draftorder.md'
api_name: admin-rest
api_type: rest
---

The REST Admin API is a legacy API as of October 1, 2024. Starting April 1, 2025, all new public apps must be built exclusively with the [GraphQL Admin API](https://shopify.dev/docs/api/admin-graphql). For details and migration steps, visit our [migration guide](https://shopify.dev/docs/apps/build/graphql/migrate).

# Draft​Order

**Requires \`draft\_orders\` access scope.:**

**Requires access to \[protected customer data]\(https://shopify.dev/apps/store/data-protection/protected-customer-data).:**

Merchants can use draft orders to create orders on behalf of their customers. Draft orders are useful for merchants that need to do the following tasks:

* Create new orders for sales made by phone, in person, by chat, or elsewhere. When a merchant accepts payment for a draft order, an order is created.
* Send invoices to customers to pay with a secure checkout link.
* Use custom items to represent additional costs or products that aren't displayed in a shop's inventory.
* Re-create orders manually from active sales channels.
* Sell products at discount or wholesale rates.
* Take pre-orders.

**Note:**

The Draft Order resource doesn't expose reserve inventory information.

**Caution:** Only use this data if it is necessary for the intended app functionality. Shopify retains the ability to restrict access to [API Access scopes](https://shopify.dev/api/usage/access-scopes) for apps not requiring legitimate use of the associated data.

\#

## Endpoints

* [post](https://shopify.dev/docs/api/admin-rest/latest/resources/draftorder.md#post-draft-orders)

  [/admin/api/latest/draft\_​orders.​json](https://shopify.dev/docs/api/admin-rest/latest/resources/draftorder.md#post-draft-orders)

  Create a new DraftOrder

  [draftOrderCreate](https://shopify.dev/docs/api/admin-graphql/latest/mutations/draftOrderCreate)

* [post](https://shopify.dev/docs/api/admin-rest/latest/resources/draftorder.md#post-draft-orders-draft-order-id-send-invoice)

  [/admin/api/latest/draft\_​orders/{draft\_​order\_​id}/send\_​invoice.​json](https://shopify.dev/docs/api/admin-rest/latest/resources/draftorder.md#post-draft-orders-draft-order-id-send-invoice)

  Send an invoice

  [draftOrderInvoiceSend](https://shopify.dev/docs/api/admin-graphql/latest/mutations/draftOrderInvoiceSend?example=send-an-invoice)

* [get](https://shopify.dev/docs/api/admin-rest/latest/resources/draftorder.md#get-draft-orders)

  [/admin/api/latest/draft\_​orders.​json](https://shopify.dev/docs/api/admin-rest/latest/resources/draftorder.md#get-draft-orders)

  Retrieves a list of draft orders

  [draftOrders](https://shopify.dev/docs/api/admin-graphql/latest/queries/draftOrders?example=retrieves-a-list-of-draft-orders)

* [get](https://shopify.dev/docs/api/admin-rest/latest/resources/draftorder.md#get-draft-orders-draft-order-id)

  [/admin/api/latest/draft\_​orders/{draft\_​order\_​id}.​json](https://shopify.dev/docs/api/admin-rest/latest/resources/draftorder.md#get-draft-orders-draft-order-id)

  Receive a single DraftOrder

  [draftOrder](https://shopify.dev/docs/api/admin-graphql/latest/queries/draftOrder?example=receive-a-single-draftorder)

* [get](https://shopify.dev/docs/api/admin-rest/latest/resources/draftorder.md#get-draft-orders-count)

  [/admin/api/latest/draft\_​orders/count.​json](https://shopify.dev/docs/api/admin-rest/latest/resources/draftorder.md#get-draft-orders-count)

  Receive a count of all DraftOrders

  [draftOrdersCount](https://shopify.dev/docs/api/admin-graphql/latest/queries/draftOrdersCount)

* [put](https://shopify.dev/docs/api/admin-rest/latest/resources/draftorder.md#put-draft-orders-draft-order-id)

  [/admin/api/latest/draft\_​orders/{draft\_​order\_​id}.​json](https://shopify.dev/docs/api/admin-rest/latest/resources/draftorder.md#put-draft-orders-draft-order-id)

  Modify an existing DraftOrder

  [draftOrderUpdate](https://shopify.dev/docs/api/admin-graphql/latest/mutations/draftOrderUpdate?example=modify-an-existing-draftorder)

* [put](https://shopify.dev/docs/api/admin-rest/latest/resources/draftorder.md#put-draft-orders-draft-order-id-complete)

  [/admin/api/latest/draft\_​orders/{draft\_​order\_​id}/complete.​json](https://shopify.dev/docs/api/admin-rest/latest/resources/draftorder.md#put-draft-orders-draft-order-id-complete)

  Complete a draft order

  [draftOrderComplete](https://shopify.dev/docs/api/admin-graphql/latest/mutations/draftOrderComplete?example=complete-a-draft-order)

* [del](https://shopify.dev/docs/api/admin-rest/latest/resources/draftorder.md#delete-draft-orders-draft-order-id)

  [/admin/api/latest/draft\_​orders/{draft\_​order\_​id}.​json](https://shopify.dev/docs/api/admin-rest/latest/resources/draftorder.md#delete-draft-orders-draft-order-id)

  Remove an existing DraftOrder

  [draftOrderDelete](https://shopify.dev/docs/api/admin-graphql/latest/mutations/draftOrderDelete?example=remove-an-existing-draftorder)

***

## The DraftOrder resource

### Properties

***

id

**read-only**

->[id](https://shopify.dev/docs/api/admin-graphql/latest/objects/DraftOrder#field-DraftOrder.fields.id)

The ID of the draft order.

***

order\_id

**read-only**

->[id](https://shopify.dev/docs/api/admin-graphql/latest/objects/Order#field-Order.fields.id)

The ID of the order that's created and associated with the draft order after the draft order is completed.

***

name

**read-only**

->[name](https://shopify.dev/docs/api/admin-graphql/latest/objects/DraftOrder#field-DraftOrder.fields.name)

Name of the draft order.

***

customer

->[customer](https://shopify.dev/docs/api/admin-graphql/latest/objects/DraftOrder#field-DraftOrder.fields.customer)

The customer resource, which contains information about the customer. Learn more about [loading and removing customers](#loading-and-removing-customers). For more information about the `customer` resource, see the [Customer](https://shopify.dev/api/admin-rest/current/resources/customer) documentation.

***

shipping\_address

->[shippingAddress](https://shopify.dev/docs/api/admin-graphql/latest/objects/DraftOrder#field-DraftOrder.fields.shippingAddress)

The address to ship the order to. The `shipping_address` is optional and will not be available on orders that don't require shipping. The `shipping_address` resource has the following properties:

* **address1**: The street address of the shipping address.
* **address2**: An optional additional field for the street address of the shipping address.
* **city**: The city of the shipping address.
* **company**: The company of the person associated with the shipping address.
* **country**: The name of the country of the shipping address.
* **country\_code**: The two-letter code for the country of the shipping address.
* **first\_name**: The first name of the person associated with the payment method.
* **last\_name**: The last name of the person associated with the payment method.
* **latitude**: The latitude of the shipping address.
* **longitude**: The longitude of the shipping address.
* **name**: The full name of the person associated with the payment method.
* **phone**: The phone number at the shipping address.
* **province**: The name of the state or province of the shipping address.
* **province\_code**: The alphanumeric abbreviation of the state or province of the shipping address.
* **zip**: The zip or postal code of the shipping address.

***

billing\_address

->[billingAddress](https://shopify.dev/docs/api/admin-graphql/latest/objects/DraftOrder#field-DraftOrder.fields.billingAddress)

The mailing address associated with the payment method. This address is an optional field that won't be available on orders that do not require a payment method. The `billing_address` resource has the following properties:

* **address1**: The street address of the billing address.
* **address2**: An optional additional field for the street address of the billing address.
* **city**: The city of the billing address.
* **company**: The company of the person associated with the billing address.
* **country**: The name of the country of the billing address.
* **country\_code**: The two-letter code ([ISO 3166-1 alpha-2 two-letter country code](https://en.wikipedia.org/wiki/ISO_3166-1_alpha-2)) for the country of the billing address.
* **first\_name**: The first name of the person associated with the payment method.
* **last\_name**: The last name of the person associated with the payment method.
* **latitude**: The latitude of the billing address.
* **longitude**: The longitude of the billing address.
* **name**: The full name of the person associated with the payment method.
* **phone**: The phone number at the billing address.
* **province**: The name of the billing address region, such as province, state, or prefecture.
* **province\_code**: The alphanumeric abbreviation of the region for the billing address.
* **zip**: The postal code of the billing address, such as zip, postcode, or Eircode.

***

note

->[note2](https://shopify.dev/docs/api/admin-graphql/latest/objects/DraftOrder#field-DraftOrder.fields.note2)

The text of an optional note that a merchant can attach to the draft order.

***

note\_attributes

->[customAttributes](https://shopify.dev/docs/api/admin-graphql/latest/objects/DraftOrder#field-DraftOrder.fields.customAttributes)

The extra information that's added to the order. The information appears in the**Additional details** section of an order details page. Each array entry must contain a hash with `name` and `value` keys.

***

email

->[email](https://shopify.dev/docs/api/admin-graphql/latest/objects/DraftOrder#field-DraftOrder.fields.email)

The customer's email address.

***

currency

**read-only**

->[currencyCode](https://shopify.dev/docs/api/admin-graphql/latest/objects/DraftOrder#field-DraftOrder.fields.currencyCode)

The three letter code ([ISO 4217](https://en.wikipedia.org/wiki/ISO_4217) format) for the currency used for the payment.

***

invoice\_sent\_at

**read-only**

->[invoiceSentAt](https://shopify.dev/docs/api/admin-graphql/latest/objects/DraftOrder#field-DraftOrder.fields.invoiceSentAt)

The date and time ([ISO 8601](https://en.wikipedia.org/wiki/ISO_8601) format) when the invoice was emailed to the customer.

***

invoice\_url

**read-only**

->[invoiceUrl](https://shopify.dev/docs/api/admin-graphql/latest/objects/DraftOrder#field-DraftOrder.fields.invoiceUrl)

The URL for the invoice.

***

{}

## The DraftOrder resource

```json
{
  "id": 450789469,
  "order_id": {
    "id": 456789101
  },
  "name": "#1001",
  "customer": {
    "id": 207119551,
    "email": "bob.norman@mail.example.com",
    "accepts_marketing": false,
    "created_at": "2012-03-13T16:09:55-04:00",
    "updated_at": "2012-03-13T16:09:55-04:00",
    "first_name": "Bob",
    "last_name": "Norman",
    "orders_count": "1",
    "state": "disabled",
    "total_spent": "0.00",
    "last_order_id": 450789469,
    "note": null,
    "verified_email": true,
    "multipass_identifier": null,
    "tax_exempt": false,
    "tax_exemptions": {},
    "phone": "+13125551212",
    "tags": "loyal",
    "last_order_name": "#1001",
    "currency": "USD",
    "addresses": {},
    "admin_graphql_api_id": "gid://shopify/Customer/207119551",
    "default_address": {}
  },
  "shipping_address": {
    "address1": "123 Amoebobacterieae St",
    "address2": "",
    "city": "Ottawa",
    "company": null,
    "country": "Canada",
    "first_name": "Bob",
    "last_name": "Bobsen",
    "latitude": "45.41634",
    "longitude": "-75.6868",
    "phone": "555-625-1199",
    "province": "Ontario",
    "zip": "K2P0V6",
    "name": "Bob Bobsen",
    "country_code": "CA",
    "province_code": "ON"
  },
  "billing_address": {
    "address1": "123 Amoebobacterieae St",
    "address2": "",
    "city": "Ottawa",
    "company": null,
    "country": "US",
    "first_name": null,
    "id": 207119551,
    "last_name": null,
    "phone": "(555)555-5555",
    "province": "KY",
    "zip": "40202",
    "name": null,
    "province_code": null,
    "country_code": null,
    "default": true
  },
  "note": null,
  "note_attributes": [
    {
      "name": "custom name",
      "value": "custom value"
    }
  ],
  "email": "bob.norman@example.com",
  "currency": "USD",
  "invoice_sent_at": "2008-01-10T11:00:00-05:00",
  "invoice_url": "https://www.example.com/14376108/checkouts/91a9b3f92d7d42e57268eff5ebd570df",
  "line_items": {
    "custom": false,
    "fulfillable_quantity": 1,
    "fulfillment_service": "amazon",
    "grams": 500,
    "id": 669751112,
    "price": "199.99",
    "product_id": 7513594,
    "quantity": 1,
    "requires_shipping": true,
    "sku": "IPOD-342-N",
    "title": "IPod Nano",
    "variant_id": 4264112,
    "variant_title": "Pink",
    "vendor": "Apple",
    "name": "IPod Nano - Pink",
    "gift_card": false,
    "properties": [
      {
        "name": "custom engraving",
        "value": "Happy Birthday Mom!"
      }
    ],
    "taxable": true,
    "tax_lines": [
      {
        "title": "title of tax line",
        "rate": "10",
        "price": "18"
      }
    ],
    "applied_discount": {
      "title": "title of the discount",
      "description": "Description of discount!",
      "value": "10",
      "value_type": "percentage",
      "amount": "19.99"
    }
  },
  "payment_terms": {
    "amount": 70,
    "currency": "CAD",
    "payment_terms_name": "NET_30",
    "payment_terms_type": "NET",
    "due_in_days": 30,
    "payment_schedules": [
      {
        "amount": 70,
        "currency": "CAD",
        "issued_at": "2020-07-29T13:02:43-04:00",
        "due_at": "2020-08-29T13:02:43-04:00",
        "completed_at": "null",
        "expected_payment_method": "shopify_payments"
      }
    ]
  },
  "shipping_line": {
    "handle": "shopify-Standard%20Shipping-8.00",
    "price": 0,
    "title": "Free Shipping"
  },
  "source_name": "instagram",
  "tags": "tagsational",
  "tax_exempt": false,
  "tax_lines": [
    {
      "price": 11.94,
      "rate": 0.06,
      "title": "State Tax"
    }
  ],
  "applied_discount": {
    "title": "Title of the discount",
    "description": "Description",
    "value": "10",
    "value_type": "fixed_amount",
    "amount": "10"
  },
  "taxes_included": false,
  "total_tax": "11.94",
  "subtotal_price": "398.00",
  "total_price": "409.94",
  "completed_at": "2012-08-24T14:02:15-04:00",
  "created_at": "2008-01-10T11:00:00-05:00",
  "updated_at": "2012-08-24T14:02:15-04:00",
  "status": "authorized"
}
```

***

## postCreate a new Draft​Order

[draftOrderCreate](https://shopify.dev/docs/api/admin-graphql/latest/mutations/draftOrderCreate)

Creates a draft order.

Using the `DraftOrder` resource you can create orders in draft state using product variant line items, or custom line items. To create a product variant draft order, provide the `variant_id`, `quantity` and `discount` properties. To create a custom line item, provide the `title`, `price`, `taxable`, and `quantity` properties.

**Note:**

If you are using this endpoint with a Partner development store or a trial store, then you can only create five draft orders per minute.

### Polling

When you create and update draft orders some calculations are done asynchronously, such as calculating shipping and taxes. There might be times when a draft order is created but these calculations haven't completed. In these cases, you need to poll the draft order until the calculations are finished. When a draft order requires polling, a `202 accepted` response code is returned along with `location` and `retry-after` response headers. The `location` header refers to the URL to be polled, and `retry-after` denotes the interval (in seconds) at which polling requests should be sent. When the draft order is ready, a `200 OK` response code will be returned.

### About custom shipping lines

You can use the DraftOrder resource to send orders with custom shipping lines. A custom shipping line includes a `title` and `price` with `handle` set to `Nil`. A shipping line with a carrier provided shipping rate (currently set via the Shopify admin) includes the shipping rate handle.

### Applying discounts

A draft order and its line items can have one discount each. Calculations for discounts are based on the setting of the `value_type` property, which can be set to either `fixed_amount` or `percentage`. For example, you can apply a fixed amount discount to a draft order to reduce the price by the specified `value` property. When you use a percentage discount, the discount `amount` property is the price multiplied by the `value` property. For line item discounts, the `value` property is applied per individual unit of the item, based on the line item's quantity.

**Calculating line item discount amounts**

For `fixed_amount` discounts, the total `amount` corresponds to the line item quantity times the value of the discount. For percentage discounts, the total `amount` corresponds to the following:

`amount = floor(price * quantity * value) / 100`, where `floor()` is the usual round down function.

For non-fractional currencies, this formula needs to use `round()` instead of `floor()`, and the division by 100 takes place inside the rounding, resulting in a non-fractional value. Otherwise, an error is returned.

`amount = round(price * quantity * value / 100)`

**Line item examples**

*Fixed amount discount*

For a $19.99 line item with quantity of 2 and with $5 dollars off, discount amount corresponds to $10 ($5 \* 2):

`applied_discount: { "value_type": "fixed_amount", "value": 5, "amount": 10 }`

*Percentage discount*

For a $19.99 line item with quantity of 2 and with 15% off, discount amount corresponds to $5.99 (floor ($19.99 \* 2 \* 15) / 100):

`applied_discount: { "value_type": "percentage", "value": 15, "amount": 5.99 }`

### Loading and removing customers

You can load a customer to a draft order by sending the `customer_id` as part of the draft order resource. We recommend removing a customer from a draft order by making a POST request with the `Customer` resource set to `null`, without specifying an email, shipping address, or billing address. A customer can also be removed by setting `customer`, `email`, `shipping_address`, and `billing_address` to `null`.

### Parameters

***

api\_version

**string**

**required**

***

customer\_id

Used to load the customer. When a customer is loaded, the customer’s email address is also associated.

***

use\_customer\_default\_address

**boolean**

**default false**

An optional boolean that you can send as part of a draft order resource to load customer shipping information. Valid values: true or false.

***

### Examples

### Create a draft order with a discount

### Request body

draft\_​order​[](https://shopify.dev/apps/store/data-protection/protected-customer-data)

**Draft\_order resource**

draft\_​order.line\_​items:​\[{"title":"Custom Tee",​"price":"20.00",​"quantity":2}]

->[lineItems](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/DraftOrderInput#fields-lineItems)

The product variant line item or custom line item associated to the draft order. Each draft order must include at least one `line_item`. Note that Draft orders don't currently support subscriptions. Each `line_item` resource has the following properties:

* **custom**: *Read only field* Whether this is a custom line item or a product variant line item. If set to `true` indicates a custom line item. If set to `false` indicates a product variant line item.
* **id**: The ID of the line item.
* **variant\_id**: The ID of the product variant corresponding to the line item. Required for a product variant line item. Set to `null` for a custom line item.
* **product\_id**: The ID of the product corresponding to the line item’s product variant.
* **name**: The name of the product.
* **variant\_title**: The title of the product variant. Defaults to `Custom` for custom line items created via the API.
* **vendor**: The vendor.
* **quantity**: The number of products that were purchased.
* **gift\_card**: Indicates if the product is a gift card. Valid values: `true` or `false`.
* **fulfillment\_service**: The service provider responsible for fulfillment. Valid values are either `manual` or the name of the provider, for example amazon, shipwire. Defaults to `manual` for custom line items.
* **properties**: An array of custom information for an item that has been added to the draft order, often used to provide [product customization options](https://shopify.dev/api/liquid/objects/line_item#line_item-properties). Copied to created order when draft order is completed.
* **applied\_discount**: The discount applied to the line item. For more information, see the `applied_discount` property.
* **tax\_lines**: *Read only field* The calculated rate and amount of taxes for the line item.
* * **price**: The amount of tax to be charged.
  * **rate**: The rate of tax to be applied.
  * **title**: The name of the tax.
  **title**: The title of the product or variant. Applicable only to custom line items. *Required field*.
* **price**: The price of the item before discounts have been applied. Applicable only to custom line items. *Required field*.
* **grams**: The weight of the item in grams. Applicable only to custom line items. If not specified, defaults to 0.
* **requires\_shipping**: Whether the fulfillment requires shipping. Applicable only to custom line items. Valid values: `true` or `false.`
* **sku**: A unique identifier for the item in the fulfillment. Applicable only to custom line items.
* **taxable**: Whether the product is taxable. Applicable only to custom line items.

draft\_​order.applied\_​discount:​{"description":"Custom discount",​"value\_type":"fixed\_amount",​"value":"10.0",​"amount":"10.00",​"title":"Custom"}

->[appliedDiscount](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/DraftOrderInput#fields-appliedDiscount)

The discount applied to the line item or the draft order resource. Each draft order resource can have one `applied_discount` resource and each draft order line item can have its own `applied_discount`. The `applied_discount` resource has the following properties:

* **title**: Title of the discount.
* **description**: Reason for the discount.
* **value**: The value of the discount. If the type of discount is `fixed_amount`, then it corresponds to a fixed dollar amount. If the type is `percentage`, then it corresponds to percentage.
* **value\_type**: The type of discount. Valid values: `percentage`, `fixed_amount`.
* **amount**: The applied amount of the discount, based on the setting of `value_type`. For more information, see [*Applying discounts*](#applying-discounts).

draft\_​order.customer:​{"id":207119551}

The customer resource, which contains information about the customer. Learn more about [loading and removing customers](#loading-and-removing-customers). For more information about the `customer` resource, see the [Customer](https://shopify.dev/api/admin-rest/current/resources/customer) documentation.

### Create a draft order with a percent discount on a line item

### Request body

draft\_​order​[](https://shopify.dev/apps/store/data-protection/protected-customer-data)

**Draft\_order resource**

draft\_​order.line\_​items:​\[{"title":"Custom Tee",​"price":"20.00",​"quantity":1,​"applied\_discount":{"description":"Custom discount",​"value\_type":"percentage",​"value":"10.0",​"amount":"2.0",​"title":"Custom"}}]

->[lineItems](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/DraftOrderInput#fields-lineItems)

The product variant line item or custom line item associated to the draft order. Each draft order must include at least one `line_item`. Note that Draft orders don't currently support subscriptions. Each `line_item` resource has the following properties:

* **custom**: *Read only field* Whether this is a custom line item or a product variant line item. If set to `true` indicates a custom line item. If set to `false` indicates a product variant line item.
* **id**: The ID of the line item.
* **variant\_id**: The ID of the product variant corresponding to the line item. Required for a product variant line item. Set to `null` for a custom line item.
* **product\_id**: The ID of the product corresponding to the line item’s product variant.
* **name**: The name of the product.
* **variant\_title**: The title of the product variant. Defaults to `Custom` for custom line items created via the API.
* **vendor**: The vendor.
* **quantity**: The number of products that were purchased.
* **gift\_card**: Indicates if the product is a gift card. Valid values: `true` or `false`.
* **fulfillment\_service**: The service provider responsible for fulfillment. Valid values are either `manual` or the name of the provider, for example amazon, shipwire. Defaults to `manual` for custom line items.
* **properties**: An array of custom information for an item that has been added to the draft order, often used to provide [product customization options](https://shopify.dev/api/liquid/objects/line_item#line_item-properties). Copied to created order when draft order is completed.
* **applied\_discount**: The discount applied to the line item. For more information, see the `applied_discount` property.
* **tax\_lines**: *Read only field* The calculated rate and amount of taxes for the line item.
* * **price**: The amount of tax to be charged.
  * **rate**: The rate of tax to be applied.
  * **title**: The name of the tax.
  **title**: The title of the product or variant. Applicable only to custom line items. *Required field*.
* **price**: The price of the item before discounts have been applied. Applicable only to custom line items. *Required field*.
* **grams**: The weight of the item in grams. Applicable only to custom line items. If not specified, defaults to 0.
* **requires\_shipping**: Whether the fulfillment requires shipping. Applicable only to custom line items. Valid values: `true` or `false.`
* **sku**: A unique identifier for the item in the fulfillment. Applicable only to custom line items.
* **taxable**: Whether the product is taxable. Applicable only to custom line items.

### Create custom draft order

### Request body

draft\_​order​[](https://shopify.dev/apps/store/data-protection/protected-customer-data)

**Draft\_order resource**

draft\_​order.line\_​items:​\[{"title":"Custom Tee",​"price":"20.00",​"quantity":2}]

->[lineItems](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/DraftOrderInput#fields-lineItems)

The product variant line item or custom line item associated to the draft order. Each draft order must include at least one `line_item`. Note that Draft orders don't currently support subscriptions. Each `line_item` resource has the following properties:

* **custom**: *Read only field* Whether this is a custom line item or a product variant line item. If set to `true` indicates a custom line item. If set to `false` indicates a product variant line item.
* **id**: The ID of the line item.
* **variant\_id**: The ID of the product variant corresponding to the line item. Required for a product variant line item. Set to `null` for a custom line item.
* **product\_id**: The ID of the product corresponding to the line item’s product variant.
* **name**: The name of the product.
* **variant\_title**: The title of the product variant. Defaults to `Custom` for custom line items created via the API.
* **vendor**: The vendor.
* **quantity**: The number of products that were purchased.
* **gift\_card**: Indicates if the product is a gift card. Valid values: `true` or `false`.
* **fulfillment\_service**: The service provider responsible for fulfillment. Valid values are either `manual` or the name of the provider, for example amazon, shipwire. Defaults to `manual` for custom line items.
* **properties**: An array of custom information for an item that has been added to the draft order, often used to provide [product customization options](https://shopify.dev/api/liquid/objects/line_item#line_item-properties). Copied to created order when draft order is completed.
* **applied\_discount**: The discount applied to the line item. For more information, see the `applied_discount` property.
* **tax\_lines**: *Read only field* The calculated rate and amount of taxes for the line item.
* * **price**: The amount of tax to be charged.
  * **rate**: The rate of tax to be applied.
  * **title**: The name of the tax.
  **title**: The title of the product or variant. Applicable only to custom line items. *Required field*.
* **price**: The price of the item before discounts have been applied. Applicable only to custom line items. *Required field*.
* **grams**: The weight of the item in grams. Applicable only to custom line items. If not specified, defaults to 0.
* **requires\_shipping**: Whether the fulfillment requires shipping. Applicable only to custom line items. Valid values: `true` or `false.`
* **sku**: A unique identifier for the item in the fulfillment. Applicable only to custom line items.
* **taxable**: Whether the product is taxable. Applicable only to custom line items.

draft\_​order.customer:​{"id":207119551}

The customer resource, which contains information about the customer. Learn more about [loading and removing customers](#loading-and-removing-customers). For more information about the `customer` resource, see the [Customer](https://shopify.dev/api/admin-rest/current/resources/customer) documentation.

### Create draft order with custom billing address

### Request body

draft\_​order​[](https://shopify.dev/apps/store/data-protection/protected-customer-data)

**Draft\_order resource**

draft\_​order.line\_​items:​\[{"variant\_id":447654529,​"quantity":1}]

->[lineItems](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/DraftOrderInput#fields-lineItems)

The product variant line item or custom line item associated to the draft order. Each draft order must include at least one `line_item`. Note that Draft orders don't currently support subscriptions. Each `line_item` resource has the following properties:

* **custom**: *Read only field* Whether this is a custom line item or a product variant line item. If set to `true` indicates a custom line item. If set to `false` indicates a product variant line item.
* **id**: The ID of the line item.
* **variant\_id**: The ID of the product variant corresponding to the line item. Required for a product variant line item. Set to `null` for a custom line item.
* **product\_id**: The ID of the product corresponding to the line item’s product variant.
* **name**: The name of the product.
* **variant\_title**: The title of the product variant. Defaults to `Custom` for custom line items created via the API.
* **vendor**: The vendor.
* **quantity**: The number of products that were purchased.
* **gift\_card**: Indicates if the product is a gift card. Valid values: `true` or `false`.
* **fulfillment\_service**: The service provider responsible for fulfillment. Valid values are either `manual` or the name of the provider, for example amazon, shipwire. Defaults to `manual` for custom line items.
* **properties**: An array of custom information for an item that has been added to the draft order, often used to provide [product customization options](https://shopify.dev/api/liquid/objects/line_item#line_item-properties). Copied to created order when draft order is completed.
* **applied\_discount**: The discount applied to the line item. For more information, see the `applied_discount` property.
* **tax\_lines**: *Read only field* The calculated rate and amount of taxes for the line item.
* * **price**: The amount of tax to be charged.
  * **rate**: The rate of tax to be applied.
  * **title**: The name of the tax.
  **title**: The title of the product or variant. Applicable only to custom line items. *Required field*.
* **price**: The price of the item before discounts have been applied. Applicable only to custom line items. *Required field*.
* **grams**: The weight of the item in grams. Applicable only to custom line items. If not specified, defaults to 0.
* **requires\_shipping**: Whether the fulfillment requires shipping. Applicable only to custom line items. Valid values: `true` or `false.`
* **sku**: A unique identifier for the item in the fulfillment. Applicable only to custom line items.
* **taxable**: Whether the product is taxable. Applicable only to custom line items.

draft\_​order.billing\_​address:​{"first\_name":"Bob",​"last\_name":"Norman",​"address1":"123 Main St",​"city":"Anytown",​"province":"ON",​"country":"Canada",​"zip":"A1B2C3",​"phone":"555-555-5555"}

->[billingAddress](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/DraftOrderInput#fields-billingAddress)

The mailing address associated with the payment method. This address is an optional field that won't be available on orders that do not require a payment method. The `billing_address` resource has the following properties:

* **address1**: The street address of the billing address.
* **address2**: An optional additional field for the street address of the billing address.
* **city**: The city of the billing address.
* **company**: The company of the person associated with the billing address.
* **country**: The name of the country of the billing address.
* **country\_code**: The two-letter code ([ISO 3166-1 alpha-2 two-letter country code](https://en.wikipedia.org/wiki/ISO_3166-1_alpha-2)) for the country of the billing address.
* **first\_name**: The first name of the person associated with the payment method.
* **last\_name**: The last name of the person associated with the payment method.
* **latitude**: The latitude of the billing address.
* **longitude**: The longitude of the billing address.
* **name**: The full name of the person associated with the payment method.
* **phone**: The phone number at the billing address.
* **province**: The name of the billing address region, such as province, state, or prefecture.
* **province\_code**: The alphanumeric abbreviation of the region for the billing address.
* **zip**: The postal code of the billing address, such as zip, postcode, or Eircode.

### Create draft order with custom shipping address

### Request body

draft\_​order​[](https://shopify.dev/apps/store/data-protection/protected-customer-data)

**Draft\_order resource**

draft\_​order.line\_​items:​\[{"variant\_id":447654529,​"quantity":1}]

->[lineItems](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/DraftOrderInput#fields-lineItems)

The product variant line item or custom line item associated to the draft order. Each draft order must include at least one `line_item`. Note that Draft orders don't currently support subscriptions. Each `line_item` resource has the following properties:

* **custom**: *Read only field* Whether this is a custom line item or a product variant line item. If set to `true` indicates a custom line item. If set to `false` indicates a product variant line item.
* **id**: The ID of the line item.
* **variant\_id**: The ID of the product variant corresponding to the line item. Required for a product variant line item. Set to `null` for a custom line item.
* **product\_id**: The ID of the product corresponding to the line item’s product variant.
* **name**: The name of the product.
* **variant\_title**: The title of the product variant. Defaults to `Custom` for custom line items created via the API.
* **vendor**: The vendor.
* **quantity**: The number of products that were purchased.
* **gift\_card**: Indicates if the product is a gift card. Valid values: `true` or `false`.
* **fulfillment\_service**: The service provider responsible for fulfillment. Valid values are either `manual` or the name of the provider, for example amazon, shipwire. Defaults to `manual` for custom line items.
* **properties**: An array of custom information for an item that has been added to the draft order, often used to provide [product customization options](https://shopify.dev/api/liquid/objects/line_item#line_item-properties). Copied to created order when draft order is completed.
* **applied\_discount**: The discount applied to the line item. For more information, see the `applied_discount` property.
* **tax\_lines**: *Read only field* The calculated rate and amount of taxes for the line item.
* * **price**: The amount of tax to be charged.
  * **rate**: The rate of tax to be applied.
  * **title**: The name of the tax.
  **title**: The title of the product or variant. Applicable only to custom line items. *Required field*.
* **price**: The price of the item before discounts have been applied. Applicable only to custom line items. *Required field*.
* **grams**: The weight of the item in grams. Applicable only to custom line items. If not specified, defaults to 0.
* **requires\_shipping**: Whether the fulfillment requires shipping. Applicable only to custom line items. Valid values: `true` or `false.`
* **sku**: A unique identifier for the item in the fulfillment. Applicable only to custom line items.
* **taxable**: Whether the product is taxable. Applicable only to custom line items.

draft\_​order.shipping\_​address:​{"first\_name":"Bob",​"last\_name":"Norman",​"address1":"123 Main St",​"city":"Anytown",​"province":"ON",​"country":"Canada",​"zip":"A1B2C3",​"phone":"555-555-5555"}

->[shippingAddress](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/DraftOrderInput#fields-shippingAddress)

The address to ship the order to. The `shipping_address` is optional and will not be available on orders that don't require shipping. The `shipping_address` resource has the following properties:

* **address1**: The street address of the shipping address.
* **address2**: An optional additional field for the street address of the shipping address.
* **city**: The city of the shipping address.
* **company**: The company of the person associated with the shipping address.
* **country**: The name of the country of the shipping address.
* **country\_code**: The two-letter code for the country of the shipping address.
* **first\_name**: The first name of the person associated with the payment method.
* **last\_name**: The last name of the person associated with the payment method.
* **latitude**: The latitude of the shipping address.
* **longitude**: The longitude of the shipping address.
* **name**: The full name of the person associated with the payment method.
* **phone**: The phone number at the shipping address.
* **province**: The name of the state or province of the shipping address.
* **province\_code**: The alphanumeric abbreviation of the state or province of the shipping address.
* **zip**: The zip or postal code of the shipping address.

### Create a draft order with a discounted line item

### Request body

draft\_​order​[](https://shopify.dev/apps/store/data-protection/protected-customer-data)

**Draft\_order resource**

draft\_​order.line\_​items:​\[{"title":"Custom Tee",​"price":"20.00",​"quantity":1,​"applied\_discount":{"description":"Custom discount",​"value\_type":"fixed\_amount",​"value":"10.0",​"amount":"10.0",​"title":"Custom"}}]

->[lineItems](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/DraftOrderInput#fields-lineItems)

The product variant line item or custom line item associated to the draft order. Each draft order must include at least one `line_item`. Note that Draft orders don't currently support subscriptions. Each `line_item` resource has the following properties:

* **custom**: *Read only field* Whether this is a custom line item or a product variant line item. If set to `true` indicates a custom line item. If set to `false` indicates a product variant line item.
* **id**: The ID of the line item.
* **variant\_id**: The ID of the product variant corresponding to the line item. Required for a product variant line item. Set to `null` for a custom line item.
* **product\_id**: The ID of the product corresponding to the line item’s product variant.
* **name**: The name of the product.
* **variant\_title**: The title of the product variant. Defaults to `Custom` for custom line items created via the API.
* **vendor**: The vendor.
* **quantity**: The number of products that were purchased.
* **gift\_card**: Indicates if the product is a gift card. Valid values: `true` or `false`.
* **fulfillment\_service**: The service provider responsible for fulfillment. Valid values are either `manual` or the name of the provider, for example amazon, shipwire. Defaults to `manual` for custom line items.
* **properties**: An array of custom information for an item that has been added to the draft order, often used to provide [product customization options](https://shopify.dev/api/liquid/objects/line_item#line_item-properties). Copied to created order when draft order is completed.
* **applied\_discount**: The discount applied to the line item. For more information, see the `applied_discount` property.
* **tax\_lines**: *Read only field* The calculated rate and amount of taxes for the line item.
* * **price**: The amount of tax to be charged.
  * **rate**: The rate of tax to be applied.
  * **title**: The name of the tax.
  **title**: The title of the product or variant. Applicable only to custom line items. *Required field*.
* **price**: The price of the item before discounts have been applied. Applicable only to custom line items. *Required field*.
* **grams**: The weight of the item in grams. Applicable only to custom line items. If not specified, defaults to 0.
* **requires\_shipping**: Whether the fulfillment requires shipping. Applicable only to custom line items. Valid values: `true` or `false.`
* **sku**: A unique identifier for the item in the fulfillment. Applicable only to custom line items.
* **taxable**: Whether the product is taxable. Applicable only to custom line items.

### Create a simple draft order with only a product variant ID.

### Request body

draft\_​order​[](https://shopify.dev/apps/store/data-protection/protected-customer-data)

**Draft\_order resource**

draft\_​order.line\_​items:​\[{"variant\_id":447654529,​"quantity":1}]

->[lineItems](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/DraftOrderInput#fields-lineItems)

The product variant line item or custom line item associated to the draft order. Each draft order must include at least one `line_item`. Note that Draft orders don't currently support subscriptions. Each `line_item` resource has the following properties:

* **custom**: *Read only field* Whether this is a custom line item or a product variant line item. If set to `true` indicates a custom line item. If set to `false` indicates a product variant line item.
* **id**: The ID of the line item.
* **variant\_id**: The ID of the product variant corresponding to the line item. Required for a product variant line item. Set to `null` for a custom line item.
* **product\_id**: The ID of the product corresponding to the line item’s product variant.
* **name**: The name of the product.
* **variant\_title**: The title of the product variant. Defaults to `Custom` for custom line items created via the API.
* **vendor**: The vendor.
* **quantity**: The number of products that were purchased.
* **gift\_card**: Indicates if the product is a gift card. Valid values: `true` or `false`.
* **fulfillment\_service**: The service provider responsible for fulfillment. Valid values are either `manual` or the name of the provider, for example amazon, shipwire. Defaults to `manual` for custom line items.
* **properties**: An array of custom information for an item that has been added to the draft order, often used to provide [product customization options](https://shopify.dev/api/liquid/objects/line_item#line_item-properties). Copied to created order when draft order is completed.
* **applied\_discount**: The discount applied to the line item. For more information, see the `applied_discount` property.
* **tax\_lines**: *Read only field* The calculated rate and amount of taxes for the line item.
* * **price**: The amount of tax to be charged.
  * **rate**: The rate of tax to be applied.
  * **title**: The name of the tax.
  **title**: The title of the product or variant. Applicable only to custom line items. *Required field*.
* **price**: The price of the item before discounts have been applied. Applicable only to custom line items. *Required field*.
* **grams**: The weight of the item in grams. Applicable only to custom line items. If not specified, defaults to 0.
* **requires\_shipping**: Whether the fulfillment requires shipping. Applicable only to custom line items. Valid values: `true` or `false.`
* **sku**: A unique identifier for the item in the fulfillment. Applicable only to custom line items.
* **taxable**: Whether the product is taxable. Applicable only to custom line items.

post

## /admin/api/2026-07/draft\_​orders.​json

```bash
curl -d '{"draft_order":{"line_items":[{"title":"Custom Tee","price":"20.00","quantity":2}],"applied_discount":{"description":"Custom discount","value_type":"fixed_amount","value":"10.0","amount":"10.00","title":"Custom"},"customer":{"id":207119551},"use_customer_default_address":true}}' \
-X POST "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders.json" \
-H "X-Shopify-Access-Token: {access_token}" \
-H "Content-Type: application/json"
```

{}

## Response

JSON

```json
HTTP/1.1 201 Created
{
  "draft_order": {
    "id": 1069920533,
    "note": null,
    "email": "bob.norman@mail.example.com",
    "taxes_included": false,
    "currency": "USD",
    "invoice_sent_at": null,
    "created_at": "2026-07-02T11:07:49-04:00",
    "updated_at": "2026-07-02T11:07:49-04:00",
    "tax_exempt": false,
    "completed_at": null,
    "name": "#D5",
    "allow_discount_codes_in_checkout?": false,
    "b2b?": false,
    "status": "open",
    "line_items": [
      {
        "id": 1066630439,
        "variant_id": null,
        "product_id": null,
        "title": "Custom Tee",
        "variant_title": null,
        "sku": null,
        "vendor": null,
        "quantity": 2,
        "requires_shipping": false,
        "taxable": true,
        "gift_card": false,
        "fulfillment_service": "manual",
        "grams": 0,
        "tax_lines": [
          {
            "rate": 0.06,
            "title": "Tax",
            "price": "1.80"
          }
        ],
        "applied_discount": null,
        "name": "Custom Tee",
        "properties": [],
        "custom": true,
        "price": "20.00",
        "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/1066630439"
      }
    ],
    "api_client_id": 755357713,
    "shipping_address": {
      "first_name": null,
      "address1": "Chestnut Street 92",
      "phone": "555-625-1199",
      "city": "Louisville",
      "zip": "40202",
      "province": "Kentucky",
      "country": "United States",
      "last_name": null,
      "address2": "",
      "company": null,
      "latitude": null,
      "longitude": null,
      "name": "",
      "country_code": "US",
      "province_code": "KY"
    },
    "billing_address": {
      "first_name": null,
      "address1": "Chestnut Street 92",
      "phone": "555-625-1199",
      "city": "Louisville",
      "zip": "40202",
      "province": "Kentucky",
      "country": "United States",
      "last_name": null,
      "address2": "",
      "company": null,
      "latitude": null,
      "longitude": null,
      "name": "",
      "country_code": "US",
      "province_code": "KY"
    },
    "invoice_url": "https://jsmith.myshopify.com/548380009/invoices/af822475caf7bacac67cd6d06683a852",
    "created_on_api_version_handle": "unstable",
    "applied_discount": {
      "description": "Custom discount",
      "value": "10.0",
      "title": "Custom",
      "amount": "10.00",
      "value_type": "fixed_amount"
    },
    "order_id": null,
    "shipping_line": null,
    "tax_lines": [
      {
        "rate": 0.06,
        "title": "Tax",
        "price": "1.80"
      }
    ],
    "tags": "",
    "note_attributes": [],
    "total_price": "31.80",
    "subtotal_price": "30.00",
    "total_tax": "1.80",
    "payment_terms": null,
    "presentment_currency": "USD",
    "total_line_items_price_set": {
      "shop_money": {
        "amount": "40.00",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "40.00",
        "currency_code": "USD"
      }
    },
    "total_price_set": {
      "shop_money": {
        "amount": "31.80",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "31.80",
        "currency_code": "USD"
      }
    },
    "subtotal_price_set": {
      "shop_money": {
        "amount": "30.00",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "30.00",
        "currency_code": "USD"
      }
    },
    "total_tax_set": {
      "shop_money": {
        "amount": "1.80",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "1.80",
        "currency_code": "USD"
      }
    },
    "total_discounts_set": {
      "shop_money": {
        "amount": "10.00",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "10.00",
        "currency_code": "USD"
      }
    },
    "total_shipping_price_set": {
      "shop_money": {
        "amount": "0.00",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "0.00",
        "currency_code": "USD"
      }
    },
    "total_additional_fees_set": null,
    "total_duties_set": null,
    "amount_due_now_set": {
      "shop_money": {
        "amount": "31.80",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "31.80",
        "currency_code": "USD"
      }
    },
    "amount_due_later_set": {
      "shop_money": {
        "amount": "0.00",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "0.00",
        "currency_code": "USD"
      }
    },
    "admin_graphql_api_id": "gid://shopify/DraftOrder/1069920533",
    "customer": {
      "id": 207119551,
      "created_at": "2026-07-02T10:36:00-04:00",
      "updated_at": "2026-07-02T10:36:00-04:00",
      "first_name": "Bob",
      "last_name": "Norman",
      "orders_count": 1,
      "state": "disabled",
      "total_spent": "199.65",
      "last_order_id": 450789469,
      "note": null,
      "verified_email": true,
      "multipass_identifier": null,
      "tax_exempt": false,
      "tags": "Léon, Noël",
      "last_order_name": "#1001",
      "email": "bob.norman@mail.example.com",
      "phone": "+16136120707",
      "currency": "USD",
      "tax_exemptions": [],
      "email_marketing_consent": {
        "state": "not_subscribed",
        "opt_in_level": null,
        "consent_updated_at": null
      },
      "sms_marketing_consent": {
        "state": "not_subscribed",
        "opt_in_level": null,
        "consent_updated_at": null,
        "consent_collected_from": null
      },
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
}
```

### examples

* #### \<span id="create-a-draft-order-with-a-discount">Create a draft order with a discount\</span>

  #####

  ```curl
  curl -d '{"draft_order":{"line_items":[{"title":"Custom Tee","price":"20.00","quantity":2}],"applied_discount":{"description":"Custom discount","value_type":"fixed_amount","value":"10.0","amount":"10.00","title":"Custom"},"customer":{"id":207119551},"use_customer_default_address":true}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

  #### response

  ```json
  HTTP/1.1 201 Created{"draft_order":{"id":1069920533,"note":null,"email":"bob.norman@mail.example.com","taxes_included":false,"currency":"USD","invoice_sent_at":null,"created_at":"2026-07-02T11:07:49-04:00","updated_at":"2026-07-02T11:07:49-04:00","tax_exempt":false,"completed_at":null,"name":"#D5","allow_discount_codes_in_checkout?":false,"b2b?":false,"status":"open","line_items":[{"id":1066630439,"variant_id":null,"product_id":null,"title":"Custom Tee","variant_title":null,"sku":null,"vendor":null,"quantity":2,"requires_shipping":false,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":0,"tax_lines":[{"rate":0.06,"title":"Tax","price":"1.80"}],"applied_discount":null,"name":"Custom Tee","properties":[],"custom":true,"price":"20.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/1066630439"}],"api_client_id":755357713,"shipping_address":{"first_name":null,"address1":"Chestnut Street 92","phone":"555-625-1199","city":"Louisville","zip":"40202","province":"Kentucky","country":"United States","last_name":null,"address2":"","company":null,"latitude":null,"longitude":null,"name":"","country_code":"US","province_code":"KY"},"billing_address":{"first_name":null,"address1":"Chestnut Street 92","phone":"555-625-1199","city":"Louisville","zip":"40202","province":"Kentucky","country":"United States","last_name":null,"address2":"","company":null,"latitude":null,"longitude":null,"name":"","country_code":"US","province_code":"KY"},"invoice_url":"https://jsmith.myshopify.com/548380009/invoices/af822475caf7bacac67cd6d06683a852","created_on_api_version_handle":"unstable","applied_discount":{"description":"Custom discount","value":"10.0","title":"Custom","amount":"10.00","value_type":"fixed_amount"},"order_id":null,"shipping_line":null,"tax_lines":[{"rate":0.06,"title":"Tax","price":"1.80"}],"tags":"","note_attributes":[],"total_price":"31.80","subtotal_price":"30.00","total_tax":"1.80","payment_terms":null,"presentment_currency":"USD","total_line_items_price_set":{"shop_money":{"amount":"40.00","currency_code":"USD"},"presentment_money":{"amount":"40.00","currency_code":"USD"}},"total_price_set":{"shop_money":{"amount":"31.80","currency_code":"USD"},"presentment_money":{"amount":"31.80","currency_code":"USD"}},"subtotal_price_set":{"shop_money":{"amount":"30.00","currency_code":"USD"},"presentment_money":{"amount":"30.00","currency_code":"USD"}},"total_tax_set":{"shop_money":{"amount":"1.80","currency_code":"USD"},"presentment_money":{"amount":"1.80","currency_code":"USD"}},"total_discounts_set":{"shop_money":{"amount":"10.00","currency_code":"USD"},"presentment_money":{"amount":"10.00","currency_code":"USD"}},"total_shipping_price_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"total_additional_fees_set":null,"total_duties_set":null,"amount_due_now_set":{"shop_money":{"amount":"31.80","currency_code":"USD"},"presentment_money":{"amount":"31.80","currency_code":"USD"}},"amount_due_later_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"admin_graphql_api_id":"gid://shopify/DraftOrder/1069920533","customer":{"id":207119551,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","first_name":"Bob","last_name":"Norman","orders_count":1,"state":"disabled","total_spent":"199.65","last_order_id":450789469,"note":null,"verified_email":true,"multipass_identifier":null,"tax_exempt":false,"tags":"Léon, Noël","last_order_name":"#1001","email":"bob.norman@mail.example.com","phone":"+16136120707","currency":"USD","tax_exemptions":[],"email_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null},"sms_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null,"consent_collected_from":null},"admin_graphql_api_id":"gid://shopify/Customer/207119551","default_address":{"id":207119551,"customer_id":207119551,"first_name":null,"last_name":null,"company":null,"address1":"Chestnut Street 92","address2":"","city":"Louisville","province":"Kentucky","country":"United States","zip":"40202","phone":"555-625-1199","name":"","province_code":"KY","country_code":"US","country_name":"United States","default":true}}}}
  ```

* #### \<span id="create-a-percent-discount-on-a-line-item">Create a draft order with a percent discount on a line item\</span>

  #####

  ```curl
  curl -d '{"draft_order":{"line_items":[{"title":"Custom Tee","price":"20.00","quantity":1,"applied_discount":{"description":"Custom discount","value_type":"percentage","value":"10.0","amount":"2.0","title":"Custom"}}]}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### \<span id="create-custom-draft-order">Create custom draft order\</span>

  #####

  ```curl
  curl -d '{"draft_order":{"line_items":[{"title":"Custom Tee","price":"20.00","quantity":2}],"customer":{"id":207119551},"use_customer_default_address":true}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### \<span id="create-draft-order-billing-address">Create draft order with custom billing address\</span>

  #####

  ```curl
  curl -d '{"draft_order":{"line_items":[{"variant_id":447654529,"quantity":1}],"billing_address":{"first_name":"Bob","last_name":"Norman","address1":"123 Main St","city":"Anytown","province":"ON","country":"Canada","zip":"A1B2C3","phone":"555-555-5555"}}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### \<span id="create-draft-order-shipping-address">Create draft order with custom shipping address\</span>

  #####

  ```curl
  curl -d '{"draft_order":{"line_items":[{"variant_id":447654529,"quantity":1}],"shipping_address":{"first_name":"Bob","last_name":"Norman","address1":"123 Main St","city":"Anytown","province":"ON","country":"Canada","zip":"A1B2C3","phone":"555-555-5555"}}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Create a draft order with a discounted line item

  #####

  ```curl
  curl -d '{"draft_order":{"line_items":[{"title":"Custom Tee","price":"20.00","quantity":1,"applied_discount":{"description":"Custom discount","value_type":"fixed_amount","value":"10.0","amount":"10.0","title":"Custom"}}]}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Create a simple draft order with only a product variant ID.

  #####

  ```curl
  curl -d '{"draft_order":{"line_items":[{"variant_id":447654529,"quantity":1}]}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

***

## postSend an invoice

[draftOrderInvoiceSend](https://shopify.dev/docs/api/admin-graphql/latest/mutations/draftOrderInvoiceSend?example=send-an-invoice)

Sends an invoice for the draft order.

You can include the following parameters in the body of the request:

* **draft\_order\_invoice**: The resource to send in the body of the request.

  * **to**: The email address that will populate the **to** field of the email.
  * **from**: The email address that will populate the **from** field of the email.
  * **bcc**: The list of email addresses to include in the **bcc** field of the email. Emails must be associated with staff accounts on the shop.
  * **subject**: The email subject.
  * **custom\_message**: The custom message displayed in the email.

### Parameters

***

api\_version

**string**

**required**

***

draft\_order\_id

**string**

**required**

***

### Examples

### Send a customized invoice

### Path parameters

draft\_​order\_​id=​994118539

**string**

**required**

### Send the default invoice

### Path parameters

draft\_​order\_​id=​994118539

**string**

**required**

post

## /admin/api/2026-07/draft\_​orders/994118539/send\_​invoice.​json

```bash
curl -d '{"draft_order_invoice":{"to":"first@example.com","from":"j.smith@example.com","bcc":["j.smith@example.com"],"subject":"Apple Computer Invoice","custom_message":"Thank you for ordering!"}}' \
-X POST "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/994118539/send_invoice.json" \
-H "X-Shopify-Access-Token: {access_token}" \
-H "Content-Type: application/json"
```

{}

## Response

JSON

```json
HTTP/1.1 201 Created
{
  "draft_order_invoice": {
    "to": "first@example.com",
    "from": "j.smith@example.com",
    "subject": "Apple Computer Invoice",
    "custom_message": "Thank you for ordering!",
    "bcc": [
      "j.smith@example.com"
    ]
  }
}
```

### examples

* #### Send a customized invoice

  #####

  ```curl
  curl -d '{"draft_order_invoice":{"to":"first@example.com","from":"j.smith@example.com","bcc":["j.smith@example.com"],"subject":"Apple Computer Invoice","custom_message":"Thank you for ordering!"}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/994118539/send_invoice.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

  #### response

  ```json
  HTTP/1.1 201 Created{"draft_order_invoice":{"to":"first@example.com","from":"j.smith@example.com","subject":"Apple Computer Invoice","custom_message":"Thank you for ordering!","bcc":["j.smith@example.com"]}}
  ```

* #### Send the default invoice

  #####

  ```curl
  curl -d '{"draft_order_invoice":{}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/994118539/send_invoice.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

***

## getRetrieves a list of draft orders

[draftOrders](https://shopify.dev/docs/api/admin-graphql/latest/queries/draftOrders?example=retrieves-a-list-of-draft-orders)

Retrieves a list of draft orders. **Note:** This endpoint implements pagination by using links that are provided in the response header. To learn more, refer to [Make paginated requests to the REST Admin API](https://shopify.dev/api/usage/pagination-rest).

### Parameters

***

api\_version

**string**

**required**

***

fields

A comma-separated list of fields to include in the response

***

fields

comma-separated list of fields to include in the response

***

ids

Filter by list of IDs

***

limit

**≤ 250**

**default 50**

Amount of results

***

since\_id

Restrict results to after the specified ID

***

status

**enum**

**default open**

Filter draft orders by their status.

* **open**: All open orders (default)

* **invoice\_sent**: Draft orders for which invoice has been sent to the customer

* **completed**: Draft orders that have been completed and turned into an order

***

updated\_at\_max

Show orders last updated before date (format: 2014-04-25T16:15:47-04:00)

***

updated\_at\_min

Show orders last updated after date (format: 2014-04-25T16:15:47-04:00)

***

### Examples

### List all draft orders

### Retrieve all draft orders after the specified ID

### Query parameters

since\_​id=​123

Restrict results to after the specified ID

### Retrieve all draft orders but show only certain properties

### Query parameters

fields=​created\_at,​id,​name,​total-price

comma-separated list of fields to include in the response

### Retrieve draft orders last updated after 2005-07-31 15:57:11 in the EDT timezone

### Query parameters

updated\_​at\_​min=​2005-07-31T15:57:11-04:00

Show orders last updated after date (format: 2014-04-25T16:15:47-04:00)

get

## /admin/api/2026-07/draft\_​orders.​json

```bash
curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders.json" \
-H "X-Shopify-Access-Token: {access_token}"
```

{}

## Response

JSON

```json
HTTP/1.1 200 OK
{
  "draft_orders": [
    {
      "id": 47884561,
      "note": null,
      "email": null,
      "taxes_included": false,
      "currency": "USD",
      "invoice_sent_at": null,
      "created_at": "2023-12-31T19:00:00-05:00",
      "updated_at": "2023-12-31T19:00:00-05:00",
      "tax_exempt": false,
      "completed_at": null,
      "name": "#D3",
      "allow_discount_codes_in_checkout?": false,
      "b2b?": false,
      "status": "open",
      "line_items": [
        {
          "id": 396451837,
          "variant_id": 39072856,
          "product_id": 632910392,
          "title": "IPod Nano - 8GB",
          "variant_title": "Green",
          "sku": "IPOD2008GREEN",
          "vendor": "Apple",
          "quantity": 1,
          "requires_shipping": true,
          "taxable": true,
          "gift_card": false,
          "fulfillment_service": "manual",
          "grams": 567,
          "tax_lines": [
            {
              "rate": 0.08,
              "title": "Tax",
              "price": "15.92"
            },
            {
              "rate": 0.04,
              "title": "GST",
              "price": "7.96"
            }
          ],
          "applied_discount": null,
          "name": "IPod Nano - 8GB - Green",
          "properties": [],
          "custom": false,
          "price": "199.00",
          "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/396451837"
        },
        {
          "id": 547778412,
          "variant_id": 457924702,
          "product_id": 632910392,
          "title": "IPod Nano - 8GB",
          "variant_title": "Black",
          "sku": "IPOD2008BLACK",
          "vendor": "Apple",
          "quantity": 1,
          "requires_shipping": true,
          "taxable": true,
          "gift_card": false,
          "fulfillment_service": "manual",
          "grams": 567,
          "tax_lines": [
            {
              "rate": 0.04,
              "title": "GST",
              "price": "7.96"
            },
            {
              "rate": 0.08,
              "title": "Tax",
              "price": "15.92"
            }
          ],
          "applied_discount": null,
          "name": "IPod Nano - 8GB - Black",
          "properties": [],
          "custom": false,
          "price": "199.00",
          "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/547778412"
        }
      ],
      "api_client_id": 1354745,
      "shipping_address": null,
      "billing_address": null,
      "invoice_url": "https://jsmith.myshopify.com/548380009/invoices/05a560b8d92324c169cf8cec0154ffd2",
      "created_on_api_version_handle": null,
      "applied_discount": null,
      "order_id": null,
      "shipping_line": null,
      "tax_lines": [
        {
          "rate": 0.08,
          "title": "Tax",
          "price": "15.92"
        },
        {
          "rate": 0.04,
          "title": "GST",
          "price": "7.96"
        },
        {
          "rate": 0.04,
          "title": "GST",
          "price": "7.96"
        },
        {
          "rate": 0.08,
          "title": "Tax",
          "price": "15.92"
        }
      ],
      "tags": "",
      "note_attributes": [],
      "total_price": "445.76",
      "subtotal_price": "398.00",
      "total_tax": "47.76",
      "payment_terms": null,
      "presentment_currency": "USD",
      "total_line_items_price_set": {
        "shop_money": {
          "amount": "398.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "398.00",
          "currency_code": "USD"
        }
      },
      "total_price_set": {
        "shop_money": {
          "amount": "445.76",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "445.76",
          "currency_code": "USD"
        }
      },
      "subtotal_price_set": {
        "shop_money": {
          "amount": "398.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "398.00",
          "currency_code": "USD"
        }
      },
      "total_tax_set": {
        "shop_money": {
          "amount": "47.76",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "47.76",
          "currency_code": "USD"
        }
      },
      "total_discounts_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "total_shipping_price_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "total_additional_fees_set": null,
      "total_duties_set": null,
      "amount_due_now_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "amount_due_later_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "admin_graphql_api_id": "gid://shopify/DraftOrder/47884561",
      "customer": {
        "id": 207119551,
        "created_at": "2026-07-02T10:36:00-04:00",
        "updated_at": "2026-07-02T10:36:00-04:00",
        "first_name": "Bob",
        "last_name": "Norman",
        "orders_count": 1,
        "state": "disabled",
        "total_spent": "199.65",
        "last_order_id": 450789469,
        "note": null,
        "verified_email": true,
        "multipass_identifier": null,
        "tax_exempt": false,
        "tags": "Léon, Noël",
        "last_order_name": "#1001",
        "email": "bob.norman@mail.example.com",
        "phone": "+16136120707",
        "currency": "USD",
        "tax_exemptions": [],
        "email_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null
        },
        "sms_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null,
          "consent_collected_from": null
        },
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
    },
    {
      "id": 72885271,
      "note": "rush order",
      "email": "bob.norman@mail.example.com",
      "taxes_included": false,
      "currency": "USD",
      "invoice_sent_at": null,
      "created_at": "2026-07-02T10:36:00-04:00",
      "updated_at": "2026-07-02T10:36:00-04:00",
      "tax_exempt": false,
      "completed_at": null,
      "name": "#D1",
      "allow_discount_codes_in_checkout?": false,
      "b2b?": false,
      "status": "completed",
      "line_items": [
        {
          "id": 498266019,
          "variant_id": 39072856,
          "product_id": 632910392,
          "title": "IPod Nano - 8GB",
          "variant_title": "Green",
          "sku": "IPOD2008GREEN",
          "vendor": "Apple",
          "quantity": 2,
          "requires_shipping": true,
          "taxable": true,
          "gift_card": false,
          "fulfillment_service": "manual",
          "grams": 567,
          "tax_lines": [
            {
              "rate": 0.06,
              "title": "Tax",
              "price": "23.88"
            }
          ],
          "applied_discount": null,
          "name": "IPod Nano - 8GB - Green",
          "properties": [],
          "custom": false,
          "price": "199.00",
          "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/498266019"
        }
      ],
      "api_client_id": 1354745,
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
      "invoice_url": "https://jsmith.myshopify.com/548380009/invoices/f945c7e2b158dbb69fa642cb8d79171f",
      "created_on_api_version_handle": null,
      "applied_discount": null,
      "order_id": 450789469,
      "shipping_line": {
        "custom": true,
        "handle": null,
        "title": "custom shipping",
        "price": "10.00"
      },
      "tax_lines": [
        {
          "rate": 0.06,
          "title": "Tax",
          "price": "23.88"
        }
      ],
      "tags": "",
      "note_attributes": [],
      "total_price": "431.88",
      "subtotal_price": "398.00",
      "total_tax": "23.88",
      "payment_terms": null,
      "presentment_currency": "USD",
      "total_line_items_price_set": {
        "shop_money": {
          "amount": "398.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "398.00",
          "currency_code": "USD"
        }
      },
      "total_price_set": {
        "shop_money": {
          "amount": "431.88",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "431.88",
          "currency_code": "USD"
        }
      },
      "subtotal_price_set": {
        "shop_money": {
          "amount": "398.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "398.00",
          "currency_code": "USD"
        }
      },
      "total_tax_set": {
        "shop_money": {
          "amount": "23.88",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "23.88",
          "currency_code": "USD"
        }
      },
      "total_discounts_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "total_shipping_price_set": {
        "shop_money": {
          "amount": "10.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "10.00",
          "currency_code": "USD"
        }
      },
      "total_additional_fees_set": null,
      "total_duties_set": null,
      "amount_due_now_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "amount_due_later_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "admin_graphql_api_id": "gid://shopify/DraftOrder/72885271",
      "customer": {
        "id": 207119551,
        "created_at": "2026-07-02T10:36:00-04:00",
        "updated_at": "2026-07-02T10:36:00-04:00",
        "first_name": "Bob",
        "last_name": "Norman",
        "orders_count": 1,
        "state": "disabled",
        "total_spent": "199.65",
        "last_order_id": 450789469,
        "note": null,
        "verified_email": true,
        "multipass_identifier": null,
        "tax_exempt": false,
        "tags": "Léon, Noël",
        "last_order_name": "#1001",
        "email": "bob.norman@mail.example.com",
        "phone": "+16136120707",
        "currency": "USD",
        "tax_exemptions": [],
        "email_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null
        },
        "sms_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null,
          "consent_collected_from": null
        },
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
    },
    {
      "id": 256700579,
      "note": null,
      "email": null,
      "taxes_included": false,
      "currency": "USD",
      "invoice_sent_at": null,
      "created_at": "2023-12-31T19:00:00-05:00",
      "updated_at": "2023-12-31T19:00:00-05:00",
      "tax_exempt": false,
      "completed_at": null,
      "name": "#D4",
      "allow_discount_codes_in_checkout?": false,
      "b2b?": false,
      "status": "open",
      "line_items": [
        {
          "id": 164272150,
          "variant_id": 39072856,
          "product_id": 632910392,
          "title": "IPod Nano - 8GB",
          "variant_title": "Green",
          "sku": "IPOD2008GREEN",
          "vendor": "Apple",
          "quantity": 1,
          "requires_shipping": true,
          "taxable": true,
          "gift_card": false,
          "fulfillment_service": "manual",
          "grams": 567,
          "tax_lines": [
            {
              "rate": 0.08,
              "title": "Tax",
              "price": "14.33"
            },
            {
              "rate": 0.04,
              "title": "GST",
              "price": "7.16"
            }
          ],
          "applied_discount": null,
          "name": "IPod Nano - 8GB - Green",
          "properties": [],
          "custom": false,
          "price": "199.00",
          "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/164272150"
        }
      ],
      "api_client_id": 1354745,
      "shipping_address": null,
      "billing_address": null,
      "invoice_url": "https://jsmith.myshopify.com/548380009/invoices/966f65dca73e605f446c569fd1234fe2",
      "created_on_api_version_handle": null,
      "applied_discount": {
        "description": "Special discount",
        "value": "10.0",
        "title": "Holiday Sale",
        "amount": "19.90",
        "value_type": "percentage"
      },
      "order_id": null,
      "shipping_line": null,
      "tax_lines": [
        {
          "rate": 0.08,
          "title": "Tax",
          "price": "14.33"
        },
        {
          "rate": 0.04,
          "title": "GST",
          "price": "7.16"
        }
      ],
      "tags": "",
      "note_attributes": [],
      "total_price": "200.59",
      "subtotal_price": "179.10",
      "total_tax": "21.49",
      "payment_terms": null,
      "presentment_currency": "USD",
      "total_line_items_price_set": {
        "shop_money": {
          "amount": "199.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "199.00",
          "currency_code": "USD"
        }
      },
      "total_price_set": {
        "shop_money": {
          "amount": "200.59",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "200.59",
          "currency_code": "USD"
        }
      },
      "subtotal_price_set": {
        "shop_money": {
          "amount": "179.10",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "179.10",
          "currency_code": "USD"
        }
      },
      "total_tax_set": {
        "shop_money": {
          "amount": "21.49",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "21.49",
          "currency_code": "USD"
        }
      },
      "total_discounts_set": {
        "shop_money": {
          "amount": "19.90",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "19.90",
          "currency_code": "USD"
        }
      },
      "total_shipping_price_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "total_additional_fees_set": null,
      "total_duties_set": null,
      "amount_due_now_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "amount_due_later_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "admin_graphql_api_id": "gid://shopify/DraftOrder/256700579",
      "customer": {
        "id": 207119551,
        "created_at": "2026-07-02T10:36:00-04:00",
        "updated_at": "2026-07-02T10:36:00-04:00",
        "first_name": "Bob",
        "last_name": "Norman",
        "orders_count": 1,
        "state": "disabled",
        "total_spent": "199.65",
        "last_order_id": 450789469,
        "note": null,
        "verified_email": true,
        "multipass_identifier": null,
        "tax_exempt": false,
        "tags": "Léon, Noël",
        "last_order_name": "#1001",
        "email": "bob.norman@mail.example.com",
        "phone": "+16136120707",
        "currency": "USD",
        "tax_exemptions": [],
        "email_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null
        },
        "sms_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null,
          "consent_collected_from": null
        },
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
    },
    {
      "id": 508385801,
      "note": null,
      "email": null,
      "taxes_included": false,
      "currency": "USD",
      "invoice_sent_at": null,
      "created_at": "2023-12-31T19:00:00-05:00",
      "updated_at": "2023-12-31T19:00:00-05:00",
      "tax_exempt": false,
      "completed_at": null,
      "name": "#D4",
      "allow_discount_codes_in_checkout?": false,
      "b2b?": false,
      "status": "open",
      "line_items": [
        {
          "id": 986473298,
          "variant_id": 39072856,
          "product_id": 632910392,
          "title": "IPod Nano - 8GB",
          "variant_title": "Green",
          "sku": "IPOD2008GREEN",
          "vendor": "Apple",
          "quantity": 1,
          "requires_shipping": true,
          "taxable": true,
          "gift_card": false,
          "fulfillment_service": "manual",
          "grams": 567,
          "tax_lines": [
            {
              "rate": 0.04,
              "title": "GST",
              "price": "2.00"
            },
            {
              "rate": 0.08,
              "title": "Tax",
              "price": "4.00"
            }
          ],
          "applied_discount": null,
          "name": "IPod Nano - 8GB - Green",
          "properties": [],
          "custom": false,
          "price": "50.00",
          "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/986473298"
        }
      ],
      "api_client_id": 1354745,
      "shipping_address": null,
      "billing_address": null,
      "invoice_url": "https://jsmith.myshopify.com/548380009/invoices/82e7e23cf49deb86d398d26cc037d958",
      "created_on_api_version_handle": null,
      "applied_discount": null,
      "order_id": null,
      "shipping_line": null,
      "tax_lines": [
        {
          "rate": 0.04,
          "title": "GST",
          "price": "2.00"
        },
        {
          "rate": 0.08,
          "title": "Tax",
          "price": "4.00"
        }
      ],
      "tags": "",
      "note_attributes": [],
      "total_price": "56.00",
      "subtotal_price": "50.00",
      "total_tax": "6.00",
      "payment_terms": null,
      "presentment_currency": "USD",
      "total_line_items_price_set": {
        "shop_money": {
          "amount": "50.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "50.00",
          "currency_code": "USD"
        }
      },
      "total_price_set": {
        "shop_money": {
          "amount": "56.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "56.00",
          "currency_code": "USD"
        }
      },
      "subtotal_price_set": {
        "shop_money": {
          "amount": "50.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "50.00",
          "currency_code": "USD"
        }
      },
      "total_tax_set": {
        "shop_money": {
          "amount": "6.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "6.00",
          "currency_code": "USD"
        }
      },
      "total_discounts_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "total_shipping_price_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "total_additional_fees_set": null,
      "total_duties_set": null,
      "amount_due_now_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "amount_due_later_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "admin_graphql_api_id": "gid://shopify/DraftOrder/508385801",
      "customer": {
        "id": 207119551,
        "created_at": "2026-07-02T10:36:00-04:00",
        "updated_at": "2026-07-02T10:36:00-04:00",
        "first_name": "Bob",
        "last_name": "Norman",
        "orders_count": 1,
        "state": "disabled",
        "total_spent": "199.65",
        "last_order_id": 450789469,
        "note": null,
        "verified_email": true,
        "multipass_identifier": null,
        "tax_exempt": false,
        "tags": "Léon, Noël",
        "last_order_name": "#1001",
        "email": "bob.norman@mail.example.com",
        "phone": "+16136120707",
        "currency": "USD",
        "tax_exemptions": [],
        "email_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null
        },
        "sms_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null,
          "consent_collected_from": null
        },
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
    },
    {
      "id": 622762746,
      "note": "rush order",
      "email": "bob.norman@mail.example.com",
      "taxes_included": false,
      "currency": "USD",
      "invoice_sent_at": null,
      "created_at": "2026-07-02T10:36:00-04:00",
      "updated_at": "2026-07-02T10:36:00-04:00",
      "tax_exempt": false,
      "completed_at": null,
      "name": "#D1",
      "allow_discount_codes_in_checkout?": false,
      "b2b?": false,
      "status": "open",
      "line_items": [
        {
          "id": 466157049,
          "variant_id": 39072856,
          "product_id": 632910392,
          "title": "IPod Nano - 8GB",
          "variant_title": "Green",
          "sku": "IPOD2008GREEN",
          "vendor": "Apple",
          "quantity": 1,
          "requires_shipping": true,
          "taxable": true,
          "gift_card": false,
          "fulfillment_service": "manual",
          "grams": 567,
          "tax_lines": [
            {
              "rate": 0.06,
              "title": "Tax",
              "price": "11.94"
            }
          ],
          "applied_discount": null,
          "name": "IPod Nano - 8GB - Green",
          "properties": [],
          "custom": false,
          "price": "199.00",
          "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/466157049"
        },
        {
          "id": 605833968,
          "variant_id": null,
          "product_id": null,
          "title": "IPod Nano Engraving",
          "variant_title": null,
          "sku": "IPODENGRAVING",
          "vendor": null,
          "quantity": 1,
          "requires_shipping": false,
          "taxable": true,
          "gift_card": false,
          "fulfillment_service": "manual",
          "grams": 0,
          "tax_lines": [
            {
              "rate": 0.06,
              "title": "Tax",
              "price": "1.80"
            }
          ],
          "applied_discount": null,
          "name": "IPod Nano Engraving",
          "properties": [],
          "custom": true,
          "price": "30.00",
          "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/605833968"
        },
        {
          "id": 783764327,
          "variant_id": 457924702,
          "product_id": 632910392,
          "title": "IPod Nano - 8GB",
          "variant_title": "Black",
          "sku": "IPOD2008BLACK",
          "vendor": "Apple",
          "quantity": 3,
          "requires_shipping": true,
          "taxable": true,
          "gift_card": false,
          "fulfillment_service": "manual",
          "grams": 567,
          "tax_lines": [
            {
              "rate": 0.06,
              "title": "Tax",
              "price": "35.82"
            }
          ],
          "applied_discount": null,
          "name": "IPod Nano - 8GB - Black",
          "properties": [],
          "custom": false,
          "price": "199.00",
          "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/783764327"
        }
      ],
      "api_client_id": 1354745,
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
      "invoice_url": "https://jsmith.myshopify.com/548380009/invoices/f1df1a91d10a6d7704cf2f0315461api",
      "created_on_api_version_handle": null,
      "applied_discount": null,
      "order_id": null,
      "shipping_line": {
        "custom": true,
        "handle": null,
        "title": "custom shipping",
        "price": "10.00"
      },
      "tax_lines": [
        {
          "rate": 0.06,
          "title": "Tax",
          "price": "1.80"
        },
        {
          "rate": 0.06,
          "title": "Tax",
          "price": "35.82"
        },
        {
          "rate": 0.06,
          "title": "Tax",
          "price": "11.94"
        }
      ],
      "tags": "",
      "note_attributes": [],
      "total_price": "885.56",
      "subtotal_price": "826.00",
      "total_tax": "49.56",
      "payment_terms": null,
      "presentment_currency": "USD",
      "total_line_items_price_set": {
        "shop_money": {
          "amount": "826.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "826.00",
          "currency_code": "USD"
        }
      },
      "total_price_set": {
        "shop_money": {
          "amount": "885.56",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "885.56",
          "currency_code": "USD"
        }
      },
      "subtotal_price_set": {
        "shop_money": {
          "amount": "826.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "826.00",
          "currency_code": "USD"
        }
      },
      "total_tax_set": {
        "shop_money": {
          "amount": "49.56",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "49.56",
          "currency_code": "USD"
        }
      },
      "total_discounts_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "total_shipping_price_set": {
        "shop_money": {
          "amount": "10.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "10.00",
          "currency_code": "USD"
        }
      },
      "total_additional_fees_set": null,
      "total_duties_set": null,
      "amount_due_now_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "amount_due_later_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "admin_graphql_api_id": "gid://shopify/DraftOrder/622762746",
      "customer": {
        "id": 207119551,
        "created_at": "2026-07-02T10:36:00-04:00",
        "updated_at": "2026-07-02T10:36:00-04:00",
        "first_name": "Bob",
        "last_name": "Norman",
        "orders_count": 1,
        "state": "disabled",
        "total_spent": "199.65",
        "last_order_id": 450789469,
        "note": null,
        "verified_email": true,
        "multipass_identifier": null,
        "tax_exempt": false,
        "tags": "Léon, Noël",
        "last_order_name": "#1001",
        "email": "bob.norman@mail.example.com",
        "phone": "+16136120707",
        "currency": "USD",
        "tax_exemptions": [],
        "email_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null
        },
        "sms_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null,
          "consent_collected_from": null
        },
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
    },
    {
      "id": 691042898,
      "note": "rush order",
      "email": "bob.norman@mail.example.com",
      "taxes_included": false,
      "currency": "USD",
      "invoice_sent_at": "2016-12-31T19:00:00-05:00",
      "created_at": "2026-07-02T10:36:00-04:00",
      "updated_at": "2026-07-02T10:36:00-04:00",
      "tax_exempt": false,
      "completed_at": "2016-12-31T19:00:00-05:00",
      "name": "#D1",
      "allow_discount_codes_in_checkout?": false,
      "b2b?": false,
      "status": "completed",
      "line_items": [
        {
          "id": 158115779,
          "variant_id": 39072856,
          "product_id": 632910392,
          "title": "IPod Nano - 8GB",
          "variant_title": "Green",
          "sku": "IPOD2008GREEN",
          "vendor": "Apple",
          "quantity": 1,
          "requires_shipping": true,
          "taxable": true,
          "gift_card": false,
          "fulfillment_service": "manual",
          "grams": 567,
          "tax_lines": [
            {
              "rate": 0.06,
              "title": "Tax",
              "price": "11.94"
            }
          ],
          "applied_discount": null,
          "name": "IPod Nano - 8GB - Green",
          "properties": [],
          "custom": false,
          "price": "199.00",
          "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/158115779"
        }
      ],
      "api_client_id": 755357713,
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
      "invoice_url": "https://jsmith.myshopify.com/548380009/invoices/56dd92fb7adc1a2c38402b1aab15b2f4",
      "created_on_api_version_handle": "unstable",
      "applied_discount": null,
      "order_id": 450789469,
      "shipping_line": {
        "custom": true,
        "handle": null,
        "title": "custom shipping",
        "price": "10.00"
      },
      "tax_lines": [
        {
          "rate": 0.06,
          "title": "Tax",
          "price": "11.94"
        }
      ],
      "tags": "",
      "note_attributes": [],
      "total_price": "220.94",
      "subtotal_price": "199.00",
      "total_tax": "11.94",
      "payment_terms": null,
      "presentment_currency": "USD",
      "total_line_items_price_set": {
        "shop_money": {
          "amount": "199.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "199.00",
          "currency_code": "USD"
        }
      },
      "total_price_set": {
        "shop_money": {
          "amount": "220.94",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "220.94",
          "currency_code": "USD"
        }
      },
      "subtotal_price_set": {
        "shop_money": {
          "amount": "199.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "199.00",
          "currency_code": "USD"
        }
      },
      "total_tax_set": {
        "shop_money": {
          "amount": "11.94",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "11.94",
          "currency_code": "USD"
        }
      },
      "total_discounts_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "total_shipping_price_set": {
        "shop_money": {
          "amount": "10.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "10.00",
          "currency_code": "USD"
        }
      },
      "total_additional_fees_set": null,
      "total_duties_set": null,
      "amount_due_now_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "amount_due_later_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "admin_graphql_api_id": "gid://shopify/DraftOrder/691042898",
      "customer": {
        "id": 207119551,
        "created_at": "2026-07-02T10:36:00-04:00",
        "updated_at": "2026-07-02T10:36:00-04:00",
        "first_name": "Bob",
        "last_name": "Norman",
        "orders_count": 1,
        "state": "disabled",
        "total_spent": "199.65",
        "last_order_id": 450789469,
        "note": null,
        "verified_email": true,
        "multipass_identifier": null,
        "tax_exempt": false,
        "tags": "Léon, Noël",
        "last_order_name": "#1001",
        "email": "bob.norman@mail.example.com",
        "phone": "+16136120707",
        "currency": "USD",
        "tax_exemptions": [],
        "email_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null
        },
        "sms_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null,
          "consent_collected_from": null
        },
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
    },
    {
      "id": 728442221,
      "note": null,
      "email": null,
      "taxes_included": false,
      "currency": "USD",
      "invoice_sent_at": null,
      "created_at": "2023-12-31T19:00:00-05:00",
      "updated_at": "2023-12-31T19:00:00-05:00",
      "tax_exempt": false,
      "completed_at": null,
      "name": "#D4",
      "allow_discount_codes_in_checkout?": false,
      "b2b?": false,
      "status": "open",
      "line_items": [
        {
          "id": 508031037,
          "variant_id": 39072856,
          "product_id": 632910392,
          "title": "IPod Nano - 8GB",
          "variant_title": "Green",
          "sku": "IPOD2008GREEN",
          "vendor": "Apple",
          "quantity": 1,
          "requires_shipping": true,
          "taxable": true,
          "gift_card": false,
          "fulfillment_service": "manual",
          "grams": 567,
          "tax_lines": [
            {
              "rate": 0.04,
              "title": "GST",
              "price": "7.96"
            },
            {
              "rate": 0.08,
              "title": "Tax",
              "price": "15.92"
            }
          ],
          "applied_discount": null,
          "name": "IPod Nano - 8GB - Green",
          "properties": [],
          "custom": false,
          "price": "199.00",
          "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/508031037"
        }
      ],
      "api_client_id": 1354745,
      "shipping_address": {
        "first_name": "John",
        "address1": "123 Test St",
        "phone": null,
        "city": "Ottawa",
        "zip": "K1A 0A1",
        "province": "Ontario",
        "country": "Canada",
        "last_name": "Doe",
        "address2": "",
        "company": "",
        "latitude": null,
        "longitude": null,
        "name": "John Doe",
        "country_code": "CA",
        "province_code": "ON"
      },
      "billing_address": null,
      "invoice_url": "https://jsmith.myshopify.com/548380009/invoices/9fccc075645d9a60dfafdeef758b7153",
      "created_on_api_version_handle": null,
      "applied_discount": null,
      "order_id": null,
      "shipping_line": null,
      "tax_lines": [
        {
          "rate": 0.04,
          "title": "GST",
          "price": "7.96"
        },
        {
          "rate": 0.08,
          "title": "Tax",
          "price": "15.92"
        }
      ],
      "tags": "",
      "note_attributes": [],
      "total_price": "222.88",
      "subtotal_price": "199.00",
      "total_tax": "23.88",
      "payment_terms": null,
      "presentment_currency": "USD",
      "total_line_items_price_set": {
        "shop_money": {
          "amount": "199.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "199.00",
          "currency_code": "USD"
        }
      },
      "total_price_set": {
        "shop_money": {
          "amount": "222.88",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "222.88",
          "currency_code": "USD"
        }
      },
      "subtotal_price_set": {
        "shop_money": {
          "amount": "199.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "199.00",
          "currency_code": "USD"
        }
      },
      "total_tax_set": {
        "shop_money": {
          "amount": "23.88",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "23.88",
          "currency_code": "USD"
        }
      },
      "total_discounts_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "total_shipping_price_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "total_additional_fees_set": null,
      "total_duties_set": null,
      "amount_due_now_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "amount_due_later_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "admin_graphql_api_id": "gid://shopify/DraftOrder/728442221",
      "customer": {
        "id": 207119551,
        "created_at": "2026-07-02T10:36:00-04:00",
        "updated_at": "2026-07-02T10:36:00-04:00",
        "first_name": "Bob",
        "last_name": "Norman",
        "orders_count": 1,
        "state": "disabled",
        "total_spent": "199.65",
        "last_order_id": 450789469,
        "note": null,
        "verified_email": true,
        "multipass_identifier": null,
        "tax_exempt": false,
        "tags": "Léon, Noël",
        "last_order_name": "#1001",
        "email": "bob.norman@mail.example.com",
        "phone": "+16136120707",
        "currency": "USD",
        "tax_exemptions": [],
        "email_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null
        },
        "sms_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null,
          "consent_collected_from": null
        },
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
    },
    {
      "id": 783426003,
      "note": null,
      "email": "bob.norman@mail.example.com",
      "taxes_included": false,
      "currency": "USD",
      "invoice_sent_at": null,
      "created_at": "2023-12-31T19:00:00-05:00",
      "updated_at": "2023-12-31T19:00:00-05:00",
      "tax_exempt": false,
      "completed_at": null,
      "name": "#D1",
      "allow_discount_codes_in_checkout?": false,
      "b2b?": false,
      "status": "open",
      "line_items": [
        {
          "id": 419321901,
          "variant_id": 39072856,
          "product_id": 632910392,
          "title": "IPod Nano - 8GB",
          "variant_title": "Green",
          "sku": "IPOD2008GREEN",
          "vendor": "Apple",
          "quantity": 1,
          "requires_shipping": true,
          "taxable": true,
          "gift_card": false,
          "fulfillment_service": "manual",
          "grams": 567,
          "tax_lines": [
            {
              "rate": 0.06,
              "title": "Tax",
              "price": "11.94"
            }
          ],
          "applied_discount": null,
          "name": "IPod Nano - 8GB - Green",
          "properties": [],
          "custom": false,
          "price": "199.00",
          "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/419321901"
        }
      ],
      "api_client_id": 1354745,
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
      "invoice_url": "https://jsmith.myshopify.com/548380009/invoices/f1df1a91d10a6d7704cf2f0315461208",
      "created_on_api_version_handle": null,
      "applied_discount": null,
      "order_id": null,
      "shipping_line": {
        "custom": true,
        "handle": null,
        "title": "custom shipping",
        "price": "10.00"
      },
      "tax_lines": [
        {
          "rate": 0.06,
          "title": "Tax",
          "price": "11.94"
        }
      ],
      "tags": "",
      "note_attributes": [],
      "total_price": "220.94",
      "subtotal_price": "199.00",
      "total_tax": "11.94",
      "payment_terms": null,
      "presentment_currency": "USD",
      "total_line_items_price_set": {
        "shop_money": {
          "amount": "199.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "199.00",
          "currency_code": "USD"
        }
      },
      "total_price_set": {
        "shop_money": {
          "amount": "220.94",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "220.94",
          "currency_code": "USD"
        }
      },
      "subtotal_price_set": {
        "shop_money": {
          "amount": "199.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "199.00",
          "currency_code": "USD"
        }
      },
      "total_tax_set": {
        "shop_money": {
          "amount": "11.94",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "11.94",
          "currency_code": "USD"
        }
      },
      "total_discounts_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "total_shipping_price_set": {
        "shop_money": {
          "amount": "10.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "10.00",
          "currency_code": "USD"
        }
      },
      "total_additional_fees_set": null,
      "total_duties_set": null,
      "amount_due_now_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "amount_due_later_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "admin_graphql_api_id": "gid://shopify/DraftOrder/783426003",
      "customer": {
        "id": 207119551,
        "created_at": "2026-07-02T10:36:00-04:00",
        "updated_at": "2026-07-02T10:36:00-04:00",
        "first_name": "Bob",
        "last_name": "Norman",
        "orders_count": 1,
        "state": "disabled",
        "total_spent": "199.65",
        "last_order_id": 450789469,
        "note": null,
        "verified_email": true,
        "multipass_identifier": null,
        "tax_exempt": false,
        "tags": "Léon, Noël",
        "last_order_name": "#1001",
        "email": "bob.norman@mail.example.com",
        "phone": "+16136120707",
        "currency": "USD",
        "tax_exemptions": [],
        "email_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null
        },
        "sms_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null,
          "consent_collected_from": null
        },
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
    },
    {
      "id": 814621489,
      "note": null,
      "email": null,
      "taxes_included": false,
      "currency": "USD",
      "invoice_sent_at": null,
      "created_at": "2023-12-31T19:00:00-05:00",
      "updated_at": "2023-12-31T19:00:00-05:00",
      "tax_exempt": false,
      "completed_at": null,
      "name": "#D4",
      "allow_discount_codes_in_checkout?": false,
      "b2b?": false,
      "status": "open",
      "line_items": [
        {
          "id": 190124544,
          "variant_id": 39072856,
          "product_id": 632910392,
          "title": "IPod Nano - 8GB",
          "variant_title": "Green",
          "sku": "IPOD2008GREEN",
          "vendor": "Apple",
          "quantity": 1,
          "requires_shipping": true,
          "taxable": true,
          "gift_card": false,
          "fulfillment_service": "manual",
          "grams": 567,
          "tax_lines": [
            {
              "rate": 0.08,
              "title": "Tax",
              "price": "15.92"
            },
            {
              "rate": 0.04,
              "title": "GST",
              "price": "7.96"
            }
          ],
          "applied_discount": null,
          "name": "IPod Nano - 8GB - Green",
          "properties": [],
          "custom": false,
          "price": "199.00",
          "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/190124544"
        }
      ],
      "api_client_id": 1354745,
      "shipping_address": null,
      "billing_address": null,
      "invoice_url": "https://jsmith.myshopify.com/548380009/invoices/afb4c5626c5afd22d0056eabeee287b0",
      "created_on_api_version_handle": null,
      "applied_discount": null,
      "order_id": null,
      "shipping_line": null,
      "tax_lines": [
        {
          "rate": 0.08,
          "title": "Tax",
          "price": "15.92"
        },
        {
          "rate": 0.04,
          "title": "GST",
          "price": "7.96"
        }
      ],
      "tags": "",
      "note_attributes": [],
      "total_price": "222.88",
      "subtotal_price": "199.00",
      "total_tax": "23.88",
      "payment_terms": null,
      "presentment_currency": "USD",
      "total_line_items_price_set": {
        "shop_money": {
          "amount": "199.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "199.00",
          "currency_code": "USD"
        }
      },
      "total_price_set": {
        "shop_money": {
          "amount": "222.88",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "222.88",
          "currency_code": "USD"
        }
      },
      "subtotal_price_set": {
        "shop_money": {
          "amount": "199.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "199.00",
          "currency_code": "USD"
        }
      },
      "total_tax_set": {
        "shop_money": {
          "amount": "23.88",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "23.88",
          "currency_code": "USD"
        }
      },
      "total_discounts_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "total_shipping_price_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "total_additional_fees_set": null,
      "total_duties_set": null,
      "amount_due_now_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "amount_due_later_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "admin_graphql_api_id": "gid://shopify/DraftOrder/814621489",
      "customer": {
        "id": 207119551,
        "created_at": "2026-07-02T10:36:00-04:00",
        "updated_at": "2026-07-02T10:36:00-04:00",
        "first_name": "Bob",
        "last_name": "Norman",
        "orders_count": 1,
        "state": "disabled",
        "total_spent": "199.65",
        "last_order_id": 450789469,
        "note": null,
        "verified_email": true,
        "multipass_identifier": null,
        "tax_exempt": false,
        "tags": "Léon, Noël",
        "last_order_name": "#1001",
        "email": "bob.norman@mail.example.com",
        "phone": "+16136120707",
        "currency": "USD",
        "tax_exemptions": [],
        "email_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null
        },
        "sms_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null,
          "consent_collected_from": null
        },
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
    },
    {
      "id": 994118539,
      "note": "rush order",
      "email": "bob.norman@mail.example.com",
      "taxes_included": false,
      "currency": "USD",
      "invoice_sent_at": null,
      "created_at": "2026-07-02T10:36:00-04:00",
      "updated_at": "2026-07-02T10:36:00-04:00",
      "tax_exempt": false,
      "completed_at": null,
      "name": "#D2",
      "allow_discount_codes_in_checkout?": false,
      "b2b?": false,
      "status": "open",
      "line_items": [
        {
          "id": 994118539,
          "variant_id": 39072856,
          "product_id": 632910392,
          "title": "IPod Nano - 8GB",
          "variant_title": "Green",
          "sku": "IPOD2008GREEN",
          "vendor": "Apple",
          "quantity": 1,
          "requires_shipping": true,
          "taxable": true,
          "gift_card": false,
          "fulfillment_service": "manual",
          "grams": 567,
          "tax_lines": [
            {
              "rate": 0.06,
              "title": "Tax",
              "price": "11.64"
            }
          ],
          "applied_discount": null,
          "name": "IPod Nano - 8GB - Green",
          "properties": [],
          "custom": false,
          "price": "199.00",
          "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/994118539"
        }
      ],
      "api_client_id": 1354745,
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
      "invoice_url": "https://jsmith.myshopify.com/548380009/invoices/ba8dcf6c022ccad3d47e3909e378e33f",
      "created_on_api_version_handle": null,
      "applied_discount": {
        "description": "$5promo",
        "value": "5.0",
        "title": "$5promo",
        "amount": "5.00",
        "value_type": "fixed_amount"
      },
      "order_id": null,
      "shipping_line": {
        "custom": false,
        "handle": "eyJhbGciOiJIUzI1NiJ9.eyJ0aXRsZSI6IlVQUyBHcm91bmQiLCJjb2RlIjoiMyIsInNvdXJjZSI6InVwcyIsInByaWNlIjoiMTIuMjUiLCJjdXJyZW5jeSI6IlVTRCIsInByaWNlX3ByZXNlbnRtZW50IjoiMTIuMjUiLCJjdXJyZW5jeV9wcmVzZW50bWVudCI6IlVTRCIsImVzdGltYXRlZF9kZWxpdmVyeV90aW1lX3JhbmdlIjpudWxsLCJncm91cF9pZCI6bnVsbH0.5rCkHw9aNgCeQZi3Tf45S-PbW9JJd6PC5ZEapMVgIYY",
        "title": "UPS Ground",
        "price": "12.25"
      },
      "tax_lines": [
        {
          "rate": 0.06,
          "title": "Tax",
          "price": "11.64"
        }
      ],
      "tags": "Wholesale",
      "note_attributes": [],
      "total_price": "217.89",
      "subtotal_price": "194.00",
      "total_tax": "11.64",
      "payment_terms": {
        "id": 1054663032,
        "payment_terms_name": "Due on receipt",
        "payment_terms_type": "receipt",
        "due_in_days": null,
        "created_at": "2020-12-31T19:00:00-05:00",
        "updated_at": "2020-12-31T19:00:00-05:00",
        "payment_schedules": [
          {
            "id": 247860422,
            "created_at": "2020-12-31T19:00:00-05:00",
            "updated_at": "2020-12-31T19:00:00-05:00",
            "payment_terms_id": 1054663032,
            "reference_id": 994118539,
            "reference_type": "DraftOrder",
            "issued_at": null,
            "due_at": "2020-12-31T19:00:00-05:00",
            "completed_at": null,
            "amount": "217.89",
            "currency": "USD",
            "total_price": "217.89",
            "total_price_currency": "USD",
            "balance_due": "217.89",
            "balance_due_currency": "USD",
            "total_balance": "217.89",
            "total_balance_currency": "USD",
            "outstanding_balance": "217.89",
            "outstanding_balance_currency": "USD"
          }
        ],
        "can_pay_early": true
      },
      "presentment_currency": "USD",
      "total_line_items_price_set": {
        "shop_money": {
          "amount": "199.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "199.00",
          "currency_code": "USD"
        }
      },
      "total_price_set": {
        "shop_money": {
          "amount": "217.89",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "217.89",
          "currency_code": "USD"
        }
      },
      "subtotal_price_set": {
        "shop_money": {
          "amount": "194.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "194.00",
          "currency_code": "USD"
        }
      },
      "total_tax_set": {
        "shop_money": {
          "amount": "11.64",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "11.64",
          "currency_code": "USD"
        }
      },
      "total_discounts_set": {
        "shop_money": {
          "amount": "5.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "5.00",
          "currency_code": "USD"
        }
      },
      "total_shipping_price_set": {
        "shop_money": {
          "amount": "12.25",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "12.25",
          "currency_code": "USD"
        }
      },
      "total_additional_fees_set": null,
      "total_duties_set": null,
      "amount_due_now_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "amount_due_later_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "admin_graphql_api_id": "gid://shopify/DraftOrder/994118539",
      "customer": {
        "id": 207119551,
        "created_at": "2026-07-02T10:36:00-04:00",
        "updated_at": "2026-07-02T10:36:00-04:00",
        "first_name": "Bob",
        "last_name": "Norman",
        "orders_count": 1,
        "state": "disabled",
        "total_spent": "199.65",
        "last_order_id": 450789469,
        "note": null,
        "verified_email": true,
        "multipass_identifier": null,
        "tax_exempt": false,
        "tags": "Léon, Noël",
        "last_order_name": "#1001",
        "email": "bob.norman@mail.example.com",
        "phone": "+16136120707",
        "currency": "USD",
        "tax_exemptions": [],
        "email_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null
        },
        "sms_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null,
          "consent_collected_from": null
        },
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
    },
    {
      "id": 1002081543,
      "note": null,
      "email": null,
      "taxes_included": false,
      "currency": "USD",
      "invoice_sent_at": null,
      "created_at": "2023-12-31T19:00:00-05:00",
      "updated_at": "2023-12-31T19:00:00-05:00",
      "tax_exempt": false,
      "completed_at": null,
      "name": "#D4",
      "allow_discount_codes_in_checkout?": false,
      "b2b?": false,
      "status": "open",
      "line_items": [
        {
          "id": 315140064,
          "variant_id": 39072856,
          "product_id": 632910392,
          "title": "IPod Nano - 8GB",
          "variant_title": "Green",
          "sku": "IPOD2008GREEN",
          "vendor": "Apple",
          "quantity": 2,
          "requires_shipping": true,
          "taxable": true,
          "gift_card": false,
          "fulfillment_service": "manual",
          "grams": 567,
          "tax_lines": [
            {
              "rate": 0.04,
              "title": "GST",
              "price": "15.92"
            },
            {
              "rate": 0.08,
              "title": "Tax",
              "price": "31.84"
            }
          ],
          "applied_discount": null,
          "name": "IPod Nano - 8GB - Green",
          "properties": [],
          "custom": false,
          "price": "199.00",
          "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/315140064"
        },
        {
          "id": 634361719,
          "variant_id": 457924702,
          "product_id": 632910392,
          "title": "IPod Nano - 8GB",
          "variant_title": "Black",
          "sku": "IPOD2008BLACK",
          "vendor": "Apple",
          "quantity": 3,
          "requires_shipping": true,
          "taxable": true,
          "gift_card": false,
          "fulfillment_service": "manual",
          "grams": 567,
          "tax_lines": [
            {
              "rate": 0.08,
              "title": "Tax",
              "price": "47.76"
            },
            {
              "rate": 0.04,
              "title": "GST",
              "price": "23.88"
            }
          ],
          "applied_discount": null,
          "name": "IPod Nano - 8GB - Black",
          "properties": [],
          "custom": false,
          "price": "199.00",
          "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/634361719"
        }
      ],
      "api_client_id": 1354745,
      "shipping_address": null,
      "billing_address": null,
      "invoice_url": "https://jsmith.myshopify.com/548380009/invoices/9327747231c7a04573ad8dffb96ed3db",
      "created_on_api_version_handle": null,
      "applied_discount": null,
      "order_id": null,
      "shipping_line": null,
      "tax_lines": [
        {
          "rate": 0.04,
          "title": "GST",
          "price": "15.92"
        },
        {
          "rate": 0.08,
          "title": "Tax",
          "price": "47.76"
        },
        {
          "rate": 0.08,
          "title": "Tax",
          "price": "31.84"
        },
        {
          "rate": 0.04,
          "title": "GST",
          "price": "23.88"
        }
      ],
      "tags": "",
      "note_attributes": [],
      "total_price": "1114.40",
      "subtotal_price": "995.00",
      "total_tax": "119.40",
      "payment_terms": null,
      "presentment_currency": "USD",
      "total_line_items_price_set": {
        "shop_money": {
          "amount": "995.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "995.00",
          "currency_code": "USD"
        }
      },
      "total_price_set": {
        "shop_money": {
          "amount": "1114.40",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "1114.40",
          "currency_code": "USD"
        }
      },
      "subtotal_price_set": {
        "shop_money": {
          "amount": "995.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "995.00",
          "currency_code": "USD"
        }
      },
      "total_tax_set": {
        "shop_money": {
          "amount": "119.40",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "119.40",
          "currency_code": "USD"
        }
      },
      "total_discounts_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "total_shipping_price_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "total_additional_fees_set": null,
      "total_duties_set": null,
      "amount_due_now_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "amount_due_later_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "admin_graphql_api_id": "gid://shopify/DraftOrder/1002081543",
      "customer": {
        "id": 207119551,
        "created_at": "2026-07-02T10:36:00-04:00",
        "updated_at": "2026-07-02T10:36:00-04:00",
        "first_name": "Bob",
        "last_name": "Norman",
        "orders_count": 1,
        "state": "disabled",
        "total_spent": "199.65",
        "last_order_id": 450789469,
        "note": null,
        "verified_email": true,
        "multipass_identifier": null,
        "tax_exempt": false,
        "tags": "Léon, Noël",
        "last_order_name": "#1001",
        "email": "bob.norman@mail.example.com",
        "phone": "+16136120707",
        "currency": "USD",
        "tax_exemptions": [],
        "email_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null
        },
        "sms_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null,
          "consent_collected_from": null
        },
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
    },
    {
      "id": 1012750869,
      "note": "rush order",
      "email": "bob.norman@mail.example.com",
      "taxes_included": false,
      "currency": "USD",
      "invoice_sent_at": null,
      "created_at": "2026-07-02T10:36:00-04:00",
      "updated_at": "2026-07-02T10:36:00-04:00",
      "tax_exempt": false,
      "completed_at": null,
      "name": "#D2",
      "allow_discount_codes_in_checkout?": false,
      "b2b?": false,
      "status": "open",
      "line_items": [
        {
          "id": 294997122,
          "variant_id": 39072856,
          "product_id": 632910392,
          "title": "IPod Nano - 8GB",
          "variant_title": "Green",
          "sku": "IPOD2008GREEN",
          "vendor": "Apple",
          "quantity": 1,
          "requires_shipping": true,
          "taxable": true,
          "gift_card": false,
          "fulfillment_service": "manual",
          "grams": 567,
          "tax_lines": [
            {
              "rate": 0.04,
              "title": "GST",
              "price": "7.96"
            },
            {
              "rate": 0.08,
              "title": "Tax",
              "price": "15.92"
            }
          ],
          "applied_discount": null,
          "name": "IPod Nano - 8GB - Green",
          "properties": [],
          "custom": false,
          "price": "199.00",
          "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/294997122"
        }
      ],
      "api_client_id": 1354745,
      "shipping_address": null,
      "billing_address": null,
      "invoice_url": "https://jsmith.myshopify.com/548380009/invoices/f1df1a91d10a6noaddressapi",
      "created_on_api_version_handle": null,
      "applied_discount": null,
      "order_id": null,
      "shipping_line": {
        "custom": true,
        "handle": null,
        "title": "custom shipping",
        "price": "10.00"
      },
      "tax_lines": [
        {
          "rate": 0.04,
          "title": "GST",
          "price": "7.96"
        },
        {
          "rate": 0.08,
          "title": "Tax",
          "price": "15.92"
        }
      ],
      "tags": "",
      "note_attributes": [],
      "total_price": "232.88",
      "subtotal_price": "199.00",
      "total_tax": "23.88",
      "payment_terms": null,
      "presentment_currency": "USD",
      "total_line_items_price_set": {
        "shop_money": {
          "amount": "199.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "199.00",
          "currency_code": "USD"
        }
      },
      "total_price_set": {
        "shop_money": {
          "amount": "232.88",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "232.88",
          "currency_code": "USD"
        }
      },
      "subtotal_price_set": {
        "shop_money": {
          "amount": "199.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "199.00",
          "currency_code": "USD"
        }
      },
      "total_tax_set": {
        "shop_money": {
          "amount": "23.88",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "23.88",
          "currency_code": "USD"
        }
      },
      "total_discounts_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "total_shipping_price_set": {
        "shop_money": {
          "amount": "10.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "10.00",
          "currency_code": "USD"
        }
      },
      "total_additional_fees_set": null,
      "total_duties_set": null,
      "amount_due_now_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "amount_due_later_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "admin_graphql_api_id": "gid://shopify/DraftOrder/1012750869"
    },
    {
      "id": 1036704632,
      "note": null,
      "email": null,
      "taxes_included": false,
      "currency": "USD",
      "invoice_sent_at": null,
      "created_at": "2023-12-31T19:00:00-05:00",
      "updated_at": "2023-12-31T19:00:00-05:00",
      "tax_exempt": false,
      "completed_at": null,
      "name": "#D4",
      "allow_discount_codes_in_checkout?": false,
      "b2b?": false,
      "status": "open",
      "line_items": [
        {
          "id": 504047742,
          "variant_id": 39072856,
          "product_id": 632910392,
          "title": "IPod Nano - 8GB",
          "variant_title": "Green",
          "sku": "IPOD2008GREEN",
          "vendor": "Apple",
          "quantity": 1,
          "requires_shipping": true,
          "taxable": true,
          "gift_card": false,
          "fulfillment_service": "manual",
          "grams": 567,
          "tax_lines": [
            {
              "rate": 0.08,
              "title": "Tax",
              "price": "15.92"
            },
            {
              "rate": 0.04,
              "title": "GST",
              "price": "7.96"
            }
          ],
          "applied_discount": null,
          "name": "IPod Nano - 8GB - Green",
          "properties": [],
          "custom": false,
          "price": "199.00",
          "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/504047742"
        }
      ],
      "api_client_id": 1354745,
      "shipping_address": null,
      "billing_address": null,
      "invoice_url": "https://jsmith.myshopify.com/548380009/invoices/cac4c28ffa078f51efe6f1db2703ec23",
      "created_on_api_version_handle": null,
      "applied_discount": null,
      "order_id": null,
      "shipping_line": {
        "custom": true,
        "handle": null,
        "title": "Express Shipping",
        "price": "15.00"
      },
      "tax_lines": [
        {
          "rate": 0.08,
          "title": "Tax",
          "price": "15.92"
        },
        {
          "rate": 0.04,
          "title": "GST",
          "price": "7.96"
        }
      ],
      "tags": "",
      "note_attributes": [],
      "total_price": "237.88",
      "subtotal_price": "199.00",
      "total_tax": "23.88",
      "payment_terms": null,
      "presentment_currency": "USD",
      "total_line_items_price_set": {
        "shop_money": {
          "amount": "199.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "199.00",
          "currency_code": "USD"
        }
      },
      "total_price_set": {
        "shop_money": {
          "amount": "237.88",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "237.88",
          "currency_code": "USD"
        }
      },
      "subtotal_price_set": {
        "shop_money": {
          "amount": "199.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "199.00",
          "currency_code": "USD"
        }
      },
      "total_tax_set": {
        "shop_money": {
          "amount": "23.88",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "23.88",
          "currency_code": "USD"
        }
      },
      "total_discounts_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "total_shipping_price_set": {
        "shop_money": {
          "amount": "15.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "15.00",
          "currency_code": "USD"
        }
      },
      "total_additional_fees_set": null,
      "total_duties_set": null,
      "amount_due_now_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "amount_due_later_set": {
        "shop_money": {
          "amount": "0.00",
          "currency_code": "USD"
        },
        "presentment_money": {
          "amount": "0.00",
          "currency_code": "USD"
        }
      },
      "admin_graphql_api_id": "gid://shopify/DraftOrder/1036704632",
      "customer": {
        "id": 207119551,
        "created_at": "2026-07-02T10:36:00-04:00",
        "updated_at": "2026-07-02T10:36:00-04:00",
        "first_name": "Bob",
        "last_name": "Norman",
        "orders_count": 1,
        "state": "disabled",
        "total_spent": "199.65",
        "last_order_id": 450789469,
        "note": null,
        "verified_email": true,
        "multipass_identifier": null,
        "tax_exempt": false,
        "tags": "Léon, Noël",
        "last_order_name": "#1001",
        "email": "bob.norman@mail.example.com",
        "phone": "+16136120707",
        "currency": "USD",
        "tax_exemptions": [],
        "email_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null
        },
        "sms_marketing_consent": {
          "state": "not_subscribed",
          "opt_in_level": null,
          "consent_updated_at": null,
          "consent_collected_from": null
        },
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

* #### List all draft orders

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

  #### response

  ```json
  HTTP/1.1 200 OK{"draft_orders":[{"id":47884561,"note":null,"email":null,"taxes_included":false,"currency":"USD","invoice_sent_at":null,"created_at":"2023-12-31T19:00:00-05:00","updated_at":"2023-12-31T19:00:00-05:00","tax_exempt":false,"completed_at":null,"name":"#D3","allow_discount_codes_in_checkout?":false,"b2b?":false,"status":"open","line_items":[{"id":396451837,"variant_id":39072856,"product_id":632910392,"title":"IPod Nano - 8GB","variant_title":"Green","sku":"IPOD2008GREEN","vendor":"Apple","quantity":1,"requires_shipping":true,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":567,"tax_lines":[{"rate":0.08,"title":"Tax","price":"15.92"},{"rate":0.04,"title":"GST","price":"7.96"}],"applied_discount":null,"name":"IPod Nano - 8GB - Green","properties":[],"custom":false,"price":"199.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/396451837"},{"id":547778412,"variant_id":457924702,"product_id":632910392,"title":"IPod Nano - 8GB","variant_title":"Black","sku":"IPOD2008BLACK","vendor":"Apple","quantity":1,"requires_shipping":true,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":567,"tax_lines":[{"rate":0.04,"title":"GST","price":"7.96"},{"rate":0.08,"title":"Tax","price":"15.92"}],"applied_discount":null,"name":"IPod Nano - 8GB - Black","properties":[],"custom":false,"price":"199.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/547778412"}],"api_client_id":1354745,"shipping_address":null,"billing_address":null,"invoice_url":"https://jsmith.myshopify.com/548380009/invoices/05a560b8d92324c169cf8cec0154ffd2","created_on_api_version_handle":null,"applied_discount":null,"order_id":null,"shipping_line":null,"tax_lines":[{"rate":0.08,"title":"Tax","price":"15.92"},{"rate":0.04,"title":"GST","price":"7.96"},{"rate":0.04,"title":"GST","price":"7.96"},{"rate":0.08,"title":"Tax","price":"15.92"}],"tags":"","note_attributes":[],"total_price":"445.76","subtotal_price":"398.00","total_tax":"47.76","payment_terms":null,"presentment_currency":"USD","total_line_items_price_set":{"shop_money":{"amount":"398.00","currency_code":"USD"},"presentment_money":{"amount":"398.00","currency_code":"USD"}},"total_price_set":{"shop_money":{"amount":"445.76","currency_code":"USD"},"presentment_money":{"amount":"445.76","currency_code":"USD"}},"subtotal_price_set":{"shop_money":{"amount":"398.00","currency_code":"USD"},"presentment_money":{"amount":"398.00","currency_code":"USD"}},"total_tax_set":{"shop_money":{"amount":"47.76","currency_code":"USD"},"presentment_money":{"amount":"47.76","currency_code":"USD"}},"total_discounts_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"total_shipping_price_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"total_additional_fees_set":null,"total_duties_set":null,"amount_due_now_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"amount_due_later_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"admin_graphql_api_id":"gid://shopify/DraftOrder/47884561","customer":{"id":207119551,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","first_name":"Bob","last_name":"Norman","orders_count":1,"state":"disabled","total_spent":"199.65","last_order_id":450789469,"note":null,"verified_email":true,"multipass_identifier":null,"tax_exempt":false,"tags":"Léon, Noël","last_order_name":"#1001","email":"bob.norman@mail.example.com","phone":"+16136120707","currency":"USD","tax_exemptions":[],"email_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null},"sms_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null,"consent_collected_from":null},"admin_graphql_api_id":"gid://shopify/Customer/207119551","default_address":{"id":207119551,"customer_id":207119551,"first_name":null,"last_name":null,"company":null,"address1":"Chestnut Street 92","address2":"","city":"Louisville","province":"Kentucky","country":"United States","zip":"40202","phone":"555-625-1199","name":"","province_code":"KY","country_code":"US","country_name":"United States","default":true}}},{"id":72885271,"note":"rush order","email":"bob.norman@mail.example.com","taxes_included":false,"currency":"USD","invoice_sent_at":null,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","tax_exempt":false,"completed_at":null,"name":"#D1","allow_discount_codes_in_checkout?":false,"b2b?":false,"status":"completed","line_items":[{"id":498266019,"variant_id":39072856,"product_id":632910392,"title":"IPod Nano - 8GB","variant_title":"Green","sku":"IPOD2008GREEN","vendor":"Apple","quantity":2,"requires_shipping":true,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":567,"tax_lines":[{"rate":0.06,"title":"Tax","price":"23.88"}],"applied_discount":null,"name":"IPod Nano - 8GB - Green","properties":[],"custom":false,"price":"199.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/498266019"}],"api_client_id":1354745,"shipping_address":{"first_name":"Bob","address1":"Chestnut Street 92","phone":"+1(502)-459-2181","city":"Louisville","zip":"40202","province":"Kentucky","country":"United States","last_name":"Norman","address2":"","company":null,"latitude":45.41634,"longitude":-75.6868,"name":"Bob Norman","country_code":"US","province_code":"KY"},"billing_address":{"first_name":"Bob","address1":"Chestnut Street 92","phone":"+1(502)-459-2181","city":"Louisville","zip":"40202","province":"Kentucky","country":"United States","last_name":"Norman","address2":"","company":null,"latitude":45.41634,"longitude":-75.6868,"name":"Bob Norman","country_code":"US","province_code":"KY"},"invoice_url":"https://jsmith.myshopify.com/548380009/invoices/f945c7e2b158dbb69fa642cb8d79171f","created_on_api_version_handle":null,"applied_discount":null,"order_id":450789469,"shipping_line":{"custom":true,"handle":null,"title":"custom shipping","price":"10.00"},"tax_lines":[{"rate":0.06,"title":"Tax","price":"23.88"}],"tags":"","note_attributes":[],"total_price":"431.88","subtotal_price":"398.00","total_tax":"23.88","payment_terms":null,"presentment_currency":"USD","total_line_items_price_set":{"shop_money":{"amount":"398.00","currency_code":"USD"},"presentment_money":{"amount":"398.00","currency_code":"USD"}},"total_price_set":{"shop_money":{"amount":"431.88","currency_code":"USD"},"presentment_money":{"amount":"431.88","currency_code":"USD"}},"subtotal_price_set":{"shop_money":{"amount":"398.00","currency_code":"USD"},"presentment_money":{"amount":"398.00","currency_code":"USD"}},"total_tax_set":{"shop_money":{"amount":"23.88","currency_code":"USD"},"presentment_money":{"amount":"23.88","currency_code":"USD"}},"total_discounts_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"total_shipping_price_set":{"shop_money":{"amount":"10.00","currency_code":"USD"},"presentment_money":{"amount":"10.00","currency_code":"USD"}},"total_additional_fees_set":null,"total_duties_set":null,"amount_due_now_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"amount_due_later_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"admin_graphql_api_id":"gid://shopify/DraftOrder/72885271","customer":{"id":207119551,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","first_name":"Bob","last_name":"Norman","orders_count":1,"state":"disabled","total_spent":"199.65","last_order_id":450789469,"note":null,"verified_email":true,"multipass_identifier":null,"tax_exempt":false,"tags":"Léon, Noël","last_order_name":"#1001","email":"bob.norman@mail.example.com","phone":"+16136120707","currency":"USD","tax_exemptions":[],"email_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null},"sms_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null,"consent_collected_from":null},"admin_graphql_api_id":"gid://shopify/Customer/207119551","default_address":{"id":207119551,"customer_id":207119551,"first_name":null,"last_name":null,"company":null,"address1":"Chestnut Street 92","address2":"","city":"Louisville","province":"Kentucky","country":"United States","zip":"40202","phone":"555-625-1199","name":"","province_code":"KY","country_code":"US","country_name":"United States","default":true}}},{"id":256700579,"note":null,"email":null,"taxes_included":false,"currency":"USD","invoice_sent_at":null,"created_at":"2023-12-31T19:00:00-05:00","updated_at":"2023-12-31T19:00:00-05:00","tax_exempt":false,"completed_at":null,"name":"#D4","allow_discount_codes_in_checkout?":false,"b2b?":false,"status":"open","line_items":[{"id":164272150,"variant_id":39072856,"product_id":632910392,"title":"IPod Nano - 8GB","variant_title":"Green","sku":"IPOD2008GREEN","vendor":"Apple","quantity":1,"requires_shipping":true,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":567,"tax_lines":[{"rate":0.08,"title":"Tax","price":"14.33"},{"rate":0.04,"title":"GST","price":"7.16"}],"applied_discount":null,"name":"IPod Nano - 8GB - Green","properties":[],"custom":false,"price":"199.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/164272150"}],"api_client_id":1354745,"shipping_address":null,"billing_address":null,"invoice_url":"https://jsmith.myshopify.com/548380009/invoices/966f65dca73e605f446c569fd1234fe2","created_on_api_version_handle":null,"applied_discount":{"description":"Special discount","value":"10.0","title":"Holiday Sale","amount":"19.90","value_type":"percentage"},"order_id":null,"shipping_line":null,"tax_lines":[{"rate":0.08,"title":"Tax","price":"14.33"},{"rate":0.04,"title":"GST","price":"7.16"}],"tags":"","note_attributes":[],"total_price":"200.59","subtotal_price":"179.10","total_tax":"21.49","payment_terms":null,"presentment_currency":"USD","total_line_items_price_set":{"shop_money":{"amount":"199.00","currency_code":"USD"},"presentment_money":{"amount":"199.00","currency_code":"USD"}},"total_price_set":{"shop_money":{"amount":"200.59","currency_code":"USD"},"presentment_money":{"amount":"200.59","currency_code":"USD"}},"subtotal_price_set":{"shop_money":{"amount":"179.10","currency_code":"USD"},"presentment_money":{"amount":"179.10","currency_code":"USD"}},"total_tax_set":{"shop_money":{"amount":"21.49","currency_code":"USD"},"presentment_money":{"amount":"21.49","currency_code":"USD"}},"total_discounts_set":{"shop_money":{"amount":"19.90","currency_code":"USD"},"presentment_money":{"amount":"19.90","currency_code":"USD"}},"total_shipping_price_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"total_additional_fees_set":null,"total_duties_set":null,"amount_due_now_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"amount_due_later_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"admin_graphql_api_id":"gid://shopify/DraftOrder/256700579","customer":{"id":207119551,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","first_name":"Bob","last_name":"Norman","orders_count":1,"state":"disabled","total_spent":"199.65","last_order_id":450789469,"note":null,"verified_email":true,"multipass_identifier":null,"tax_exempt":false,"tags":"Léon, Noël","last_order_name":"#1001","email":"bob.norman@mail.example.com","phone":"+16136120707","currency":"USD","tax_exemptions":[],"email_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null},"sms_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null,"consent_collected_from":null},"admin_graphql_api_id":"gid://shopify/Customer/207119551","default_address":{"id":207119551,"customer_id":207119551,"first_name":null,"last_name":null,"company":null,"address1":"Chestnut Street 92","address2":"","city":"Louisville","province":"Kentucky","country":"United States","zip":"40202","phone":"555-625-1199","name":"","province_code":"KY","country_code":"US","country_name":"United States","default":true}}},{"id":508385801,"note":null,"email":null,"taxes_included":false,"currency":"USD","invoice_sent_at":null,"created_at":"2023-12-31T19:00:00-05:00","updated_at":"2023-12-31T19:00:00-05:00","tax_exempt":false,"completed_at":null,"name":"#D4","allow_discount_codes_in_checkout?":false,"b2b?":false,"status":"open","line_items":[{"id":986473298,"variant_id":39072856,"product_id":632910392,"title":"IPod Nano - 8GB","variant_title":"Green","sku":"IPOD2008GREEN","vendor":"Apple","quantity":1,"requires_shipping":true,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":567,"tax_lines":[{"rate":0.04,"title":"GST","price":"2.00"},{"rate":0.08,"title":"Tax","price":"4.00"}],"applied_discount":null,"name":"IPod Nano - 8GB - Green","properties":[],"custom":false,"price":"50.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/986473298"}],"api_client_id":1354745,"shipping_address":null,"billing_address":null,"invoice_url":"https://jsmith.myshopify.com/548380009/invoices/82e7e23cf49deb86d398d26cc037d958","created_on_api_version_handle":null,"applied_discount":null,"order_id":null,"shipping_line":null,"tax_lines":[{"rate":0.04,"title":"GST","price":"2.00"},{"rate":0.08,"title":"Tax","price":"4.00"}],"tags":"","note_attributes":[],"total_price":"56.00","subtotal_price":"50.00","total_tax":"6.00","payment_terms":null,"presentment_currency":"USD","total_line_items_price_set":{"shop_money":{"amount":"50.00","currency_code":"USD"},"presentment_money":{"amount":"50.00","currency_code":"USD"}},"total_price_set":{"shop_money":{"amount":"56.00","currency_code":"USD"},"presentment_money":{"amount":"56.00","currency_code":"USD"}},"subtotal_price_set":{"shop_money":{"amount":"50.00","currency_code":"USD"},"presentment_money":{"amount":"50.00","currency_code":"USD"}},"total_tax_set":{"shop_money":{"amount":"6.00","currency_code":"USD"},"presentment_money":{"amount":"6.00","currency_code":"USD"}},"total_discounts_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"total_shipping_price_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"total_additional_fees_set":null,"total_duties_set":null,"amount_due_now_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"amount_due_later_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"admin_graphql_api_id":"gid://shopify/DraftOrder/508385801","customer":{"id":207119551,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","first_name":"Bob","last_name":"Norman","orders_count":1,"state":"disabled","total_spent":"199.65","last_order_id":450789469,"note":null,"verified_email":true,"multipass_identifier":null,"tax_exempt":false,"tags":"Léon, Noël","last_order_name":"#1001","email":"bob.norman@mail.example.com","phone":"+16136120707","currency":"USD","tax_exemptions":[],"email_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null},"sms_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null,"consent_collected_from":null},"admin_graphql_api_id":"gid://shopify/Customer/207119551","default_address":{"id":207119551,"customer_id":207119551,"first_name":null,"last_name":null,"company":null,"address1":"Chestnut Street 92","address2":"","city":"Louisville","province":"Kentucky","country":"United States","zip":"40202","phone":"555-625-1199","name":"","province_code":"KY","country_code":"US","country_name":"United States","default":true}}},{"id":622762746,"note":"rush order","email":"bob.norman@mail.example.com","taxes_included":false,"currency":"USD","invoice_sent_at":null,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","tax_exempt":false,"completed_at":null,"name":"#D1","allow_discount_codes_in_checkout?":false,"b2b?":false,"status":"open","line_items":[{"id":466157049,"variant_id":39072856,"product_id":632910392,"title":"IPod Nano - 8GB","variant_title":"Green","sku":"IPOD2008GREEN","vendor":"Apple","quantity":1,"requires_shipping":true,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":567,"tax_lines":[{"rate":0.06,"title":"Tax","price":"11.94"}],"applied_discount":null,"name":"IPod Nano - 8GB - Green","properties":[],"custom":false,"price":"199.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/466157049"},{"id":605833968,"variant_id":null,"product_id":null,"title":"IPod Nano Engraving","variant_title":null,"sku":"IPODENGRAVING","vendor":null,"quantity":1,"requires_shipping":false,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":0,"tax_lines":[{"rate":0.06,"title":"Tax","price":"1.80"}],"applied_discount":null,"name":"IPod Nano Engraving","properties":[],"custom":true,"price":"30.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/605833968"},{"id":783764327,"variant_id":457924702,"product_id":632910392,"title":"IPod Nano - 8GB","variant_title":"Black","sku":"IPOD2008BLACK","vendor":"Apple","quantity":3,"requires_shipping":true,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":567,"tax_lines":[{"rate":0.06,"title":"Tax","price":"35.82"}],"applied_discount":null,"name":"IPod Nano - 8GB - Black","properties":[],"custom":false,"price":"199.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/783764327"}],"api_client_id":1354745,"shipping_address":{"first_name":"Bob","address1":"Chestnut Street 92","phone":"+1(502)-459-2181","city":"Louisville","zip":"40202","province":"Kentucky","country":"United States","last_name":"Norman","address2":"","company":null,"latitude":45.41634,"longitude":-75.6868,"name":"Bob Norman","country_code":"US","province_code":"KY"},"billing_address":{"first_name":"Bob","address1":"Chestnut Street 92","phone":"+1(502)-459-2181","city":"Louisville","zip":"40202","province":"Kentucky","country":"United States","last_name":"Norman","address2":"","company":null,"latitude":45.41634,"longitude":-75.6868,"name":"Bob Norman","country_code":"US","province_code":"KY"},"invoice_url":"https://jsmith.myshopify.com/548380009/invoices/f1df1a91d10a6d7704cf2f0315461api","created_on_api_version_handle":null,"applied_discount":null,"order_id":null,"shipping_line":{"custom":true,"handle":null,"title":"custom shipping","price":"10.00"},"tax_lines":[{"rate":0.06,"title":"Tax","price":"1.80"},{"rate":0.06,"title":"Tax","price":"35.82"},{"rate":0.06,"title":"Tax","price":"11.94"}],"tags":"","note_attributes":[],"total_price":"885.56","subtotal_price":"826.00","total_tax":"49.56","payment_terms":null,"presentment_currency":"USD","total_line_items_price_set":{"shop_money":{"amount":"826.00","currency_code":"USD"},"presentment_money":{"amount":"826.00","currency_code":"USD"}},"total_price_set":{"shop_money":{"amount":"885.56","currency_code":"USD"},"presentment_money":{"amount":"885.56","currency_code":"USD"}},"subtotal_price_set":{"shop_money":{"amount":"826.00","currency_code":"USD"},"presentment_money":{"amount":"826.00","currency_code":"USD"}},"total_tax_set":{"shop_money":{"amount":"49.56","currency_code":"USD"},"presentment_money":{"amount":"49.56","currency_code":"USD"}},"total_discounts_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"total_shipping_price_set":{"shop_money":{"amount":"10.00","currency_code":"USD"},"presentment_money":{"amount":"10.00","currency_code":"USD"}},"total_additional_fees_set":null,"total_duties_set":null,"amount_due_now_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"amount_due_later_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"admin_graphql_api_id":"gid://shopify/DraftOrder/622762746","customer":{"id":207119551,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","first_name":"Bob","last_name":"Norman","orders_count":1,"state":"disabled","total_spent":"199.65","last_order_id":450789469,"note":null,"verified_email":true,"multipass_identifier":null,"tax_exempt":false,"tags":"Léon, Noël","last_order_name":"#1001","email":"bob.norman@mail.example.com","phone":"+16136120707","currency":"USD","tax_exemptions":[],"email_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null},"sms_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null,"consent_collected_from":null},"admin_graphql_api_id":"gid://shopify/Customer/207119551","default_address":{"id":207119551,"customer_id":207119551,"first_name":null,"last_name":null,"company":null,"address1":"Chestnut Street 92","address2":"","city":"Louisville","province":"Kentucky","country":"United States","zip":"40202","phone":"555-625-1199","name":"","province_code":"KY","country_code":"US","country_name":"United States","default":true}}},{"id":691042898,"note":"rush order","email":"bob.norman@mail.example.com","taxes_included":false,"currency":"USD","invoice_sent_at":"2016-12-31T19:00:00-05:00","created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","tax_exempt":false,"completed_at":"2016-12-31T19:00:00-05:00","name":"#D1","allow_discount_codes_in_checkout?":false,"b2b?":false,"status":"completed","line_items":[{"id":158115779,"variant_id":39072856,"product_id":632910392,"title":"IPod Nano - 8GB","variant_title":"Green","sku":"IPOD2008GREEN","vendor":"Apple","quantity":1,"requires_shipping":true,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":567,"tax_lines":[{"rate":0.06,"title":"Tax","price":"11.94"}],"applied_discount":null,"name":"IPod Nano - 8GB - Green","properties":[],"custom":false,"price":"199.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/158115779"}],"api_client_id":755357713,"shipping_address":{"first_name":"Bob","address1":"Chestnut Street 92","phone":"+1(502)-459-2181","city":"Louisville","zip":"40202","province":"Kentucky","country":"United States","last_name":"Norman","address2":"","company":null,"latitude":45.41634,"longitude":-75.6868,"name":"Bob Norman","country_code":"US","province_code":"KY"},"billing_address":{"first_name":"Bob","address1":"Chestnut Street 92","phone":"+1(502)-459-2181","city":"Louisville","zip":"40202","province":"Kentucky","country":"United States","last_name":"Norman","address2":"","company":null,"latitude":45.41634,"longitude":-75.6868,"name":"Bob Norman","country_code":"US","province_code":"KY"},"invoice_url":"https://jsmith.myshopify.com/548380009/invoices/56dd92fb7adc1a2c38402b1aab15b2f4","created_on_api_version_handle":"unstable","applied_discount":null,"order_id":450789469,"shipping_line":{"custom":true,"handle":null,"title":"custom shipping","price":"10.00"},"tax_lines":[{"rate":0.06,"title":"Tax","price":"11.94"}],"tags":"","note_attributes":[],"total_price":"220.94","subtotal_price":"199.00","total_tax":"11.94","payment_terms":null,"presentment_currency":"USD","total_line_items_price_set":{"shop_money":{"amount":"199.00","currency_code":"USD"},"presentment_money":{"amount":"199.00","currency_code":"USD"}},"total_price_set":{"shop_money":{"amount":"220.94","currency_code":"USD"},"presentment_money":{"amount":"220.94","currency_code":"USD"}},"subtotal_price_set":{"shop_money":{"amount":"199.00","currency_code":"USD"},"presentment_money":{"amount":"199.00","currency_code":"USD"}},"total_tax_set":{"shop_money":{"amount":"11.94","currency_code":"USD"},"presentment_money":{"amount":"11.94","currency_code":"USD"}},"total_discounts_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"total_shipping_price_set":{"shop_money":{"amount":"10.00","currency_code":"USD"},"presentment_money":{"amount":"10.00","currency_code":"USD"}},"total_additional_fees_set":null,"total_duties_set":null,"amount_due_now_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"amount_due_later_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"admin_graphql_api_id":"gid://shopify/DraftOrder/691042898","customer":{"id":207119551,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","first_name":"Bob","last_name":"Norman","orders_count":1,"state":"disabled","total_spent":"199.65","last_order_id":450789469,"note":null,"verified_email":true,"multipass_identifier":null,"tax_exempt":false,"tags":"Léon, Noël","last_order_name":"#1001","email":"bob.norman@mail.example.com","phone":"+16136120707","currency":"USD","tax_exemptions":[],"email_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null},"sms_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null,"consent_collected_from":null},"admin_graphql_api_id":"gid://shopify/Customer/207119551","default_address":{"id":207119551,"customer_id":207119551,"first_name":null,"last_name":null,"company":null,"address1":"Chestnut Street 92","address2":"","city":"Louisville","province":"Kentucky","country":"United States","zip":"40202","phone":"555-625-1199","name":"","province_code":"KY","country_code":"US","country_name":"United States","default":true}}},{"id":728442221,"note":null,"email":null,"taxes_included":false,"currency":"USD","invoice_sent_at":null,"created_at":"2023-12-31T19:00:00-05:00","updated_at":"2023-12-31T19:00:00-05:00","tax_exempt":false,"completed_at":null,"name":"#D4","allow_discount_codes_in_checkout?":false,"b2b?":false,"status":"open","line_items":[{"id":508031037,"variant_id":39072856,"product_id":632910392,"title":"IPod Nano - 8GB","variant_title":"Green","sku":"IPOD2008GREEN","vendor":"Apple","quantity":1,"requires_shipping":true,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":567,"tax_lines":[{"rate":0.04,"title":"GST","price":"7.96"},{"rate":0.08,"title":"Tax","price":"15.92"}],"applied_discount":null,"name":"IPod Nano - 8GB - Green","properties":[],"custom":false,"price":"199.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/508031037"}],"api_client_id":1354745,"shipping_address":{"first_name":"John","address1":"123 Test St","phone":null,"city":"Ottawa","zip":"K1A 0A1","province":"Ontario","country":"Canada","last_name":"Doe","address2":"","company":"","latitude":null,"longitude":null,"name":"John Doe","country_code":"CA","province_code":"ON"},"billing_address":null,"invoice_url":"https://jsmith.myshopify.com/548380009/invoices/9fccc075645d9a60dfafdeef758b7153","created_on_api_version_handle":null,"applied_discount":null,"order_id":null,"shipping_line":null,"tax_lines":[{"rate":0.04,"title":"GST","price":"7.96"},{"rate":0.08,"title":"Tax","price":"15.92"}],"tags":"","note_attributes":[],"total_price":"222.88","subtotal_price":"199.00","total_tax":"23.88","payment_terms":null,"presentment_currency":"USD","total_line_items_price_set":{"shop_money":{"amount":"199.00","currency_code":"USD"},"presentment_money":{"amount":"199.00","currency_code":"USD"}},"total_price_set":{"shop_money":{"amount":"222.88","currency_code":"USD"},"presentment_money":{"amount":"222.88","currency_code":"USD"}},"subtotal_price_set":{"shop_money":{"amount":"199.00","currency_code":"USD"},"presentment_money":{"amount":"199.00","currency_code":"USD"}},"total_tax_set":{"shop_money":{"amount":"23.88","currency_code":"USD"},"presentment_money":{"amount":"23.88","currency_code":"USD"}},"total_discounts_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"total_shipping_price_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"total_additional_fees_set":null,"total_duties_set":null,"amount_due_now_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"amount_due_later_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"admin_graphql_api_id":"gid://shopify/DraftOrder/728442221","customer":{"id":207119551,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","first_name":"Bob","last_name":"Norman","orders_count":1,"state":"disabled","total_spent":"199.65","last_order_id":450789469,"note":null,"verified_email":true,"multipass_identifier":null,"tax_exempt":false,"tags":"Léon, Noël","last_order_name":"#1001","email":"bob.norman@mail.example.com","phone":"+16136120707","currency":"USD","tax_exemptions":[],"email_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null},"sms_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null,"consent_collected_from":null},"admin_graphql_api_id":"gid://shopify/Customer/207119551","default_address":{"id":207119551,"customer_id":207119551,"first_name":null,"last_name":null,"company":null,"address1":"Chestnut Street 92","address2":"","city":"Louisville","province":"Kentucky","country":"United States","zip":"40202","phone":"555-625-1199","name":"","province_code":"KY","country_code":"US","country_name":"United States","default":true}}},{"id":783426003,"note":null,"email":"bob.norman@mail.example.com","taxes_included":false,"currency":"USD","invoice_sent_at":null,"created_at":"2023-12-31T19:00:00-05:00","updated_at":"2023-12-31T19:00:00-05:00","tax_exempt":false,"completed_at":null,"name":"#D1","allow_discount_codes_in_checkout?":false,"b2b?":false,"status":"open","line_items":[{"id":419321901,"variant_id":39072856,"product_id":632910392,"title":"IPod Nano - 8GB","variant_title":"Green","sku":"IPOD2008GREEN","vendor":"Apple","quantity":1,"requires_shipping":true,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":567,"tax_lines":[{"rate":0.06,"title":"Tax","price":"11.94"}],"applied_discount":null,"name":"IPod Nano - 8GB - Green","properties":[],"custom":false,"price":"199.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/419321901"}],"api_client_id":1354745,"shipping_address":{"first_name":"Bob","address1":"Chestnut Street 92","phone":"+1(502)-459-2181","city":"Louisville","zip":"40202","province":"Kentucky","country":"United States","last_name":"Norman","address2":"","company":null,"latitude":45.41634,"longitude":-75.6868,"name":"Bob Norman","country_code":"US","province_code":"KY"},"billing_address":{"first_name":"Bob","address1":"Chestnut Street 92","phone":"+1(502)-459-2181","city":"Louisville","zip":"40202","province":"Kentucky","country":"United States","last_name":"Norman","address2":"","company":null,"latitude":45.41634,"longitude":-75.6868,"name":"Bob Norman","country_code":"US","province_code":"KY"},"invoice_url":"https://jsmith.myshopify.com/548380009/invoices/f1df1a91d10a6d7704cf2f0315461208","created_on_api_version_handle":null,"applied_discount":null,"order_id":null,"shipping_line":{"custom":true,"handle":null,"title":"custom shipping","price":"10.00"},"tax_lines":[{"rate":0.06,"title":"Tax","price":"11.94"}],"tags":"","note_attributes":[],"total_price":"220.94","subtotal_price":"199.00","total_tax":"11.94","payment_terms":null,"presentment_currency":"USD","total_line_items_price_set":{"shop_money":{"amount":"199.00","currency_code":"USD"},"presentment_money":{"amount":"199.00","currency_code":"USD"}},"total_price_set":{"shop_money":{"amount":"220.94","currency_code":"USD"},"presentment_money":{"amount":"220.94","currency_code":"USD"}},"subtotal_price_set":{"shop_money":{"amount":"199.00","currency_code":"USD"},"presentment_money":{"amount":"199.00","currency_code":"USD"}},"total_tax_set":{"shop_money":{"amount":"11.94","currency_code":"USD"},"presentment_money":{"amount":"11.94","currency_code":"USD"}},"total_discounts_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"total_shipping_price_set":{"shop_money":{"amount":"10.00","currency_code":"USD"},"presentment_money":{"amount":"10.00","currency_code":"USD"}},"total_additional_fees_set":null,"total_duties_set":null,"amount_due_now_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"amount_due_later_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"admin_graphql_api_id":"gid://shopify/DraftOrder/783426003","customer":{"id":207119551,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","first_name":"Bob","last_name":"Norman","orders_count":1,"state":"disabled","total_spent":"199.65","last_order_id":450789469,"note":null,"verified_email":true,"multipass_identifier":null,"tax_exempt":false,"tags":"Léon, Noël","last_order_name":"#1001","email":"bob.norman@mail.example.com","phone":"+16136120707","currency":"USD","tax_exemptions":[],"email_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null},"sms_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null,"consent_collected_from":null},"admin_graphql_api_id":"gid://shopify/Customer/207119551","default_address":{"id":207119551,"customer_id":207119551,"first_name":null,"last_name":null,"company":null,"address1":"Chestnut Street 92","address2":"","city":"Louisville","province":"Kentucky","country":"United States","zip":"40202","phone":"555-625-1199","name":"","province_code":"KY","country_code":"US","country_name":"United States","default":true}}},{"id":814621489,"note":null,"email":null,"taxes_included":false,"currency":"USD","invoice_sent_at":null,"created_at":"2023-12-31T19:00:00-05:00","updated_at":"2023-12-31T19:00:00-05:00","tax_exempt":false,"completed_at":null,"name":"#D4","allow_discount_codes_in_checkout?":false,"b2b?":false,"status":"open","line_items":[{"id":190124544,"variant_id":39072856,"product_id":632910392,"title":"IPod Nano - 8GB","variant_title":"Green","sku":"IPOD2008GREEN","vendor":"Apple","quantity":1,"requires_shipping":true,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":567,"tax_lines":[{"rate":0.08,"title":"Tax","price":"15.92"},{"rate":0.04,"title":"GST","price":"7.96"}],"applied_discount":null,"name":"IPod Nano - 8GB - Green","properties":[],"custom":false,"price":"199.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/190124544"}],"api_client_id":1354745,"shipping_address":null,"billing_address":null,"invoice_url":"https://jsmith.myshopify.com/548380009/invoices/afb4c5626c5afd22d0056eabeee287b0","created_on_api_version_handle":null,"applied_discount":null,"order_id":null,"shipping_line":null,"tax_lines":[{"rate":0.08,"title":"Tax","price":"15.92"},{"rate":0.04,"title":"GST","price":"7.96"}],"tags":"","note_attributes":[],"total_price":"222.88","subtotal_price":"199.00","total_tax":"23.88","payment_terms":null,"presentment_currency":"USD","total_line_items_price_set":{"shop_money":{"amount":"199.00","currency_code":"USD"},"presentment_money":{"amount":"199.00","currency_code":"USD"}},"total_price_set":{"shop_money":{"amount":"222.88","currency_code":"USD"},"presentment_money":{"amount":"222.88","currency_code":"USD"}},"subtotal_price_set":{"shop_money":{"amount":"199.00","currency_code":"USD"},"presentment_money":{"amount":"199.00","currency_code":"USD"}},"total_tax_set":{"shop_money":{"amount":"23.88","currency_code":"USD"},"presentment_money":{"amount":"23.88","currency_code":"USD"}},"total_discounts_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"total_shipping_price_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"total_additional_fees_set":null,"total_duties_set":null,"amount_due_now_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"amount_due_later_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"admin_graphql_api_id":"gid://shopify/DraftOrder/814621489","customer":{"id":207119551,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","first_name":"Bob","last_name":"Norman","orders_count":1,"state":"disabled","total_spent":"199.65","last_order_id":450789469,"note":null,"verified_email":true,"multipass_identifier":null,"tax_exempt":false,"tags":"Léon, Noël","last_order_name":"#1001","email":"bob.norman@mail.example.com","phone":"+16136120707","currency":"USD","tax_exemptions":[],"email_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null},"sms_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null,"consent_collected_from":null},"admin_graphql_api_id":"gid://shopify/Customer/207119551","default_address":{"id":207119551,"customer_id":207119551,"first_name":null,"last_name":null,"company":null,"address1":"Chestnut Street 92","address2":"","city":"Louisville","province":"Kentucky","country":"United States","zip":"40202","phone":"555-625-1199","name":"","province_code":"KY","country_code":"US","country_name":"United States","default":true}}},{"id":994118539,"note":"rush order","email":"bob.norman@mail.example.com","taxes_included":false,"currency":"USD","invoice_sent_at":null,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","tax_exempt":false,"completed_at":null,"name":"#D2","allow_discount_codes_in_checkout?":false,"b2b?":false,"status":"open","line_items":[{"id":994118539,"variant_id":39072856,"product_id":632910392,"title":"IPod Nano - 8GB","variant_title":"Green","sku":"IPOD2008GREEN","vendor":"Apple","quantity":1,"requires_shipping":true,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":567,"tax_lines":[{"rate":0.06,"title":"Tax","price":"11.64"}],"applied_discount":null,"name":"IPod Nano - 8GB - Green","properties":[],"custom":false,"price":"199.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/994118539"}],"api_client_id":1354745,"shipping_address":{"first_name":"Bob","address1":"Chestnut Street 92","phone":"+1(502)-459-2181","city":"Louisville","zip":"40202","province":"Kentucky","country":"United States","last_name":"Norman","address2":"","company":null,"latitude":45.41634,"longitude":-75.6868,"name":"Bob Norman","country_code":"US","province_code":"KY"},"billing_address":{"first_name":"Bob","address1":"Chestnut Street 92","phone":"+1(502)-459-2181","city":"Louisville","zip":"40202","province":"Kentucky","country":"United States","last_name":"Norman","address2":"","company":null,"latitude":45.41634,"longitude":-75.6868,"name":"Bob Norman","country_code":"US","province_code":"KY"},"invoice_url":"https://jsmith.myshopify.com/548380009/invoices/ba8dcf6c022ccad3d47e3909e378e33f","created_on_api_version_handle":null,"applied_discount":{"description":"$5promo","value":"5.0","title":"$5promo","amount":"5.00","value_type":"fixed_amount"},"order_id":null,"shipping_line":{"custom":false,"handle":"eyJhbGciOiJIUzI1NiJ9.eyJ0aXRsZSI6IlVQUyBHcm91bmQiLCJjb2RlIjoiMyIsInNvdXJjZSI6InVwcyIsInByaWNlIjoiMTIuMjUiLCJjdXJyZW5jeSI6IlVTRCIsInByaWNlX3ByZXNlbnRtZW50IjoiMTIuMjUiLCJjdXJyZW5jeV9wcmVzZW50bWVudCI6IlVTRCIsImVzdGltYXRlZF9kZWxpdmVyeV90aW1lX3JhbmdlIjpudWxsLCJncm91cF9pZCI6bnVsbH0.5rCkHw9aNgCeQZi3Tf45S-PbW9JJd6PC5ZEapMVgIYY","title":"UPS Ground","price":"12.25"},"tax_lines":[{"rate":0.06,"title":"Tax","price":"11.64"}],"tags":"Wholesale","note_attributes":[],"total_price":"217.89","subtotal_price":"194.00","total_tax":"11.64","payment_terms":{"id":1054663032,"payment_terms_name":"Due on receipt","payment_terms_type":"receipt","due_in_days":null,"created_at":"2020-12-31T19:00:00-05:00","updated_at":"2020-12-31T19:00:00-05:00","payment_schedules":[{"id":247860422,"created_at":"2020-12-31T19:00:00-05:00","updated_at":"2020-12-31T19:00:00-05:00","payment_terms_id":1054663032,"reference_id":994118539,"reference_type":"DraftOrder","issued_at":null,"due_at":"2020-12-31T19:00:00-05:00","completed_at":null,"amount":"217.89","currency":"USD","total_price":"217.89","total_price_currency":"USD","balance_due":"217.89","balance_due_currency":"USD","total_balance":"217.89","total_balance_currency":"USD","outstanding_balance":"217.89","outstanding_balance_currency":"USD"}],"can_pay_early":true},"presentment_currency":"USD","total_line_items_price_set":{"shop_money":{"amount":"199.00","currency_code":"USD"},"presentment_money":{"amount":"199.00","currency_code":"USD"}},"total_price_set":{"shop_money":{"amount":"217.89","currency_code":"USD"},"presentment_money":{"amount":"217.89","currency_code":"USD"}},"subtotal_price_set":{"shop_money":{"amount":"194.00","currency_code":"USD"},"presentment_money":{"amount":"194.00","currency_code":"USD"}},"total_tax_set":{"shop_money":{"amount":"11.64","currency_code":"USD"},"presentment_money":{"amount":"11.64","currency_code":"USD"}},"total_discounts_set":{"shop_money":{"amount":"5.00","currency_code":"USD"},"presentment_money":{"amount":"5.00","currency_code":"USD"}},"total_shipping_price_set":{"shop_money":{"amount":"12.25","currency_code":"USD"},"presentment_money":{"amount":"12.25","currency_code":"USD"}},"total_additional_fees_set":null,"total_duties_set":null,"amount_due_now_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"amount_due_later_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"admin_graphql_api_id":"gid://shopify/DraftOrder/994118539","customer":{"id":207119551,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","first_name":"Bob","last_name":"Norman","orders_count":1,"state":"disabled","total_spent":"199.65","last_order_id":450789469,"note":null,"verified_email":true,"multipass_identifier":null,"tax_exempt":false,"tags":"Léon, Noël","last_order_name":"#1001","email":"bob.norman@mail.example.com","phone":"+16136120707","currency":"USD","tax_exemptions":[],"email_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null},"sms_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null,"consent_collected_from":null},"admin_graphql_api_id":"gid://shopify/Customer/207119551","default_address":{"id":207119551,"customer_id":207119551,"first_name":null,"last_name":null,"company":null,"address1":"Chestnut Street 92","address2":"","city":"Louisville","province":"Kentucky","country":"United States","zip":"40202","phone":"555-625-1199","name":"","province_code":"KY","country_code":"US","country_name":"United States","default":true}}},{"id":1002081543,"note":null,"email":null,"taxes_included":false,"currency":"USD","invoice_sent_at":null,"created_at":"2023-12-31T19:00:00-05:00","updated_at":"2023-12-31T19:00:00-05:00","tax_exempt":false,"completed_at":null,"name":"#D4","allow_discount_codes_in_checkout?":false,"b2b?":false,"status":"open","line_items":[{"id":315140064,"variant_id":39072856,"product_id":632910392,"title":"IPod Nano - 8GB","variant_title":"Green","sku":"IPOD2008GREEN","vendor":"Apple","quantity":2,"requires_shipping":true,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":567,"tax_lines":[{"rate":0.04,"title":"GST","price":"15.92"},{"rate":0.08,"title":"Tax","price":"31.84"}],"applied_discount":null,"name":"IPod Nano - 8GB - Green","properties":[],"custom":false,"price":"199.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/315140064"},{"id":634361719,"variant_id":457924702,"product_id":632910392,"title":"IPod Nano - 8GB","variant_title":"Black","sku":"IPOD2008BLACK","vendor":"Apple","quantity":3,"requires_shipping":true,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":567,"tax_lines":[{"rate":0.08,"title":"Tax","price":"47.76"},{"rate":0.04,"title":"GST","price":"23.88"}],"applied_discount":null,"name":"IPod Nano - 8GB - Black","properties":[],"custom":false,"price":"199.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/634361719"}],"api_client_id":1354745,"shipping_address":null,"billing_address":null,"invoice_url":"https://jsmith.myshopify.com/548380009/invoices/9327747231c7a04573ad8dffb96ed3db","created_on_api_version_handle":null,"applied_discount":null,"order_id":null,"shipping_line":null,"tax_lines":[{"rate":0.04,"title":"GST","price":"15.92"},{"rate":0.08,"title":"Tax","price":"47.76"},{"rate":0.08,"title":"Tax","price":"31.84"},{"rate":0.04,"title":"GST","price":"23.88"}],"tags":"","note_attributes":[],"total_price":"1114.40","subtotal_price":"995.00","total_tax":"119.40","payment_terms":null,"presentment_currency":"USD","total_line_items_price_set":{"shop_money":{"amount":"995.00","currency_code":"USD"},"presentment_money":{"amount":"995.00","currency_code":"USD"}},"total_price_set":{"shop_money":{"amount":"1114.40","currency_code":"USD"},"presentment_money":{"amount":"1114.40","currency_code":"USD"}},"subtotal_price_set":{"shop_money":{"amount":"995.00","currency_code":"USD"},"presentment_money":{"amount":"995.00","currency_code":"USD"}},"total_tax_set":{"shop_money":{"amount":"119.40","currency_code":"USD"},"presentment_money":{"amount":"119.40","currency_code":"USD"}},"total_discounts_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"total_shipping_price_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"total_additional_fees_set":null,"total_duties_set":null,"amount_due_now_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"amount_due_later_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"admin_graphql_api_id":"gid://shopify/DraftOrder/1002081543","customer":{"id":207119551,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","first_name":"Bob","last_name":"Norman","orders_count":1,"state":"disabled","total_spent":"199.65","last_order_id":450789469,"note":null,"verified_email":true,"multipass_identifier":null,"tax_exempt":false,"tags":"Léon, Noël","last_order_name":"#1001","email":"bob.norman@mail.example.com","phone":"+16136120707","currency":"USD","tax_exemptions":[],"email_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null},"sms_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null,"consent_collected_from":null},"admin_graphql_api_id":"gid://shopify/Customer/207119551","default_address":{"id":207119551,"customer_id":207119551,"first_name":null,"last_name":null,"company":null,"address1":"Chestnut Street 92","address2":"","city":"Louisville","province":"Kentucky","country":"United States","zip":"40202","phone":"555-625-1199","name":"","province_code":"KY","country_code":"US","country_name":"United States","default":true}}},{"id":1012750869,"note":"rush order","email":"bob.norman@mail.example.com","taxes_included":false,"currency":"USD","invoice_sent_at":null,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","tax_exempt":false,"completed_at":null,"name":"#D2","allow_discount_codes_in_checkout?":false,"b2b?":false,"status":"open","line_items":[{"id":294997122,"variant_id":39072856,"product_id":632910392,"title":"IPod Nano - 8GB","variant_title":"Green","sku":"IPOD2008GREEN","vendor":"Apple","quantity":1,"requires_shipping":true,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":567,"tax_lines":[{"rate":0.04,"title":"GST","price":"7.96"},{"rate":0.08,"title":"Tax","price":"15.92"}],"applied_discount":null,"name":"IPod Nano - 8GB - Green","properties":[],"custom":false,"price":"199.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/294997122"}],"api_client_id":1354745,"shipping_address":null,"billing_address":null,"invoice_url":"https://jsmith.myshopify.com/548380009/invoices/f1df1a91d10a6noaddressapi","created_on_api_version_handle":null,"applied_discount":null,"order_id":null,"shipping_line":{"custom":true,"handle":null,"title":"custom shipping","price":"10.00"},"tax_lines":[{"rate":0.04,"title":"GST","price":"7.96"},{"rate":0.08,"title":"Tax","price":"15.92"}],"tags":"","note_attributes":[],"total_price":"232.88","subtotal_price":"199.00","total_tax":"23.88","payment_terms":null,"presentment_currency":"USD","total_line_items_price_set":{"shop_money":{"amount":"199.00","currency_code":"USD"},"presentment_money":{"amount":"199.00","currency_code":"USD"}},"total_price_set":{"shop_money":{"amount":"232.88","currency_code":"USD"},"presentment_money":{"amount":"232.88","currency_code":"USD"}},"subtotal_price_set":{"shop_money":{"amount":"199.00","currency_code":"USD"},"presentment_money":{"amount":"199.00","currency_code":"USD"}},"total_tax_set":{"shop_money":{"amount":"23.88","currency_code":"USD"},"presentment_money":{"amount":"23.88","currency_code":"USD"}},"total_discounts_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"total_shipping_price_set":{"shop_money":{"amount":"10.00","currency_code":"USD"},"presentment_money":{"amount":"10.00","currency_code":"USD"}},"total_additional_fees_set":null,"total_duties_set":null,"amount_due_now_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"amount_due_later_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"admin_graphql_api_id":"gid://shopify/DraftOrder/1012750869"},{"id":1036704632,"note":null,"email":null,"taxes_included":false,"currency":"USD","invoice_sent_at":null,"created_at":"2023-12-31T19:00:00-05:00","updated_at":"2023-12-31T19:00:00-05:00","tax_exempt":false,"completed_at":null,"name":"#D4","allow_discount_codes_in_checkout?":false,"b2b?":false,"status":"open","line_items":[{"id":504047742,"variant_id":39072856,"product_id":632910392,"title":"IPod Nano - 8GB","variant_title":"Green","sku":"IPOD2008GREEN","vendor":"Apple","quantity":1,"requires_shipping":true,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":567,"tax_lines":[{"rate":0.08,"title":"Tax","price":"15.92"},{"rate":0.04,"title":"GST","price":"7.96"}],"applied_discount":null,"name":"IPod Nano - 8GB - Green","properties":[],"custom":false,"price":"199.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/504047742"}],"api_client_id":1354745,"shipping_address":null,"billing_address":null,"invoice_url":"https://jsmith.myshopify.com/548380009/invoices/cac4c28ffa078f51efe6f1db2703ec23","created_on_api_version_handle":null,"applied_discount":null,"order_id":null,"shipping_line":{"custom":true,"handle":null,"title":"Express Shipping","price":"15.00"},"tax_lines":[{"rate":0.08,"title":"Tax","price":"15.92"},{"rate":0.04,"title":"GST","price":"7.96"}],"tags":"","note_attributes":[],"total_price":"237.88","subtotal_price":"199.00","total_tax":"23.88","payment_terms":null,"presentment_currency":"USD","total_line_items_price_set":{"shop_money":{"amount":"199.00","currency_code":"USD"},"presentment_money":{"amount":"199.00","currency_code":"USD"}},"total_price_set":{"shop_money":{"amount":"237.88","currency_code":"USD"},"presentment_money":{"amount":"237.88","currency_code":"USD"}},"subtotal_price_set":{"shop_money":{"amount":"199.00","currency_code":"USD"},"presentment_money":{"amount":"199.00","currency_code":"USD"}},"total_tax_set":{"shop_money":{"amount":"23.88","currency_code":"USD"},"presentment_money":{"amount":"23.88","currency_code":"USD"}},"total_discounts_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"total_shipping_price_set":{"shop_money":{"amount":"15.00","currency_code":"USD"},"presentment_money":{"amount":"15.00","currency_code":"USD"}},"total_additional_fees_set":null,"total_duties_set":null,"amount_due_now_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"amount_due_later_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"admin_graphql_api_id":"gid://shopify/DraftOrder/1036704632","customer":{"id":207119551,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","first_name":"Bob","last_name":"Norman","orders_count":1,"state":"disabled","total_spent":"199.65","last_order_id":450789469,"note":null,"verified_email":true,"multipass_identifier":null,"tax_exempt":false,"tags":"Léon, Noël","last_order_name":"#1001","email":"bob.norman@mail.example.com","phone":"+16136120707","currency":"USD","tax_exemptions":[],"email_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null},"sms_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null,"consent_collected_from":null},"admin_graphql_api_id":"gid://shopify/Customer/207119551","default_address":{"id":207119551,"customer_id":207119551,"first_name":null,"last_name":null,"company":null,"address1":"Chestnut Street 92","address2":"","city":"Louisville","province":"Kentucky","country":"United States","zip":"40202","phone":"555-625-1199","name":"","province_code":"KY","country_code":"US","country_name":"United States","default":true}}}]}
  ```

* #### Retrieve all draft orders after the specified ID

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders.json?since_id=123" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve all draft orders but show only certain properties

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders.json?fields=created_at%2Cid%2Cname%2Ctotal-price" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve draft orders last updated after 2005-07-31 15:57:11 in the EDT timezone

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders.json?updated_at_min=2005-07-31T15%3A57%3A11-04%3A00" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

***

## getReceive a single Draft​Order

[draftOrder](https://shopify.dev/docs/api/admin-graphql/latest/queries/draftOrder?example=receive-a-single-draftorder)

Retrieves a specific draft order

### Parameters

***

api\_version

**string**

**required**

***

draft\_order\_id

**string**

**required**

***

fields

A comma-separated list of fields to include in the response

***

### Examples

### Get a representation of a single draft order

### Path parameters

draft\_​order\_​id=​994118539

**string**

**required**

get

## /admin/api/2026-07/draft\_​orders/994118539.​json

```bash
curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/994118539.json" \
-H "X-Shopify-Access-Token: {access_token}"
```

{}

## Response

JSON

```json
HTTP/1.1 200 OK
{
  "draft_order": {
    "id": 994118539,
    "note": "rush order",
    "email": "bob.norman@mail.example.com",
    "taxes_included": false,
    "currency": "USD",
    "invoice_sent_at": null,
    "created_at": "2026-07-02T10:36:00-04:00",
    "updated_at": "2026-07-02T10:36:00-04:00",
    "tax_exempt": false,
    "completed_at": null,
    "name": "#D2",
    "allow_discount_codes_in_checkout?": false,
    "b2b?": false,
    "status": "open",
    "line_items": [
      {
        "id": 994118539,
        "variant_id": 39072856,
        "product_id": 632910392,
        "title": "IPod Nano - 8GB",
        "variant_title": "Green",
        "sku": "IPOD2008GREEN",
        "vendor": "Apple",
        "quantity": 1,
        "requires_shipping": true,
        "taxable": true,
        "gift_card": false,
        "fulfillment_service": "manual",
        "grams": 567,
        "tax_lines": [
          {
            "rate": 0.06,
            "title": "Tax",
            "price": "11.64"
          }
        ],
        "applied_discount": null,
        "name": "IPod Nano - 8GB - Green",
        "properties": [],
        "custom": false,
        "price": "199.00",
        "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/994118539"
      }
    ],
    "api_client_id": 1354745,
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
    "invoice_url": "https://jsmith.myshopify.com/548380009/invoices/ba8dcf6c022ccad3d47e3909e378e33f",
    "created_on_api_version_handle": null,
    "applied_discount": {
      "description": "$5promo",
      "value": "5.0",
      "title": "$5promo",
      "amount": "5.00",
      "value_type": "fixed_amount"
    },
    "order_id": null,
    "shipping_line": {
      "custom": false,
      "handle": "eyJhbGciOiJIUzI1NiJ9.eyJ0aXRsZSI6IlVQUyBHcm91bmQiLCJjb2RlIjoiMyIsInNvdXJjZSI6InVwcyIsInByaWNlIjoiMTIuMjUiLCJjdXJyZW5jeSI6IlVTRCIsInByaWNlX3ByZXNlbnRtZW50IjoiMTIuMjUiLCJjdXJyZW5jeV9wcmVzZW50bWVudCI6IlVTRCIsImVzdGltYXRlZF9kZWxpdmVyeV90aW1lX3JhbmdlIjpudWxsLCJncm91cF9pZCI6bnVsbH0.5rCkHw9aNgCeQZi3Tf45S-PbW9JJd6PC5ZEapMVgIYY",
      "title": "UPS Ground",
      "price": "12.25"
    },
    "tax_lines": [
      {
        "rate": 0.06,
        "title": "Tax",
        "price": "11.64"
      }
    ],
    "tags": "Wholesale",
    "note_attributes": [],
    "total_price": "217.89",
    "subtotal_price": "194.00",
    "total_tax": "11.64",
    "payment_terms": {
      "id": 1054663032,
      "payment_terms_name": "Due on receipt",
      "payment_terms_type": "receipt",
      "due_in_days": null,
      "created_at": "2020-12-31T19:00:00-05:00",
      "updated_at": "2020-12-31T19:00:00-05:00",
      "payment_schedules": [
        {
          "id": 247860422,
          "created_at": "2020-12-31T19:00:00-05:00",
          "updated_at": "2020-12-31T19:00:00-05:00",
          "payment_terms_id": 1054663032,
          "reference_id": 994118539,
          "reference_type": "DraftOrder",
          "issued_at": null,
          "due_at": "2020-12-31T19:00:00-05:00",
          "completed_at": null,
          "amount": "217.89",
          "currency": "USD",
          "total_price": "217.89",
          "total_price_currency": "USD",
          "balance_due": "217.89",
          "balance_due_currency": "USD",
          "total_balance": "217.89",
          "total_balance_currency": "USD",
          "outstanding_balance": "217.89",
          "outstanding_balance_currency": "USD"
        }
      ],
      "can_pay_early": true
    },
    "admin_graphql_api_id": "gid://shopify/DraftOrder/994118539",
    "customer": {
      "id": 207119551,
      "created_at": "2026-07-02T10:36:00-04:00",
      "updated_at": "2026-07-02T10:36:00-04:00",
      "first_name": "Bob",
      "last_name": "Norman",
      "orders_count": 1,
      "state": "disabled",
      "total_spent": "199.65",
      "last_order_id": 450789469,
      "note": null,
      "verified_email": true,
      "multipass_identifier": null,
      "tax_exempt": false,
      "tags": "Léon, Noël",
      "last_order_name": "#1001",
      "email": "bob.norman@mail.example.com",
      "phone": "+16136120707",
      "currency": "USD",
      "tax_exemptions": [],
      "email_marketing_consent": {
        "state": "not_subscribed",
        "opt_in_level": null,
        "consent_updated_at": null
      },
      "sms_marketing_consent": {
        "state": "not_subscribed",
        "opt_in_level": null,
        "consent_updated_at": null,
        "consent_collected_from": null
      },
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
}
```

### examples

* #### Get a representation of a single draft order

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/994118539.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

  #### response

  ```json
  HTTP/1.1 200 OK{"draft_order":{"id":994118539,"note":"rush order","email":"bob.norman@mail.example.com","taxes_included":false,"currency":"USD","invoice_sent_at":null,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","tax_exempt":false,"completed_at":null,"name":"#D2","allow_discount_codes_in_checkout?":false,"b2b?":false,"status":"open","line_items":[{"id":994118539,"variant_id":39072856,"product_id":632910392,"title":"IPod Nano - 8GB","variant_title":"Green","sku":"IPOD2008GREEN","vendor":"Apple","quantity":1,"requires_shipping":true,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":567,"tax_lines":[{"rate":0.06,"title":"Tax","price":"11.64"}],"applied_discount":null,"name":"IPod Nano - 8GB - Green","properties":[],"custom":false,"price":"199.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/994118539"}],"api_client_id":1354745,"shipping_address":{"first_name":"Bob","address1":"Chestnut Street 92","phone":"+1(502)-459-2181","city":"Louisville","zip":"40202","province":"Kentucky","country":"United States","last_name":"Norman","address2":"","company":null,"latitude":45.41634,"longitude":-75.6868,"name":"Bob Norman","country_code":"US","province_code":"KY"},"billing_address":{"first_name":"Bob","address1":"Chestnut Street 92","phone":"+1(502)-459-2181","city":"Louisville","zip":"40202","province":"Kentucky","country":"United States","last_name":"Norman","address2":"","company":null,"latitude":45.41634,"longitude":-75.6868,"name":"Bob Norman","country_code":"US","province_code":"KY"},"invoice_url":"https://jsmith.myshopify.com/548380009/invoices/ba8dcf6c022ccad3d47e3909e378e33f","created_on_api_version_handle":null,"applied_discount":{"description":"$5promo","value":"5.0","title":"$5promo","amount":"5.00","value_type":"fixed_amount"},"order_id":null,"shipping_line":{"custom":false,"handle":"eyJhbGciOiJIUzI1NiJ9.eyJ0aXRsZSI6IlVQUyBHcm91bmQiLCJjb2RlIjoiMyIsInNvdXJjZSI6InVwcyIsInByaWNlIjoiMTIuMjUiLCJjdXJyZW5jeSI6IlVTRCIsInByaWNlX3ByZXNlbnRtZW50IjoiMTIuMjUiLCJjdXJyZW5jeV9wcmVzZW50bWVudCI6IlVTRCIsImVzdGltYXRlZF9kZWxpdmVyeV90aW1lX3JhbmdlIjpudWxsLCJncm91cF9pZCI6bnVsbH0.5rCkHw9aNgCeQZi3Tf45S-PbW9JJd6PC5ZEapMVgIYY","title":"UPS Ground","price":"12.25"},"tax_lines":[{"rate":0.06,"title":"Tax","price":"11.64"}],"tags":"Wholesale","note_attributes":[],"total_price":"217.89","subtotal_price":"194.00","total_tax":"11.64","payment_terms":{"id":1054663032,"payment_terms_name":"Due on receipt","payment_terms_type":"receipt","due_in_days":null,"created_at":"2020-12-31T19:00:00-05:00","updated_at":"2020-12-31T19:00:00-05:00","payment_schedules":[{"id":247860422,"created_at":"2020-12-31T19:00:00-05:00","updated_at":"2020-12-31T19:00:00-05:00","payment_terms_id":1054663032,"reference_id":994118539,"reference_type":"DraftOrder","issued_at":null,"due_at":"2020-12-31T19:00:00-05:00","completed_at":null,"amount":"217.89","currency":"USD","total_price":"217.89","total_price_currency":"USD","balance_due":"217.89","balance_due_currency":"USD","total_balance":"217.89","total_balance_currency":"USD","outstanding_balance":"217.89","outstanding_balance_currency":"USD"}],"can_pay_early":true},"admin_graphql_api_id":"gid://shopify/DraftOrder/994118539","customer":{"id":207119551,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T10:36:00-04:00","first_name":"Bob","last_name":"Norman","orders_count":1,"state":"disabled","total_spent":"199.65","last_order_id":450789469,"note":null,"verified_email":true,"multipass_identifier":null,"tax_exempt":false,"tags":"Léon, Noël","last_order_name":"#1001","email":"bob.norman@mail.example.com","phone":"+16136120707","currency":"USD","tax_exemptions":[],"email_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null},"sms_marketing_consent":{"state":"not_subscribed","opt_in_level":null,"consent_updated_at":null,"consent_collected_from":null},"admin_graphql_api_id":"gid://shopify/Customer/207119551","default_address":{"id":207119551,"customer_id":207119551,"first_name":null,"last_name":null,"company":null,"address1":"Chestnut Street 92","address2":"","city":"Louisville","province":"Kentucky","country":"United States","zip":"40202","phone":"555-625-1199","name":"","province_code":"KY","country_code":"US","country_name":"United States","default":true}}}}
  ```

***

## getReceive a count of all Draft​Orders

[draftOrdersCount](https://shopify.dev/docs/api/admin-graphql/latest/queries/draftOrdersCount)

Retrieves a count of draft orders

### Parameters

***

api\_version

**string**

**required**

***

since\_id

Count draft orders after the specified ID.

***

status

**default open**

Count draft orders that have a given status.

* **open**: All open orders (default)

* **invoice\_sent**: Draft orders for which invoice has been sent to the customer

* **completed**: Draft orders that have been completed and turned into an order

***

updated\_at\_max

Count draft orders last updated before the specified date (format: 2014-04-25T16:15:47-04:00).

***

updated\_at\_min

Count draft orders last updated after the specified date (format: 2014-04-25T16:15:47-04:00).

***

### Examples

### Count all draft orders

get

## /admin/api/2026-07/draft\_​orders/count.​json

```bash
curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/count.json" \
-H "X-Shopify-Access-Token: {access_token}"
```

{}

## Response

JSON

```json
HTTP/1.1 200 OK
{
  "count": 13
}
```

### examples

* #### Count all draft orders

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/count.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

  #### response

  ```json
  HTTP/1.1 200 OK{"count":13}
  ```

***

## putModify an existing Draft​Order

[draftOrderUpdate](https://shopify.dev/docs/api/admin-graphql/latest/mutations/draftOrderUpdate?example=modify-an-existing-draftorder)

Updates a draft order.

All non read-only properties of the [DraftOrder Resource](#resource-object) can be edited.

**Caution:**

If a checkout has been started for a draft order, any update to the draft will unlink the checkout. Checkouts are created but not immediately completed when opening the merchant credit card modal in the admin, and when a buyer opens the invoice URL. This is usually fine, but there is an edge case where a checkout is in progress and the draft is updated before the checkout completes. This will not interfere with the checkout and order creation, but if the link from draft to checkout is broken the draft will remain open even after the order is created.

### Parameters

***

api\_version

**string**

**required**

***

draft\_order\_id

**string**

**required**

***

### Examples

### Set a discount on a draft order

### Path parameters

draft\_​order\_​id=​1012750869

**string**

**required**

### Request body

draft\_​order​[](https://shopify.dev/apps/store/data-protection/protected-customer-data)

**Draft\_order resource**

draft\_​order.id:​1012750869

**read-only**

The ID of the draft order.

draft\_​order.applied\_​discount:​{"description":"Custom discount",​"value\_type":"percentage",​"value":"10.0",​"amount":"19.90",​"title":"Custom"}

->[appliedDiscount](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/DraftOrderInput#fields-appliedDiscount)

The discount applied to the line item or the draft order resource. Each draft order resource can have one `applied_discount` resource and each draft order line item can have its own `applied_discount`. The `applied_discount` resource has the following properties:

* **title**: Title of the discount.
* **description**: Reason for the discount.
* **value**: The value of the discount. If the type of discount is `fixed_amount`, then it corresponds to a fixed dollar amount. If the type is `percentage`, then it corresponds to percentage.
* **value\_type**: The type of discount. Valid values: `percentage`, `fixed_amount`.
* **amount**: The applied amount of the discount, based on the setting of `value_type`. For more information, see [*Applying discounts*](#applying-discounts).

### Add a note to a draft order

### Path parameters

draft\_​order\_​id=​1012750869

**string**

**required**

### Request body

draft\_​order​[](https://shopify.dev/apps/store/data-protection/protected-customer-data)

**Draft\_order resource**

draft\_​order.id:​1012750869

**read-only**

The ID of the draft order.

draft\_​order.note:​"Customer contacted us about a custom engraving on this iPod"

->[note](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/DraftOrderInput#fields-note)

The text of an optional note that a merchant can attach to the draft order.

### Change a line item on a draft order

### Path parameters

draft\_​order\_​id=​1012750869

**string**

**required**

### Request body

draft\_​order​[](https://shopify.dev/apps/store/data-protection/protected-customer-data)

**Draft\_order resource**

draft\_​order.id:​1012750869

**read-only**

The ID of the draft order.

draft\_​order.line\_​items:​\[{"variant\_id":447654529,​"quantity":1}]

->[lineItems](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/DraftOrderInput#fields-lineItems)

The product variant line item or custom line item associated to the draft order. Each draft order must include at least one `line_item`. Note that Draft orders don't currently support subscriptions. Each `line_item` resource has the following properties:

* **custom**: *Read only field* Whether this is a custom line item or a product variant line item. If set to `true` indicates a custom line item. If set to `false` indicates a product variant line item.
* **id**: The ID of the line item.
* **variant\_id**: The ID of the product variant corresponding to the line item. Required for a product variant line item. Set to `null` for a custom line item.
* **product\_id**: The ID of the product corresponding to the line item’s product variant.
* **name**: The name of the product.
* **variant\_title**: The title of the product variant. Defaults to `Custom` for custom line items created via the API.
* **vendor**: The vendor.
* **quantity**: The number of products that were purchased.
* **gift\_card**: Indicates if the product is a gift card. Valid values: `true` or `false`.
* **fulfillment\_service**: The service provider responsible for fulfillment. Valid values are either `manual` or the name of the provider, for example amazon, shipwire. Defaults to `manual` for custom line items.
* **properties**: An array of custom information for an item that has been added to the draft order, often used to provide [product customization options](https://shopify.dev/api/liquid/objects/line_item#line_item-properties). Copied to created order when draft order is completed.
* **applied\_discount**: The discount applied to the line item. For more information, see the `applied_discount` property.
* **tax\_lines**: *Read only field* The calculated rate and amount of taxes for the line item.
* * **price**: The amount of tax to be charged.
  * **rate**: The rate of tax to be applied.
  * **title**: The name of the tax.
  **title**: The title of the product or variant. Applicable only to custom line items. *Required field*.
* **price**: The price of the item before discounts have been applied. Applicable only to custom line items. *Required field*.
* **grams**: The weight of the item in grams. Applicable only to custom line items. If not specified, defaults to 0.
* **requires\_shipping**: Whether the fulfillment requires shipping. Applicable only to custom line items. Valid values: `true` or `false.`
* **sku**: A unique identifier for the item in the fulfillment. Applicable only to custom line items.
* **taxable**: Whether the product is taxable. Applicable only to custom line items.

put

## /admin/api/2026-07/draft\_​orders/1012750869.​json

```bash
curl -d '{"draft_order":{"id":1012750869,"applied_discount":{"description":"Custom discount","value_type":"percentage","value":"10.0","amount":"19.90","title":"Custom"}}}' \
-X PUT "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/1012750869.json" \
-H "X-Shopify-Access-Token: {access_token}" \
-H "Content-Type: application/json"
```

{}

## Response

JSON

```json
HTTP/1.1 200 OK
{
  "draft_order": {
    "taxes_included": false,
    "email": "bob.norman@mail.example.com",
    "currency": "USD",
    "note": "rush order",
    "id": 1012750869,
    "invoice_sent_at": null,
    "created_at": "2026-07-02T10:36:00-04:00",
    "updated_at": "2026-07-02T11:07:50-04:00",
    "tax_exempt": false,
    "completed_at": null,
    "name": "#D2",
    "allow_discount_codes_in_checkout?": false,
    "b2b?": false,
    "status": "open",
    "line_items": [
      {
        "id": 294997122,
        "variant_id": 39072856,
        "product_id": 632910392,
        "title": "IPod Nano - 8GB",
        "variant_title": "Green",
        "sku": "IPOD2008GREEN",
        "vendor": "Apple",
        "quantity": 1,
        "requires_shipping": true,
        "taxable": true,
        "gift_card": false,
        "fulfillment_service": "manual",
        "grams": 567,
        "tax_lines": [
          {
            "rate": 0.04,
            "title": "GST",
            "price": "7.16"
          },
          {
            "rate": 0.08,
            "title": "Tax",
            "price": "14.33"
          }
        ],
        "applied_discount": null,
        "name": "IPod Nano - 8GB - Green",
        "properties": [],
        "custom": false,
        "price": "199.00",
        "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/294997122"
      }
    ],
    "api_client_id": 1354745,
    "shipping_address": null,
    "billing_address": null,
    "invoice_url": "https://jsmith.myshopify.com/548380009/invoices/f1df1a91d10a6noaddressapi",
    "created_on_api_version_handle": null,
    "applied_discount": {
      "description": "Custom discount",
      "value": "10.0",
      "title": "Custom",
      "amount": "19.90",
      "value_type": "percentage"
    },
    "order_id": null,
    "shipping_line": {
      "custom": true,
      "handle": null,
      "title": "custom shipping",
      "price": "10.00"
    },
    "tax_lines": [
      {
        "rate": 0.04,
        "title": "GST",
        "price": "7.16"
      },
      {
        "rate": 0.08,
        "title": "Tax",
        "price": "14.33"
      }
    ],
    "tags": "",
    "note_attributes": [],
    "total_price": "210.59",
    "subtotal_price": "179.10",
    "total_tax": "21.49",
    "payment_terms": null,
    "presentment_currency": "USD",
    "total_line_items_price_set": {
      "shop_money": {
        "amount": "199.00",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "199.00",
        "currency_code": "USD"
      }
    },
    "total_price_set": {
      "shop_money": {
        "amount": "210.59",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "210.59",
        "currency_code": "USD"
      }
    },
    "subtotal_price_set": {
      "shop_money": {
        "amount": "179.10",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "179.10",
        "currency_code": "USD"
      }
    },
    "total_tax_set": {
      "shop_money": {
        "amount": "21.49",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "21.49",
        "currency_code": "USD"
      }
    },
    "total_discounts_set": {
      "shop_money": {
        "amount": "19.90",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "19.90",
        "currency_code": "USD"
      }
    },
    "total_shipping_price_set": {
      "shop_money": {
        "amount": "10.00",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "10.00",
        "currency_code": "USD"
      }
    },
    "total_additional_fees_set": null,
    "total_duties_set": null,
    "amount_due_now_set": {
      "shop_money": {
        "amount": "210.59",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "210.59",
        "currency_code": "USD"
      }
    },
    "amount_due_later_set": {
      "shop_money": {
        "amount": "0.00",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "0.00",
        "currency_code": "USD"
      }
    },
    "admin_graphql_api_id": "gid://shopify/DraftOrder/1012750869"
  }
}
```

### examples

* #### \<span id="set-discount-on-a-draft-order">Set a discount on a draft order\</span>

  #####

  ```curl
  curl -d '{"draft_order":{"id":1012750869,"applied_discount":{"description":"Custom discount","value_type":"percentage","value":"10.0","amount":"19.90","title":"Custom"}}}' \
  -X PUT "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/1012750869.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

  #### response

  ```json
  HTTP/1.1 200 OK{"draft_order":{"taxes_included":false,"email":"bob.norman@mail.example.com","currency":"USD","note":"rush order","id":1012750869,"invoice_sent_at":null,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T11:07:50-04:00","tax_exempt":false,"completed_at":null,"name":"#D2","allow_discount_codes_in_checkout?":false,"b2b?":false,"status":"open","line_items":[{"id":294997122,"variant_id":39072856,"product_id":632910392,"title":"IPod Nano - 8GB","variant_title":"Green","sku":"IPOD2008GREEN","vendor":"Apple","quantity":1,"requires_shipping":true,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":567,"tax_lines":[{"rate":0.04,"title":"GST","price":"7.16"},{"rate":0.08,"title":"Tax","price":"14.33"}],"applied_discount":null,"name":"IPod Nano - 8GB - Green","properties":[],"custom":false,"price":"199.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/294997122"}],"api_client_id":1354745,"shipping_address":null,"billing_address":null,"invoice_url":"https://jsmith.myshopify.com/548380009/invoices/f1df1a91d10a6noaddressapi","created_on_api_version_handle":null,"applied_discount":{"description":"Custom discount","value":"10.0","title":"Custom","amount":"19.90","value_type":"percentage"},"order_id":null,"shipping_line":{"custom":true,"handle":null,"title":"custom shipping","price":"10.00"},"tax_lines":[{"rate":0.04,"title":"GST","price":"7.16"},{"rate":0.08,"title":"Tax","price":"14.33"}],"tags":"","note_attributes":[],"total_price":"210.59","subtotal_price":"179.10","total_tax":"21.49","payment_terms":null,"presentment_currency":"USD","total_line_items_price_set":{"shop_money":{"amount":"199.00","currency_code":"USD"},"presentment_money":{"amount":"199.00","currency_code":"USD"}},"total_price_set":{"shop_money":{"amount":"210.59","currency_code":"USD"},"presentment_money":{"amount":"210.59","currency_code":"USD"}},"subtotal_price_set":{"shop_money":{"amount":"179.10","currency_code":"USD"},"presentment_money":{"amount":"179.10","currency_code":"USD"}},"total_tax_set":{"shop_money":{"amount":"21.49","currency_code":"USD"},"presentment_money":{"amount":"21.49","currency_code":"USD"}},"total_discounts_set":{"shop_money":{"amount":"19.90","currency_code":"USD"},"presentment_money":{"amount":"19.90","currency_code":"USD"}},"total_shipping_price_set":{"shop_money":{"amount":"10.00","currency_code":"USD"},"presentment_money":{"amount":"10.00","currency_code":"USD"}},"total_additional_fees_set":null,"total_duties_set":null,"amount_due_now_set":{"shop_money":{"amount":"210.59","currency_code":"USD"},"presentment_money":{"amount":"210.59","currency_code":"USD"}},"amount_due_later_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"admin_graphql_api_id":"gid://shopify/DraftOrder/1012750869"}}
  ```

* #### Add a note to a draft order

  #####

  ```curl
  curl -d '{"draft_order":{"id":1012750869,"note":"Customer contacted us about a custom engraving on this iPod"}}' \
  -X PUT "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/1012750869.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Change a line item on a draft order

  #####

  ```curl
  curl -d '{"draft_order":{"id":1012750869,"line_items":[{"variant_id":447654529,"quantity":1}]}}' \
  -X PUT "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/1012750869.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

***

## putComplete a draft order

[draftOrderComplete](https://shopify.dev/docs/api/admin-graphql/latest/mutations/draftOrderComplete?example=complete-a-draft-order)

Completes a draft order.

Using the DraftOrder resource, you can create a draft order and transition it to an order.

The following flows are supported:

* Create a draft order that calculates taxes and totals but accept payment from the customer outside of Shopify.
* Create a draft order and send an invoice to the customer.

### Parameters

***

api\_version

**string**

**required**

***

draft\_order\_id

**string**

**required**

***

payment\_gateway\_id

Sets the payment gateway ID. For more information, see the [Payments API](https://shopify.dev/docs/api/admin-rest/reference/resources/payment#create-{{%20current_version%20}}}).

***

payment\_pending

Sets payment pending to true or false.

* **true**: The resulting order will be unpaid and can be captured later.

* **false**: The resulting order will be marked as paid through either the default or specified gateway.

***

### Examples

### Complete a draft order, marking it as paid

### Path parameters

draft\_​order\_​id=​622762746

**string**

**required**

### Complete a draft order, marking it as pending

### Path parameters

draft\_​order\_​id=​622762746

**string**

**required**

### Query parameters

payment\_​pending=​true

Sets payment pending to true or false.

* **true**: The resulting order will be unpaid and can be captured later.

* **false**: The resulting order will be marked as paid through either the default or specified gateway.

put

## /admin/api/2026-07/draft\_​orders/622762746/complete.​json

```bash
curl -X PUT "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/622762746/complete.json" \
-H "X-Shopify-Access-Token: {access_token}"
```

{}

## Response

JSON

```json
HTTP/1.1 200 OK
{
  "draft_order": {
    "id": 622762746,
    "note": "rush order",
    "email": "bob.norman@mail.example.com",
    "taxes_included": false,
    "currency": "USD",
    "invoice_sent_at": null,
    "created_at": "2026-07-02T10:36:00-04:00",
    "updated_at": "2026-07-02T11:07:52-04:00",
    "tax_exempt": false,
    "completed_at": "2026-07-02T11:07:52-04:00",
    "name": "#D1",
    "allow_discount_codes_in_checkout?": false,
    "b2b?": false,
    "status": "completed",
    "line_items": [
      {
        "id": 466157049,
        "variant_id": 39072856,
        "product_id": 632910392,
        "title": "IPod Nano - 8GB",
        "variant_title": "Green",
        "sku": "IPOD2008GREEN",
        "vendor": "Apple",
        "quantity": 1,
        "requires_shipping": true,
        "taxable": true,
        "gift_card": false,
        "fulfillment_service": "manual",
        "grams": 567,
        "tax_lines": [
          {
            "rate": 0.06,
            "title": "Tax",
            "price": "11.94"
          }
        ],
        "applied_discount": null,
        "name": "IPod Nano - 8GB - Green",
        "properties": [],
        "custom": false,
        "price": "199.00",
        "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/466157049"
      },
      {
        "id": 605833968,
        "variant_id": null,
        "product_id": null,
        "title": "IPod Nano Engraving",
        "variant_title": null,
        "sku": "IPODENGRAVING",
        "vendor": null,
        "quantity": 1,
        "requires_shipping": false,
        "taxable": true,
        "gift_card": false,
        "fulfillment_service": "manual",
        "grams": 0,
        "tax_lines": [
          {
            "rate": 0.06,
            "title": "Tax",
            "price": "1.80"
          }
        ],
        "applied_discount": null,
        "name": "IPod Nano Engraving",
        "properties": [],
        "custom": true,
        "price": "30.00",
        "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/605833968"
      },
      {
        "id": 783764327,
        "variant_id": 457924702,
        "product_id": 632910392,
        "title": "IPod Nano - 8GB",
        "variant_title": "Black",
        "sku": "IPOD2008BLACK",
        "vendor": "Apple",
        "quantity": 3,
        "requires_shipping": true,
        "taxable": true,
        "gift_card": false,
        "fulfillment_service": "manual",
        "grams": 567,
        "tax_lines": [
          {
            "rate": 0.06,
            "title": "Tax",
            "price": "35.82"
          }
        ],
        "applied_discount": null,
        "name": "IPod Nano - 8GB - Black",
        "properties": [],
        "custom": false,
        "price": "199.00",
        "admin_graphql_api_id": "gid://shopify/DraftOrderLineItem/783764327"
      }
    ],
    "api_client_id": 1354745,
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
    "invoice_url": "https://jsmith.myshopify.com/548380009/invoices/f1df1a91d10a6d7704cf2f0315461api",
    "created_on_api_version_handle": null,
    "applied_discount": null,
    "order_id": 1073459991,
    "shipping_line": {
      "custom": true,
      "handle": null,
      "title": "custom shipping",
      "price": "10.00"
    },
    "tax_lines": [
      {
        "rate": 0.06,
        "title": "Tax",
        "price": "1.80"
      },
      {
        "rate": 0.06,
        "title": "Tax",
        "price": "35.82"
      },
      {
        "rate": 0.06,
        "title": "Tax",
        "price": "11.94"
      }
    ],
    "tags": "",
    "note_attributes": [],
    "total_price": "885.56",
    "subtotal_price": "826.00",
    "total_tax": "49.56",
    "payment_terms": null,
    "presentment_currency": "USD",
    "total_line_items_price_set": {
      "shop_money": {
        "amount": "826.00",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "826.00",
        "currency_code": "USD"
      }
    },
    "total_price_set": {
      "shop_money": {
        "amount": "885.56",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "885.56",
        "currency_code": "USD"
      }
    },
    "subtotal_price_set": {
      "shop_money": {
        "amount": "826.00",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "826.00",
        "currency_code": "USD"
      }
    },
    "total_tax_set": {
      "shop_money": {
        "amount": "49.56",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "49.56",
        "currency_code": "USD"
      }
    },
    "total_discounts_set": {
      "shop_money": {
        "amount": "0.00",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "0.00",
        "currency_code": "USD"
      }
    },
    "total_shipping_price_set": {
      "shop_money": {
        "amount": "10.00",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "10.00",
        "currency_code": "USD"
      }
    },
    "total_additional_fees_set": null,
    "total_duties_set": null,
    "amount_due_now_set": {
      "shop_money": {
        "amount": "0.00",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "0.00",
        "currency_code": "USD"
      }
    },
    "amount_due_later_set": {
      "shop_money": {
        "amount": "0.00",
        "currency_code": "USD"
      },
      "presentment_money": {
        "amount": "0.00",
        "currency_code": "USD"
      }
    },
    "admin_graphql_api_id": "gid://shopify/DraftOrder/622762746",
    "customer": {
      "id": 207119551,
      "created_at": "2026-07-02T10:36:00-04:00",
      "updated_at": "2026-07-02T11:07:52-04:00",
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
}
```

### examples

* #### Complete a draft order, marking it as paid

  #####

  ```curl
  curl -X PUT "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/622762746/complete.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

  #### response

  ```json
  HTTP/1.1 200 OK{"draft_order":{"id":622762746,"note":"rush order","email":"bob.norman@mail.example.com","taxes_included":false,"currency":"USD","invoice_sent_at":null,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T11:07:52-04:00","tax_exempt":false,"completed_at":"2026-07-02T11:07:52-04:00","name":"#D1","allow_discount_codes_in_checkout?":false,"b2b?":false,"status":"completed","line_items":[{"id":466157049,"variant_id":39072856,"product_id":632910392,"title":"IPod Nano - 8GB","variant_title":"Green","sku":"IPOD2008GREEN","vendor":"Apple","quantity":1,"requires_shipping":true,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":567,"tax_lines":[{"rate":0.06,"title":"Tax","price":"11.94"}],"applied_discount":null,"name":"IPod Nano - 8GB - Green","properties":[],"custom":false,"price":"199.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/466157049"},{"id":605833968,"variant_id":null,"product_id":null,"title":"IPod Nano Engraving","variant_title":null,"sku":"IPODENGRAVING","vendor":null,"quantity":1,"requires_shipping":false,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":0,"tax_lines":[{"rate":0.06,"title":"Tax","price":"1.80"}],"applied_discount":null,"name":"IPod Nano Engraving","properties":[],"custom":true,"price":"30.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/605833968"},{"id":783764327,"variant_id":457924702,"product_id":632910392,"title":"IPod Nano - 8GB","variant_title":"Black","sku":"IPOD2008BLACK","vendor":"Apple","quantity":3,"requires_shipping":true,"taxable":true,"gift_card":false,"fulfillment_service":"manual","grams":567,"tax_lines":[{"rate":0.06,"title":"Tax","price":"35.82"}],"applied_discount":null,"name":"IPod Nano - 8GB - Black","properties":[],"custom":false,"price":"199.00","admin_graphql_api_id":"gid://shopify/DraftOrderLineItem/783764327"}],"api_client_id":1354745,"shipping_address":{"first_name":"Bob","address1":"Chestnut Street 92","phone":"+1(502)-459-2181","city":"Louisville","zip":"40202","province":"Kentucky","country":"United States","last_name":"Norman","address2":"","company":null,"latitude":45.41634,"longitude":-75.6868,"name":"Bob Norman","country_code":"US","province_code":"KY"},"billing_address":{"first_name":"Bob","address1":"Chestnut Street 92","phone":"+1(502)-459-2181","city":"Louisville","zip":"40202","province":"Kentucky","country":"United States","last_name":"Norman","address2":"","company":null,"latitude":45.41634,"longitude":-75.6868,"name":"Bob Norman","country_code":"US","province_code":"KY"},"invoice_url":"https://jsmith.myshopify.com/548380009/invoices/f1df1a91d10a6d7704cf2f0315461api","created_on_api_version_handle":null,"applied_discount":null,"order_id":1073459991,"shipping_line":{"custom":true,"handle":null,"title":"custom shipping","price":"10.00"},"tax_lines":[{"rate":0.06,"title":"Tax","price":"1.80"},{"rate":0.06,"title":"Tax","price":"35.82"},{"rate":0.06,"title":"Tax","price":"11.94"}],"tags":"","note_attributes":[],"total_price":"885.56","subtotal_price":"826.00","total_tax":"49.56","payment_terms":null,"presentment_currency":"USD","total_line_items_price_set":{"shop_money":{"amount":"826.00","currency_code":"USD"},"presentment_money":{"amount":"826.00","currency_code":"USD"}},"total_price_set":{"shop_money":{"amount":"885.56","currency_code":"USD"},"presentment_money":{"amount":"885.56","currency_code":"USD"}},"subtotal_price_set":{"shop_money":{"amount":"826.00","currency_code":"USD"},"presentment_money":{"amount":"826.00","currency_code":"USD"}},"total_tax_set":{"shop_money":{"amount":"49.56","currency_code":"USD"},"presentment_money":{"amount":"49.56","currency_code":"USD"}},"total_discounts_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"total_shipping_price_set":{"shop_money":{"amount":"10.00","currency_code":"USD"},"presentment_money":{"amount":"10.00","currency_code":"USD"}},"total_additional_fees_set":null,"total_duties_set":null,"amount_due_now_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"amount_due_later_set":{"shop_money":{"amount":"0.00","currency_code":"USD"},"presentment_money":{"amount":"0.00","currency_code":"USD"}},"admin_graphql_api_id":"gid://shopify/DraftOrder/622762746","customer":{"id":207119551,"created_at":"2026-07-02T10:36:00-04:00","updated_at":"2026-07-02T11:07:52-04:00","first_name":"Bob","last_name":"Norman","state":"disabled","note":null,"verified_email":true,"multipass_identifier":null,"tax_exempt":false,"email":"bob.norman@mail.example.com","phone":"+16136120707","currency":"USD","tax_exemptions":[],"admin_graphql_api_id":"gid://shopify/Customer/207119551","default_address":{"id":207119551,"customer_id":207119551,"first_name":null,"last_name":null,"company":null,"address1":"Chestnut Street 92","address2":"","city":"Louisville","province":"Kentucky","country":"United States","zip":"40202","phone":"555-625-1199","name":"","province_code":"KY","country_code":"US","country_name":"United States","default":true}}}}
  ```

* #### Complete a draft order, marking it as pending

  #####

  ```curl
  curl -X PUT "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/622762746/complete.json?payment_pending=true" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

***

## delRemove an existing Draft​Order

[draftOrderDelete](https://shopify.dev/docs/api/admin-graphql/latest/mutations/draftOrderDelete?example=remove-an-existing-draftorder)

Deletes a draft order

### Parameters

***

api\_version

**string**

**required**

***

draft\_order\_id

**string**

**required**

***

### Examples

### Permanently delete a draft order

### Path parameters

draft\_​order\_​id=​994118539

**string**

**required**

del

## /admin/api/2026-07/draft\_​orders/994118539.​json

```bash
curl -X DELETE "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/994118539.json" \
-H "X-Shopify-Access-Token: {access_token}"
```

{}

## Response

JSON

```json
HTTP/1.1 200 OK
{}
```

### examples

* #### Permanently delete a draft order

  #####

  ```curl
  curl -X DELETE "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/994118539.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

  #### response

  ```json
  HTTP/1.1 200 OK{}
  ```
