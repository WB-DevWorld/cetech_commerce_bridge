"""Say whether the key tool's three variables reached this container. Never prints a key.

For trying the route of `Run-OnStaging.ps1` with a made-up key: it prints the shop address (not
secret), and for each half of the key only whether it arrived, how it starts (ck_ or cs_) and how long it is.
"""

import os

address = os.environ.get("CETECH_SHOP_URL", "")
print(f"address: {address or '(none)'}")
for name, start in (("CETECH_CONSUMER_KEY", "ck_"), ("CETECH_CONSUMER_SECRET", "cs_")):
	value = os.environ.get(name, "")
	print(
		f"{name}: {'arrived' if value else 'missing'}, starts {start}: {value.startswith(start)}, {len(value)} characters"
	)
