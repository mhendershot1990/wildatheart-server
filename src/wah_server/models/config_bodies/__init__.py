"""What each kind of config row holds in its `body` (dev-docs/02 config).

These models check every body on save and parse it on load. The API's create and update
models (schemas/) reuse their fields, so a request and a stored row follow the same rules.
Nothing here may import `wah_server.schemas`: the tables import this package.
"""

from wah_server.models.config_bodies.fields import (
    FieldGroup,
    FieldOption,
    ProjectFieldBody,
)
from wah_server.models.config_bodies.offload_templates import OffloadTemplateBody
from wah_server.models.config_bodies.paths import PathTemplateBody
from wah_server.models.config_bodies.resolve import (
    JobRecipeBody,
    RenderPresetBody,
    ResolveProjectBody,
)
from wah_server.models.config_bodies.settings import AppSettingBody, FileTypesBody

__all__ = [
    "AppSettingBody",
    "FieldGroup",
    "FieldOption",
    "FileTypesBody",
    "JobRecipeBody",
    "OffloadTemplateBody",
    "PathTemplateBody",
    "ProjectFieldBody",
    "RenderPresetBody",
    "ResolveProjectBody",
]
