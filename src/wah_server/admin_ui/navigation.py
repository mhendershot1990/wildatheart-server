"""The menus at the top of every admin page."""

MENUS = {
    "Assets": {
        "/admin/assets": "Browse and add",
        "/admin/files-to-check": "Files to check",
        "/admin/schema": "Schema",
    },
    "People & Macs": {
        "/admin/users": "Users",
        "/admin/workstations": "Macs",
        "/admin/software": "Software",
        "/admin/api-keys": "API keys",
    },
    "System": {
        "/admin/storage-roots": "Locations",
        "/admin/audit": "Audit log",
        "/admin/tables": "Tables",
    },
    # Goes away at the switch-over (dev-docs/18 step 8).
    "Old system": {
        "/admin/project-fields": "Project fields",
        "/admin/project-code": "Project code and folder name",
        "/admin/tokens": "All tokens",
        "/admin/asset-types": "Asset types",
        "/admin/path-templates": "Paths",
        "/admin/file-types": "File types",
        "/admin/workflows": "Workflows",
        "/admin/render-presets": "Resolve render presets",
        "/admin/resolve-projects": "Resolve projects",
        "/admin/folder-check": "Folder check",
    },
}
