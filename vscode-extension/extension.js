'use strict';
/**
 * Velum Forge — VS Code / VelumCode extension.
 *
 * Locates (or reports) the VelumForge engine checkout, starts its Mission
 * Control studio server (`python -m velum_forge.cli studio --port <free>
 * --no-open`) and shows the live dashboard in a WebviewPanel. Also exposes
 * Doctor and GitHub-pull commands. No bundled engine: the .venv / Blender
 * are far too large for a .vsix, so the engine stays on disk (auto-detected
 * or installed by VelumCode's Forge "Install / Pull from GitHub" flow).
 */
const vscode = require('vscode');
const fs = require('fs');
const os = require('os');
const path = require('path');
const http = require('http');
const net = require('net');
const { spawn, execFile } = require('child_process');

let serverChild = null;
let serverUrl = null;
let dashboardPanel = null;
let output = null;

function log(msg) {
  if (!output) output = vscode.window.createOutputChannel('Velum Forge');
  output.appendLine(`[velum-forge] ${msg}`);
}

function cfg(key) {
  return vscode.workspace.getConfiguration('velumForge').get(key) || '';
}

function homeDir() {
  return os.homedir();
}

function candidateForgeDirs() {
  const dirs = [];
  if (cfg('home')) dirs.push(cfg('home'));
  if (process.env.VELUM_FORGE_HOME) dirs.push(process.env.VELUM_FORGE_HOME);
  const home = homeDir();
  dirs.push(path.join(home, 'OneDrive', 'Desktop', 'VelumForge'));
  dirs.push(path.join(home, 'Desktop', 'VelumForge'));
  dirs.push(path.join(home, 'VelumForge'));
  dirs.push(path.join(home, '.velum-forge', 'repo'));
  if (process.env.LOCALAPPDATA) {
    dirs.push(path.join(process.env.LOCALAPPDATA, 'VelumForge'));
    dirs.push(path.join(process.env.LOCALAPPDATA, 'Velum Code GPUI', 'tools', 'VelumForge'));
    dirs.push(path.join(process.env.LOCALAPPDATA, 'Velum Code GPUI', 'velum-forge'));
  }
  // Workspace-local submodule (velum-code-2 ships velum-forge as a submodule).
  for (const folder of vscode.workspace.workspaceFolders || []) {
    dirs.push(path.join(folder.uri.fsPath, 'velum-forge'));
  }
  return dirs;
}

function findForgeDir() {
  for (const dir of candidateForgeDirs()) {
    try {
      if (dir && fs.existsSync(path.join(dir, 'velum_forge', 'cli.py'))) return dir;
    } catch (_) {}
  }
  return null;
}

function findPython(forgeDir) {
  if (cfg('python')) return cfg('python');
  try {
    const cfgPath = path.join(homeDir(), '.velum-forge', 'config.json');
    if (fs.existsSync(cfgPath)) {
      const parsed = JSON.parse(fs.readFileSync(cfgPath, 'utf8'));
      if (parsed.python_exe && fs.existsSync(parsed.python_exe)) return parsed.python_exe;
    }
  } catch (_) {}
  if (forgeDir) {
    const venvPy = process.platform === 'win32'
      ? path.join(forgeDir, '.venv', 'Scripts', 'python.exe')
      : path.join(forgeDir, '.venv', 'bin', 'python');
    if (fs.existsSync(venvPy)) return venvPy;
  }
  return process.platform === 'win32' ? 'python.exe' : 'python3';
}

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.once('error', reject);
    srv.listen(0, '127.0.0.1', () => {
      const port = srv.address().port;
      srv.close(() => resolve(port));
    });
  });
}

function waitForServer(url, timeoutMs) {
  const deadline = Date.now() + (timeoutMs || 20000);
  return new Promise((resolve, reject) => {
    const attempt = () => {
      const req = http.get(url, (res) => {
        res.resume();
        resolve(true);
      });
      req.on('error', () => {
        if (Date.now() > deadline) reject(new Error(`Studio server did not start at ${url}`));
        else setTimeout(attempt, 250);
      });
      req.setTimeout(800, () => req.destroy(new Error('timeout')));
    };
    attempt();
  });
}

async function ensureServer() {
  if (serverChild && serverUrl) {
    try {
      await waitForServer(serverUrl, 1500);
      return serverUrl;
    } catch (_) {
      serverChild = null;
      serverUrl = null;
    }
  }
  const forgeDir = findForgeDir();
  if (!forgeDir) {
    const pick = await vscode.window.showErrorMessage(
      'Velum Forge engine not found. Install it (Desktop\\VelumForge, VELUM_FORGE_HOME, or the velum-forge workspace submodule) and retry.',
      'Open GitHub'
    );
    if (pick === 'Open GitHub') {
      await vscode.env.openExternal(vscode.Uri.parse('https://github.com/velumix/velum-forge'));
    }
    return null;
  }
  const python = findPython(forgeDir);
  const port = await freePort();
  const workspaceDir = (vscode.workspace.workspaceFolders || [])[0]?.uri.fsPath || forgeDir;
  log(`starting studio: ${python} -m velum_forge.cli studio --port ${port} (cwd ${forgeDir})`);
  serverChild = spawn(python, ['-m', 'velum_forge.cli', 'studio', '--port', String(port), '--no-open'], {
    cwd: forgeDir,
    windowsHide: true,
    env: {
      ...process.env,
      PYTHONPATH: forgeDir,
      PYTHONUNBUFFERED: '1',
      VELUM_WORKSPACE_DIR: workspaceDir,
      VELUM_ASSET_ROOTS: workspaceDir,
      VELUM_FORGE_DISABLE_BG_UPDATER: '1',
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  serverChild.stdout.on('data', (d) => log(String(d).trimEnd()));
  serverChild.stderr.on('data', (d) => log(String(d).trimEnd()));
  serverChild.on('exit', (code) => {
    log(`studio server exited (${code})`);
    serverChild = null;
    serverUrl = null;
  });
  serverUrl = `http://127.0.0.1:${port}`;
  await waitForServer(serverUrl, 25000);
  log(`studio live at ${serverUrl}`);
  return serverUrl;
}

async function openDashboard() {
  const url = await ensureServer();
  if (!url) return;
  if (dashboardPanel) {
    dashboardPanel.reveal(vscode.ViewColumn.One);
    return;
  }
  dashboardPanel = vscode.window.createWebviewPanel(
    'velumForge.dashboard',
    'Velum Forge — Mission Control',
    vscode.ViewColumn.One,
    { enableScripts: true, retainContextWhenHidden: true }
  );
  dashboardPanel.webview.html = [
    '<!doctype html><html><head><meta charset="utf-8">',
    `<script>location.replace(${JSON.stringify(url + '/')});</script>`,
    '</head><body style="background:#0b1220;color:#e2e8f0;font-family:sans-serif;padding:24px">',
    'Loading Velum Forge Mission Control…',
    '</body></html>',
  ].join('');
  dashboardPanel.onDidDispose(() => {
    dashboardPanel = null;
  });
}

function runVforge(args) {
  return new Promise((resolve) => {
    const forgeDir = findForgeDir();
    if (!forgeDir) {
      void vscode.window.showErrorMessage('Velum Forge engine not found.');
      resolve(1);
      return;
    }
    const python = findPython(forgeDir);
    log(`run: ${python} -m velum_forge.cli ${args.join(' ')}`);
    const child = execFile(python, ['-m', 'velum_forge.cli', ...args], {
      cwd: forgeDir,
      windowsHide: true,
      env: { ...process.env, PYTHONPATH: forgeDir, PYTHONUNBUFFERED: '1' },
      maxBuffer: 8 * 1024 * 1024,
    }, (err, stdout, stderr) => {
      if (stdout) log(stdout.trimEnd());
      if (stderr) log(stderr.trimEnd());
      resolve(err ? (err.code || 1) : 0);
    });
    child.stdout?.on('data', () => {});
  });
}

async function doctor() {
  output?.show(true);
  const code = await vscode.window.withProgress(
    { location: vscode.ProgressLocation.Notification, title: 'Velum Forge Doctor…' },
    async () => runVforge(['doctor'])
  );
  if (code === 0) void vscode.window.showInformationMessage('Velum Forge Doctor finished — see the Velum Forge output channel.');
  else void vscode.window.showErrorMessage(`Velum Forge Doctor exited with code ${code} — see the Velum Forge output channel.`);
}

async function pullGitHub() {
  const forgeDir = findForgeDir();
  if (!forgeDir) {
    void vscode.window.showErrorMessage('Velum Forge engine not found — nothing to pull.');
    return;
  }
  output?.show(true);
  log(`git -C ${forgeDir} pull --ff-only`);
  await new Promise((resolve) => {
    execFile('git', ['-C', forgeDir, 'pull', '--ff-only'], { windowsHide: true }, (err, stdout, stderr) => {
      if (stdout) log(stdout.trimEnd());
      if (stderr) log(stderr.trimEnd());
      if (err) void vscode.window.showErrorMessage('Velum Forge pull failed — see the Velum Forge output channel.');
      else void vscode.window.showInformationMessage('Velum Forge is up to date on GitHub.');
      resolve();
    });
  });
}

function activate(context) {
  output = vscode.window.createOutputChannel('Velum Forge');
  const status = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 90);
  status.text = '$(flame) Velum Forge';
  status.tooltip = 'Open Velum Forge Mission Control';
  status.command = 'velumForge.openDashboard';
  status.show();
  context.subscriptions.push(
    status,
    output,
    vscode.commands.registerCommand('velumForge.openDashboard', openDashboard),
    vscode.commands.registerCommand('velumForge.doctor', doctor),
    vscode.commands.registerCommand('velumForge.pullGitHub', pullGitHub)
  );
  log('extension activated');
}

function deactivate() {
  if (serverChild) {
    try {
      if (process.platform === 'win32' && serverChild.pid) {
        spawn('taskkill', ['/PID', String(serverChild.pid), '/T', '/F'], { windowsHide: true });
      } else {
        serverChild.kill();
      }
    } catch (_) {}
    serverChild = null;
    serverUrl = null;
  }
}

module.exports = { activate, deactivate };
