# The public picture store

Frank's choice of 22 Dec 2026 ("Cloudflare R2, start building"). Built and tested against a stand-in; not yet run against a real bucket. Off until a System Manager switches it on.

## What it does

The PIM keeps each original picture, private, on the ERPNext site. When a product prepared for a shop is worked out, each of its pictures is copied once to an object store that speaks S3 (Cloudflare R2 is the one chosen), and shops are given that address. Shoppers' browsers then load pictures from the store's network and never from ERPNext.

| File | Longest side | For |
| --- | --- | --- |
| JPEG, quality 88 | at most 2048 | Google, WooCommerce |
| WebP, quality 80 | 400, 800 and 1600 | web pages, each device the size it shows |

- A picture is never enlarged: a small original gives fewer sizes, the largest being its own.
- A photo lying on its side is turned, details of the camera are left out, and a clear background becomes white.
- An address looks like `https://media.example.com/p1/<20 letters>/yellow-pump-2048.jpg`. The letters come from the picture itself, so an address always shows the same picture and may be kept for a year (`Cache-Control: public, max-age=31536000, immutable`). A changed picture gets new addresses.
- `p1` is the recipe. Raise `RECIPE` in `copies.py` when the sizes or quality change, and clear the Picture Copies records so that all are made again.

## Who gets what

- **Medusa:** the largest WebP as picture and thumbnail; every size in `metadata.cetech_pictures`: `[{"url", "jpeg", "sizes": [{"url", "width", "height"}]}]`. A product whose pictures are being copied waits, for an hour at most, then goes without saying anything about pictures, so the shop keeps those it has. A product the PIM keeps out of a sales channel never waits.
- **Google file:** the JPEG. While it is being copied, the product's line says to make the file again in a few minutes.
- **WooCommerce:** the JPEG when it is there, otherwise the 30-minute link as before. WooCommerce fetches it once and keeps its own copy. Sending to WooCommerce does not itself ask for a copy.
- **A picture held as a web address** is not copied; its own address is used, as before.

## What is made public

Only a picture in the sealed copy of an approved listing. If the file was changed or replaced after the approval, it is not copied, and Picture Copies says so. A copied picture can be opened by anyone who has the address, also after the product is taken off sale: the store app never deletes. To take one down, delete its folder in the bucket and clear it from the store's cache.

## Setting it up at Cloudflare

1. **R2 Object Storage > Create bucket.** A bucket for product pictures only, never the one for backups.
2. Open the bucket, **Settings > Custom Domains > Add**, and connect a name on a domain that is on the same Cloudflare account, such as `media.example.com`. It is Active within a few minutes. Leave the `r2.dev` address off: Cloudflare limits its speed and means it for trying out.
3. On the R2 page, **Account Details > API Tokens > Manage > Create Account API token**: permission **Object Read & Write**, limited to this bucket. Cloudflare shows the Secret Access Key once. The S3 address is `https://<account id>.r2.cloudflarestorage.com` (with `.eu` before `.r2` for a bucket kept in the EU).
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

- `picture_store/client.py`: the only code that talks to the store. One PUT and one GET, no redirects, no delete; Signature Version 4 checked against Amazon's published example and against botocore.
- `picture_store/copies.py`: `copy_of` (what a shop's code asks), `ready_jpeg`, `copy_waiting` (the round, on the long queue, up to 20 minutes), `renditions` (the sizes), `test_picture_store` and `try_again` (the buttons).
- Record types: `Bridge Picture Store` (settings), `Bridge Picture Copy` (one for each picture as approved).
- Tests: `tests/test_picture_store.py`.
