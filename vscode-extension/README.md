# Velum Forge — 3D Asset Studio (VS Code / VelumCode Extension)

Generate, QA, bake, inspect (2D sheets + read-only WebGL 3D `.glb`), and review production 3D assets with Velum Forge v2.5 (Blender 5.2+ + `build123d`) without leaving your editor.

## Commands

- **Velum Forge: Open Studio Dashboard** — starts the local Forge v2.5 studio server (`VELUM_FORGE_LIVE_PREVIEW=0`, `VELUM_FORGE_DISABLE_BG_UPDATER=1` — zero background Blender rebuilds or startup git pulls) and shows the dashboard in a webview panel.
- **Velum Forge: Run Doctor** — checks Blender 5.2+, the CAD `.venv`, GPU, and AI agent plugins; full log lands in the *Velum Forge* output channel.
- **Velum Forge: Pull Latest from GitHub (Clean `main` Only)** — verifies the checkout is on a clean `main` branch (`git status --porcelain == ""`) before running `git pull --ff-only origin main`.

A `$(flame) Velum Forge` status-bar item opens the Studio dashboard.

## Requirements

The engine itself is **not** bundled (its Python `.venv` + Blender far exceed `.vsix` size limits). The extension auto-detects a Velum Forge checkout in order: `velumForge.home` setting, `$VELUM_FORGE_HOME`, open workspace root or `velum-forge/` submodule, `~/OneDrive/Desktop/VelumForge`, `~/Desktop/VelumForge`, `~/.velum-forge/repo`, or `%LOCALAPPDATA%\VelumForge`.

## VelumCode support

In VelumCode the dashboard opens through `vscode.window.createWebviewPanel`, hosted by the native WebView2 preview pane. The dashboard communicates with the local studio server over HTTP/SSE, and forwards native `wgpu` 3D viewport and Roblox Studio handoff actions when `window.ipc.postMessage` is available.

## Settings

- `velumForge.home` — explicit engine path (folder containing `velum_forge/cli.py`).
- `velumForge.python` — explicit Python executable (default: engine `.venv` or `~/.velum-forge/config.json`).
