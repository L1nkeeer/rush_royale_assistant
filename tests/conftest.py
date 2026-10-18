"""Tests must not overwrite the user's config, database or collected dataset."""
from pathlib import Path
import pytest
from app.config import AssistantConfig

@pytest.fixture(autouse=True)
def isolated_application_paths(tmp_path, monkeypatch):
    original = AssistantConfig.__init__
    root = Path(__file__).resolve().parent.parent
    def initialize(self, *args, **kwargs):
        original(self, *args, **kwargs)
        if self.base_dir == root:
            self.base_dir = tmp_path
        if self.data_dir == root / "data":
            self.data_dir = tmp_path / "data"
        if self.dataset_dir == root / "dataset":
            self.dataset_dir = tmp_path / "dataset"
        self.save_on_close = False
    monkeypatch.setattr(AssistantConfig, "__init__", initialize)
