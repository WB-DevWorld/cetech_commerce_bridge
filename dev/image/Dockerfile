# The CETECH suite image with one version of cetech_commerce_bridge added to it.
#
# It is built on a suite image that already holds cetech_pim, named by digest, and adds or
# replaces only apps/cetech_commerce_bridge. frappe, erpnext, cetech_pim and the other apps
# stay the layers of the base, so they cannot move by accident.
#
#   docker build -f dev/image/Dockerfile \
#     --build-arg BASE=ghcr.io/wb-devworld/cetech-frappe-suite-pim@sha256:<digest> \
#     --build-arg BRIDGE_VERSION=0.1.0 \
#     -t ghcr.io/wb-devworld/cetech-frappe-suite-pim:bridge-0.1.0-on-<first 8 of the digest> \
#     <folder that holds ctx/>
#
# ctx/ is `git archive <tag>` of this repository without CLAUDE.md, .github and dev.
# .github/workflows/suite-image.yml does all of this. The base that workflow uses on a
# version tag is the one line in dev/image/BASE_IMAGE.
#
# The site's stack lists its apps from the apps folder each time it starts, so the new folder
# is all it needs to see the app. The app is still not installed on a site until
# `bench --site <site> install-app cetech_commerce_bridge` has run there.
ARG BASE
FROM ${BASE}
ARG BRIDGE_VERSION
USER frappe
WORKDIR /home/frappe/frappe-bench
# An older version's folder, package record and assets link go first, so only one is on record.
RUN rm -rf apps/cetech_commerce_bridge assets/cetech_commerce_bridge \
      env/lib/python3.*/site-packages/cetech_commerce_bridge-*.dist-info \
 && mkdir apps/cetech_commerce_bridge
COPY --chown=frappe:root ctx/ apps/cetech_commerce_bridge/
RUN env/bin/python -m pip install --no-cache-dir --no-deps -e apps/cetech_commerce_bridge \
 && ln -s /home/frappe/frappe-bench/apps/cetech_commerce_bridge/cetech_commerce_bridge/public assets/cetech_commerce_bridge \
 && env/bin/python -c "import cetech_commerce_bridge, importlib.metadata as m; want='${BRIDGE_VERSION}'; assert cetech_commerce_bridge.__version__ == want, (cetech_commerce_bridge.__version__, want); assert m.version('cetech_commerce_bridge') == want; assert cetech_commerce_bridge.__file__.startswith('/home/frappe/frappe-bench/apps/cetech_commerce_bridge/')" \
 && env/bin/python -c "import cetech_pim; from pathlib import Path; root = Path(cetech_pim.__file__).parent; assert not (root / 'publication' / 'woocommerce').exists(), 'this base holds a cetech_pim that still has the WooCommerce part: use cetech_pim 0.14.0 or later'" \
 && test -f assets/cetech_commerce_bridge/js/woocommerce_plan_snapshot.js
LABEL org.opencontainers.image.title="cetech-frappe-suite-pim" \
      cetech.bridge.version="${BRIDGE_VERSION}"
