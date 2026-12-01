"""Folders of the repository, in one place.

The code lives in src/lynx/; configuration, mappings and stylesheets are at the repository root:

    config/lynx.yaml, config/datasets/   project and dataset configuration
    mappings/                            YAML XML -> CIDOC-CRM mappings
    xslt/                                stylesheets of the export
    output_data/                         default output folder (git-ignored)

Relative paths in the configuration are relative to the repository root.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT / "config"
MAPPINGS_DIR = ROOT / "mappings"
XSLT_DIR = ROOT / "xslt"
DEFAULT_OUTPUT_DIR = ROOT / "output_data"
# Where the registries were before they moved to the data repository (lynx registries --move).
LEGACY_REGISTRIES_DIR = ROOT / "script" / "config"
