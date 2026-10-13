---
title: Metafield
description: Add metafields to store resources.
api_version: 2026-07
source_url:
  html: 'https://shopify.dev/docs/api/admin-rest/latest/resources/metafield'
  md: 'https://shopify.dev/docs/api/admin-rest/latest/resources/metafield.md'
api_name: admin-rest
api_type: rest
---

The REST Admin API is a legacy API as of October 1, 2024. Starting April 1, 2025, all new public apps must be built exclusively with the [GraphQL Admin API](https://shopify.dev/docs/api/admin-graphql). For details and migration steps, visit our [migration guide](https://shopify.dev/docs/apps/build/graphql/migrate).

# Metafield

Metafields are a flexible way to attach additional information to a Shopify resource (e.g. Product, Collection, etc.). Some examples of data stored using metafields include specifications, size charts, downloadable documents, release dates, images, or part numbers. Metafields are identified by an owner resource, a namespace, and a key and they store a value along with type information for that context.

## Resources that can have metafields

* [Article](https://shopify.dev/api/admin-rest/latest/resources/article)
* [Blog](https://shopify.dev/api/admin-rest/latest/resources/blog)
* [Collection](https://shopify.dev/api/admin-rest/latest/resources/collection)
* [Smart Collection](https://shopify.dev/api/admin-rest/latest/resources/smartcollection)
* [Customer](https://shopify.dev/api/admin-rest/latest/resources/customer)
* [Draft Order](https://shopify.dev/api/admin-rest/latest/resources/draftorder)
* [Location](https://shopify.dev/api/admin-rest/latest/resources/location)
* [Order](https://shopify.dev/api/admin-rest/latest/resources/order)
* [Page](https://shopify.dev/api/admin-rest/latest/resources/page)
* [Product](https://shopify.dev/api/admin-rest/latest/resources/product)
* [Product Image](https://shopify.dev/api/admin-rest/latest/resources/product-image)
* [Product Variant](https://shopify.dev/api/admin-rest/latest/resources/product-variant)
* [Shop](https://shopify.dev/api/admin-rest/latest/resources/shop)

\#

## Endpoints

* [post](https://shopify.dev/docs/api/admin-rest/latest/resources/metafield.md#post-blogs-blog-id-metafields)

  [/admin/api/latest/blogs/{blog\_​id}/metafields.​json](https://shopify.dev/docs/api/admin-rest/latest/resources/metafield.md#post-blogs-blog-id-metafields)

  Create a metafield

  [metafieldsSet](https://shopify.dev/docs/api/admin-graphql/latest/mutations/metafieldsSet?example=create-a-metafield)

* [get](https://shopify.dev/docs/api/admin-rest/latest/resources/metafield.md#get-blogs-blog-id-metafields)

  [/admin/api/latest/blogs/{blog\_​id}/metafields.​json](https://shopify.dev/docs/api/admin-rest/latest/resources/metafield.md#get-blogs-blog-id-metafields)

  Retrieve a list of metafields from the resource's endpoint

  [product](https://shopify.dev/docs/api/admin-graphql/latest/queries/product)

* [get](https://shopify.dev/docs/api/admin-rest/latest/resources/metafield.md#get-blogs-blog-id-metafields-metafield-id)

  [/admin/api/latest/blogs/{blog\_​id}/metafields/{metafield\_​id}.​json](https://shopify.dev/docs/api/admin-rest/latest/resources/metafield.md#get-blogs-blog-id-metafields-metafield-id)

  Retrieve a specific metafield

  [product](https://shopify.dev/docs/api/admin-graphql/latest/queries/product)

* [get](https://shopify.dev/docs/api/admin-rest/latest/resources/metafield.md#get-blogs-blog-id-metafields-count)

  [/admin/api/latest/blogs/{blog\_​id}/metafields/count.​json](https://shopify.dev/docs/api/admin-rest/latest/resources/metafield.md#get-blogs-blog-id-metafields-count)

  Retrieve a count of a resource's metafields.

  [metafieldDefinition](https://shopify.dev/docs/api/admin-graphql/latest/queries/metafieldDefinition?example=retrieve-a-count-of-a-resources-metafields)

* [put](https://shopify.dev/docs/api/admin-rest/latest/resources/metafield.md#put-blogs-blog-id-metafields-metafield-id)

  [/admin/api/latest/blogs/{blog\_​id}/metafields/{metafield\_​id}.​json](https://shopify.dev/docs/api/admin-rest/latest/resources/metafield.md#put-blogs-blog-id-metafields-metafield-id)

  Updates a metafield

  [metafieldsSet](https://shopify.dev/docs/api/admin-graphql/latest/mutations/metafieldsSet?example=updates-a-metafield)

* [del](https://shopify.dev/docs/api/admin-rest/latest/resources/metafield.md#delete-blogs-blog-id-metafields-metafield-id)

  [/admin/api/latest/blogs/{blog\_​id}/metafields/{metafield\_​id}.​json](https://shopify.dev/docs/api/admin-rest/latest/resources/metafield.md#delete-blogs-blog-id-metafields-metafield-id)

  Deletes a metafield by its ID

  [metafieldsDelete](https://shopify.dev/docs/api/admin-graphql/latest/mutations/metafieldsDelete?example=deletes-a-metafield-by-its-id)

***

## The Metafield resource

### Properties

***

created\_at

**read-only**

->[createdAt](https://shopify.dev/docs/api/admin-graphql/latest/objects/Metafield#field-Metafield.fields.createdAt)

The date and time ([ISO 8601 format](https://en.wikipedia.org/wiki/ISO_8601)) when the metafield was created.

***

description

->[description](https://shopify.dev/docs/api/admin-graphql/latest/objects/Metafield#field-Metafield.fields.description)

The description of the metafield.

***

id

**read-only**

->[id](https://shopify.dev/docs/api/admin-graphql/latest/objects/Metafield#field-Metafield.fields.id)

The unique ID of the metafield.\
Required when updating a metafield, but should not be included when creating as it's created automatically.

***

key

->[key](https://shopify.dev/docs/api/admin-graphql/latest/objects/Metafield#field-Metafield.fields.key)

The unique identifier for a metafield within its namespace.\
Must be 3-64 characters long and can contain alphanumeric, hyphen, and underscore characters.

***

namespace

->[namespace](https://shopify.dev/docs/api/admin-graphql/latest/objects/Metafield#field-Metafield.fields.namespace)

The container for a group of metafields that the metafield is or will be associated with. Used in tandem with `key` to lookup a metafield on a resource, preventing conflicts with other metafields with the same `key`.\
Must be 3-255 characters long and can contain alphanumeric, hyphen, and underscore characters.

***

owner\_id

->[owner](https://shopify.dev/docs/api/admin-graphql/latest/objects/Metafield#field-Metafield.fields.owner)

The unique ID of the resource that the metafield is attached to.

***

owner\_resource

->[ownerType](https://shopify.dev/docs/api/admin-graphql/latest/objects/Metafield#field-Metafield.fields.ownerType)

The type of resource that the metafield is attached to.

***

updated\_at

**read-only**

->[updatedAt](https://shopify.dev/docs/api/admin-graphql/latest/objects/Metafield#field-Metafield.fields.updatedAt)

The date and time ([ISO 8601 format](https://en.wikipedia.org/wiki/ISO_8601)) when the metafield was last updated.

***

value

->[value](https://shopify.dev/docs/api/admin-graphql/latest/objects/Metafield#field-Metafield.fields.value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

***

type

->[type](https://shopify.dev/docs/api/admin-graphql/latest/objects/Metafield#field-Metafield.fields.type)

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

***

{}

## The Metafield resource

```json
{
  "created_at": "2012-03-13T16:09:54-04:00",
  "description": "The number of units at the warehouse.",
  "id": 915396206,
  "key": "warehouse",
  "namespace": "inventory",
  "owner_id": 548380009,
  "owner_resource": "product",
  "updated_at": "2012-08-24T14:02:15-04:00",
  "value": "25",
  "type": "single_line_text_field"
}
```

***

## postCreate a metafield

[metafieldsSet](https://shopify.dev/docs/api/admin-graphql/latest/mutations/metafieldsSet?example=create-a-metafield)

You can create any number of metafields for a resource. To create metafields, use the corresponding resource's endpoint as listed on the examples.

### Parameters

***

api\_version

**string**

**required**

***

blog\_id

**string**

**required**

***

### Examples

### Create a metafield for a blog

### Path parameters

blog\_​id=​382285388

**string**

**required**

### Request body

metafield​

**Metafield resource**

metafield.namespace:​"my\_fields"

->[namespace](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-namespace)

The container for a group of metafields that the metafield is or will be associated with. Used in tandem with `key` to lookup a metafield on a resource, preventing conflicts with other metafields with the same `key`.\
Must be 3-255 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.key:​"sponsor"

->[key](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-key)

The unique identifier for a metafield within its namespace.\
Must be 3-64 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.type:​"single\_line\_text\_field"

->[type](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-type)

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

metafield.value:​"Shopify"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

### Create a metafield for a collection

### Request body

metafield​

**Metafield resource**

metafield.namespace:​"my\_fields"

->[namespace](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-namespace)

The container for a group of metafields that the metafield is or will be associated with. Used in tandem with `key` to lookup a metafield on a resource, preventing conflicts with other metafields with the same `key`.\
Must be 3-255 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.key:​"discount"

->[key](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-key)

The unique identifier for a metafield within its namespace.\
Must be 3-64 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.type:​"single\_line\_text\_field"

->[type](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-type)

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

metafield.value:​"25%"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

### Create a metafield for a customer

### Request body

metafield​

**Metafield resource**

metafield.namespace:​"discounts"

->[namespace](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-namespace)

The container for a group of metafields that the metafield is or will be associated with. Used in tandem with `key` to lookup a metafield on a resource, preventing conflicts with other metafields with the same `key`.\
Must be 3-255 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.key:​"special"

->[key](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-key)

The unique identifier for a metafield within its namespace.\
Must be 3-64 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.value:​"yes"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

metafield.type:​"single\_line\_text\_field"

->[type](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-type)

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

### Create a metafield for a draft order

### Request body

metafield​

**Metafield resource**

metafield.namespace:​"my\_fields"

->[namespace](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-namespace)

The container for a group of metafields that the metafield is or will be associated with. Used in tandem with `key` to lookup a metafield on a resource, preventing conflicts with other metafields with the same `key`.\
Must be 3-255 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.key:​"purchase\_order"

->[key](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-key)

The unique identifier for a metafield within its namespace.\
Must be 3-64 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.type:​"single\_line\_text\_field"

->[type](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-type)

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

metafield.value:​"97453"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

### Create a metafield for a page

### Request body

metafield​

**Metafield resource**

metafield.namespace:​"my\_fields"

->[namespace](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-namespace)

The container for a group of metafields that the metafield is or will be associated with. Used in tandem with `key` to lookup a metafield on a resource, preventing conflicts with other metafields with the same `key`.\
Must be 3-255 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.key:​"subtitle"

->[key](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-key)

The unique identifier for a metafield within its namespace.\
Must be 3-64 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.type:​"single\_line\_text\_field"

->[type](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-type)

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

metafield.value:​"A subtitle for my page"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

### Create a metafield for a product

### Request body

metafield​

**Metafield resource**

metafield.namespace:​"inventory"

->[namespace](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-namespace)

The container for a group of metafields that the metafield is or will be associated with. Used in tandem with `key` to lookup a metafield on a resource, preventing conflicts with other metafields with the same `key`.\
Must be 3-255 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.key:​"warehouse"

->[key](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-key)

The unique identifier for a metafield within its namespace.\
Must be 3-64 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.value:​25

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

metafield.type:​"number\_integer"

->[type](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-type)

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

### Create a metafield for a product image

### Request body

metafield​

**Metafield resource**

metafield.namespace:​"translation"

->[namespace](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-namespace)

The container for a group of metafields that the metafield is or will be associated with. Used in tandem with `key` to lookup a metafield on a resource, preventing conflicts with other metafields with the same `key`.\
Must be 3-255 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.key:​"title\_spanish"

->[key](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-key)

The unique identifier for a metafield within its namespace.\
Must be 3-64 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.type:​"single\_line\_text\_field"

->[type](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-type)

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

metafield.value:​"botas"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

### Create a metafield for a product variant

### Request body

metafield​

**Metafield resource**

metafield.namespace:​"my\_fields"

->[namespace](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-namespace)

The container for a group of metafields that the metafield is or will be associated with. Used in tandem with `key` to lookup a metafield on a resource, preventing conflicts with other metafields with the same `key`.\
Must be 3-255 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.key:​"liner\_material"

->[key](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-key)

The unique identifier for a metafield within its namespace.\
Must be 3-64 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.type:​"single\_line\_text\_field"

->[type](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-type)

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

metafield.value:​"synthetic leather"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

### Create a metafield for an article

### Request body

metafield​

**Metafield resource**

metafield.namespace:​"my\_fields"

->[namespace](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-namespace)

The container for a group of metafields that the metafield is or will be associated with. Used in tandem with `key` to lookup a metafield on a resource, preventing conflicts with other metafields with the same `key`.\
Must be 3-255 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.key:​"category"

->[key](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-key)

The unique identifier for a metafield within its namespace.\
Must be 3-64 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.type:​"single\_line\_text\_field"

->[type](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-type)

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

metafield.value:​"outdoors"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

### Create a metafield for an order

### Request body

metafield​

**Metafield resource**

metafield.namespace:​"my\_fields"

->[namespace](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-namespace)

The container for a group of metafields that the metafield is or will be associated with. Used in tandem with `key` to lookup a metafield on a resource, preventing conflicts with other metafields with the same `key`.\
Must be 3-255 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.key:​"purchase\_order"

->[key](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-key)

The unique identifier for a metafield within its namespace.\
Must be 3-64 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.type:​"single\_line\_text\_field"

->[type](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-type)

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

metafield.value:​"123"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

### Create a metafield for the Shop resource

### Request body

metafield​

**Metafield resource**

metafield.namespace:​"my\_fields"

->[namespace](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-namespace)

The container for a group of metafields that the metafield is or will be associated with. Used in tandem with `key` to lookup a metafield on a resource, preventing conflicts with other metafields with the same `key`.\
Must be 3-255 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.key:​"my\_items"

->[key](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-key)

The unique identifier for a metafield within its namespace.\
Must be 3-64 characters long and can contain alphanumeric, hyphen, and underscore characters.

metafield.value:​"{\\"items\\":\[\\"some item\\"]}"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

metafield.type:​"json"

->[type](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-type)

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

### Creating a metafield without a key will fail and return an error

### Request body

metafield​

**Metafield resource**

metafield.key:​null

->[key](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldDefinitionInput#fields-key)

The unique identifier for a metafield within its namespace.\
Must be 3-64 characters long and can contain alphanumeric, hyphen, and underscore characters.

post

## /admin/api/2026-07/blogs/382285388/metafields.​json

```bash
curl -d '{"metafield":{"namespace":"my_fields","key":"sponsor","type":"single_line_text_field","value":"Shopify"}}' \
-X POST "https://your-development-store.myshopify.com/admin/api/2026-07/blogs/382285388/metafields.json" \
-H "X-Shopify-Access-Token: {access_token}" \
-H "Content-Type: application/json"
```

{}

## Response

JSON

```json
HTTP/1.1 201 Created
{
  "metafield": {
    "id": 1069228995,
    "namespace": "my_fields",
    "key": "sponsor",
    "value": "Shopify",
    "description": null,
    "owner_id": 382285388,
    "created_at": "2026-07-01T12:16:23-04:00",
    "updated_at": "2026-07-01T12:16:23-04:00",
    "owner_resource": "blog",
    "type": "single_line_text_field",
    "admin_graphql_api_id": "gid://shopify/Metafield/1069228995"
  }
}
```

### examples

* #### Create a metafield for a blog

  #####

  ```curl
  curl -d '{"metafield":{"namespace":"my_fields","key":"sponsor","type":"single_line_text_field","value":"Shopify"}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/blogs/382285388/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

  #### response

  ```json
  HTTP/1.1 201 Created{"metafield":{"id":1069228995,"namespace":"my_fields","key":"sponsor","value":"Shopify","description":null,"owner_id":382285388,"created_at":"2026-07-01T12:16:23-04:00","updated_at":"2026-07-01T12:16:23-04:00","owner_resource":"blog","type":"single_line_text_field","admin_graphql_api_id":"gid://shopify/Metafield/1069228995"}}
  ```

* #### Create a metafield for a collection

  #####

  ```curl
  curl -d '{"metafield":{"namespace":"my_fields","key":"discount","type":"single_line_text_field","value":"25%"}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/collections/482865238/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Create a metafield for a customer

  #####

  ```curl
  curl -d '{"metafield":{"namespace":"discounts","key":"special","value":"yes","type":"single_line_text_field"}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/customers/207119551/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Create a metafield for a draft order

  #####

  ```curl
  curl -d '{"metafield":{"namespace":"my_fields","key":"purchase_order","type":"single_line_text_field","value":"97453"}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/622762746/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Create a metafield for a page

  #####

  ```curl
  curl -d '{"metafield":{"namespace":"my_fields","key":"subtitle","type":"single_line_text_field","value":"A subtitle for my page"}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/pages/131092082/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Create a metafield for a product

  #####

  ```curl
  curl -d '{"metafield":{"namespace":"inventory","key":"warehouse","value":25,"type":"number_integer"}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/products/632910392/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Create a metafield for a product image

  #####

  ```curl
  curl -d '{"metafield":{"namespace":"translation","key":"title_spanish","type":"single_line_text_field","value":"botas"}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/product_images/850703190/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Create a metafield for a product variant

  #####

  ```curl
  curl -d '{"metafield":{"namespace":"my_fields","key":"liner_material","type":"single_line_text_field","value":"synthetic leather"}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/variants/49148385/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Create a metafield for an article

  #####

  ```curl
  curl -d '{"metafield":{"namespace":"my_fields","key":"category","type":"single_line_text_field","value":"outdoors"}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/articles/674387490/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Create a metafield for an order

  #####

  ```curl
  curl -d '{"metafield":{"namespace":"my_fields","key":"purchase_order","type":"single_line_text_field","value":"123"}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/orders/450789469/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Create a metafield for the Shop resource

  #####

  ```curl
  curl -d '{"metafield":{"namespace":"my_fields","key":"my_items","value":"{\"items\":[\"some item\"]}","type":"json"}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Creating a metafield without a key will fail and return an error

  #####

  ```curl
  curl -d '{"metafield":{"key":null}}' \
  -X POST "https://your-development-store.myshopify.com/admin/api/2026-07/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

  #### response

  ```json
  HTTP/1.1 422 Unprocessable Entity{"errors":{"type":["can't be blank"],"namespace":["can't be blank","is too short (minimum is 3 characters)"],"key":["can't be blank","is too short (minimum is 2 characters)"]}}
  ```

***

## getRetrieve a list of metafields from the resource's endpoint

[product](https://shopify.dev/docs/api/admin-graphql/latest/queries/product)

Retrieves a list of metafields attached to a particular resource by using the resource's endpoint.

### Parameters

***

api\_version

**string**

**required**

***

blog\_id

**string**

**required**

***

created\_at\_max

Show metafields created before date (format: 2022-02-25T16:15:47-04:00)

***

created\_at\_min

Show metafields created after date (format: 2022-02-25T16:15:47-04:00)

***

fields

Retrieve only certain fields, specified by a comma-separated list of fields names.

***

key

Show metafields with given key

***

limit

**≤ 250**

**default 50**

The maximum number of results to show on a page.

***

namespace

Show metafields with given namespace

***

since\_id

Show metafields created after the specified ID.

***

type

The type of data that the metafield stores in the `value` field. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

***

updated\_at\_max

Show metafields last updated before date (format: 2022-02-25T16:15:47-04:00)

***

updated\_at\_min

Show metafields last updated after date (format: 2022-02-25T16:15:47-04:00)

***

### Examples

### Retrieve metafields attached to a Blog

### Path parameters

blog\_​id=​382285388

**string**

**required**

### Retrieve metafields attached to a Collection

### Retrieve metafields attached to a Customer

### Retrieve metafields attached to a Draft Order

### Retrieve metafields attached to a Page

### Retrieve metafields attached to a Product

### Retrieve metafields attached to a Product Image

### Retrieve metafields attached to a Product Variant

### Retrieve metafields attached to an Article

### Retrieve metafields attached to an Order

### Retrieve metafields attached to the Shop

### Retrieve metafields attached to the Shop after the specified ID

### Query parameters

since\_​id=​721389482

Show metafields created after the specified ID.

get

## /admin/api/2026-07/blogs/382285388/metafields.​json

```bash
curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/blogs/382285388/metafields.json" \
-H "X-Shopify-Access-Token: {access_token}"
```

{}

## Response

JSON

```json
HTTP/1.1 200 OK
{
  "metafields": [
    {
      "id": 1069228999,
      "namespace": "my_fields",
      "key": "sponsor",
      "value": "Shopify",
      "description": null,
      "owner_id": 382285388,
      "created_at": "2026-07-01T12:16:27-04:00",
      "updated_at": "2026-07-01T12:16:27-04:00",
      "owner_resource": "blog",
      "type": "single_line_text_field",
      "admin_graphql_api_id": "gid://shopify/Metafield/1069228999"
    }
  ]
}
```

### examples

* #### Retrieve metafields attached to a Blog

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/blogs/382285388/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

  #### response

  ```json
  HTTP/1.1 200 OK{"metafields":[{"id":1069228999,"namespace":"my_fields","key":"sponsor","value":"Shopify","description":null,"owner_id":382285388,"created_at":"2026-07-01T12:16:27-04:00","updated_at":"2026-07-01T12:16:27-04:00","owner_resource":"blog","type":"single_line_text_field","admin_graphql_api_id":"gid://shopify/Metafield/1069228999"}]}
  ```

* #### Retrieve metafields attached to a Collection

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/collections/482865238/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve metafields attached to a Customer

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/customers/207119551/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve metafields attached to a Draft Order

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/622762746/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve metafields attached to a Page

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/pages/131092082/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve metafields attached to a Product

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/products/632910392/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve metafields attached to a Product Image

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/product_images/850703190/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve metafields attached to a Product Variant

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/variants/49148385/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve metafields attached to an Article

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/articles/674387490/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve metafields attached to an Order

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/orders/450789469/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve metafields attached to the Shop

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/metafields.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve metafields attached to the Shop after the specified ID

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/metafields.json?since_id=721389482" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

***

## getRetrieve a specific metafield

[product](https://shopify.dev/docs/api/admin-graphql/latest/queries/product)

Retrieve a metafield by specifying the ID. All fields of a metafield are returned unless specific fields are named.

### Parameters

***

api\_version

**string**

**required**

***

blog\_id

**string**

**required**

***

metafield\_id

**string**

**required**

***

fields

Retrieve only certain fields, specified by a comma-separated list of fields names.

***

### Examples

### Retrieve a single metafield by its ID attached to a Blog

### Retrieve a single metafield by its ID attached to a Collection

### Retrieve a single metafield by its ID attached to a Customer

### Retrieve a single metafield by its ID attached to a Draft Order

### Retrieve a single metafield by its ID attached to a Page

### Retrieve a single metafield by its ID attached to a Product

### Retrieve a single metafield by its ID attached to a Product Image

### Retrieve a single metafield by its ID attached to a Product Variant

### Retrieve a single metafield by its ID attached to an Article

### Retrieve a single metafield by its ID attached to an Order

### Retrieve a single metafield by its ID attached to the Shop resource

get

## /admin/api/2026-07/blogs/382285388/metafields/534526895.​json

```bash
curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/blogs/382285388/metafields/534526895.json" \
-H "X-Shopify-Access-Token: {access_token}"
```

{}

## Response

JSON

```json
HTTP/1.1 200 OK
{
  "metafield": {
    "id": 534526895,
    "namespace": "translation",
    "key": "title_fr",
    "value": "Le iPod",
    "description": "Blog French title translation",
    "owner_id": 241253187,
    "created_at": "2026-07-01T12:15:55-04:00",
    "updated_at": "2026-07-01T12:15:55-04:00",
    "owner_resource": "blog",
    "type": "single_line_text_field",
    "admin_graphql_api_id": "gid://shopify/Metafield/534526895"
  }
}
```

### examples

* #### Retrieve a single metafield by its ID attached to a Blog

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/blogs/382285388/metafields/534526895.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

  #### response

  ```json
  HTTP/1.1 200 OK{"metafield":{"id":534526895,"namespace":"translation","key":"title_fr","value":"Le iPod","description":"Blog French title translation","owner_id":241253187,"created_at":"2026-07-01T12:15:55-04:00","updated_at":"2026-07-01T12:15:55-04:00","owner_resource":"blog","type":"single_line_text_field","admin_graphql_api_id":"gid://shopify/Metafield/534526895"}}
  ```

* #### Retrieve a single metafield by its ID attached to a Collection

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/collections/482865238/metafields/1010236510.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve a single metafield by its ID attached to a Customer

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/customers/207119551/metafields/220591908.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve a single metafield by its ID attached to a Draft Order

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/622762746/metafields/106172460.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve a single metafield by its ID attached to a Page

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/pages/131092082/metafields/290519330.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve a single metafield by its ID attached to a Product

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/products/632910392/metafields/1001077698.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve a single metafield by its ID attached to a Product Image

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/product_images/850703190/metafields/625663657.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve a single metafield by its ID attached to a Product Variant

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/variants/49148385/metafields/323119633.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve a single metafield by its ID attached to an Article

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/articles/674387490/metafields/838981074.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve a single metafield by its ID attached to an Order

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/orders/450789469/metafields/915396079.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve a single metafield by its ID attached to the Shop resource

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/metafields/721389482.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

***

## getRetrieve a count of a resource's metafields.

[metafieldDefinition](https://shopify.dev/docs/api/admin-graphql/latest/queries/metafieldDefinition?example=retrieve-a-count-of-a-resources-metafields)

Get a count of all metafields that belong to a particular resource.

### Parameters

***

api\_version

**string**

**required**

***

blog\_id

**string**

**required**

***

### Examples

### Retrieve a count of metafields attached to a Blog

### Path parameters

blog\_​id=​382285388

**string**

**required**

### Retrieve a count of metafields attached to a Collection

### Retrieve a count of metafields attached to a Customer

### Retrieve a count of metafields attached to a Draft Order

### Retrieve a count of metafields attached to a Page

### Retrieve a count of metafields attached to a Product

### Retrieve a count of metafields attached to a Product Image

### Retrieve a count of metafields attached to a Product Variant

### Retrieve a count of metafields attached to an Article

### Retrieve a count of metafields attached to an Order

### Retrieve a count of metafields attached to the Shop resource

get

## /admin/api/2026-07/blogs/382285388/metafields/count.​json

```bash
curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/blogs/382285388/metafields/count.json" \
-H "X-Shopify-Access-Token: {access_token}"
```

{}

## Response

JSON

```json
HTTP/1.1 200 OK
{
  "count": 0
}
```

### examples

* #### Retrieve a count of metafields attached to a Blog

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/blogs/382285388/metafields/count.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

  #### response

  ```json
  HTTP/1.1 200 OK{"count":0}
  ```

* #### Retrieve a count of metafields attached to a Collection

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/collections/482865238/metafields/count.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve a count of metafields attached to a Customer

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/customers/207119551/metafields/count.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve a count of metafields attached to a Draft Order

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/622762746/metafields/count.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve a count of metafields attached to a Page

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/pages/131092082/metafields/count.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve a count of metafields attached to a Product

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/products/632910392/metafields/count.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve a count of metafields attached to a Product Image

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/product_images/850703190/metafields/count.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve a count of metafields attached to a Product Variant

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/variants/49148385/metafields/count.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve a count of metafields attached to an Article

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/articles/674387490/metafields/count.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve a count of metafields attached to an Order

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/orders/450789469/metafields/count.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Retrieve a count of metafields attached to the Shop resource

  #####

  ```curl
  curl -X GET "https://your-development-store.myshopify.com/admin/api/2026-07/metafields/count.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

***

## putUpdates a metafield

[metafieldsSet](https://shopify.dev/docs/api/admin-graphql/latest/mutations/metafieldsSet?example=updates-a-metafield)

Updates a metafield. The properties that can be updated are `value` and `type`.

### Parameters

***

api\_version

**string**

**required**

***

blog\_id

**string**

**required**

***

metafield\_id

**string**

**required**

***

### Examples

### Update a metafield for a Blog

### Request body

metafield​

**Metafield resource**

metafield.id:​534526895

**read-only**

The unique ID of the metafield.\
Required when updating a metafield, but should not be included when creating as it's created automatically.

metafield.value:​"a translated blog title"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

metafield.type:​"single\_line\_text\_field"

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

### Update a metafield for a Collection

### Request body

metafield​

**Metafield resource**

metafield.id:​1010236510

**read-only**

The unique ID of the metafield.\
Required when updating a metafield, but should not be included when creating as it's created automatically.

metafield.value:​"seo title"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

metafield.type:​"single\_line\_text\_field"

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

### Update a metafield for a Customer

### Request body

metafield​

**Metafield resource**

metafield.id:​220591908

**read-only**

The unique ID of the metafield.\
Required when updating a metafield, but should not be included when creating as it's created automatically.

metafield.value:​"yes"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

metafield.type:​"single\_line\_text\_field"

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

### Update a metafield for a Draft Order

### Request body

metafield​

**Metafield resource**

metafield.id:​106172460

**read-only**

The unique ID of the metafield.\
Required when updating a metafield, but should not be included when creating as it's created automatically.

metafield.value:​"110000"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

metafield.type:​"single\_line\_text\_field"

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

### Update a metafield for a Page

### Request body

metafield​

**Metafield resource**

metafield.id:​290519330

**read-only**

The unique ID of the metafield.\
Required when updating a metafield, but should not be included when creating as it's created automatically.

metafield.value:​"An updated translation"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

metafield.type:​"single\_line\_text\_field"

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

### Update a metafield for a Product

### Request body

metafield​

**Metafield resource**

metafield.id:​1001077698

**read-only**

The unique ID of the metafield.\
Required when updating a metafield, but should not be included when creating as it's created automatically.

metafield.value:​"having fun"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

metafield.type:​"single\_line\_text\_field"

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

### Update a metafield for a Product Image

### Request body

metafield​

**Metafield resource**

metafield.id:​625663657

**read-only**

The unique ID of the metafield.\
Required when updating a metafield, but should not be included when creating as it's created automatically.

metafield.value:​"translated description"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

metafield.type:​"single\_line\_text\_field"

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

### Update a metafield for a Product Variant

### Request body

metafield​

**Metafield resource**

metafield.id:​323119633

**read-only**

The unique ID of the metafield.\
Required when updating a metafield, but should not be included when creating as it's created automatically.

metafield.value:​"Red"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

metafield.type:​"single\_line\_text\_field"

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

### Update a metafield for a Shop resource

### Request body

metafield​

**Metafield resource**

metafield.id:​721389482

**read-only**

The unique ID of the metafield.\
Required when updating a metafield, but should not be included when creating as it's created automatically.

metafield.value:​"\[\\"something new\\"]"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

metafield.type:​"list.single\_line\_text\_field"

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

### Update a metafield for an Article

### Request body

metafield​

**Metafield resource**

metafield.id:​838981074

**read-only**

The unique ID of the metafield.\
Required when updating a metafield, but should not be included when creating as it's created automatically.

metafield.value:​"a translated title"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

metafield.type:​"single\_line\_text\_field"

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

### Update a metafield for an Order

### Request body

metafield​

**Metafield resource**

metafield.id:​915396079

**read-only**

The unique ID of the metafield.\
Required when updating a metafield, but should not be included when creating as it's created automatically.

metafield.value:​"Provided a discount code"

->[value](https://shopify.dev/docs/api/admin-graphql/latest/input-objects/MetafieldsSetInput#fields-value)

The data stored in the metafield. Always stored as a string, regardless of the metafield's type.

metafield.type:​"single\_line\_text\_field"

The type of data that is stored in the metafield. Refer to the list of [supported types](https://shopify.dev/apps/metafields/types).

put

## /admin/api/2026-07/blogs/382285388/metafields/534526895.​json

```bash
curl -d '{"metafield":{"id":534526895,"value":"a translated blog title","type":"single_line_text_field"}}' \
-X PUT "https://your-development-store.myshopify.com/admin/api/2026-07/blogs/382285388/metafields/534526895.json" \
-H "X-Shopify-Access-Token: {access_token}" \
-H "Content-Type: application/json"
```

{}

## Response

JSON

```json
HTTP/1.1 200 OK
{
  "metafield": {
    "value": "a translated blog title",
    "owner_id": 241253187,
    "description": "Blog French title translation",
    "namespace": "translation",
    "key": "title_fr",
    "id": 534526895,
    "created_at": "2026-07-01T12:15:55-04:00",
    "updated_at": "2026-07-01T12:16:19-04:00",
    "owner_resource": "blog",
    "type": "single_line_text_field",
    "admin_graphql_api_id": "gid://shopify/Metafield/534526895"
  }
}
```

### examples

* #### Update a metafield for a Blog

  #####

  ```curl
  curl -d '{"metafield":{"id":534526895,"value":"a translated blog title","type":"single_line_text_field"}}' \
  -X PUT "https://your-development-store.myshopify.com/admin/api/2026-07/blogs/382285388/metafields/534526895.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

  #### response

  ```json
  HTTP/1.1 200 OK{"metafield":{"value":"a translated blog title","owner_id":241253187,"description":"Blog French title translation","namespace":"translation","key":"title_fr","id":534526895,"created_at":"2026-07-01T12:15:55-04:00","updated_at":"2026-07-01T12:16:19-04:00","owner_resource":"blog","type":"single_line_text_field","admin_graphql_api_id":"gid://shopify/Metafield/534526895"}}
  ```

* #### Update a metafield for a Collection

  #####

  ```curl
  curl -d '{"metafield":{"id":1010236510,"value":"seo title","type":"single_line_text_field"}}' \
  -X PUT "https://your-development-store.myshopify.com/admin/api/2026-07/collections/482865238/metafields/1010236510.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Update a metafield for a Customer

  #####

  ```curl
  curl -d '{"metafield":{"id":220591908,"value":"yes","type":"single_line_text_field"}}' \
  -X PUT "https://your-development-store.myshopify.com/admin/api/2026-07/customers/207119551/metafields/220591908.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Update a metafield for a Draft Order

  #####

  ```curl
  curl -d '{"metafield":{"id":106172460,"value":"110000","type":"single_line_text_field"}}' \
  -X PUT "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/622762746/metafields/106172460.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Update a metafield for a Page

  #####

  ```curl
  curl -d '{"metafield":{"id":290519330,"value":"An updated translation","type":"single_line_text_field"}}' \
  -X PUT "https://your-development-store.myshopify.com/admin/api/2026-07/pages/131092082/metafields/290519330.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Update a metafield for a Product

  #####

  ```curl
  curl -d '{"metafield":{"id":1001077698,"value":"having fun","type":"single_line_text_field"}}' \
  -X PUT "https://your-development-store.myshopify.com/admin/api/2026-07/products/632910392/metafields/1001077698.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Update a metafield for a Product Image

  #####

  ```curl
  curl -d '{"metafield":{"id":625663657,"value":"translated description","type":"single_line_text_field"}}' \
  -X PUT "https://your-development-store.myshopify.com/admin/api/2026-07/product_images/850703190/metafields/625663657.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Update a metafield for a Product Variant

  #####

  ```curl
  curl -d '{"metafield":{"id":323119633,"value":"Red","type":"single_line_text_field"}}' \
  -X PUT "https://your-development-store.myshopify.com/admin/api/2026-07/variants/49148385/metafields/323119633.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Update a metafield for a Shop resource

  #####

  ```curl
  curl -d '{"metafield":{"id":721389482,"value":"[\"something new\"]","type":"list.single_line_text_field"}}' \
  -X PUT "https://your-development-store.myshopify.com/admin/api/2026-07/metafields/721389482.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Update a metafield for an Article

  #####

  ```curl
  curl -d '{"metafield":{"id":838981074,"value":"a translated title","type":"single_line_text_field"}}' \
  -X PUT "https://your-development-store.myshopify.com/admin/api/2026-07/articles/674387490/metafields/838981074.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

* #### Update a metafield for an Order

  #####

  ```curl
  curl -d '{"metafield":{"id":915396079,"value":"Provided a discount code","type":"single_line_text_field"}}' \
  -X PUT "https://your-development-store.myshopify.com/admin/api/2026-07/orders/450789469/metafields/915396079.json" \
  -H "X-Shopify-Access-Token: {access_token}" \
  -H "Content-Type: application/json"
  ```

***

## delDeletes a metafield by its ID

[metafieldsDelete](https://shopify.dev/docs/api/admin-graphql/latest/mutations/metafieldsDelete?example=deletes-a-metafield-by-its-id)

Deletes a metafield by its ID.

### Parameters

***

api\_version

**string**

**required**

***

blog\_id

**string**

**required**

***

metafield\_id

**string**

**required**

***

### Examples

### Delete a metafield by its ID for a Blog

### Delete a metafield by its ID for a Collection

### Delete a metafield by its ID for a Customer

### Delete a metafield by its ID for a Draft Order

### Delete a metafield by its ID for a Page

### Delete a metafield by its ID for a Product

### Delete a metafield by its ID for a Product Image

### Delete a metafield by its ID for a Product Variant

### Delete a metafield by its ID for an Article

### Delete a metafield by its ID for an Order

### Delete a metafield by its ID for the Shop resource

del

## /admin/api/2026-07/blogs/382285388/metafields/534526895.​json

```bash
curl -X DELETE "https://your-development-store.myshopify.com/admin/api/2026-07/blogs/382285388/metafields/534526895.json" \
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

* #### Delete a metafield by its ID for a Blog

  #####

  ```curl
  curl -X DELETE "https://your-development-store.myshopify.com/admin/api/2026-07/blogs/382285388/metafields/534526895.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

  #### response

  ```json
  HTTP/1.1 200 OK{}
  ```

* #### Delete a metafield by its ID for a Collection

  #####

  ```curl
  curl -X DELETE "https://your-development-store.myshopify.com/admin/api/2026-07/collections/482865238/metafields/1010236510.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Delete a metafield by its ID for a Customer

  #####

  ```curl
  curl -X DELETE "https://your-development-store.myshopify.com/admin/api/2026-07/customers/207119551/metafields/220591908.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Delete a metafield by its ID for a Draft Order

  #####

  ```curl
  curl -X DELETE "https://your-development-store.myshopify.com/admin/api/2026-07/draft_orders/622762746/metafields/106172460.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Delete a metafield by its ID for a Page

  #####

  ```curl
  curl -X DELETE "https://your-development-store.myshopify.com/admin/api/2026-07/pages/131092082/metafields/290519330.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Delete a metafield by its ID for a Product

  #####

  ```curl
  curl -X DELETE "https://your-development-store.myshopify.com/admin/api/2026-07/products/632910392/metafields/1001077698.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Delete a metafield by its ID for a Product Image

  #####

  ```curl
  curl -X DELETE "https://your-development-store.myshopify.com/admin/api/2026-07/product_images/850703190/metafields/625663657.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Delete a metafield by its ID for a Product Variant

  #####

  ```curl
  curl -X DELETE "https://your-development-store.myshopify.com/admin/api/2026-07/variants/49148385/metafields/323119633.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Delete a metafield by its ID for an Article

  #####

  ```curl
  curl -X DELETE "https://your-development-store.myshopify.com/admin/api/2026-07/articles/674387490/metafields/838981074.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Delete a metafield by its ID for an Order

  #####

  ```curl
  curl -X DELETE "https://your-development-store.myshopify.com/admin/api/2026-07/orders/450789469/metafields/915396079.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```

* #### Delete a metafield by its ID for the Shop resource

  #####

  ```curl
  curl -X DELETE "https://your-development-store.myshopify.com/admin/api/2026-07/metafields/721389482.json" \
  -H "X-Shopify-Access-Token: {access_token}"
  ```
