"""
Manage container for coding agent.

Workflow:

- When this script is invoked, we search for the project root (a git dir)
- We launch a container using podman (using our own base image w/ minimal pixi
                                      and Pi coding agent install)
- We set up nvidia CDI
- We mount ~/.pi/agent as a volume (TODO: localize to current project?)
- We mount the current working directory as a volume
- We check for any symlinks in the current working directory. For each of
  these, we prompt for whether to include them in the container startup. Save
  this information in a container.json for future reference.

TODO: better config read / write

Group issue when launching w CDI
https://github.com/NVIDIA/nvidia-container-toolkit/issues/1909
"""

import itertools
import json
import os
import re
import shutil
import sys
from importlib import resources
from pathlib import Path

import sh
import typer
from questionary import Choice, checkbox
from rich import print

LOCAL_CONFIG = "container.json"

IMAGE_NAME = "localhost/tupper"

NVCT_INSTALL_DIR = Path.home() / "nvct"
NVIDIA_REPO_PATH = (
    "https://nvidia.github.io/libnvidia-container/stable/deb/amd64/Packages"
)
NVIDIA_DOWNLOAD_PATH = "https://nvidia.github.io/libnvidia-container/stable/deb/amd64/"
CDI_PATH = Path.home() / ".cdi" / "nvidia.yaml"

os.environ["PATH"] = (
    str(NVCT_INSTALL_DIR / "install" / "usr" / "bin") + ":" + os.environ["PATH"]
)


def note(msg):
    print(f"[bold yellow]Note:[/bold yellow] {msg}")


def success(msg):
    print(f"[bold green]{msg}[/bold green]")


def uninstall_nvct():
    """Remove the locally installed NVCT files and downloaded packages."""
    if NVCT_INSTALL_DIR.exists():
        shutil.rmtree(NVCT_INSTALL_DIR)


def uninstall_cdi():
    """Remove the generated CDI configuration if it exists."""
    CDI_PATH.unlink(missing_ok=True)


def install_nvct():
    """Install NVCT locally without root using dpkg-deb."""
    packages = [
        "nvidia-container-toolkit",
        "nvidia-container-toolkit-base",
        "libnvidia-container-tools",
        "libnvidia-container1",
    ]

    uninstall_nvct()
    NVCT_INSTALL_DIR.mkdir(parents=True, exist_ok=True)
    repository = sh.curl("-s", NVIDIA_REPO_PATH)
    downloaded = {}
    for package in packages:
        matches = re.findall(f"Filename: ./{package}_.*.deb", repository)
        if not matches:
            raise RuntimeError(f"Could not find {package} in NVCT repository")
        package_filename = matches[-1].split()[-1]
        destination = NVCT_INSTALL_DIR / package_filename
        sh.curl(
            "-o",
            destination,
            "-L",
            NVIDIA_DOWNLOAD_PATH + package_filename,
        )
        downloaded[package] = destination

    sh.dpkg_deb(
        "-x",
        downloaded["nvidia-container-toolkit-base"],
        NVCT_INSTALL_DIR / "install",
    )


def install_cdi():
    if not shutil.which("nvidia-ctk"):
        note("nvidia-ctk not installed. installing...")
        install_nvct()
    if not shutil.which("nvidia-ctk"):
        raise RuntimeError("nvidia-ctk is not available after installation")

    uninstall_cdi()
    CDI_PATH.parent.mkdir(parents=True, exist_ok=True)
    new_env = os.environ.copy()
    new_env["LD_LIBRARY_PATH"] = (
        str(NVCT_INSTALL_DIR / "install" / "usr" / "lib" / "x86_64-linux-gnu")
        + ":"
        + new_env.get("LD_LIBRARY_PATH", "")
    )
    sh.nvidia_ctk("cdi", "generate", f"--output={CDI_PATH}", _env=new_env)


def get_image_id():
    return str(sh.podman("image", "list", "--quiet", IMAGE_NAME)).strip()


def build_image():
    with resources.as_file(resources.files(__package__)) as package_dir:
        sh.podman("build", "--tag", IMAGE_NAME, package_dir)


def check_dependencies(cdi):
    """Make sure podman is installed. Set up CDI."""
    try:
        images = sh.podman("image", "list", IMAGE_NAME)
        if IMAGE_NAME not in images:
            note(f"image {IMAGE_NAME} not found. creating...")
            build_image()

    except sh.CommandNotFound:
        note("podman is not installed")
        return False

    if cdi and not (Path.home() / ".cdi" / "nvidia.yaml").exists():
        note("nvidia CDI not installed. installing now...")
        install_cdi()
        return True

    return True


def ask_for_symlinks():
    symlinks = [
        Choice(title=str(item), value=item)
        for item in Path.cwd().iterdir()
        if item.is_symlink()
    ]
    if not symlinks:
        return {}
    selections = checkbox(
        "Symlinks detected. Which do you want to mount?",
        choices=symlinks,
    ).ask()  # returns value of selection
    return {
        str(item.readlink().resolve()): f"/workspace/{item.name}" for item in selections
    }


def get_mount_dirs():
    config_path = Path.cwd() / LOCAL_CONFIG
    if config_path.exists():
        with config_path.open() as config_file:
            return json.load(config_file)["mounts"]
    mount_dirs = {
        str(Path.cwd()): "/workspace",
        str(Path.home() / ".pi" / "agent"): "/root/.pi/agent",
        **ask_for_symlinks(),
    }
    with config_path.open("w") as config_file:
        json.dump({"mounts": mount_dirs}, config_file)
    return mount_dirs


def main(command: list[str], cdi: bool = True):
    if not check_dependencies(cdi):
        return

    if cdi:
        cdi_args = [
            "--cdi-spec-dir",
            CDI_PATH.parent,
            "--device",
            "nvidia.com/gpu=all",
            "--security-opt=label=disable",
        ]
    else:
        cdi_args = []

    mount_dirs = get_mount_dirs()
    mount_args = itertools.chain.from_iterable(
        ("--volume", f"{src}:{tgt}") for src, tgt in mount_dirs.items()
    )

    argv = [
        "podman",
        "run",
        "--rm",
        *cdi_args,
        *mount_args,
        "-it" if sys.stdin.isatty() else "-i",
        IMAGE_NAME,
        *command,
    ]
    os.execvp(argv[0], argv)  # never returns


def update():
    """Rebuild the container image."""
    previous_id = get_image_id()
    note("Rebuilding container image...")
    build_image()
    current_id = get_image_id()
    if previous_id == current_id:
        success("Container image is already up to date.")
    else:
        success("Container image rebuilt.")


def reinstall():
    """Reinstall NVCT and regenerate the CDI configuration."""
    install_nvct()
    install_cdi()
    success("NVCT and CDI configuration reinstalled.")


cli = typer.Typer(
    context_settings={"allow_interspersed_args": False},
    add_completion=False,
)
cli.command()(main)

management_cli = typer.Typer(add_completion=False)
management_cli.command()(update)
management_cli.command()(reinstall)


def app():
    if len(sys.argv) > 1 and sys.argv[1] in {"update", "reinstall"}:
        management_cli()
    else:
        cli()
