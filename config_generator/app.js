// VulcanoCraft Production Configuration Generator Logic

function escapeHtml(value) {
    return String(value)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, '&#39;');
}

document.addEventListener('DOMContentLoaded', () => {
  const elements = {
    mongoHost: document.getElementById('mongoHost'),
    mongoPort: document.getElementById('mongoPort'),
    mongoUser: document.getElementById('mongoUser'),
    mongoPassword: document.getElementById('mongoPassword'),
    mongoDbName: document.getElementById('mongoDbName'),
    flaskSecretKey: document.getElementById('flaskSecretKey'),
    adminDefaultPassword: document.getElementById('adminDefaultPassword'),
    appPort: document.getElementById('appPort'),
    curseforgeApiKey: document.getElementById('curseforgeApiKey'),
    githubToken: document.getElementById('githubToken'),
    enableBackups: document.getElementById('enableBackups'),
    backupIntervalHours: document.getElementById('backupIntervalHours'),
    backupIntervalGroup: document.getElementById('backupIntervalGroup'),
    envPreview: document.getElementById('envPreview'),
    btnCopyEnv: document.getElementById('btnCopyEnv'),
    btnDownloadEnv: document.getElementById('btnDownloadEnv'),
    btnGenerateAllSecrets: document.getElementById('btnGenerateAllSecrets'),
    btnUploadEnv: document.getElementById('btnUploadEnv'),
    envFileInput: document.getElementById('envFileInput'),
    dropZone: document.getElementById('dropZone'),
    uploadStatusBadge: document.getElementById('uploadStatusBadge'),
    uploadedFileName: document.getElementById('uploadedFileName'),
    uploadedStats: document.getElementById('uploadedStats'),
    btnClearUpload: document.getElementById('btnClearUpload'),
    customVarsBadge: document.getElementById('customVarsBadge'),
    customVarsCount: document.getElementById('customVarsCount'),
    deploymentInstructions: document.getElementById('deploymentInstructions'),
    appToast: document.getElementById('appToast'),
    toastMessage: document.getElementById('toastMessage')
  };

  const bsToast = new bootstrap.Toast(elements.appToast, { delay: 3500 });

  // Current deployment method: 'docker', 'local', or 'arm64'
  let currentDeployMethod = 'docker';

  // How the app containers get their image: 'pull' (prebuilt from GHCR) or 'build'
  let currentImageMode = 'pull';

  // Store non-standard / additional custom variables loaded from uploaded .env files
  let customEnvVars = {};
  // The same custom variables exactly as written in the imported file
  // (quotes included), so a download keeps their meaning.
  let customEnvRaw = {};
  // Keys the preview block writes itself; left out of the custom section so
  // they appear once.
  const PREVIEW_KEYS = new Set(['COMPOSE_PROJECT_NAME', 'VULCANOCRAFT_PORT', 'VULCANOCRAFT_IMAGE', 'VULANOCRAFT_IMAGE']);


  // Standard keys known to the generator form
  const standardKeys = new Set([
    'MONGO_ROOT_USERNAME',
    'MONGO_ROOT_PASSWORD',
    'MONGO_DB_NAME',
    'MONGO_URI',
    'MONGO_BACKUP_URI',
    'FLASK_SECRET_KEY',
    'ADMIN_DEFAULT_PASSWORD',
    'CURSEFORGE_API_KEY',
    'GITHUB_TOKEN',
    'ENABLE_BACKUPS',
    'BACKUP_INTERVAL_HOURS'
  ]);

  function showToast(message, isSuccess = true) {
    elements.appToast.className = `toast text-white border-0 shadow-lg ${isSuccess ? 'bg-success' : 'bg-danger'}`;
    elements.toastMessage.textContent = message;
    bsToast.show();
  }

  const EXAMPLE_FLASK_KEY = 'a1b2c3d4e5f67890a1b2c3d4e5f67890a1b2c3d4e5f67890a1b2c3d4e5f67890';
  // Published keys (this page's example and .env.example): never export them.
  const PUBLIC_FLASK_KEYS = new Set([EXAMPLE_FLASK_KEY, 'change-me-strong-flask-secret-key']);
  // A key is written unquoted, so it must read back unchanged: no spaces,
  // quotes, #, $, backslashes or backticks (Compose would cut or expand it).
  function usableFlaskKey(value) {
    const key = String(value || '').trim();
    return /^[A-Za-z0-9!%&()*+,\-.\/:;<=>?@\[\]^_{|}~]+$/.test(key) && !PUBLIC_FLASK_KEYS.has(key);
  }

  function generateHexSecret(length = 64) {
    const chars = '0123456789abcdef';
    const array = new Uint8Array(length);
    window.crypto.getRandomValues(array);
    let result = '';
    for (let i = 0; i < length; i++) {
      result += chars[array[i] % chars.length];
    }
    return result;
  }

  // Fallback for an emptied key field: random, generated once per page load.
  const defaultFlaskKey = generateHexSecret(64);

  function generateAlphanumericSecret(length = 24) {
    const chars = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789!@#$%^&*()_+-=';
    const array = new Uint8Array(length);
    window.crypto.getRandomValues(array);
    let result = '';
    for (let i = 0; i < length; i++) {
      result += chars[array[i] % chars.length];
    }
    return result;
  }

  // Decodes a quoted .env value the way Compose does, or returns null when
  // the value is not quoted or never closes. Single quotes only escape the
  // quote itself; double quotes also decode \\, \n and \t. $ handling is
  // left to the caller, since Compose interpolates unquoted and double-quoted
  // values alike.
  function readQuoted(val) {
    const quote = val[0];
    if (quote !== '"' && quote !== "'") return null;
    let out = '';
    for (let i = 1; i < val.length; i++) {
      const ch = val[i];
      if (ch === quote) return out;
      if (ch === '\\' && i + 1 < val.length) {
        const next = val[i + 1];
        if (next === quote) { out += next; i++; continue; }
        if (quote === '"') {
          const decoded = { '\\': '\\', n: '\n', t: '\t' }[next];
          if (decoded !== undefined) { out += decoded; i++; continue; }
        }
      }
      out += ch;
    }
    return null;
  }

  // True when a continuation line holds the closing quote, read with the
  // escapes readQuoted uses. A backslash at a line end never escapes across
  // the line break, so each line can be checked on its own.
  function hasClosingQuote(line, quote) {
    for (let i = 0; i < line.length; i++) {
      if (line[i] === quote) return true;
      if (line[i] === '\\' && i + 1 < line.length
        && (line[i + 1] === quote || (quote === '"' && line[i + 1] === '\\'))) i++;
    }
    return false;
  }

  function parseEnvContent(text) {
    const lines = text.split(/\r?\n/);
    const parsedKV = {};
    const customKV = {};
    const customRaw = {};
    const interpolated = new Set();
    const unclosed = new Set();

    for (let i = 0; i < lines.length; i++) {
      const trimmed = lines[i].trim();
      if (!trimmed || trimmed.startsWith('#')) continue;

      const eqIdx = trimmed.indexOf('=');
      if (eqIdx === -1) continue;

      const key = trimmed.substring(0, eqIdx).trim();
      let val = trimmed.substring(eqIdx + 1).trim();
      // Compose lets a quoted value span lines: join them up to its closing
      // quote. One that never closes is reported instead of cut short.
      let quoted = readQuoted(val);
      if (quoted === null && (val[0] === '"' || val[0] === "'")) {
        // Start from the untrimmed line, so spaces inside the open quote stay.
        const parts = [lines[i].substring(lines[i].indexOf('=') + 1).trimStart()];
        let j = i + 1;
        while (j < lines.length && !hasClosingQuote(lines[j], val[0])) parts.push(lines[j++]);
        if (j < lines.length) {
          parts.push(lines[j++]);
          const joined = parts.join('\n');
          quoted = readQuoted(joined);
          val = joined.replace(/\s+$/, '');
        }
        if (quoted === null) {
          unclosed.add(key);
          delete parsedKV[key];
          delete customKV[key];
          delete customRaw[key];
          break;
        }
        i = j - 1;
      }
      const rawVal = val;
      unclosed.delete(key);

      // Read the value as Compose does: a quoted value ends at its first
      // unescaped closing quote; in an unquoted value, " #" starts a comment.
      val = quoted !== null ? quoted : val.replace(/\s+#.*$/, '');
      // Outside single quotes Compose reads $$ as $ and $NAME or ${NAME} as
      // a variable reference, which a plain form value cannot express. A
      // later assignment of the same key replaces the earlier verdict.
      interpolated.delete(key);
      if (rawVal[0] !== "'") {
        if (/\$(\{|[A-Za-z_])/.test(val.replace(/\$\$/g, ''))) interpolated.add(key);
        val = val.replace(/\$\$/g, '$');
      }

      parsedKV[key] = val;
      if (!standardKeys.has(key)) {
        customKV[key] = val;
        customRaw[key] = rawVal;
      }
    }

    return { parsedKV, customKV, customRaw, interpolated, unclosed };
  }

  function applyMongoCredentials(parsedKV, skipped) {
    if (parsedKV['MONGO_URI'] && parsedKV['MONGO_URI'].startsWith('mongodb://')) {
      const match = parsedKV['MONGO_URI'].match(/^mongodb:\/\/([^:]+):([^@]+)@([^:\/]+)(?::(\d+))?\/([^?]+)/);
      if (match) {
        // Credentials are percent-encoded. One that decodes to a line break,
        // or does not decode, cannot fit its single-line field: skip it and
        // report MONGO_URI, unless an explicit root value replaces it anyway.
        const fields = [
          [match[1], elements.mongoUser, 'MONGO_ROOT_USERNAME'],
          [match[2], elements.mongoPassword, 'MONGO_ROOT_PASSWORD'],
        ];
        let bad = false;
        fields.forEach(([part, field, explicitKey]) => {
          let value = null;
          try { value = decodeURIComponent(part); } catch (e) { /* invalid encoding */ }
          if (value !== null && !/[\r\n]/.test(value)) {
            field.value = value;
          } else if (!parsedKV[explicitKey]) {
            // Never leave an earlier value next to the imported credentials.
            field.value = '';
            bad = true;
          }
        });
        if (bad) skipped.push('MONGO_URI');
        elements.mongoHost.value = match[3];
        if (match[4]) elements.mongoPort.value = match[4];
        elements.mongoDbName.value = match[5];
      }
    }
    if (parsedKV['MONGO_ROOT_USERNAME']) elements.mongoUser.value = parsedKV['MONGO_ROOT_USERNAME'];
    if (parsedKV['MONGO_ROOT_PASSWORD']) elements.mongoPassword.value = parsedKV['MONGO_ROOT_PASSWORD'];
    if (parsedKV['MONGO_DB_NAME']) elements.mongoDbName.value = parsedKV['MONGO_DB_NAME'];
  }

  function applyServerAndApiCredentials(parsedKV) {
    if (parsedKV['FLASK_SECRET_KEY']) elements.flaskSecretKey.value = parsedKV['FLASK_SECRET_KEY'];
    if (parsedKV['ADMIN_DEFAULT_PASSWORD']) elements.adminDefaultPassword.value = parsedKV['ADMIN_DEFAULT_PASSWORD'];
    if (parsedKV['CURSEFORGE_API_KEY'] !== undefined) elements.curseforgeApiKey.value = parsedKV['CURSEFORGE_API_KEY'];
    if (parsedKV['GITHUB_TOKEN'] !== undefined) elements.githubToken.value = parsedKV['GITHUB_TOKEN'];
  }

  function applyBackupSettings(parsedKV) {
    if (parsedKV['ENABLE_BACKUPS'] !== undefined) {
      const isEnabled = parsedKV['ENABLE_BACKUPS'].toLowerCase() === 'true';
      elements.enableBackups.checked = isEnabled;
      elements.backupIntervalGroup.style.display = isEnabled ? 'block' : 'none';
    }
    if (parsedKV['BACKUP_INTERVAL_HOURS']) elements.backupIntervalHours.value = parsedKV['BACKUP_INTERVAL_HOURS'];
  }

  function updateCustomVarsBadge() {
    const customKeysCount = Object.keys(customEnvVars).length;
    if (customKeysCount > 0) {
      elements.customVarsCount.textContent = customKeysCount;
      elements.customVarsBadge.classList.remove('d-none');
    } else {
      elements.customVarsBadge.classList.add('d-none');
    }
  }

  function applyEnvToForm(fileName, parsedKV, customKV, customRaw, interpolated = new Set(), unclosed = new Set()) {
    // Form fields hold one literal line, so a standard value with a line break
    // or a variable reference cannot be kept as it is: skip it rather than
    // change it silently.
    const rejected = Object.keys(parsedKV).filter(k => standardKeys.has(k)
      && (/[\r\n]/.test(parsedKV[k]) || interpolated.has(k)));
    unclosed.forEach(k => rejected.push(k));
    // A skipped credential also clears its field, so an earlier value never
    // ends up next to the imported ones.
    const fieldFor = {
      MONGO_ROOT_USERNAME: elements.mongoUser, MONGO_ROOT_PASSWORD: elements.mongoPassword,
      ADMIN_DEFAULT_PASSWORD: elements.adminDefaultPassword, FLASK_SECRET_KEY: elements.flaskSecretKey,
      CURSEFORGE_API_KEY: elements.curseforgeApiKey, GITHUB_TOKEN: elements.githubToken,
    };
    rejected.forEach(k => {
      delete parsedKV[k];
      if (fieldFor[k]) fieldFor[k].value = '';
      // A skipped URI takes its credentials with it, unless the file sets
      // them explicitly.
      if (k === 'MONGO_URI') {
        if (!parsedKV['MONGO_ROOT_USERNAME']) elements.mongoUser.value = '';
        if (!parsedKV['MONGO_ROOT_PASSWORD']) elements.mongoPassword.value = '';
      }
    });
    customEnvVars = { ...customKV };
    customEnvRaw = { ...customRaw };
    // VULCANOCRAFT_PORT is the Compose host port; the local run keeps port 5000.
    if (currentDeployMethod !== 'local' && validHostPort(parsedKV['VULCANOCRAFT_PORT'])) {
      elements.appPort.value = parsedKV['VULCANOCRAFT_PORT'];
    }
    applyMongoCredentials(parsedKV, rejected);
    applyServerAndApiCredentials(parsedKV);
    applyBackupSettings(parsedKV);
    // Never carry a published key, or one Compose would read differently, into a download.
    if (!usableFlaskKey(elements.flaskSecretKey.value)) {
      elements.flaskSecretKey.value = defaultFlaskKey;
    }
    updateCustomVarsBadge();

    const totalCount = Object.keys(parsedKV).length;
    const customCount = Object.keys(customKV).length;
    elements.uploadedFileName.textContent = fileName || '.env';
    elements.uploadedStats.textContent = `${totalCount} variable(s) imported${customCount > 0 ? ` (${customCount} custom preserved)` : ''}`;
    elements.uploadStatusBadge.classList.remove('d-none');

    renderEnv();
    return rejected;
  }

  function handleFileRead(file) {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (e) => {
      try {
        const text = e.target.result;
        const { parsedKV, customKV, customRaw, interpolated, unclosed } = parseEnvContent(text);
        const rejected = applyEnvToForm(file.name, parsedKV, customKV, customRaw, interpolated, unclosed);
        if (rejected.length) {
          showToast(`Loaded ${file.name}, but skipped ${rejected.join(', ')}: the value contains a line break, a $ variable reference, an unclosed quote or (in MONGO_URI) invalid percent-encoding, which these fields cannot hold. Enter it again in the form.`, false);
        } else {
          showToast(`Successfully loaded configuration from ${file.name}!`);
        }
      } catch (err) {
        showToast('Error reading .env file format', false);
      }
    };
    reader.readAsText(file);
  }

  const REPO_URL = 'https://github.com/VulcanoSoftware/VulcanoCraft-plugin-repository';
  let COMPOSE_URL = 'https://raw.githubusercontent.com/VulcanoSoftware/VulcanoCraft-plugin-repository/main/docker-compose.yml';
  const PULL_CMD = 'docker compose pull app cron && docker compose up -d';
  const BUILD_CMD = 'docker compose build app && docker compose up -d';

  // Preview deployments (Pages: previews/<pr>/) carry a preview-context.json
  // next to this page describing the PR's own image and compose file.
  let previewContext = null;

  async function loadPreviewContext() {
    try {
      const res = await fetch('preview-context.json', { cache: 'no-store' });
      if (!res.ok) return;
      const ctx = await res.json();
      if (ctx && ctx.pr && ctx.image && ctx.tag && ctx.composeUrl) {
        previewContext = ctx;
        COMPOSE_URL = ctx.composeUrl;
      }
    } catch (err) {
      // Not a preview deployment: keep the main-branch defaults
    }
  }

  // Runs a preview command in a subshell without app/Compose variables and
  // image selectors from the user's shell (they would override .env); Docker
  // settings such as DOCKER_CONTEXT stay. Stops if a variable cannot be
  // removed (for example a readonly one).
  function previewCmd(cmd) {
    return `( unset COMPOSE_PROJECT_NAME $(env | grep -E '^(MONGO_|COMPOSE_|FLASK_|ADMIN_|CURSEFORGE_|BACKUP_|GITHUB_TOKEN=|VULCANOCRAFT_PORT=|ENABLE_BACKUPS=|VULC?ANOCRAFT_IMAGE=)' | cut -d= -f1) || exit 1; ${cmd} )`;
  }

  function getPullCmd() {
    if (previewContext) {
      return previewCmd('docker compose pull app cron && docker compose up -d');
    }
    return PULL_CMD;
  }

  // A PR preview tests the published PR image, so it always pulls: a local
  // build would come from whatever checkout is at hand, under the PR's tag.
  function usePrebuiltImage() {
    return Boolean(previewContext) || currentImageMode === 'pull';
  }

  function getImageModeToggle() {
    if (previewContext) return '';
    const pullActive = currentImageMode === 'pull';
    return `
          <div class="btn-group btn-group-sm mt-2" role="group" aria-label="Choose image source">
            <button type="button" class="btn ${pullActive ? 'btn-warning' : 'btn-outline-warning'} btn-image-mode" data-mode="pull" title="Download the prebuilt image from GHCR">
              <i class="fa-solid fa-download me-1"></i>Pull prebuilt image
            </button>
            <button type="button" class="btn ${pullActive ? 'btn-outline-warning' : 'btn-warning'} btn-image-mode" data-mode="build" title="Build the image yourself from source">
              <i class="fa-solid fa-hammer me-1"></i>Build it yourself
            </button>
          </div>`;
  }

  function cmdBlock(cmd) {
    const escaped = cmd.replace(/&/g, '&amp;');
    return `
          <div class="bg-black text-white p-2 rounded mt-2 font-monospace fs-7 d-flex justify-content-between align-items-center border border-secondary">
            <code>${escaped}</code>
            <button class="btn btn-sm btn-outline-warning border-0 btn-copy-cmd" data-cmd="${escaped}" title="Copy command">
              <i class="fa-solid fa-copy"></i>
            </button>
          </div>`;
  }

  function getSetupStep() {
    if (usePrebuiltImage()) {
      return `
        <li class="mb-3">
          <strong>Prepare a Folder (no clone needed):</strong> Create a new, empty folder. Click <code class="text-success">Download .env</code> above and place the <code>.env</code> file in it, then add the stack definition to the same folder:
          <div class="mt-2">
            <button type="button" class="btn btn-sm btn-success btn-compose-download" title="Download docker-compose.yml from GitHub">
              <i class="fa-solid fa-download me-1"></i>Download docker-compose.yml
            </button>
          </div>
        </li>`;
    }
    return `
        <li class="mb-3">
          <strong>Clone &amp; Save Configuration:</strong> Clone the repository, then click <code class="text-success">Download .env</code> above and place the <code>.env</code> file in the root of the cloned repository:
          ${cmdBlock('git clone ' + REPO_URL)}
        </li>`;
  }

  async function downloadComposeFile() {
    try {
      const res = await fetch(COMPOSE_URL);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const text = await res.text();
      const blob = new Blob([text], { type: 'application/x-yaml' });
      const link = document.createElement('a');
      link.href = URL.createObjectURL(blob);
      link.download = 'docker-compose.yml';
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      showToast('docker-compose.yml downloaded!');
    } catch (err) {
      showToast('Could not download docker-compose.yml. Grab it from the repository page.', false);
    }
  }

  function getStackStartStep(port, isArm64) {
    const pull = usePrebuiltImage();
    let intro;
    if (pull && previewContext) {
      intro = `This is the preview generator for <strong>PR #${previewContext.pr}</strong>: the <code>.env</code> you download here already points at this PR's own preview image <code>${previewContext.image}:${previewContext.tag}</code> (its latest commit). The command below is for a POSIX shell (bash, zsh); it leaves out app and Compose variables exported in your shell, which would override the <code>.env</code>, and keeps your Docker settings. In PowerShell, use the command from the PR comment. In the folder with your <code>.env</code> and <code>docker-compose.yml</code>, pull the image and launch Flask WSGI (${port}), MongoDB, cron, and optional backups:`;
    } else if (pull && isArm64) {
      intro = `The published GHCR image is a multi-architecture build (including <code>linux/arm64</code>), so downloading it works on ARM64 too. In the folder with your <code>.env</code> and <code>docker-compose.yml</code>, pull the image and launch Flask WSGI (${port}), MongoDB, cron, and optional backups:`;
    } else if (pull) {
      intro = `In the folder with your <code>.env</code> and <code>docker-compose.yml</code>, download the prebuilt multi-architecture image from GHCR (published automatically by GitHub Actions) and launch Flask WSGI (${port}), MongoDB, cron, and optional backups:`;
    } else if (isArm64) {
      intro = `In the cloned repository (with your <code>.env</code> in its root), build the image locally from source (Docker pulls the correct <code>linux/arm64</code> base images automatically), then launch Flask WSGI (${port}), MongoDB, cron, and optional backups:`;
    } else {
      intro = `In the cloned repository (with your <code>.env</code> in its root), build the image locally from source, then launch Flask WSGI (${port}), MongoDB, cron, and optional backups:`;
    }

    return `
        <li class="mb-3">
          <strong>Start Stack:</strong>
          ${getImageModeToggle()}
          <p class="fs-7 text-secondary mt-2 mb-1">${intro}</p>
          ${cmdBlock(pull ? getPullCmd() : BUILD_CMD)}
        </li>`;
  }


  function getDockerInstructions(port) {
    return `
      <ol class="mb-0 ps-3">
        ${getSetupStep()}
        ${getStackStartStep(port, false)}
        <li class="mb-3">
          <strong>Create Initial Admin Account:</strong>
          ${cmdBlock(previewContext ? previewCmd('docker compose exec app python create_admin.py') : 'docker compose exec app python create_admin.py')}
        </li>
        ${getAccessStep(port)}
      </ol>`;
  }

  function getAccessStep(port) {
    const link = `<a href="http://localhost:${port}" target="_blank" class="text-info fw-bold text-decoration-none">http://localhost:${port}</a>`;
    if (previewContext) {
      // Browsers share localhost cookies across ports: a normal window would
      // send a live login cookie to the PR's code.
      return `
        <li>
          <strong>Access Application:</strong> Open ${link} in a <strong>private window</strong> or another browser profile, not a normal tab: browsers share <code>localhost</code> cookies across ports, so a normal window would send your live login cookie to this PR's code.
        </li>`;
    }
    return `
        <li>
          <strong>Access Application:</strong> Open browser at ${link}.
        </li>`;
  }

  function getLocalInstructions(port) {
    return `
      <ol class="mb-0 ps-3">
        <li class="mb-3">
          <strong>Install Dependencies:</strong> Use <code>uv</code> or <code>pip</code> with Python 3.11:
          <div class="bg-black text-white p-2 rounded mt-2 font-monospace fs-7 d-flex justify-content-between align-items-center border border-secondary">
            <code>uv pip install -r requirements.txt &amp;&amp; playwright install</code>
            <button class="btn btn-sm btn-outline-warning border-0 btn-copy-cmd" data-cmd="uv pip install -r requirements.txt &amp;&amp; playwright install" title="Copy command">
              <i class="fa-solid fa-copy"></i>
            </button>
          </div>
        </li>
        <li class="mb-3">
          <strong>Start Local Server:</strong> Run Flask webserver:
          <div class="bg-black text-white p-2 rounded mt-2 font-monospace fs-7 d-flex justify-content-between align-items-center border border-secondary">
            <code>uv run webserver.py</code>
            <button class="btn btn-sm btn-outline-warning border-0 btn-copy-cmd" data-cmd="uv run webserver.py" title="Copy command">
              <i class="fa-solid fa-copy"></i>
            </button>
          </div>
        </li>
        <li>
          <strong>Access Application:</strong> Open browser at <a href="http://localhost:${port}" target="_blank" class="text-info fw-bold text-decoration-none">http://localhost:${port}</a>.
        </li>
      </ol>`;
  }

  function getArm64Instructions(port) {
    return `
      <ol class="mb-0 ps-3">
        <li class="mb-3">
          <strong>Requirements &amp; Architecture:</strong> Requires a 64-bit OS (e.g., Raspberry Pi OS 64-bit or Ubuntu Server 64-bit). The Docker stack pins <code>mongo:4.4.18</code> to guarantee ARMv8 CPU compatibility.
        </li>
        ${getSetupStep()}
        ${getStackStartStep(port, true)}
        ${getAccessStep(port)}
      </ol>`;
  }

  function renderDeploymentInstructions() {
    const rawPort = elements.appPort.value.trim();
    const port = validHostPort(rawPort) || (currentDeployMethod === 'local' ? '5000' : '8000');
    const instructionMap = {
      docker: getDockerInstructions(port),
      local: getLocalInstructions(port),
      arm64: getArm64Instructions(port)
    };

    elements.deploymentInstructions.innerHTML = instructionMap[currentDeployMethod] || getDockerInstructions(port);

    elements.deploymentInstructions.querySelectorAll('.btn-copy-cmd').forEach(btn => {
      btn.addEventListener('click', () => {
        const cmd = btn.getAttribute('data-cmd');
        navigator.clipboard.writeText(cmd)
          .then(() => showToast('Command copied to clipboard!'))
          .catch(() => showToast('Failed to copy command', false));
      });
    });

    elements.deploymentInstructions.querySelectorAll('.btn-image-mode').forEach(btn => {
      btn.addEventListener('click', () => {
        const mode = btn.getAttribute('data-mode');
        if (mode === currentImageMode) return;
        currentImageMode = mode;
        renderDeploymentInstructions();
        showToast(mode === 'pull'
          ? 'Switched to downloading the prebuilt image from GHCR'
          : 'Switched to building the image yourself');
      });
    });

    elements.deploymentInstructions.querySelectorAll('.btn-compose-download').forEach(btn => {
      btn.addEventListener('click', downloadComposeFile);
    });
  }

  // Writes a form value so Compose reads it back unchanged: bare when safe,
  // else single quotes (no interpolation), else escaped double quotes.
  function envValue(value) {
    const text = String(value);
    if (/^[A-Za-z0-9_.\/:@,+=%?&-]*$/.test(text)) return text;
    // Compose reads \' inside single quotes as an escaped quote, so any
    // backslash goes to the double-quoted form.
    if (!/['\\]/.test(text)) return `'${text}'`;
    // Double quotes with Compose's escapes: \\ and \" , and $$ for $.
    return `"${text.replace(/[\\"$]/g, ch => (ch === '$' ? '$$' : `\\${ch}`))}"`;
  }

  function buildMongoSection(user, pass, dbName, mongoUri) {
    return `# MongoDB Database Config\n` +
      `MONGO_ROOT_USERNAME=${envValue(user)}\n` +
      `MONGO_ROOT_PASSWORD=${envValue(pass)}\n` +
      `MONGO_DB_NAME=${envValue(dbName)}\n` +
      `MONGO_URI=${envValue(mongoUri)}\n` +
      `MONGO_BACKUP_URI=${envValue(mongoUri)}\n\n`;
  }

  function buildWebserverSection(flaskKey, adminPass) {
    return `# Webserver & Security\n` +
      `FLASK_SECRET_KEY=${flaskKey}\n` +
      `ADMIN_DEFAULT_PASSWORD=${envValue(adminPass)}\n\n`;
  }

  function buildApiSection(cfKey, ghToken) {
    let text = cfKey ?
      `# API Integration Key\nCURSEFORGE_API_KEY=${envValue(cfKey)}\n\n` :
      `# CURSEFORGE_API_KEY=\n\n`;

    text += ghToken ?
      `# GitHub Access Token (Prevents rate-limiting for update checks)\nGITHUB_TOKEN=${envValue(ghToken)}\n\n` :
      `# GITHUB_TOKEN=\n\n`;

    return text;
  }

  function buildBackupSection(backups, interval) {
    return `# Automatic Backups\n` +
      `ENABLE_BACKUPS=${backups ? 'true' : 'false'}\n` +
      `BACKUP_INTERVAL_HOURS=${interval}\n`;
  }

  function validHostPort(value) {
    const text = String(value || '').trim();
    return /^\d{1,5}$/.test(text) && Number(text) >= 1 && Number(text) <= 65535 ? text : null;
  }

  function isComposeMethod() {
    return currentDeployMethod === 'docker' || currentDeployMethod === 'arm64';
  }

  function buildCustomSection() {
    // For Docker, VULCANOCRAFT_PORT comes from the Application port field, so the
    // exported port always matches the instructions.
    const customKeys = Object.keys(customEnvVars).filter(k =>
      !(previewContext && PREVIEW_KEYS.has(k)) && !(isComposeMethod() && k === 'VULCANOCRAFT_PORT'));
    if (customKeys.length === 0) return '';
    let text = `\n# Additional / Custom Variables (Preserved from imported .env)\n`;
    customKeys.forEach(k => {
      text += `${k}=${customEnvRaw[k] ?? customEnvVars[k]}\n`;
    });
    return text;
  }

  function renderEnv() {
    const defaultHost = (currentDeployMethod === 'docker' || currentDeployMethod === 'arm64') ? 'mongo' : 'localhost';
    const host = elements.mongoHost.value.trim() || defaultHost;
    const port = elements.mongoPort.value.trim() || '27017';
    const user = elements.mongoUser.value.trim() || 'vulcano_root';
    // Passwords are used exactly as written (MongoDB and create_admin.py do
    // not trim them), so only a blank field falls back to the placeholder.
    const keepExact = (value, fallback) => (value.trim() ? value : fallback);
    const pass = keepExact(elements.mongoPassword.value, 'change-me-strong-mongo-password');
    const dbName = elements.mongoDbName.value.trim() || 'vulcanocraft';
    const typedFlaskKey = elements.flaskSecretKey.value.trim();
    const flaskKey = usableFlaskKey(typedFlaskKey) ? typedFlaskKey : defaultFlaskKey;
    const adminPass = keepExact(elements.adminDefaultPassword.value, 'change-me-strong-admin-password');
    const cfKey = elements.curseforgeApiKey.value.trim();
    const ghToken = elements.githubToken.value.trim();
    const backups = elements.enableBackups.checked;
    const interval = elements.backupIntervalHours.value.trim() || '24';

    const mongoUri = `mongodb://${encodeURIComponent(user)}:${encodeURIComponent(pass)}@${host}:${port}/${dbName}?authSource=admin`;

    let envContent = `# ==========================================\n` +
      `# VulcanoCraft Configuration File (.env)\n` +
      `# Target Deployment Method: ${currentDeployMethod.toUpperCase()}\n` +
      `# Generated via VulcanoCraft Configurator\n` +
      `# ==========================================\n\n`;

    envContent += buildMongoSection(user, pass, dbName, mongoUri);
    envContent += buildWebserverSection(flaskKey, adminPass);
    envContent += buildApiSection(cfKey, ghToken);
    envContent += buildBackupSection(backups, interval);
    envContent += buildCustomSection();
    if (!previewContext && isComposeMethod()) {
      const hostPort = validHostPort(elements.appPort.value) || '8000';
      if (hostPort !== '8000' || 'VULCANOCRAFT_PORT' in customEnvVars) {
        envContent += `\n# Host port for docker compose (the Application port above)\n` +
          `VULCANOCRAFT_PORT=${hostPort}\n`;
      }
    }
    if (previewContext) {
      // Keep a project name from an imported preview .env, so regenerating
      // does not switch later commands to another Compose project.
      const projectName = customEnvVars['COMPOSE_PROJECT_NAME'] || `vulcanocraft-pr-${previewContext.pr}`;
      const hostPort = validHostPort(elements.appPort.value) || '8000';
      envContent += `# VulcanoCraft PR preview (added by the PR #${previewContext.pr} preview generator)\n` +
        `# Own Compose project: never touches the containers of another install.\n` +
        `COMPOSE_PROJECT_NAME=${envValue(projectName)}\n` +
        `# Host port (the Application port above); pick another one if 8000 is already used.\n` +
        `VULCANOCRAFT_PORT=${hostPort}\n` +
        `# Kept here so later docker compose commands in this folder keep the preview image.\n` +
        `VULCANOCRAFT_IMAGE=${previewContext.image}:${previewContext.tag}\n` +
        `# Old misspelling, read by docker-compose.yml files from before the fix\n` +
        `VULANOCRAFT_IMAGE=${previewContext.image}:${previewContext.tag}\n\n`;
    }

    elements.envPreview.textContent = envContent;
    renderDeploymentInstructions();
  }

  // Handle deployment method switching
  document.querySelectorAll('#deployMethodCards .deploy-card').forEach(card => {
    card.addEventListener('click', () => {
      document.querySelectorAll('#deployMethodCards .deploy-card').forEach(c => {
        c.classList.remove('active', 'border-warning');
        c.classList.add('border-secondary');
      });

      card.classList.add('active', 'border-warning');
      card.classList.remove('border-secondary');

      currentDeployMethod = card.getAttribute('data-method');

      if (currentDeployMethod === 'docker' || currentDeployMethod === 'arm64') {
        elements.mongoHost.value = 'mongo';
        elements.appPort.value = '8000';
      } else if (currentDeployMethod === 'local') {
        elements.mongoHost.value = 'localhost';
        elements.appPort.value = '5000';
      }

      renderEnv();
      showToast(`Switched deployment method to ${card.querySelector('h6').textContent}`);
    });
  });

  // Toggle backup interval input visibility
  elements.enableBackups.addEventListener('change', () => {
    elements.backupIntervalGroup.style.display = elements.enableBackups.checked ? 'block' : 'none';
    renderEnv();
  });

  // Upload button & File Input events
  elements.btnUploadEnv.addEventListener('click', () => {
    elements.envFileInput.click();
  });

  elements.dropZone.addEventListener('click', () => {
    elements.envFileInput.click();
  });

  elements.envFileInput.addEventListener('change', (e) => {
    if (e.target.files && e.target.files[0]) {
      handleFileRead(e.target.files[0]);
    }
  });

  // Clear imported configuration
  elements.btnClearUpload.addEventListener('click', (e) => {
    e.stopPropagation();
    customEnvVars = {};
    customEnvRaw = {};
    elements.uploadStatusBadge.classList.add('d-none');
    updateCustomVarsBadge();
    elements.envFileInput.value = '';
    renderEnv();
    showToast('Imported configuration reset.');
  });

  // Drag and Drop events
  ['dragenter', 'dragover'].forEach(eventName => {
    elements.dropZone.addEventListener(eventName, (e) => {
      e.preventDefault();
      e.stopPropagation();
      elements.dropZone.classList.add('dragover');
    }, false);
  });

  ['dragleave', 'drop'].forEach(eventName => {
    elements.dropZone.addEventListener(eventName, (e) => {
      e.preventDefault();
      e.stopPropagation();
      elements.dropZone.classList.remove('dragover');
    }, false);
  });

  elements.dropZone.addEventListener('drop', (e) => {
    const dt = e.dataTransfer;
    if (dt && dt.files && dt.files.length > 0) {
      handleFileRead(dt.files[0]);
    }
  });

  // Re-render preview on input change
  const inputs = [
    elements.mongoHost, elements.mongoPort, elements.mongoUser, elements.mongoPassword,
    elements.mongoDbName, elements.flaskSecretKey, elements.adminDefaultPassword,
    elements.appPort, elements.curseforgeApiKey, elements.githubToken, elements.backupIntervalHours
  ];
  inputs.forEach(input => input.addEventListener('input', renderEnv));

  // Individual secret generators
  document.querySelectorAll('.btn-gen-secret').forEach(button => {
    button.addEventListener('click', () => {
      const targetId = button.getAttribute('data-target');
      const targetInput = document.getElementById(targetId);
      if (targetInput) {
        if (targetId === 'flaskSecretKey') {
          targetInput.value = generateHexSecret(64);
        } else {
          targetInput.value = generateAlphanumericSecret(24);
        }
        renderEnv();
        showToast('New secure secret key generated!');
      }
    });
  });

  // Generate all secrets at once
  elements.btnGenerateAllSecrets.addEventListener('click', () => {
    elements.mongoPassword.value = generateAlphanumericSecret(24);
    elements.flaskSecretKey.value = generateHexSecret(64);
    elements.adminDefaultPassword.value = generateAlphanumericSecret(20);
    renderEnv();
    showToast('All passwords and secret keys renewed!');
  });

  // Copy .env preview
  elements.btnCopyEnv.addEventListener('click', () => {
    navigator.clipboard.writeText(elements.envPreview.textContent)
      .then(() => showToast('.env content copied to clipboard!'))
      .catch(() => showToast('Failed to copy content', false));
  });

  // Download .env file
  elements.btnDownloadEnv.addEventListener('click', () => {
    const blob = new Blob([elements.envPreview.textContent], { type: 'text/plain;charset=utf-8' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = '.env';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    showToast('.env file downloaded!');
  });

  // The page ships with a public example key; replace it with a random one
  // so a downloaded .env never signs sessions with a key everyone knows.
  if (!usableFlaskKey(elements.flaskSecretKey.value)) {
    elements.flaskSecretKey.value = defaultFlaskKey;
  }

  // Initial render (after any preview context is loaded)
  loadPreviewContext().then(renderEnv);
});
