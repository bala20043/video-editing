from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.data_paths import data_root, motion_engine_root, motion_workspace_root


class DesktopStoragePathTests(unittest.TestCase):
    def test_default_roots_preserve_existing_development_workspace(self) -> None:
        repo = Path(tempfile.gettempdir()) / "framelab-data-path-test"
        engine = motion_engine_root(repo, {})
        self.assertEqual(data_root(repo, {}), repo.resolve() / "workspace")
        self.assertEqual(engine, repo.resolve() / "workspace" / "motion-educator")
        self.assertEqual(motion_workspace_root(engine, {}), engine)

    def test_desktop_data_and_motion_workspaces_can_live_outside_repo(self) -> None:
        repo = Path(tempfile.gettempdir()) / "framelab-data-path-test"
        user_data = Path(tempfile.gettempdir()) / "framelab-user-data-test"
        engine = Path(tempfile.gettempdir()) / "framelab-engine-test"
        motion_workspace = user_data / "motion-workspace"
        env = {
            "FRAMELAB_DATA_DIR": str(user_data / "data"),
            "FRAMELAB_MOTION_ENGINE_DIR": str(engine),
            "FRAMELAB_MOTION_WORKSPACE_DIR": str(motion_workspace),
        }

        self.assertEqual(data_root(repo, env), (user_data / "data").resolve())
        self.assertEqual(motion_engine_root(repo, env), engine.resolve())
        self.assertEqual(motion_workspace_root(engine, env), motion_workspace.resolve())


if __name__ == "__main__":
    unittest.main()
