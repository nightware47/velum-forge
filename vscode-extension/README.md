# Velum Forge — 3D Asset Studio (VS Code / VelumCode Extension)

Generate, QA, bake and review production 3D assets with Velum Forge
(Blender 5.2+ + build123d) without leaving your editor.

## Commands

- **Velum Forge: Open Mission Control Dashboard** — starts the local Forge
  studio server and shows the live Mission Control dashboard (assets, QA,
  honest ratings, GitHub sync, live 3D) in a webview panel.
- **Velum Forge: Run Doctor** — checks Blender, the CAD `.venv`, GPU and AI
  agent plugins; full log lands in the *Velum Forge* output channel.
- **Velum Forge: Pull Latest from GitHub** — `git pull --ff-only` of the
  `velumix/velum-forge` engine checkout.

A `$(flame) Velum Forge` status-bar item opens the dashboard.

## Requirements

The engine itself is **not** bundled (its Python `.venv` + Blender far
exceed `.vsix` size limits). The extension auto-detects a VelumForge
checkout at, in order: `velumForge.home` setting, `$VELUM_FORGE_HOME`,
`~/OneDrive/Desktop/VelumForge`, `~/Desktop/VelumForge`, `~/.velum-forge`,
`%LOCALAPPDATA%\VelumForge`, or a `velum-forge/` folder (git submodule)
inside the open workspace. VelumCode's built-in Forge *Install / Pull from
GitHub* flow provisions the same checkout.

## VelumCode support

In VelumCode the dashboard opens through `vscode.window.createWebviewPanel`,
hosted by the app's native WebView2 preview pane (extension-host bridge:
`ui/createWebviewPanel` → GPUI split preview). In VS Code the same standard
API shows the panel natively. Page→extension `postMessage` is not wired in
VelumCode yet; the dashboard talks to its local studio server over HTTP/SSE,
so no extension messaging is required.

## Settings

- `velumForge.home` — explicit engine path (folder containing `velum_forge/cli.py`).
- `velumForge.python` — explicit Python executable (default: engine `.venv`
  or `~/.velum-forge/config.json`).
