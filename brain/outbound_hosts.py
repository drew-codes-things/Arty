import app_settings
import arty_code
import connections
import expiry
import local_docs
import mail_box
import media
import online_models
import own_web_apps
import reckon
import sharing
import weather

from screen_review import TRAINER_URL_SETTING
from settings import (ARTY_ENGINE_URL, CODE_RUNNER_URL, HUB_URL, OUTBOUND_KNOWN_HOSTS, OWN_APPS_FILE, PUBLIC_URL,
                      STARFIRE_URL, VOICE_CHECKER_URL)

ADDRESS_SUFFIX = "_URL"
MAIL_HOST_SETTINGS = ("MAIL_IMAP_HOST", "MAIL_SMTP_HOST")
BUILT_IN_SERVICES = (weather.FORECAST_URL, weather.GEOCODE_URL, reckon.CURRENCY_URL, expiry.RDAP_URL)


def own_app_addresses() -> list[str]:
    values = app_settings.read_settings(own_web_apps.SETTINGS_FILE)
    return [value for name, value in values.items() if name.endswith(ADDRESS_SUFFIX)]


def mail_hosts() -> list[str]:
    values = app_settings.read_settings(mail_box.SETTINGS_FILE)
    return [values.get(name, "") for name in MAIL_HOST_SETTINGS]


def trainer_address(config: dict) -> str:
    jobs = config.get("jobs")
    return str(jobs.get(TRAINER_URL_SETTING) or "") if isinstance(jobs, dict) else ""


def service_addresses(config: dict) -> list[str]:
    return [HUB_URL, ARTY_ENGINE_URL, PUBLIC_URL, STARFIRE_URL, CODE_RUNNER_URL, media.FILES_PUBLIC_URL,
            local_docs.LIBRARY_URL, sharing.SEARXNG_URL, *BUILT_IN_SERVICES, *own_app_addresses(), *mail_hosts(),
            *online_models.addresses(), VOICE_CHECKER_URL,
            *connections.listed_own_apps(OWN_APPS_FILE), trainer_address(config), arty_code.address_in(config), *OUTBOUND_KNOWN_HOSTS]


def configured_service_addresses() -> list[str]:
    return service_addresses(connections.load_config())
