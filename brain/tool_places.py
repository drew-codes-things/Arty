import connections
import store

from sandbox_rules import Named

TOOL_HUB = Named("the tool hub", lambda: connections.HUB_URL)
OWN_APPS_LIST = Named("the own apps list", lambda: connections.OWN_APPS_FILE)
BRAIN_DATABASE = Named("the brain database", lambda: store.DB_FILE)
