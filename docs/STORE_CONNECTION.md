# A store's connection

How the store app reaches one store. From 18 November 2026, when Frank named the staging shop (`staging.cetechbpa.com`, decision D13). **It only reads.** Nothing in the store app can create, change or delete anything at a store until the first sender, on the owner's word.

## Setting one up

1. In the store's WordPress, as an administrator: WooCommerce, Settings, Advanced, REST API, **Add key**. Give it a plain description ("CETECH store app, read only"), a user who manages the shop, and **Read** permission. WooCommerce shows the Consumer Key and Consumer Secret once.
2. In the PIM, as a System Manager: open the store's **PIM External Instance** and check that its Base URL is the store's address with https.
3. Open **Store Connections** and add one for that store. Paste the Consumer Key and the Consumer Secret into their boxes, and save. The person who made the key types it; it is never sent by chat or kept in a file.
4. Press **Test the connection**. Works means the store answered and accepted the key. The page then shows the store's WooCommerce version, its currency and how many products it has.

The key is kept encrypted by Frappe and is never shown again. To change it, paste a new one; the connection then shows Not Tested until it is tried. To stop the store app reaching the store at all, revoke the key in WooCommerce.

## What the test does

Two requests, both reading: the store's status (`system_status`) and one product (`products`, to learn how many there are). It keeps only the WooCommerce version, the currency and the number of products, and nothing else of what the store sent.

| Result | Meaning |
| --- | --- |
| Not Tested | The key it holds has not been tried |
| Works | The store answered and accepted the key |
| Refused | The store answered no. What the Store Said gives its reason, never the key |
| Could Not Reach | No answer: wrong address, the store is down, or the line dropped |

## Who may do what

A System Manager enters and changes keys. A PIM Manager may open a connection and test it. Nobody else sees connections.

## For whoever builds on it

All talk with a store goes through `woocommerce/client.py`, `ReadOnlyClient(connection).get(path, params)`. It reads the key at the moment of the request, sends it only over https, follows no redirect, stays inside the store's `/wp-json/wc/v3/`, and raises `StoreUnreachable` or `StoreRefused`. The guard in `tests/test_bridge_app.py` fails if anything else opens a web connection, if the client gains a way to write, or if a key field appears outside `Bridge Store Connection`. Adding writing is the step that needs the owner's word, and the guard is changed with it, on purpose.
