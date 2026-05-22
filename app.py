import numpy as np
from flask import Flask, request, jsonify, render_template
from PIL import Image
import io, base64, os, threading, uuid, time

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024

UPLOAD_FOLDER = os.path.join(os.path.dirname(__file__), 'uploads')
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

jobs = {}   # job store in-memory

# ─────────────────────────────────────────────────────────────────
#   COURS – Section 1/2 : Modèle d'observation
#   x_i = θ_i + ε_i,  ε_i ~ N(0, σ²_x)
#   f(x|θ) = Π N(x_i; θ_i, σ²_x)
# ─────────────────────────────────────────────────────────────────

def create_checkerboard_masks(shape):
    """
    COURS – Section 4 (Algorithme de Gibbs) :
    Damier pair/impair pour mise à jour vectorisée.
    Chaque pixel ne dépend conditionnellement que de ses voisins (MRF).
    """
    idx = np.indices(shape)
    cb  = (idx[0] + idx[1]) % 2
    return cb == 0, cb == 1


def get_neighbor_average(X):
    """
    COURS – Section 3 (A priori π(θ)) :
    Energie MRF : Energy = (1/n) Σ E_i(x_i − σ_i²)
    La moyenne des 4-voisins est le terme de régularité MRF.
    """
    avg  = np.roll(X,  1, axis=0)
    avg += np.roll(X, -1, axis=0)
    avg += np.roll(X,  1, axis=1)
    avg += np.roll(X, -1, axis=1)
    return avg / 4.0


def compute_log_posterior(theta, X_obs, sigma_x, sigma_p):
    """
    Calcule la densité log-a posteriori (à une constante additive près) :
    log p(theta | x) = log f(x | theta) + log pi(theta)
    
    Vraisemblance : x_i | theta_i ~ N(theta_i, sigma_x^2)
    A priori MRF gaussien : theta_i | voisins ~ N(mu_voisins, sigma_p^2)
    """
    # Log-vraisemblance
    log_lik = -0.5 * np.sum(((X_obs - theta) / sigma_x)**2)
    
    # Log-a priori MRF gaussien (périodique pour correspondre à get_neighbor_average)
    diff_h = theta - np.roll(theta, 1, axis=1)
    diff_v = theta - np.roll(theta, 1, axis=0)
    log_prior = -0.5 * (np.sum(diff_h**2) + np.sum(diff_v**2)) / (sigma_p**2)
    
    return log_lik + log_prior


def gibbs_restore(X_obs, sigma_x, sigma_p, iterations=50, burn_in=10, job_id=None):
    """
    COURS – Section 4+5 : Algorithme de Gibbs + Estimation Bayésienne
    
    Modèle :
      Observation  : x_i = θ_i + ε_i,   ε ~ N(0, σ²_x)
      A priori MRF : θ_i | voisins ~ N(μ_∂i, σ²_p)
    
    A posteriori conjugué (Gaussien-Gaussien) :
      σ²_post = 1 / (1/σ²_x + 1/σ²_p)
      μ_post  = σ²_post * (x_i/σ²_x + μ_voisins/σ²_p)
    
    Estimateur MMSE (Section 5) :
      E[θ|x] ≈ (1/T) Σ θ^(t)   [moyenne a posteriori]
    
    Estimateur MAP (Section 5) :
      θ_MAP = argmax p(θ|x)   [mode a posteriori]
    """
    shape    = X_obs.shape
    theta    = X_obs.copy()
    sum_t    = np.zeros_like(X_obs, dtype=np.float64)
    best_log_post = -np.inf
    best_theta_map = theta.copy()
    n_samples = 0

    var_post = 1.0 / (1.0 / sigma_x**2 + 1.0 / sigma_p**2)
    std_post = np.sqrt(var_post)

    mask_even, mask_odd = create_checkerboard_masks(shape)

    for i in range(iterations):
        for mask in [mask_even, mask_odd]:
            mu_vois  = get_neighbor_average(theta)
            mu_post  = var_post * (X_obs / sigma_x**2 + mu_vois / sigma_p**2)
            theta_new = mu_post + np.random.normal(0, std_post, shape)
            theta[mask] = theta_new[mask]

        if i >= burn_in:
            sum_t    += theta
            n_samples += 1
            
            # Évaluation log-posteriori exacte (cours §5 MAP)
            log_post = compute_log_posterior(theta, X_obs, sigma_x, sigma_p)
            if log_post > best_log_post:
                best_log_post = log_post
                best_theta_map = theta.copy()

        if job_id and job_id in jobs:
            jobs[job_id]['progress'] = int((i + 1) / iterations * 100)

    mmse = np.clip(sum_t / max(n_samples, 1), 0, 1)
    map_ = np.clip(best_theta_map,             0, 1)
    return mmse, map_


def compute_psnr(a, b):
    mse = np.mean((a.astype(np.float64) - b.astype(np.float64))**2)
    return float('inf') if mse == 0 else round(20 * np.log10(255.0 / np.sqrt(mse)), 2)


def arr_to_b64(arr):
    mode = 'RGB' if arr.ndim == 3 else 'L'
    img  = Image.fromarray(arr, mode)
    buf  = io.BytesIO()
    img.save(buf, format='PNG', optimize=True)
    return base64.b64encode(buf.getvalue()).decode('utf-8')


def process_channel(Y_ch, sigma_x, sigma_p, iterations, burn_in, job_id):
    """Process a single grayscale channel."""
    mmse, map_ = gibbs_restore(Y_ch, sigma_x, sigma_p, iterations, burn_in, job_id)
    return mmse, map_


def process_job(job_id, img_arr, sigma_x, sigma_p, iterations, burn_in,
                add_noise, noise_level, run_sensitivity):
    try:
        jobs[job_id].update({'status': 'running', 'progress': 0})

        # Normalize [0,1]  — notation cours : x = observation
        X_obs = img_arr.astype(np.float64) / 255.0

        # Section 2 : ajouter bruit gaussien synthétique
        if add_noise:
            X_obs = np.clip(X_obs + np.random.normal(0, noise_level, X_obs.shape), 0, 1)

        # Restauration canal par canal
        def restore_image(Y, sx, sp):
            if Y.ndim == 3:
                mmse_chs, map_chs = [], []
                for c in range(Y.shape[2]):
                    m, mp = process_channel(Y[:, :, c], sx, sp, iterations, burn_in, job_id)
                    mmse_chs.append(m); map_chs.append(mp)
                return np.stack(mmse_chs, 2), np.stack(map_chs, 2)
            return process_channel(Y, sx, sp, iterations, burn_in, job_id)

        mmse_img, map_img = restore_image(X_obs, sigma_x, sigma_p)

        noisy_u8   = (X_obs    * 255).astype(np.uint8)
        mmse_u8    = (mmse_img * 255).astype(np.uint8)
        map_u8     = (map_img  * 255).astype(np.uint8)
        clean_u8   = img_arr

        result = {
            'status'       : 'done',
            'progress'     : 100,
            'noisy_b64'    : arr_to_b64(noisy_u8),
            'mmse_b64'     : arr_to_b64(mmse_u8),
            'map_b64'      : arr_to_b64(map_u8),
            'psnr_mmse'    : compute_psnr(clean_u8, mmse_u8),
            'psnr_map'     : compute_psnr(clean_u8, map_u8),
        }

        # ── Section 6 : Étude de sensibilité ─────────────────────────
        if run_sensitivity:
            sens_sigmas = [0.03, 0.08, 0.15, 0.30]
            sens_results = []
            for sp in sens_sigmas:
                m, _ = restore_image(X_obs, sigma_x, sp)
                u8   = (m * 255).astype(np.uint8)
                sens_results.append({
                    'sigma_p': sp,
                    'b64'    : arr_to_b64(u8),
                    'psnr'   : compute_psnr(clean_u8, u8)
                })
            result['sensitivity'] = sens_results

        jobs[job_id].update(result)

    except Exception as e:
        jobs[job_id].update({'status': 'error', 'error': str(e)})


# ─────────────────────────────────────────────────────────────────
#   ROUTES
# ─────────────────────────────────────────────────────────────────

@app.route('/')
def index():
    return render_template('index.html')


@app.route('/restore', methods=['POST'])
def restore():
    if 'image' not in request.files:
        return jsonify({'error': 'Aucune image fournie'}), 400

    file = request.files['image']
    if not file or file.filename == '':
        return jsonify({'error': 'Fichier vide'}), 400

    try:
        sigma_x         = float(request.form.get('sigma_n',         0.20))
        sigma_p         = float(request.form.get('sigma_p',         0.10))
        iterations      = int(request.form.get('iterations',        50))
        burn_in         = int(request.form.get('burn_in',           10))
        add_noise       = request.form.get('add_noise', 'false') == 'true'
        noise_level     = float(request.form.get('noise_level',     0.15))
        run_sensitivity = request.form.get('sensitivity', 'false') == 'true'
    except ValueError:
        return jsonify({'error': 'Paramètres invalides'}), 400

    if burn_in >= iterations:
        return jsonify({'error': 'burn_in doit être < iterations'}), 400
    if not (0 < sigma_x <= 1) or not (0 < sigma_p <= 1):
        return jsonify({'error': 'sigma_x et sigma_p doivent être dans ]0, 1]'}), 400

    try:
        img = Image.open(file.stream).convert('RGB')
        max_dim = 256
        if max(img.size) > max_dim:
            img.thumbnail((max_dim, max_dim), Image.LANCZOS)
        img_arr = np.array(img)
    except Exception as e:
        return jsonify({'error': f'Image invalide : {e}'}), 400

    job_id = str(uuid.uuid4())
    jobs[job_id] = {'status': 'queued', 'progress': 0}

    threading.Thread(
        target=process_job,
        args=(job_id, img_arr, sigma_x, sigma_p, iterations, burn_in,
              add_noise, noise_level, run_sensitivity),
        daemon=True
    ).start()

    return jsonify({'job_id': job_id})


@app.route('/status/<job_id>')
def status(job_id):
    if job_id not in jobs:
        return jsonify({'error': 'Job introuvable'}), 404
    job = jobs[job_id]
    resp = {'status': job['status'], 'progress': job.get('progress', 0)}

    if job['status'] == 'done':
        resp.update({
            'noisy_b64'  : job.get('noisy_b64', ''),
            'mmse_b64'   : job.get('mmse_b64',  ''),
            'map_b64'    : job.get('map_b64',   ''),
            'psnr_mmse'  : job.get('psnr_mmse', 0),
            'psnr_map'   : job.get('psnr_map',  0),
            'sensitivity': job.get('sensitivity', []),
        })
        jobs.pop(job_id, None)
    elif job['status'] == 'error':
        resp['error'] = job.get('error', 'Erreur inconnue')
        jobs.pop(job_id, None)

    return jsonify(resp)


if __name__ == '__main__':
    app.run(debug=True, port=5000, threaded=True)