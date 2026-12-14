"""The Alpaca Markets integration.

Provides Home Assistant integration with Alpaca Markets trading platform:
- Account monitoring (portfolio value, cash, buying power, P&L)
- Market status (open/closed, next open/close times)
- Position tracking (open positions, unrealized P&L)
- Order management (open orders count, place/cancel orders)
- Services for order placement and position management
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api.client import AlpacaAPIClient
from .api.exceptions import AlpacaAuthError, AlpacaConnectionError, AlpacaError
from .const import (
    CONF_API_KEY_ID,
    CONF_API_SECRET_KEY,
    CONF_TRADING_MODE,
    DATA_CLIENT,
    DATA_COORDINATOR,
    DEFAULT_TRADING_MODE,
    DOMAIN,
    PLATFORMS,
)
from .coordinator import AlpacaDataCoordinator
from .services import register_services

_LOGGER = logging.getLogger(__name__)
_MARKETPLACE_CHECKED_KEY = f"{DOMAIN}_marketplace_checked"


async def async_ensure_marketplace_repo(
    hass: HomeAssistant, repo_full_name: str = "FaserF/ha-finance-hub"
) -> bool:
    """Register and auto-install the successor repo in HA Marketplace (triggers restart_required)."""
    for domain in ("marketplace", "hacs"):
        manager = hass.data.get(domain)
        if manager is None:
            continue
        target_repo = None
        repos = getattr(manager, "repositories", None)
        repo_iter = (
            list(repos.values())
            if isinstance(repos, dict)
            else list(getattr(repos, "list_all", []) or [])
        )
        for repo_obj in repo_iter:
            full_name = getattr(getattr(repo_obj, "data", None), "full_name", "") or ""
            if full_name.lower() == repo_full_name.lower():
                target_repo = repo_obj
                break
        if target_repo is None:
            register_fn = getattr(manager, "async_register_repository", None)
            if callable(register_fn):
                try:
                    await register_fn(repo_full_name, "integration")
                    repos = getattr(manager, "repositories", None)
                    repo_iter = (
                        list(repos.values())
                        if isinstance(repos, dict)
                        else list(getattr(repos, "list_all", []) or [])
                    )
                    for repo_obj in repo_iter:
                        full_name = (
                            getattr(getattr(repo_obj, "data", None), "full_name", "")
                            or ""
                        )
                        if full_name.lower() == repo_full_name.lower():
                            target_repo = repo_obj
                            break
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug(
                        "Could not register %s in %s: %s", repo_full_name, domain, err
                    )
        if target_repo is not None:
            if not getattr(getattr(target_repo, "data", None), "installed", False):
                install_fn = getattr(target_repo, "async_install", None)
                if callable(install_fn):
                    try:
                        await install_fn()
                    except Exception as err:  # noqa: BLE001
                        _LOGGER.debug(
                            "Could not auto-install %s: %s", repo_full_name, err
                        )
            return True
    return False


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    """Set up the Alpaca Markets integration."""
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Alpaca Markets from a config entry."""
    _LOGGER.error(
        "CRITICAL: Integration '%s' is DEPRECATED and no longer maintained. "
        "Please migrate to https://github.com/FaserF/ha-finance-hub and remove this integration.",
        DOMAIN,
    )
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"deprecated_integration_{entry.entry_id}",
        is_fixable=False,
        is_persistent=True,
        severity=ir.IssueSeverity.ERROR,
        translation_key="deprecated_integration",
        learn_more_url="https://github.com/FaserF/ha-finance-hub",
    )
    if not hass.data.get(_MARKETPLACE_CHECKED_KEY):
        hass.data[_MARKETPLACE_CHECKED_KEY] = True
        hass.async_create_task(async_ensure_marketplace_repo(hass))
    session = async_get_clientsession(hass)
    client = AlpacaAPIClient(
        api_key_id=entry.data[CONF_API_KEY_ID],
        api_secret_key=entry.data[CONF_API_SECRET_KEY],
        trading_mode=entry.data.get(CONF_TRADING_MODE, DEFAULT_TRADING_MODE),
        session=session,
    )

    # Validate credentials immediately
    try:
        await client.get_account()
    except AlpacaAuthError as err:
        raise ConfigEntryAuthFailed(f"Invalid Alpaca API credentials: {err}") from err
    except AlpacaConnectionError as err:
        raise ConfigEntryNotReady(f"Cannot connect to Alpaca API: {err}") from err
    except AlpacaError as err:
        raise ConfigEntryNotReady(f"Alpaca API error during setup: {err}") from err

    coordinator = AlpacaDataCoordinator(hass, entry, client)

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        DATA_COORDINATOR: coordinator,
        DATA_CLIENT: client,
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_create_background_task(
        hass,
        coordinator.async_refresh(),
        f"{DOMAIN}_first_refresh_{entry.entry_id}",
    )

    register_services(hass)

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id)
    return unload_ok


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload integration on options update."""
    await hass.config_entries.async_reload(entry.entry_id)
