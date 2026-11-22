"""Configuration for ecosystem design, environment construction, and binding."""

from dataclasses import dataclass
from pathlib import Path

from src.gen import Gen, GenConfig
from src.gen.env_gen import EnvGenConfig


@dataclass
class EcoGenConfig(GenConfig):
    agent_names = ("ecosystem", "grade")
    log_folder: str | None = None
    report_folder: str | None = None
    interface_folder: str | Path | None = None

    ecosystem_guidance: str | None = None
    environment_guidance: str | None = None
    enable_envs_extension: bool = True
    max_ecosystem_envs: int = 16
    max_env_retries: int = 1
    concurrency: int = 2
    environment_config_path: str | None = None
    sketch_folder: str | None = None
    ecosystem_config_path: str | None = None
    env_gen_config_path: str = "configs/gen/env_gen.yaml"
    # Glob patterns of earlier ecosystem registries that Design must not repeat (read-only)
    catalog_paths: tuple = ()

    def __post_init__(self):
        # Inherit omitted library paths; explicit EcoGen values keep precedence.
        if (self.environment_config_path is None or self.sketch_folder is None
                or self.ecosystem_config_path is None):
            base = (Gen.load_config(EnvGenConfig, self.env_gen_config_path)
                    if Path(self.env_gen_config_path).is_file() else None)
            if self.environment_config_path is None:
                self.environment_config_path = base.environment_config_path if base else "configs/environment_config.json"
            if self.sketch_folder is None:
                self.sketch_folder = base.sketch_folder if base else "envs/sketches"
            if self.ecosystem_config_path is None:
                self.ecosystem_config_path = base.ecosystem_config_path if base else "configs/ecosystem_config.json"
        self.interface_folder = (Path(self.interface_folder) if self.interface_folder is not None
                                 else Path(self.sketch_folder).parent / "interface")
        if self.report_folder is None:
            self.report_folder = Path(self.sketch_folder).parent / "reports"
        self.report_folder = Path(self.report_folder)
        if self.log_folder is None:
            self.log_folder = Path(self.sketch_folder).parent / "logs" / "ecosystem"
        self.agent_settings = {
            **self.agent_settings,
            "grade": {"effort": "low", "max_tokens": 16384, **self.agent_settings.get("grade", {})},
        }
        super().__post_init__()
        if type(self.enable_envs_extension) is not bool:
            raise ValueError("enable_envs_extension must be a boolean")
        for key in ("ecosystem_guidance", "environment_guidance"):
            if getattr(self, key) is not None and not isinstance(getattr(self, key), str):
                raise ValueError(f"{key} must be a string or None")
        for key in ("max_ecosystem_envs", "concurrency", "max_env_retries"):
            minimum = 0 if key == "max_env_retries" else 1
            if type(getattr(self, key)) is not int or getattr(self, key) < minimum:
                raise ValueError(f"{key} must be an integer >= {minimum}")
        if isinstance(self.catalog_paths, str) or any(not isinstance(p, str) for p in self.catalog_paths):
            raise ValueError("catalog_paths must be a list of glob patterns")
        self.catalog_paths = tuple(self.catalog_paths)
        for key in ("sketch_folder", "ecosystem_config_path", "env_gen_config_path"):
            setattr(self, key, Path(getattr(self, key)))
