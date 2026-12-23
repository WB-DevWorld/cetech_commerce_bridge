# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The shop contract and its acceptance cases stay true to the code (docs/SHOP_CONTRACT.md).

Every file the contract names must exist, and the acceptance list must hold each of the 63 cases of
the two shop plans of 22 December 2026 exactly once, with a state the quality gate knows.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "docs" / "SHOP_CONTRACT.md"
ACCEPTANCE = ROOT / "docs" / "quality" / "SHOP_ACCEPTANCE.md"
STATES = {"verified", "failed", "unverified", "n/a"}
CASES = (
	[f"T{n:02d}" for n in range(1, 26)]
	+ [f"C{n}" for n in range(1, 15)]
	+ [f"S{n}" for n in range(1, 13)]
	+ [f"X{n:02d}" for n in range(1, 13)]
)


def _named_paths(text):
	return sorted(set(re.findall(r"`((?:cetech_commerce_bridge|docs)/[\w/.-]+\.(?:py|md))`", text)))


def _case_rows(text):
	rows = {}
	for line in text.splitlines():
		cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
		if len(cells) == 5 and re.fullmatch(r"[TCSX]\d{1,2}", cells[0]):
			rows.setdefault(cells[0], []).append(cells[4])
	return rows


class TestShopContract(unittest.TestCase):
	def test_every_file_the_contract_names_exists(self):
		names = _named_paths(CONTRACT.read_text())
		self.assertTrue(names)
		self.assertEqual([name for name in names if not (ROOT / name).exists()], [])

	def test_every_acceptance_case_is_listed_once_with_a_known_state(self):
		rows = _case_rows(ACCEPTANCE.read_text())
		self.assertEqual(len(CASES), 63)
		self.assertEqual(sorted(rows), sorted(CASES))
		self.assertEqual({case: states for case, states in rows.items() if len(states) != 1}, {})
		self.assertEqual({case: s[0] for case, s in rows.items() if s[0] not in STATES}, {})
