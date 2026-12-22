"""
Manage container for coding agent.

Workflow:

- When this script is invoked, we search for the project root (a git dir)
- We launch a container using podman (using our own base image w/ minimal pixi
                                      and claude code install)
- We set up nvidia CDI
- We mount ~/.claude as a volume (TODO: localize to current project?)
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


def install_nvct():
    """Installs NVCT locally without root using dpkg-deb"""

    NVCT_INSTALL_DIR.mkdir(exist_ok=True)
    packages = [
        "nvidia-container-toolkit",
        "nvidia-container-toolkit-base",
        "libnvidia-container-tools",
        "libnvidia-container1",
    ]
    repository = sh.curl("-s", NVIDIA_REPO_PATH)
    for package in packages:
        package_file_line = re.findall(f"Filename: ./{package}_.*.deb", repository)[-1]
        package_filename = package_file_line.split()[-1]
        sh.curl(
            "-o",
            NVCT_INSTALL_DIR / package_filename,
            "-L",
            NVIDIA_DOWNLOAD_PATH + package_filename,
        )
    print(*NVCT_INSTALL_DIR.glob("nvidia-container-toolkit-base_*.deb"))
    sh.dpkg_deb(
        "-x",
        *NVCT_INSTALL_DIR.glob("nvidia-container-toolkit-base_*.deb"),
        NVCT_INSTALL_DIR / "install",
    )


def install_cdi():
    try:
        new_env = os.environ.copy()
        new_env["LD_LIBRARY_PATH"] = (
            str(NVCT_INSTALL_DIR / "install" / "usr" / "lib" / "x86_64-linux-gnu")
            + ":"
            + new_env.get("LD_LIBRARY_PATH", "")
        )
        sh.nvidia_ctk("cdi", "generate", f"--output={CDI_PATH}", _env=new_env)

        # replace the nvidia-cdi-hook because we did a local install
        hook_path = str(NVCT_INSTALL_DIR / "usr" / "bin" / "nvidia-cdi-hook")
        # print(hook_path)
        # sh.sed("-i", "-r", f"s#/usr/bin/nvidia-cdi-hook#{hook_path}#g", CDI_PATH)

        return
    except sh.CommandNotFound:
        # continue on to installation
        note("nvidia-ctk not installed. installing...")
        install_nvct()
        install_cdi()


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
    if (Path.cwd() / LOCAL_CONFIG).exists():
        return json.load((Path.cwd() / LOCAL_CONFIG).open())["mounts"]
    mount_dirs = {
        str(Path.cwd()): "/workspace",
        str(Path.home() / ".claude"): "/root/.claude",
        **ask_for_symlinks(),
    }
    json.dump({"mounts": mount_dirs}, (Path.cwd() / LOCAL_CONFIG).open("w"))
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


cli = typer.Typer(
    context_settings={"allow_interspersed_args": False},
    add_completion=False,
)
cli.command()(main)


def app():
    cli()
