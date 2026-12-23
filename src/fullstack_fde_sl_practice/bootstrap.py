"""Builds the services from settings."""

import httpx

from .config import Settings
from .reference_data import ReferenceData
from .services.duplicates import DuplicateService
from .services.pricing import PricingService
from .services.processing import QuoteProcessor
from .services.review import ReviewService
from .services.routing import RoutingService
from .services.stock import StockService
from .services.validation import ValidationService
from .store import Store


def build_processor(
    settings: Settings,
    reference: ReferenceData | None = None,
    stock_transport: httpx.BaseTransport | None = None,
) -> QuoteProcessor:
    policy = settings.policy
    reference = reference or ReferenceData.load(settings.reporting_db)
    store = Store(settings.db_path)
    return QuoteProcessor(
        reference=reference,
        clock=policy.clock,
        store=store,
        validation=ValidationService(reference),
        duplicates=DuplicateService(policy.duplicates, store),
        pricing=PricingService(reference),
        stock=StockService(policy.stock_api, transport=stock_transport),
        review=ReviewService(policy.review, reference),
        routing=RoutingService(policy.approval, reference),
    )
