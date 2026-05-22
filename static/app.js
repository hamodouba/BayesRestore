/* ─── BayesRestore v2.0 – Frontend Logic ─────────────────── */

// ── DOM refs ──────────────────────────────────────────────
const dropzone      = document.getElementById('dropzone');
const fileInput     = document.getElementById('fileInput');
const browseBtn     = document.getElementById('browseBtn');
const clearBtn      = document.getElementById('clearBtn');
const previewWrap   = document.getElementById('previewWrap');
const previewImg    = document.getElementById('previewImg');
const previewMeta   = document.getElementById('previewMeta');
const runBtn        = document.getElementById('runBtn');
const addNoise      = document.getElementById('addNoise');
const noiseRow      = document.getElementById('noiseRow');
const doSensitivity = document.getElementById('doSensitivity');

// Result states panels
const idleState     = document.getElementById('idleState');
const progressState = document.getElementById('progressState');
const resultState   = document.getElementById('resultState');
const progressBar   = document.getElementById('progressBar');
const progressLabel = document.getElementById('progressLabel');
const progressSub   = document.getElementById('progressSub');

// Images Comparison View
const noisyImgCmp   = document.getElementById('noisyImgCmp');
const mmseImgCmp    = document.getElementById('mmseImgCmp');
const mapImgCmp     = document.getElementById('mapImgCmp');

// Zoom Single Views
const mmseImgBig    = document.getElementById('mmseImgBig');
const mapImgBig     = document.getElementById('mapImgBig');
const noisyImgBig   = document.getElementById('noisyImgBig');

// Sensitivity Grid
const sensGrid      = document.getElementById('sensGrid');

// Stats Bar
const psnrMmse      = document.getElementById('psnrMmse');
const psnrMap       = document.getElementById('psnrMap');
const iterVal       = document.getElementById('iterVal');
const sigmaVal      = document.getElementById('sigmaVal');

// Downloads
const dlMmse        = document.getElementById('dlMmse');
const dlMap         = document.getElementById('dlMap');

// ── State variables ───────────────────────────────────────
let selectedFile    = null;
let mmseB64         = null;
let mapB64          = null;
let pollInterval    = null;

// ── Sliders Initialization and Auto-Fill Gradient ─────────
const sliderIds = ['sigma_n','sigma_p','iterations','burn_in','noise_level'];
sliderIds.forEach(id => {
  const input = document.getElementById(id);
  const label = document.getElementById(id + '_val');
  if (!input || !label) return;

  const update = () => {
    label.textContent = parseFloat(input.value).toFixed(
      ['sigma_n','sigma_p','noise_level'].includes(id) ? 2 : 0
    );
    // Dynamic gradient background styling
    const pct = ((input.value - input.min) / (input.max - input.min)) * 100;
    const color = {
      sigma_n:'#6366f1', sigma_p:'#8b5cf6',
      iterations:'#06b6d4', burn_in:'#f59e0b', noise_level:'#ef4444'
    }[id];
    input.style.background =
      `linear-gradient(to right, ${color} 0%, ${color} ${pct}%, #1e2135 ${pct}%)`;
  };
  input.addEventListener('input', update);
  update(); // initial render
});

// ── Toggle noise slider display ────────────────────────────
addNoise.addEventListener('change', () => {
  noiseRow.classList.toggle('hidden', !addNoise.checked);
});

// ── File Drag & Drop Handlers ──────────────────────────────
browseBtn.addEventListener('click', (e) => {
  e.preventDefault();
  e.stopPropagation();
  fileInput.click();
});

dropzone.addEventListener('click', () => {
  fileInput.click();
});

dropzone.addEventListener('dragover', e => {
  e.preventDefault();
  dropzone.classList.add('drag-over');
});

dropzone.addEventListener('dragleave', () => {
  dropzone.classList.remove('drag-over');
});

dropzone.addEventListener('drop', e => {
  e.preventDefault();
  dropzone.classList.remove('drag-over');
  const file = e.dataTransfer.files[0];
  if (file) loadFile(file);
});

fileInput.addEventListener('change', () => {
  if (fileInput.files[0]) loadFile(fileInput.files[0]);
});

clearBtn.addEventListener('click', (e) => {
  e.preventDefault();
  e.stopPropagation();
  clearFile();
});

function loadFile(file) {
  const allowed = ['image/jpeg','image/jpg','image/png','image/webp','image/gif'];
  if (!allowed.includes(file.type)) {
    showError('Format non supporté. Utilisez PNG, JPG, JPEG ou WEBP.');
    return;
  }
  selectedFile = file;
  const reader = new FileReader();
  reader.onload = e => {
    previewImg.src = e.target.result;
    previewMeta.innerHTML =
      `<strong>${file.name}</strong><br>${formatBytes(file.size)} · ${file.type.split('/')[1].toUpperCase()}`;
    dropzone.classList.add('hidden');
    previewWrap.classList.remove('hidden');
    runBtn.disabled = false;
  };
  reader.readAsDataURL(file);
}

function clearFile() {
  selectedFile = null;
  fileInput.value = '';
  previewWrap.classList.add('hidden');
  dropzone.classList.remove('hidden');
  runBtn.disabled = true;
  showIdle();
}

// ── Run Restoration Request ────────────────────────────────
runBtn.addEventListener('click', async () => {
  if (!selectedFile) return;

  const sigma_n    = document.getElementById('sigma_n').value;
  const sigma_p    = document.getElementById('sigma_p').value;
  const iterations = document.getElementById('iterations').value;
  const burn_in    = document.getElementById('burn_in').value;

  if (parseInt(burn_in) >= parseInt(iterations)) {
    showError('Le burn-in doit être strictement inférieur au nombre d\'itérations.');
    return;
  }

  // Construct Form Data
  const fd = new FormData();
  fd.append('image',       selectedFile);
  fd.append('sigma_n',     sigma_n);
  fd.append('sigma_p',     sigma_p);
  fd.append('iterations',  iterations);
  fd.append('burn_in',     burn_in);
  fd.append('add_noise',   addNoise.checked ? 'true' : 'false');
  fd.append('noise_level', document.getElementById('noise_level').value);
  fd.append('sensitivity', doSensitivity.checked ? 'true' : 'false');

  // UI state: progress
  runBtn.disabled = true;
  showProgress(0, 'Envoi de l\'image…');
  progressSub.textContent = 'Téléchargement sur le serveur Flask...';

  try {
    const res  = await fetch('/restore', { method: 'POST', body: fd });
    const data = await res.json();
    if (!res.ok) {
      showError(data.error || 'Erreur du serveur lors du démarrage.');
      return;
    }

    // Begin Polling the job status
    startPolling(data.job_id, parseInt(iterations), sigma_n, sigma_p, burn_in);

  } catch (err) {
    showError('Connexion impossible au serveur Flask : ' + err.message);
  }
});

function startPolling(jobId, iterations, sigma_n, sigma_p, burn_in) {
  clearInterval(pollInterval);
  pollInterval = setInterval(async () => {
    try {
      const res  = await fetch('/status/' + jobId);
      const data = await res.json();

      if (data.status === 'running') {
        const pct = data.progress || 0;
        showProgress(pct, `Gibbs MCMC : ${pct}%`);
        progressSub.textContent = `Échantillonnage en cours : Itération ~${Math.round(pct/100*iterations)} / ${iterations}`;

      } else if (data.status === 'done') {
        clearInterval(pollInterval);
        showResult(data, iterations, sigma_n, sigma_p, burn_in);

      } else if (data.status === 'error') {
        clearInterval(pollInterval);
        showError(data.error || 'Une erreur inconnue s\'est produite dans Gibbs.');

      } else if (data.status === 'queued') {
        showProgress(0, 'En file d\'attente…');
        progressSub.textContent = 'En attente de démarrage du thread de restauration...';
      }
    } catch (e) {
      clearInterval(pollInterval);
      showError('Erreur de connexion réseau pendant la restauration.');
    }
  }, 600);
}

// ── UI States Panel Toggles ────────────────────────────────
function showIdle() {
  idleState.classList.remove('hidden');
  progressState.classList.add('hidden');
  resultState.classList.add('hidden');
}

function showProgress(pct, label) {
  idleState.classList.add('hidden');
  progressState.classList.remove('hidden');
  resultState.classList.add('hidden');
  progressBar.style.width = pct + '%';
  progressLabel.textContent = label;
}

function showResult(data, iterations, sigma_n, sigma_p, burn_in) {
  idleState.classList.add('hidden');
  progressState.classList.add('hidden');
  resultState.classList.remove('hidden');

  const noisyUrl = 'data:image/png;base64,' + data.noisy_b64;
  const mmseUrl  = 'data:image/png;base64,' + data.mmse_b64;
  const mapUrl   = 'data:image/png;base64,' + data.map_b64;
  
  mmseB64 = data.mmse_b64;
  mapB64  = data.map_b64;

  // Insert base64 images into the DOM
  noisyImgCmp.src = noisyUrl;
  mmseImgCmp.src  = mmseUrl;
  mapImgCmp.src   = mapUrl;

  noisyImgBig.src = noisyUrl;
  mmseImgBig.src  = mmseUrl;
  mapImgBig.src   = mapUrl;

  // Fill statistical data
  psnrMmse.textContent = data.psnr_mmse + ' dB';
  psnrMap.textContent  = data.psnr_map + ' dB';
  iterVal.textContent  = `${iterations} (burn-in: ${burn_in})`;
  sigmaVal.textContent = `x:${sigma_n} / p:${sigma_p}`;

  // Handle sensitivity study section §6
  const tabSens = document.getElementById('tab-sens');
  if (data.sensitivity && data.sensitivity.length > 0) {
    if (tabSens) tabSens.classList.remove('hidden');
    sensGrid.innerHTML = ''; // clear grid
    
    data.sensitivity.forEach(item => {
      const card = document.createElement('div');
      card.className = 'sens-card';
      card.innerHTML = `
        <div class="sens-card-header">
          <span class="sens-card-tag">σ<sub>p</sub> = ${item.sigma_p}</span>
          <span class="sens-card-psnr">${item.psnr} dB</span>
        </div>
        <img class="sens-img" src="data:image/png;base64,${item.b64}" alt="Sensibilité σp=${item.sigma_p}"/>
        <button class="btn-download-sens btn-download btn-ghost btn-sm" onclick="window.downloadImage('data:image/png;base64,${item.b64}', 'bayesrestore_sens_sigma_p_${item.sigma_p}.png')">
          ↓ Télécharger
        </button>
      `;
      sensGrid.appendChild(card);
    });
  } else {
    if (tabSens) tabSens.classList.add('hidden');
  }

  runBtn.disabled = false;
  setTab('compare');
}

function showError(msg) {
  runBtn.disabled = false;
  showIdle();
  alert('⚠️ ' + msg);
}

// ── Tab Management ─────────────────────────────────────────
window.setTab = function(tab) {
  const tabs = ['compare', 'mmse', 'map', 'noisy', 'sens'];
  tabs.forEach(t => {
    const btn  = document.getElementById('tab-' + t);
    const view = document.getElementById('view-' + t);
    if (btn) btn.classList.toggle('active', t === tab);
    if (view) view.classList.toggle('hidden', t !== tab);
  });
};

// ── Image Downloads Handlers ──────────────────────────────
dlMmse.addEventListener('click', () => {
  if (!mmseB64) return;
  window.downloadImage('data:image/png;base64,' + mmseB64, 'bayesrestore_mmse_result.png');
});

dlMap.addEventListener('click', () => {
  if (!mapB64) return;
  window.downloadImage('data:image/png;base64,' + mapB64, 'bayesrestore_map_result.png');
});

// Helper functions
window.downloadImage = function(dataUrl, filename) {
  const a = document.createElement('a');
  a.href    = dataUrl;
  a.download= filename;
  a.click();
};

function formatBytes(b) {
  if (b < 1024)       return b + ' o';
  if (b < 1024*1024)  return (b/1024).toFixed(1) + ' Ko';
  return (b/1024/1024).toFixed(1) + ' Mo';
}
