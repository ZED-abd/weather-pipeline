"""
OpenWeatherMap API client with retries and structured logging.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Optional

import requests

from config import config

logger = logging.getLogger(__name__)


class WeatherAPIClient:
    """
    Thin client around OpenWeatherMap's Current Weather API.

    Fetches raw JSON without transforming the payload. Retries transient
    failures with exponential backoff.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        cities: Optional[list[str]] = None,
        country_code: Optional[str] = None,
        max_retries: int = 3,
    ) -> None:
        """
        Initialize the API client.

        Args:
            api_key: OpenWeather API key (defaults to ``config.OPENWEATHER_API_KEY``).
            base_url: API base URL.
            cities: List of city names to iterate in ``fetch_all_cities``.
            country_code: ISO 3166 country code appended to the query.
            max_retries: Number of attempts per request (minimum 1).
        """
        self._api_key: str = api_key or config.OPENWEATHER_API_KEY
        self._base_url: str = base_url or config.OPENWEATHER_BASE_URL
        self._cities: list[str] = cities or list(config.CITIES)
        self._country_code: str = country_code or config.DEFAULT_COUNTRY_CODE
        self._max_retries: int = max(1, max_retries)
        self._session: requests.Session = requests.Session()

    def _log_api_call(self, city: str, detail: str) -> None:
        """Emit a standardized log line for each API interaction."""
        ts = datetime.now(timezone.utc).isoformat()
        logger.info("[%s] API call for city=%s - %s", ts, city, detail)

    def _is_placeholder_key(self) -> bool:
        """Return True if the configured key is still the template value."""
        key = (self._api_key or "").strip()
        return not key or key == "YOUR_API_KEY_HERE"

    def fetch_weather(self, city: str) -> Optional[dict[str, Any]]:
        """
        Fetch current weather for a single city.

        Args:
            city: Human-readable city name.

        Returns:
            Raw JSON dict from OpenWeather on success, or ``None`` if the city
            cannot be resolved, credentials are invalid, or retries are exhausted.
        """
        if self._is_placeholder_key():
            self._log_api_call(
                city,
                "aborted: API key not configured "
                "(set OPENWEATHER_API_KEY or edit config/config.py). "
                "Get a free key at https://openweathermap.org/api_keys",
            )
            logger.error(
                "Invalid or missing OpenWeather API key. Obtain one at "
                "https://openweathermap.org/api_keys and set OPENWEATHER_API_KEY "
                "or update config/config.py."
            )
            return None

        params = {
            "q": f"{city},{self._country_code}",
            "appid": self._api_key,
            "units": "metric",
        }

        last_error: Optional[str] = None
        for attempt in range(1, self._max_retries + 1):
            try:
                self._log_api_call(city, f"attempt {attempt}/{self._max_retries}")
                response = self._session.get(
                    self._base_url, params=params, timeout=30
                )

                if response.status_code == 401:
                    self._log_api_call(city, "401 Unauthorized - invalid API key")
                    logger.error(
                        "OpenWeather returned 401 Unauthorized. Verify your API key "
                        "at https://openweathermap.org/api_keys"
                    )
                    return None

                if response.status_code == 404:
                    self._log_api_call(city, "404 Not Found - city not found, skipping")
                    logger.warning("City not found for query %r - skipping.", city)
                    return None

                if response.status_code == 429:
                    last_error = "rate limited (429)"
                    self._log_api_call(city, f"{last_error} on attempt {attempt}")
                    logger.warning("Rate limited by OpenWeather for city=%s", city)
                elif 500 <= response.status_code < 600:
                    last_error = f"server error {response.status_code}"
                    self._log_api_call(city, f"{last_error} on attempt {attempt}")
                    logger.warning(
                        "OpenWeather server error %s for city=%s",
                        response.status_code,
                        city,
                    )
                elif response.status_code != 200:
                    last_error = f"HTTP {response.status_code}: {response.text[:200]}"
                    self._log_api_call(city, last_error)
                    logger.error("Unexpected HTTP status for city=%s: %s", city, last_error)
                    return None
                else:
                    self._log_api_call(city, "success (HTTP 200)")
                    return response.json()

            except requests.RequestException as exc:
                last_error = str(exc)
                self._log_api_call(city, f"network error on attempt {attempt}: {exc}")
                logger.warning(
                    "Network error fetching weather for %s (attempt %s/%s): %s",
                    city,
                    attempt,
                    self._max_retries,
                    exc,
                )

            if attempt < self._max_retries:
                backoff = 2 ** (attempt - 1)
                logger.info("Backing off for %s second(s) before retry...", backoff)
                time.sleep(backoff)

        logger.error(
            "Giving up on city=%s after %s attempts. Last error: %s",
            city,
            self._max_retries,
            last_error,
        )
        return None

    def fetch_all_cities(self) -> list[dict[str, Any]]:
        """
        Fetch weather sequentially for all configured cities.

        Returns:
            A list of raw JSON dicts for successful calls only (failures are
            represented by absence of an entry; see logs for details).
        """
        results: list[dict[str, Any]] = []
        for city in self._cities:
            data = self.fetch_weather(city)
            if data is not None:
                results.append(data)
        return results

    def test_connection(self) -> bool:
        """
        Perform a lightweight connectivity check using the first city.

        Returns:
            ``True`` if a 200 response is received, else ``False``.
        """
        if not self._cities:
            logger.error("No cities configured - cannot test API connection.")
            return False
        return self.fetch_weather(self._cities[0]) is not None
