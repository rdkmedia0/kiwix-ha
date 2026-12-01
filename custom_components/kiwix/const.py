"""Constants for the Kiwix integration."""

DOMAIN = "kiwix"

CONF_SOURCES = "sources"

# Created automatically and used when the user picks nothing else.
DEFAULT_SOURCE = "/share/kiwix"

# Roots HA mounts storage under. /config is deliberately never offered.
MOUNT_ROOTS = ("/media", "/share")

SERVICE_LOOKUP = "lookup"
SERVICE_RESCAN = "rescan"

DEFAULT_SENTENCES = 3
MAX_ALTERNATIVES = 4
