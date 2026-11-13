# Laptop bench with cetech_commerce_bridge next to cetech_pim.
# Built on the PIM's own laptop image, which the PIM stack builds first
# (cetech_pim/dev/laptop/Dockerfile): same Frappe, ERPNext, Python and Node.
ARG BASE=cetech-pim-laptop:f16.52.0-e16.51.1
FROM ${BASE}

USER frappe
WORKDIR /home/frappe/frappe-bench

# Register the app as an editable package. Only the packaging stub is copied;
# at run time the working tree is mounted over apps/cetech_commerce_bridge.
COPY --chown=frappe:root pyproject.toml README.md license.txt apps/cetech_commerce_bridge/
COPY --chown=frappe:root cetech_commerce_bridge/__init__.py apps/cetech_commerce_bridge/cetech_commerce_bridge/__init__.py
RUN env/bin/python -m pip install --no-cache-dir -e apps/cetech_commerce_bridge \
	&& ln -s /home/frappe/frappe-bench/apps/cetech_commerce_bridge/cetech_commerce_bridge/public assets/cetech_commerce_bridge
