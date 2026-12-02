"""Constants for the Kiwix integration."""

DOMAIN = "kiwix"

CONF_SOURCES = "sources"
CONF_AI_TOOLS = "ai_tools"  # offer the library to AI assistants as tools
CONF_AI_AGENT = "ai_agent"  # conversation agent that writes the answers to "kiwix, tell me about ..."
CONF_VOICE = "voice"  # answer "look up X" by voice, no setup needed

# Sent with every request to Kiwix's servers so they can see who is calling and where to reach us.
USER_AGENT = "kiwix-ha (unofficial Home Assistant integration; +https://github.com/rdkmedia0/kiwix-ha)"

# Created automatically and used when the user picks nothing else.
DEFAULT_SOURCE = "/share/kiwix"

# Roots HA mounts storage under. /config is deliberately never offered.
MOUNT_ROOTS = ("/media", "/share")

SERVICE_LOOKUP = "lookup"
SERVICE_RESCAN = "rescan"
SERVICE_ASK = "ask"
SERVICE_DOWNLOAD = "download"
SERVICE_DELETE = "delete"
SERVICE_DOWNLOAD_PACK = "download_pack"
SERVICE_UPDATE_BOOK = "update_book"
SERVICE_INSTALL_BLUEPRINTS = "install_blueprints"

READER_TOKEN_TTL = 12 * 3600  # seconds a reader link stays valid

PANEL_URL_PATH = "kiwix"
PANEL_STATIC_URL = "/kiwix_static"
SERVICE_SEARCH_CATALOG = "search_catalog"

EVENT_UPDATE_FINISHED = "kiwix_update_finished"
EVENT_PACK_PROGRESS = "kiwix_pack_progress"
EVENT_PACK_FINISHED = "kiwix_pack_finished"
EVENT_DOWNLOAD_PROGRESS = "kiwix_download_progress"
EVENT_DOWNLOAD_FINISHED = "kiwix_download_finished"

DEFAULT_SENTENCES = 3
MAX_ALTERNATIVES = 4
