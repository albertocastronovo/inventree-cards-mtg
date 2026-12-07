"""Background tasks (run by the InvenTree worker)."""

import structlog

logger = structlog.get_logger('inventree')


def refresh_prices(force: bool = False) -> dict:
    """Download the Cardmarket data (if it changed) and re-price all MtG parts."""
    from .clients.cardmarket import CardmarketError, refresh
    from .services.pricing import refresh_all_prices

    try:
        download = refresh(force=force)
    except CardmarketError as exc:
        logger.error('cards-mtg: Cardmarket download failed: %s', exc)
        download = {'updated': False, 'error': str(exc)}

    prices = refresh_all_prices()

    return {'download': download, 'prices': prices}
