# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The public picture store: approved product pictures, in the sizes shops need, on fast storage.

Frank's choice of 22 Dec 2026 ("Cloudflare R2, start building"). The PIM keeps each original,
private, on this site. When a shop is to show a picture of an approved product, this app copies
it to an object store (Cloudflare R2, or any other that speaks S3) and gives the shop that
address, so that shops never load pictures from ERPNext itself. See docs/PICTURE_STORE.md.

- ``client.py``: the one place that talks to the object store. It puts files and never deletes.
- ``copies.py``: makes the sizes, keeps a record of each copy, and answers "where is this picture".
"""
