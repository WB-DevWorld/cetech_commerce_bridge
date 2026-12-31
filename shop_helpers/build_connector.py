#!/usr/bin/env python3
"""Pack the shop helpers into one plugin that any WooCommerce shop can upload.

python3 shop_helpers/build_connector.py <folder for the zip>

The helper files stay where they are, one copy of each; the zip holds them under ``parts/``.
"""

import re
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "cetech-store-connector"
MAIN = HERE / NAME / f"{NAME}.php"
PARTS = (
	"cetech-shared-pictures.php",
	"cetech-quantity-discounts-read.php",
	"cetech-local-words.php",
	"cetech-one-payment-at-a-time.php",
	"cetech-new-arrivals.php",
)


def build(folder):
	"""Write the zip into ``folder`` and return its path. The same files always give the same zip."""
	version = re.search(r"^ \* Version: (\S+)$", MAIN.read_text(), re.M).group(1)
	target = Path(folder) / f"{NAME}-{version}.zip"
	files = [(f"{NAME}/{MAIN.name}", MAIN)] + [(f"{NAME}/parts/{part}", HERE / part) for part in PARTS]
	with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as packed:
		for name, path in files:
			entry = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
			entry.external_attr = 0o644 << 16
			entry.compress_type = zipfile.ZIP_DEFLATED
			packed.writestr(entry, path.read_bytes())
	return target


if __name__ == "__main__":
	print(build(sys.argv[1] if len(sys.argv) > 1 else "."))
