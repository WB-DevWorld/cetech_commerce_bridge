#!/usr/bin/env python3
"""CETECH Product Details: bring its lists in step with the PIM's, and pack it into one plugin.

python3 shop_helpers/build_product_details.py --lists <folder of cetech_pim>   writes data/ from the PIM's dictionary
python3 shop_helpers/build_product_details.py <folder for the zip>             writes cetech-product-details-<version>.zip

The PIM's lists (``cetech_pim/data/product_kinds``) are the truth. ``tests/test_product_details.py`` fails
when the plugin's copies differ from the PIM the store app is tested with.
"""

import json
import re
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent / "cetech-product-details"
NAME = HERE.name
# What a buyer may ask of any goods, for a product whose kind nobody has chosen yet.
GENERAL = {
	"code": "general",
	"name": "Other goods",
	"required": [],
	"recommended": [
		"material", "colour", "length", "width", "height", "net_weight_each", "power", "in_the_box",
		"used_for", "works_with", "how_to_use", "care", "part_number", "country_of_origin", "standards_mark",
		"warranty", "warranty_by", "warranty_covers", "further_details",
	],
	"google": [],
}  # fmt: skip


def lists(pim):
	"""``{file name: text}`` of the plugin's data files, worked out from the PIM in this folder."""
	data = Path(pim) / "cetech_pim" / "data"
	dictionary = json.loads((data / "product_kinds" / "details.json").read_text())
	kinds = json.loads((data / "product_kinds" / "kinds.json").read_text())
	groups = {row["code"]: row["name"] for row in dictionary["groups"]}
	details = {
		row["code"]: {
			"name": row["name"],
			"group": row["group"],
			"type": row["type"],
			"help": row.get("help") or "",
			"units": row.get("units") or [],
			"options": dict(row.get("options") or []),
		}
		for row in dictionary["details"]
	}
	forms = {
		row["code"]: {
			"name": row["name"],
			"must": row["required"],
			"good": row["recommended"],
			"used": row.get("used") or [],
			"documents": row.get("documents") or [],
			"note": row.get("note") or "",
			"google": row["google"],
		}
		for row in [GENERAL, *kinds["kinds"]]
	}
	taxonomy = (data / "google_product_taxonomy" / "taxonomy-with-ids.en-US.txt").read_text().splitlines()
	paths = dict(line.split(" - ", 1) for line in taxonomy if " - " in line and not line.startswith("#"))
	return {
		"dictionary.php": php({"edition": kinds["edition"], "groups": groups, "details": details}),
		"kinds.php": php(forms),
		"categories.php": php({int(number): path for number, path in paths.items()}),
		"../wpml-config.xml": _for_translations(details),
	}


def _for_translations(details):
	"""For a shop in several languages with WPML: words are translated, codes, numbers and units are the same."""
	words = {f"cetech_{code}" for code, row in details.items() if row["type"] in ("Text", "Long Text")}
	words |= {"cetech_features", "cetech_more"}
	same = {f"cetech_{code}" for code in details} | {
		f"cetech_{code}_unit" for code, row in details.items() if row["type"] == "Measurement"
	}
	same |= {"cetech_model", "cetech_videos", "cetech_diagrams", "cetech_files"}
	rows = [(name, "translate" if name in words else "copy") for name in sorted(words | same)]
	fields = "".join(f'\t\t<custom-field action="{action}">{name}</custom-field>\n' for name, action in rows)
	return (
		"<wpml-config>\n\t<custom-fields>\n"
		+ fields
		+ "\t</custom-fields>\n\t<taxonomies>\n"
		+ '\t\t<taxonomy translate="0">cetech_kind</taxonomy>\n\t</taxonomies>\n</wpml-config>\n'
	)


def php(value):
	return (
		"<?php\n// Written by shop_helpers/build_product_details.py from the PIM's lists. Never edited by hand.\n"
		f"defined( 'ABSPATH' ) || exit;\nreturn {_php(value)};\n"
	)


def _php(value, depth=0):
	if isinstance(value, dict | list):
		if not value:
			return "array()"
		pairs = value.items() if isinstance(value, dict) else ((None, one) for one in value)
		rows = [("" if key is None else f"{_php(key)} => ") + _php(one, depth + 1) for key, one in pairs]
		if depth > 1:
			return f"array( {', '.join(rows)} )"
		tab = "\t" * (depth + 1)
		return "array(\n" + "".join(f"{tab}{row},\n" for row in rows) + "\t" * depth + ")"
	if isinstance(value, int):
		return str(value)
	return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def build(folder):
	"""Write the zip into ``folder`` and return its path. The same files always give the same zip."""
	version = re.search(r"^ \* Version: (\S+)$", (HERE / f"{NAME}.php").read_text(), re.M).group(1)
	target = Path(folder) / f"{NAME}-{version}.zip"
	with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as packed:
		for path in sorted(one for one in HERE.rglob("*") if one.is_file()):
			entry = zipfile.ZipInfo(
				f"{NAME}/{path.relative_to(HERE).as_posix()}", date_time=(2026, 1, 1, 0, 0, 0)
			)
			entry.external_attr = 0o644 << 16
			entry.compress_type = zipfile.ZIP_DEFLATED
			packed.writestr(entry, path.read_bytes())
	return target


if __name__ == "__main__":
	if sys.argv[1:2] == ["--lists"]:
		for name, text in lists(sys.argv[2]).items():
			(HERE / "data" / name).write_text(text)
	else:
		print(build(sys.argv[1] if len(sys.argv) > 1 else "."))
