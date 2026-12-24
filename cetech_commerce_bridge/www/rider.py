# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The rider page: one run's drops, by the run's link (dispatch/rider.py, ADR-0013)."""

no_cache = 1


def get_context(context):
	context.no_cache = 1
	context.no_breadcrumbs = 1
	context.show_sidebar = 0
	context.title = "Your run"
	# Never indexed, never shared: the link is the rider's key to the run.
	context.metatags = {"robots": "noindex, nofollow"}
	return context
