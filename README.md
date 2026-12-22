## Installation

Install using `pipx`. If `pipx` is not installed, run `pixi global install
pipx` (or follow the `pipx` [installation instructions that apply to
you](https://pipx.pypa.io/latest/how-to/install-pipx.html)
```
pipx install 'git+https://github.com/naitian/tupper.git'
```

`podman` is a necessary dependency.

## Usage

Just run `tupper <cmd>` for any command you want to run inside the container.
For example, `tupper bash` for an interactive shell, or `tupper pi` for Pi.

If `--cdi` is enabled (default), it will set up CDI to enable GPUs in the
container.

The current working directory will be mounted, as well as `~/.pi/agent/` and
(optionally) any detected symlinks within the working dir. You can edit what
gets mounted in `container.json` that gets generated when you run `tupper` in a
directory for the first time.

### Management commands

- `tupper update` rebuilds the container image.
- `tupper reinstall` reinstalls NVCT and regenerates the CDI configuration.
