# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""This app takes from the PIM only what the PIM offers in `cetech_pim.api` (ADR-0005).

A new need is met by adding the name to `cetech_pim/api.py` first, in the PIM's repository, and
then importing it from there. The tests may still use `cetech_pim.tests` (its base class and
factories); everything else in the app's code goes through the public surface.
"""

import ast
import pathlib
import unittest

APP = pathlib.Path(__file__).resolve().parents[1]
ALLOWED = {"cetech_pim.api"}


def _outside_the_surface():
	found = []
	for path in sorted(APP.rglob("*.py")):
		if "tests" in path.relative_to(APP).parts:
			continue
		for node in ast.walk(ast.parse(path.read_text(), str(path))):
			if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] == "cetech_pim":
				if node.module not in ALLOWED:
					found.append(f"{path.relative_to(APP)}:{node.lineno} from {node.module}")
			elif isinstance(node, ast.Import):
				for alias in node.names:
					if alias.name.split(".")[0] == "cetech_pim" and alias.name not in ALLOWED:
						found.append(f"{path.relative_to(APP)}:{node.lineno} import {alias.name}")
	return found


class TestPimPublicSurface(unittest.TestCase):
	def test_the_app_imports_the_pim_only_through_its_api(self):
		self.assertEqual(_outside_the_surface(), [])

	def test_every_name_taken_is_offered(self):
		from cetech_pim import api

		for path in sorted(APP.rglob("*.py")):
			if "tests" in path.relative_to(APP).parts:
				continue
			for node in ast.walk(ast.parse(path.read_text(), str(path))):
				if isinstance(node, ast.ImportFrom) and node.module == "cetech_pim.api":
					for alias in node.names:
						self.assertIn(alias.name, api.__all__, f"{path.relative_to(APP)} takes {alias.name}")
