"""Wild at Heart pipeline server."""

from importlib.metadata import version

__version__ = version("wah-server")

# The /api/v1 contract version. Launcher/plugin builds declare the lowest one they need
# (`min_server_api`); only compatible builds can be promoted (dev-docs/04 Versioning).
API_VERSION = "1.0"
