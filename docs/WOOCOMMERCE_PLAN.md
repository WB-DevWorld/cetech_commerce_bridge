# The WooCommerce plan

How the plan is built and what it holds. This text was the section "WooCommerce provider plan" of the `cetech_pim` README up to 0.13.0 and moved here with the code. Paths that begin with `cetech_pim.publication.woocommerce` are now `cetech_commerce_bridge.woocommerce`.

A publication snapshot is not a WooCommerce request, and a provider plan is not a published product.

```text
PIM Publication Snapshot
        ↓
Canonical contract 1.0
        ↓
WooCommerce adapter contract 1.0
        ↓
Provider plan
        ↓
Future transport
        ↓
WooCommerce REST
```

Up to 0.8.2 the PIM contract is `1.0` and the WooCommerce adapter contract is its own `1.0`; on `pilot/0.9` both are `1.1`, from 0.10.0 both are `1.2`, and from 0.13.0 both are `1.3` (plain pack codes in the PIM contract; units in full and packs told apart without a lettered code in the adapter contract). Changing how the adapter writes a desired document changes the adapter contract, not the PIM contract.

The adapter is registered in application code under the provider code `woocommerce`. A profile cannot store a Python path. `PublicationTransport` is a protocol only. From 0.6.0 the WooCommerce sender (`woocommerce/sender.py`) sends a plan's documents through the send list; see `docs/SENDING_PRODUCTS.md`. Before that there was no sender, no credential field, and no WooCommerce client.

## Topology

`PIM WooCommerce Publication Profile` says how one product model appears on one sales surface in one locale. The default is Unconfigured. Nothing in migrate guesses Simple for an existing listing.

| Topology | Meaning |
| --- | --- |
| Unconfigured | Not transformable. The set of listings may be drafted first. |
| Simple | Exactly one participating listing becomes one WooCommerce simple product. |
| Variable | One product model becomes one parent. Each participating listing becomes one variation. At least two listings, and at least one family attribute with `variant_dimension`. |

Packaging offers are not variations unless a profile says so. Two offers on one SKU stay two offers. A Simple profile can include one of them and leave the other out.

ERPNext Item Variant relationships do not choose this topology. A family attribute with `variant_dimension` is the only selector signal. Other technical attributes stay specifications (`variation` false). Saving that flag does not create an ERP variant.

When the variant-dimension value is the same on every snapshot, because attribute values live on the product model, each variation option is the offer display label. If those labels collide, or two variations would reuse one ERP item code, the plan is not transportable. The WooCommerce `sku` is that ERP item code. A variable parent omits `sku` so it does not invent a second stock identity.

## Identities

| WooCommerce object | PIM identity | External entity type |
| --- | --- | --- |
| Simple product | PIM Listing | `product` |
| Variable parent | PIM Product Model | `product` |
| Variation | PIM Listing | `variation` |
| Category | PIM Category | `category` |
| Image | PIM Media Asset | `media` |

A listing is one offer on one surface in one locale, so training and production do not share a variation identity. The mapping is not proof that the remote object still exists. `remote_verified` stays false.

A variable plan is built only from a current approved snapshot for every participating listing. A missing or stale sibling snapshot blocks the plan. The adapter does not read the live product to fill a sibling.

## Desired document

Official WooCommerce REST API `wc/v3` product and variation fields used here:

| WooCommerce field | Canonical source |
| --- | --- |
| `name` | `content.title` |
| `slug` | `content.slug` |
| `description` | `content.long_description` |
| `short_description` | `content.short_description_html` where the text has bold or italic (PIM D59), else `content.short_description` |
| `type` | Profile topology, `simple` or `variable` |
| `status` | Always `draft` |
| `catalog_visibility` | Always `hidden` |
| `sku` | The listing's store SKU, which starts as the CETECH SKU's code (such as `PIM-000123`); not the ERPNext item code. An order line finds its Item through the store's number for the product first, then by a SKU that is an Item code (the shop's older products), then by a company's own SKU (`docs/ORDERS.md`). Omitted on a variable parent |
| `categories` | Resolved numeric ids only |
| `images` | Resolved attachment id, or a public URL when the snapshot already has one |
| `attributes` | Variant dimension as a selector. Other attributes as visible specifications. On `pilot/0.9` a measurement keeps its unit, so 18 with unit V reads `18 V`; the unit text is the ERPNext UOM name stored in the snapshot |
| `default_attributes` | First variation option, on a variable parent |

SEO title and meta description stay in `catalogue_seo` on the plan, read from the snapshot's `content.seo_title` and `content.meta_description`. The plan does not name an SEO plugin's keys. The sender takes `catalogue_seo` out of what it sends and, when the Store Connection names Yoast SEO or Rank Math, writes the two texts into that plugin's fields in `meta_data` (`docs/SENDING_PRODUCTS.md`, "Search title and description"; not released). Locale stays on the target. Translation linkage is `unresolved`.

The official product status default is `publish`. This adapter does not use it. Approved catalogue data is still a draft hidden document until a later explicit operation. Price, sale price, stock quantity, stock status, manage stock, and backorders are omitted. Absence is not zero.

## Transformable and transportable

Transformable means the snapshots, topology, and variant dimensions are enough to build a deterministic plan. Transportable means every category id and required media id in that plan is already known locally.

A valid snapshot with a missing category mapping is transformable and not transportable. That does not change the snapshot, the listing, or the product. The plan lists the unresolved dependency. It does not create the category or upload the file.

Private media with `export_required` stays unresolved until a mapping of entity type `media` exists. A public http(s) URL that does not need export may be a WooCommerce `src`. Primary image is position 0. Alternates follow PIM order. Disabled placements, disabled assets, disabled media roles, and unusable sources never enter the canonical payload, so they never enter the plan.

The provider document hash is the SHA-256 of the plan without that hash field. It changes when catalogue copy, topology, the adapter contract, the variation set, or a resolved external id changes. It does not change because a mapping row was touched, because Item Price changed, or because stock changed. Sync log time is not inside the plan.

The plan is computed. It is not a DocType. Preparing it writes `Provider Plan Prepared` or `Provider Plan Blocked` on the sync log. Those rows are local. Create, Update, Media Export, Reconcile, and Webhook are still not written.

## Deferred pending staging source audit

Rank Math, WPML, B2BKing, Woodmart, and CETECH plugin meta are named in `deferred_pending_staging_source_audit`. Their remote keys are not guessed. Audiences and canonical SEO remain on the plan for that later audit.

The list is left as it is although Rank Math's and Yoast SEO's keys were read on the staging shop on 6 December 2026: changing it would change every plan's fingerprint, and a plan captured earlier would read as changed. The keys are the sender's, not the plan's.

