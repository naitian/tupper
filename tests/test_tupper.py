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


class InstallTests(unittest.TestCase):
    def test_uninstall_handles_missing_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            nvct_dir = root / "nvct"
            cdi_path = root / ".cdi" / "nvidia.yaml"
            nvct_dir.mkdir()
            cdi_path.parent.mkdir()
            cdi_path.write_text("old")

            with (
                patch.object(tupper, "NVCT_INSTALL_DIR", nvct_dir),
                patch.object(tupper, "CDI_PATH", cdi_path),
            ):
                tupper.uninstall_nvct()
                tupper.uninstall_cdi()
                tupper.uninstall_nvct()
                tupper.uninstall_cdi()

            self.assertFalse(nvct_dir.exists())
            self.assertFalse(cdi_path.exists())

    def test_install_nvct_replaces_existing_installation(self):
        repository = "\n".join(
            f"Filename: ./{package}_1.0_amd64.deb"
            for package in (
                "nvidia-container-toolkit",
                "nvidia-container-toolkit-base",
                "libnvidia-container-tools",
                "libnvidia-container1",
            )
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            nvct_dir = Path(temp_dir) / "nvct"
            (nvct_dir / "install").mkdir(parents=True)
            (nvct_dir / "old.deb").write_text("old")
            (nvct_dir / "install" / "stale").write_text("stale")

            with (
                patch.object(tupper, "NVCT_INSTALL_DIR", nvct_dir),
                patch.object(tupper.sh, "curl", side_effect=[repository, None, None, None, None]),
                patch.object(tupper.sh, "dpkg_deb") as dpkg_deb,
            ):
                tupper.install_nvct()

            self.assertFalse((nvct_dir / "old.deb").exists())
            self.assertFalse((nvct_dir / "install").exists())
            dpkg_deb.assert_called_once_with(
                "-x",
                nvct_dir / "nvidia-container-toolkit-base_1.0_amd64.deb",
                nvct_dir / "install",
            )

    def test_install_cdi_replaces_stale_config(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            cdi_path = root / ".cdi" / "nvidia.yaml"
            nvct_dir = root / "nvct"
            cdi_path.parent.mkdir()
            cdi_path.write_text("old")

            def generate(*args, **kwargs):
                self.assertFalse(cdi_path.exists())

            with (
                patch.object(tupper, "CDI_PATH", cdi_path),
                patch.object(tupper, "NVCT_INSTALL_DIR", nvct_dir),
                patch.object(tupper.shutil, "which", return_value="/bin/nvidia-ctk"),
                patch.object(tupper.sh, "nvidia_ctk", side_effect=generate) as nvidia_ctk,
            ):
                tupper.install_cdi()

            self.assertEqual(nvidia_ctk.call_count, 1)

    def test_install_cdi_installs_missing_nvct(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            cdi_path = root / ".cdi" / "nvidia.yaml"

            with (
                patch.object(tupper, "CDI_PATH", cdi_path),
                patch.object(tupper.shutil, "which", side_effect=[None, "/bin/nvidia-ctk"]),
                patch.object(tupper, "install_nvct") as install_nvct,
                patch.object(tupper.sh, "nvidia_ctk"),
            ):
                tupper.install_cdi()

            install_nvct.assert_called_once_with()


class MountTests(unittest.TestCase):
    def test_default_mounts_include_pi_agent_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            workspace = root / "workspace"
            home = root / "home"
            workspace.mkdir()
            home.mkdir()

            with (
                patch.object(tupper.Path, "cwd", return_value=workspace),
                patch.object(tupper.Path, "home", return_value=home),
                patch.object(tupper, "ask_for_symlinks", return_value={}),
            ):
                mounts = tupper.get_mount_dirs()

        self.assertEqual(
            mounts,
            {
                str(workspace): "/workspace",
                str(home / ".pi" / "agent"): "/root/.pi/agent",
            },
        )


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


class ManagementTests(unittest.TestCase):
    def test_update_rebuilds_image(self):
        with (
            patch.object(tupper, "get_image_id", side_effect=["old-id", "new-id"]),
            patch.object(tupper, "build_image") as build_image,
        ):
            result = CliRunner().invoke(tupper.management_cli, ["update"])

        self.assertEqual(result.exit_code, 0, result.output)
        build_image.assert_called_once_with()
        self.assertIn("Container image rebuilt", result.output)

    def test_update_reports_unchanged_image(self):
        with (
            patch.object(tupper, "get_image_id", side_effect=["same-id", "same-id"]),
            patch.object(tupper, "build_image"),
        ):
            result = CliRunner().invoke(tupper.management_cli, ["update"])

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("already up to date", result.output)

    def test_reinstall_installs_nvct_and_cdi(self):
        with (
            patch.object(tupper, "install_nvct") as install_nvct,
            patch.object(tupper, "install_cdi") as install_cdi,
        ):
            result = CliRunner().invoke(tupper.management_cli, ["reinstall"])

        self.assertEqual(result.exit_code, 0, result.output)
        install_nvct.assert_called_once_with()
        install_cdi.assert_called_once_with()
        self.assertIn("reinstalled", result.output)

    def test_app_dispatches_management_commands(self):
        for command in ("update", "reinstall"):
            with self.subTest(command=command):
                with (
                    patch.object(tupper.sys, "argv", ["tupper", command]),
                    patch.object(tupper, "management_cli") as management_cli,
                    patch.object(tupper, "cli") as run_cli,
                ):
                    tupper.app()

                management_cli.assert_called_once_with()
                run_cli.assert_not_called()


if __name__ == "__main__":
    unittest.main()
