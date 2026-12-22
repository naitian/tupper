import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import tupper
from typer.testing import CliRunner


class DependencyTests(unittest.TestCase):
    def test_existing_image_without_cdi_returns_true(self):
        with patch.object(tupper.sh, "podman", return_value=tupper.IMAGE_NAME):
            self.assertTrue(tupper.check_dependencies(cdi=False))

    def test_existing_cdi_returns_true(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            home = Path(temp_dir)
            cdi_dir = home / ".cdi"
            cdi_dir.mkdir()
            (cdi_dir / "nvidia.yaml").touch()

            with (
                patch.object(tupper.sh, "podman", return_value=tupper.IMAGE_NAME),
                patch.object(tupper.Path, "home", return_value=home),
            ):
                self.assertTrue(tupper.check_dependencies(cdi=True))

    def test_missing_podman_returns_false(self):
        with patch.object(
            tupper.sh,
            "podman",
            side_effect=tupper.sh.CommandNotFound("podman"),
        ):
            self.assertFalse(tupper.check_dependencies(cdi=False))


class MainTests(unittest.TestCase):
    def test_main_launches_container_when_dependencies_are_ready(self):
        with (
            patch.object(tupper, "check_dependencies", return_value=True),
            patch.object(tupper, "get_mount_dirs", return_value={}),
            patch.object(tupper.sys.stdin, "isatty", return_value=False),
            patch.object(tupper.os, "execvp") as execvp,
        ):
            tupper.main(["echo"], cdi=False)

        execvp.assert_called_once_with(
            "podman",
            ["podman", "run", "--rm", "-i", tupper.IMAGE_NAME, "echo"],
        )

    def test_cli_forwards_complete_command(self):
        with (
            patch.object(tupper, "check_dependencies", return_value=True),
            patch.object(tupper, "get_mount_dirs", return_value={}),
            patch.object(tupper.sys.stdin, "isatty", return_value=False),
            patch.object(tupper.os, "execvp") as execvp,
        ):
            result = CliRunner().invoke(
                tupper.cli,
                ["--no-cdi", "python", "-c", "print('hello')", "--no-cdi"],
            )

        self.assertEqual(result.exit_code, 0, result.output)
        execvp.assert_called_once_with(
            "podman",
            [
                "podman",
                "run",
                "--rm",
                "-i",
                tupper.IMAGE_NAME,
                "python",
                "-c",
                "print('hello')",
                "--no-cdi",
            ],
        )


if __name__ == "__main__":
    unittest.main()
