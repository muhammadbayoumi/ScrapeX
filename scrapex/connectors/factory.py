"""Family -> connector dispatch (ENGINEERING.md A3, P5 explicit registry).

Only families with a landed, tested connector appear here. An unimplemented
family fails loud with a clear message — never a silent no-op.
"""
from __future__ import annotations

import sys

from ..config import SourceEntry
from ..source_settings import SourceRules
from ..vocab import ConnectorFamily
from .aramco import AramcoFuelConnector
from .base import HttpFetcher, SiteConnector, resolve_fetcher
from .centralbank import CentralBankRatesConnector
from .custom_json import CustomJsonConnector
from .gpp import GlobalPetrolPricesConnector
from .heidelberg import HeidelbergPriceMatrixConnector
from .hybris import HybrisOccConnector
from .magento import MagentoGraphqlConnector
from .pinksheet import PinkSheetConnector
from .salla import SallaConnector
from .shopify import ShopifyConnector
from .thefuelprice import TheFuelPriceConnector
from .woocommerce import WooCommerceConnector
from .zid import ZidConnector

# Families whose connector can collect the source's OWN published history (the `_history`
# mode). Declared here beside the builders so a new family cannot gain the capability
# without the registry saying so — and the Run panel offers History backfill only to these.
HISTORY_CAPABLE = frozenset({ConnectorFamily.STATIC_HTML_TABLE, ConnectorFamily.WORLDBANK_PINK_SHEET})


def supports_history(family: ConnectorFamily) -> bool:
    return family in HISTORY_CAPABLE


# The connector CLASS per family, called with the fetcher by `build_connector`
# -- the class itself rather than a lambda around it, so `entry_urls` can
# reach the connector MODULE a family is registered with and ask it for the
# urls its crawl opens on (#1410).
_BUILDERS = {
    ConnectorFamily.SHOPIFY_JSON: ShopifyConnector,
    ConnectorFamily.MAGENTO_GRAPHQL: MagentoGraphqlConnector,
    ConnectorFamily.WOOCOMMERCE_STOREAPI: WooCommerceConnector,
    ConnectorFamily.SALLA_HTML: SallaConnector,
    ConnectorFamily.HYBRIS_OCC: HybrisOccConnector,
    ConnectorFamily.ZID_HTML: ZidConnector,
    ConnectorFamily.CUSTOM_JSON_API: CustomJsonConnector,
    ConnectorFamily.HEIDELBERG_PRICE_MATRIX: HeidelbergPriceMatrixConnector,
    ConnectorFamily.STATIC_HTML_TABLE: GlobalPetrolPricesConnector,
    ConnectorFamily.ARAMCO_FUEL_PAGE: AramcoFuelConnector,
    ConnectorFamily.WORLDBANK_PINK_SHEET: PinkSheetConnector,
    ConnectorFamily.CENTRAL_BANK_RATES: CentralBankRatesConnector,
    ConnectorFamily.THEFUELPRICE_CHART: TheFuelPriceConnector,
}


def entry_urls(source: SourceEntry) -> tuple[str, ...]:
    """The urls a crawl of `source` asks for before it has read a page (#1410,
    first finding).

    The robots look judged the base url alone, and for the one family whose
    crawl opens on another path that answered wrongly: madar's connector POSTs
    every request to {base}/graphql, its robots.txt disallows /graphql while
    its root is allowed, and the look said "allows this source" for a crawl
    that would have collected nothing. The connector module registered here
    answers, so what the owner is shown before choosing is what the crawl
    itself asks (#1413's rule: the answer shown is the answer acted on). A
    family whose module declares none answers the base url -- what the look
    judged until now -- so those families' answers do not change. A family
    this registry does not know answers nothing: nothing honest is known
    about its crawl.
    """
    builder = _BUILDERS.get(source.family)
    if builder is None:
        return ()
    declare = getattr(sys.modules[builder.__module__], "entry_urls", None)
    return declare(source) if declare else (source.base_url,)


def build_connector(source: SourceEntry, rules: SourceRules,
                    crawl_settings: dict | None = None) -> tuple[SiteConnector, HttpFetcher]:
    """Return (connector, fetcher) for a source. The caller owns the fetcher's
    lifetime (close it after the crawl) so request counts can be recorded.

    `rules` is `source_settings.effective` for this source: what it is fetched AS --
    agent, pace, robots -- which is his to choose, beside `source`, which says how
    the site is read and is the manifest's.

    `crawl_settings` carries the owner's politeness and timeout choices (spec 33).
    They are passed in rather than read here, so this module keeps no opinion
    about where settings live and a test needs no database to build a connector.
    """
    builder = _BUILDERS.get(source.family)
    if builder is None:
        raise NotImplementedError(
            f"no connector implemented for family {source.family.value!r} "
            f"(source {source.source_key}); implemented: "
            f"{[f.value for f in _BUILDERS]}"
        )
    fetcher = resolve_fetcher(source, rules, crawl_settings)
    return builder(fetcher), fetcher
