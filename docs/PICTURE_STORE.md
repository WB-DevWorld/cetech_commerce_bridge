# The public picture store

Frank's choice of 22 Dec 2026 ("Cloudflare R2, start building"), widened by him on 23 Dec 2026: one shared store for every shop, one file for all of them, nothing copied or uploaded again, and what is no longer needed deleted by itself. Built and tested against a stand-in; not yet run against a real bucket. The WooCommerce part was also run against a real WooCommerce 11.3.1 on WordPress 7.2 (23 Dec 2026). Off until a System Manager switches it on.

## What it does

The PIM keeps each original picture, private, on the ERPNext site. When a product prepared for a shop is worked out, each of its pictures is copied once to an object store that speaks S3 (Cloudflare R2 is the one chosen), and shops are given that address. Shoppers' browsers then load pictures from the store's network and never from ERPNext.

| File | Longest side | For |
| --- | --- | --- |
| JPEG, quality 88 | at most 2000 | Google, WooCommerce, marketplaces ([Jumia's guide for international sellers](https://vendor.jumia.com/?p=1560) takes no more) |
| WebP, quality 80 | 400, 800 and 1600 | web pages, each device the size it shows |

- A picture is never enlarged: a small original gives fewer sizes, the largest being its own.
- A photo lying on its side is turned, details of the camera are left out, and a clear background becomes white.
- **Made with AI:** a picture whose file says so (IPTC `DigitalSourceType`) says so in every size, because [Google asks for it](https://support.google.com/merchants/answer/6324350?hl=en). Only that one word goes along, never a name, a place or a camera (`picture_store/made_with.py`). Read from the file's XMP or from its Content Credentials (C2PA), whose signature does not outlive a new size.
- An address looks like `https://media.example.com/p1/<20 letters>/yellow-pump-2000.jpg`. The letters come from the picture itself, so an address always shows the same picture and may be kept for a year (`Cache-Control: public, max-age=31536000, immutable`). A changed picture gets new addresses.
- `p1` is the recipe. Raise `RECIPE` in `copies.py` when the sizes or quality change, and clear the Picture Copies records so that all are made again; the clean-up deletes the old files once no shop shows them.

- **A PDF** (manual, datasheet, certificate) is copied as it is, under `d1/`. A file that only calls itself a PDF is refused. **A video** stays on YouTube; shops get its link.
- **The same file is stored once**, whichever records hold it: the second one gets the first one's addresses.
- **A picture that is only a link** is copied too, when its website is named under **Also Copy Pictures From**. See below.

## Who gets what

- **Medusa:** the largest WebP as picture and thumbnail; every size in `metadata.cetech_pictures`: `[{"url", "jpeg", "sizes": [{"url", "width", "height"}], "kind"}]`. `kind` is what the picture is for in the PIM, such as `primary_image`, `dimension_diagram` or `size_guide`, for a shop that gives one a place of its own. A product whose pictures are being copied waits, for an hour at most, then goes without saying anything about pictures, so the shop keeps those it has. `alt` is there when the PIM describes the picture. `metadata.cetech_documents` and `metadata.cetech_videos` are lists of `{"title", "kind", "url"}`. A product the PIM keeps out of a sales channel never waits.
- **Google file:** the JPEG. While it is being copied, the product's line says to make the file again in a few minutes.
- **WooCommerce, with the shop helper** (`shop_helpers/cetech-shared-pictures.php`, inside the CETECH Store Connector plugin that any shop can upload: `shop_helpers/README.md`): the shop shows the shared picture itself, in the size each device needs, and keeps no file. A picture the shop already has its own copy of switches to the shared one the next time its product is sent; the old file stays on the shop. Manuals and videos show in a **Downloads** tab. A product whose pictures are being copied waits for them, about an hour at most.
- **WooCommerce, without the helper:** the shop fetches the JPEG once and keeps a copy of its own.
- **A picture held as a web address** of a site that is not named keeps its own address, as before.

## A shop with its own pictures

In the PIM, for each product and each shop, staff choose the shared pictures, the shop's own choice of them, or **Left as the shop has them**; the same for videos and documents (PIM D42). The files stay one: a choice only says which of them a shop shows.

| Where | What happens |
| --- | --- |
| WooCommerce | One shop is one sales surface, so its product gets exactly what was chosen. Left as the shop has them: the change says nothing about pictures (or the Downloads tab), and what is there stays |
| Google | The same; the first picture chosen is the one in the file. There is nothing to leave, so that choice is not offered |
| Medusa | One Medusa product stands in several storefronts and has one list of pictures. That list is the choice for the surface named first on the connection. A storefront whose sales channel names another surface (**What May Be Sold Here**) gets its own set in `metadata.cetech_media_by_channel`, and shows it once its own code reads it (For the other teams, below) |
| ERPNext Items, the till | An Item holds one picture: the one marked with its own version, or else the shared main one, put there with **Show the PIM's Main Picture on Items**. A picture somebody uploaded on the Item stays |

**Pictures of one version.** In the PIM a picture can be marked with what it shows, such as Colour Red (PIM D43). The product keeps all its pictures, and each choice also gets its own:

| Where | What a choice gets |
|---|---|
| WooCommerce | Its own picture, and further ones as its gallery, by the numbers the shop gave them on the main product. A choice without one shows the main product's, and loses a picture somebody put on it at the shop. Once the last mark is taken off a product, its choices keep what they last had |
| Medusa | `thumbnail` (Matlao's shop reads it) and `metadata.cetech_variant_pictures`, a list of addresses that are also in the product's pictures. They follow the surface named first on the connection |
| Google | Its line leads with its own version's picture; pictures of other versions are left out |
| ERPNext Items | Its own version's first shared picture |

A picture that only one shop shows is in use like any other, so the clean-up leaves it.

## Pictures that are only links

Many ERPNext Items show a picture by its address on the old website, and lose it when that website goes.

1. On Picture Store, name the website under **Also Copy Pictures From**, one on each line. Name only our own.
2. **Pictures that are links > Copy linked pictures.** Every picture of the PIM and of ERPNext Items that is a link to a named site is copied in the background. Press it again to try failed ones again.
3. **Pictures that are links > Show the copies on Items.** Each Item then shows the copy. The old address stays on the Picture Copies record.

Only https, only the named sites, no redirect, at most 25 MB. A site that does not answer is left for the next round. So is one that is overloaded, or whose Cloudflare shows its check page for visitors: no picture is counted as failed for that.

**Thousands of them** take many rounds, by themselves. Pictures and documents of approved products always go first. Links get at most ten minutes of a round and are read one after the other, so that other work of the long queue gets its turn and the website is not flooded. Not timed on a real site yet: press the button on the staging site first and see how many are Ready after an hour.

## The clean-up

Once a day (**Delete What Is No Longer Used**, on unless unticked), so that nobody has to open Cloudflare for it:

- A copy is **in use** while it is on a product that is not archived or switched off, in the latest prepared copy of a listing, or shown by an Item or a PIM picture as a link.
- A copy not in use is marked **Not Used Since**. After 30 days (**After This Many Days**) its files are deleted, unless **a shop still shows it**: the last change of a product that shop took names it. Send that product again and it goes too.
- A picture that **an order names** stays, however old the order: a store keeps on each line of an order the address the picture had when it went into the basket, and shows it to the customer. This counts the orders the store app has read. A basket that was never ordered does not count.
- On Sundays the bucket's own list is read, and files no record knows are deleted once they are two days old. Only files with the store app's own kind of name are ever touched.
- **Delete now**, on a copy, does it at once, and is refused while something uses it. When only past orders still show it, it asks first: a picture may have to go for good. **Clean-up > Clean up now** does a whole round.
- **What It Did** says how many files went and how much room that made.

Three guards: only the site whose mark (`owner.txt`) is in the bucket deletes there, so that a practice site made from a backup never does; a round that would delete more than 20 copies and more than a quarter of all of them deletes nothing and asks for **Clean up now**; and the originals in the PIM are never touched.

Cloudflare's network may go on showing a deleted file for a while to someone who has its address. To stop that at once, purge the address in Cloudflare's cache.

## Take down now

For a file that should never have been public: a supplier's invoice, a paper with somebody's name on it, a picture we may not use. Asked for by the POII team in DonLoft issue 122 (PF11). A PIM Manager opens the copy in **Picture Copies** and presses **Take down now**:

1. Its files are deleted at once, whatever still uses them: products, Items, shops, past orders. Those show a gap until they are repaired.
2. It is held back: neither this record nor another with the very same file is copied again, and no shop, Google's file or temporary link gets another address of it instead. Medusa stores that take products are told at their next round; a WooCommerce shop when the product is sent again.
3. The person sees what is left: products to repair, Items that show it, shops that still name it, the addresses to clear in Cloudflare by hand (**Caching > Configuration > Custom Purge > URL**), and where it is still open outside the store: the website it was linked from, or its original when that is a public file of this site.

If the picture store does not answer, the file is held back all the same, and **Delete its files again** finishes the work. **Allow it again** is the way back after a wrong press; the file gets the same addresses.

What it cannot reach: a copy in somebody's browser (kept up to a year), a copy a WooCommerce shop or a customer made, and the same picture saved anew, which is another file. It holds only while the picture store is on. The original in the PIM is not touched: take it off the product there, and have the product approved again.

## Known gaps

Neither matters while the store is off. Both are to be closed before a shop that uses it sells goods with a safety sheet.

- **An order names its pictures, not its documents.** So the clean-up cannot know that a customer was given an older edition of a safety sheet, and deletes it like any file no longer used. Record 0033 (CETECH-ERPNext PR 170) says that edition is kept as long as the order. The simplest guard: never delete a safety sheet of a product that was ever sold.
- **What was taken down is known only to the database.** After a restore of a backup from before the press, the file would be copied again (record 0039). The list has to be kept outside the database too.

## What is made public

Only a picture in the sealed copy of an approved listing. If the file was changed or replaced after the approval, it is not copied, and Picture Copies says so. A copied file can be opened by anyone who has the address, until it is deleted (The clean-up, above). A linked picture is copied without an approval: anyone could open it already.

## Setting it up at Cloudflare

1. **R2 Object Storage > Create bucket.** A bucket for product pictures and documents only, never the one for backups. One bucket for each ERPNext site: a practice site needs its own.
2. Open the bucket, **Settings > Custom Domains > Add**, and connect a name on a domain that is on the same Cloudflare account, such as `media.example.com`. It is Active within a few minutes. Leave the `r2.dev` address off: Cloudflare limits its speed and means it for trying out.
3. On the R2 page, **Account Details > API Tokens > Manage > Create Account API token**: permission **Object Read & Write**, limited to this bucket (it includes listing and deleting, which the clean-up needs). Cloudflare shows the Secret Access Key once. The S3 address is `https://<account id>.r2.cloudflarestorage.com` (with `.eu` before `.r2` for a bucket kept in the EU).
4. In the store app, **Channels > Picture Store**: Storage Address (the S3 address without the bucket's name), Bucket, Region `auto`, Public Address, and the two keys. Save, then **Test the store**.
5. The row in CETECH-ERPNext `docs/CONNECTIONS.md` is there. Tick **Copy Approved Pictures to This Store**.

A shop that lists the addresses it may show pictures from (Matlao does) needs the public address added first.

## When something goes wrong

| What | What happens |
| --- | --- |
| The key is refused, the bucket is not found, the store is down | The round stops, Picture Store says why, no try is used up, and it goes on by itself within five minutes of being put right |
| One picture cannot be opened or is refused | Five tries, then Failed, with the reason; the others go on |
| The picture was changed or taken away after approval | Failed at once. Have the product approved and prepared again |

Failed pictures are counted by the hourly alerts.

## For whoever builds on it

- `picture_store/client.py`: the only code that talks to the store. One signed way in (put, get, list, delete), and a plain reading of a public address or a named website, never following a redirect; Signature Version 4 checked against Amazon's published example and against botocore.
- `picture_store/copies.py`: `copy_of` (what a shop's code asks), `ready_jpeg`, `copy_waiting` (the round, on the long queue, up to 20 minutes), `renditions` (the sizes), `test_picture_store` and `try_again` (the buttons).
- `picture_store/take_down.py`: `take_down` and `allow_again` (the buttons).
- `picture_store/cleaning.py`: `in_use`, `shops_showing`, `orders_showing`, `clean_up` (daily), `delete_now` and `clean_up_now` (the buttons).
- `picture_store/documents.py`: a listing's documents and videos as links. `picture_store/words.py`: what a picture shows, from the PIM. `picture_store/shop_choice.py`: what a shop keeps for itself. `picture_store/items.py`: the main picture on ERPNext Items.
- Record types: `Bridge Picture Store` (settings), `Bridge Picture Copy` (one for each picture as approved).
- Tests: `tests/test_picture_store.py`, `tests/test_shop_choice.py`.

## For the other teams: one shared store, nothing copied

The rule for every shop: **show the address you are given; do not download it and upload it again.** The addresses never change what they show and may be cached for a year.

**The Medusa team**

1. Products from the store app arrive with pictures at the shared public address. Nothing to build.
2. Files uploaded in Medusa's own admin still land on the Medusa server. Add the S3 file provider, with a bucket of its own in the same Cloudflare account and a key limited to it:

```ts
{ resolve: "@medusajs/medusa/file", options: { providers: [{
  resolve: "@medusajs/medusa/file-s3", id: "s3",
  options: {
    file_url: process.env.S3_FILE_URL, endpoint: process.env.S3_ENDPOINT, bucket: process.env.S3_BUCKET,
    access_key_id: process.env.S3_ACCESS_KEY_ID, secret_access_key: process.env.S3_SECRET_ACCESS_KEY,
    region: "auto", acl: false,
  } }] } }
```

   `acl: false`, because R2 has no access lists. **That also means R2 keeps nothing in the bucket private.** Medusa puts its exports (orders and customers, as CSV) through the same provider, so block `.csv` on that public address with a Cloudflare rule before anyone exports.
3. Files uploaded before the change stay on the server until they are uploaded again.

**The Matlao team**

1. Add the shared public address to `img-src` in `apps/web/next.config.ts`; without it the browser shows no product picture. An address under a domain already listed there needs no change.
2. Keep `metadata.cetech_pictures` from the product and use `sizes` for `srcset`, so that a phone loads 400 pixels and not 1600. `alt` describes the picture. Without the field, use the picture as before.
3. Show `metadata.cetech_documents` and `metadata.cetech_videos` as links.
4. Where `metadata.cetech_media_by_channel[<your sales channel id>]` is there, use its `cetech_pictures`, `cetech_documents` and `cetech_videos` in place of the product's own. A field that is not in it is the same as the product's; an empty list means none. A picture there has `url`, and `sizes` when the shared store has it. The other storefronts on Medusa do the same.
5. Members' photos have their own R2 code already; it needs its bucket and settings switched on.

**A WooCommerce shop**

1. Products from the PIM: the shop helper above.
2. What staff upload in the shop itself (banners, blog and page pictures) and the old Media Library: a ready-made offload plugin that takes Cloudflare R2, not our own code (Frank's question of 23 Dec 2026). Advanced Media Offloader lists R2 and moves an existing library in its free version; WP Offload Media lists Amazon, DigitalOcean and Google only. **Not tried yet.** Try it on the staging shop first, with local files kept, in a bucket of its own.
3. An offload plugin alone would not do for the PIM's products: each shop would still hold a copy of its own.

**Which bucket is whose.** One Cloudflare account; one bucket and one key for each writer (this site, Medusa, Matlao, each shop's own uploads), so that no system can delete another's files.
