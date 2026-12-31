"""The menus at the top of every admin page."""

MENUS = {
    "Assets": {
        "/admin/assets": "Browse and add",
        "/admin/files-to-check": "Files to check",
        "/admin/schema": "Schema",
    },
    "Variables": {
        "/admin/project-fields": "Project fields",
        "/admin/project-code": "Project code and folder name",
        "/admin/tokens": "All tokens",
    },
    "Files": {
        "/admin/asset-types": "Asset types",
        "/admin/path-templates": "Paths",
        "/admin/storage-roots": "Locations",
        "/admin/file-types": "File types",
    },
    "Workflows": {
        "/admin/workflows": "Workflows",
        "/admin/render-presets": "Resolve render presets",
        "/admin/resolve-projects": "Resolve projects",
    },
    "People & Macs": {
        "/admin/users": "Users",
        "/admin/workstations": "Macs",
        "/admin/software": "Software",
        "/admin/api-keys": "API keys",
    },
    "System": {
        "/admin/folder-check": "Folder check",
        "/admin/audit": "Audit log",
        "/admin/tables": "Tables",
    },
}
