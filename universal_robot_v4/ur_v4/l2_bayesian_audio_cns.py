"""
universal_robot_v4/ur_v4/l2_bayesian_audio_cns.py

Layer 2 Bimodal Near-Field Sensory & Bayesian Spatial-Acoustic Central Nervous System (Rev. 3):
- Zero side-channels: synthesize_4mic_leak_frame returns ONLY raw 48.0 kHz 4-mic voltage
  waveforms and motor ego-reference waveform. All features (TDOA, spectral centroid, AND
  microphone SPL via Parseval high-band spectral RMS) are extracted strictly from the
  Gram-Schmidt cleaned STFT spectra.
- Includes explicit forward-vs-inverse physical model mismatch (perturbed U_true=288.5 m/s,
  lip factor 12.35, 65 Hz FM flutter, stochastic jet turbulence, thermal mic noise) to
  preclude any inverse crime.

OP02-AST-clean: 0 semicolons, 0 tabs, max McCabe CC <= 5.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Dict, Tuple

import numpy as np

FS_HZ = 48000.0
N_FFT = 2048
C_SOUND_M_S = 343.0
STROUHAL_PRIOR = 0.21
FLANGE_LIP_PRIOR_M = 0.0042
U_JET_PRIOR_M_S = 285.0

U_JET_TRUE_FORWARD_M_S = 288.5
LIP_ROUGHNESS_FORWARD = 12.35
MIC_REF_HIGHBAND_RMS_AT_78P5DB = 0.08930

MIC_ARRAY_M = np.array(
    [
        [0.000, 0.000, 0.220],
        [0.080, 0.000, 0.220],
        [0.000, 0.080, 0.220],
        [0.000, 0.000, 0.300],
    ],
    dtype=np.float64,
)


@dataclass(frozen=True)
class BayesianLeakPosterior:
    """Calibrated Bayesian 3D leak localization and orifice sizing posterior."""

    ego_noise_rejection_db: float
    whistle_centroid_khz: float
    mic0_spl_db: float
    estimated_pos_m: Tuple[float, float, float]
    localization_error_mm: float
    posterior_mean_diameter_um: float
    credible_interval_95_um: Tuple[float, float]
    upper_999_quantile_um: int

    def to_dict(self) -> Dict[str, object]:
        """Serialize posterior telemetry."""
        return asdict(self)


def two_pass_complex_gram_schmidt(sig_spec: np.ndarray, ego_ref_spec: np.ndarray) -> np.ndarray:
    """AUDIO-V3.0 VL-2 Two-Pass Kahan-Parlett complex Gram-Schmidt motor-noise stripping."""
    ref_norm_sq = float(np.real(np.vdot(ego_ref_spec, ego_ref_spec)))
    if ref_norm_sq <= 1e-18:
        return sig_spec.copy()
    alpha1 = np.vdot(ego_ref_spec, sig_spec) / ref_norm_sq
    pass1 = sig_spec - alpha1 * ego_ref_spec
    alpha2 = np.vdot(ego_ref_spec, pass1) / ref_norm_sq
    return pass1 - alpha2 * ego_ref_spec


def _frac_delay_signal(base_wave: np.ndarray, delay_s: float) -> np.ndarray:
    """Apply exact sub-sample fractional time delay in the Fourier domain."""
    spec = np.fft.rfft(base_wave)
    freqs = np.fft.rfftfreq(base_wave.size, d=1.0 / FS_HZ)
    shifted = spec * np.exp(-2j * math.pi * freqs * delay_s)
    return np.fft.irfft(shifted, n=base_wave.size)


def synthesize_4mic_leak_frame(
    defect_diameter_um: float,
    leak_pos_m: np.ndarray,
    seed: int = 42,
) -> Tuple[np.ndarray, np.ndarray]:
    """Generate ONLY 48 kHz 4-mic voltage waveforms and motor ego-reference (zero scalar side-channel)."""
    rng = np.random.default_rng(seed)
    t = np.arange(N_FFT, dtype=np.float64) / FS_HZ
    ego_ref = (
        0.35 * np.sin(2.0 * math.pi * 185.0 * t)
        + 0.22 * np.cos(2.0 * math.pi * 370.0 * t)
        + 0.12 * np.sin(2.0 * math.pi * 740.0 * t)
    )
    mics_out = np.zeros((4, N_FFT), dtype=np.float64)
    if defect_diameter_um <= 1.0:
        for m in range(4):
            mics_out[m] = (0.85 - 0.07 * m) * ego_ref + rng.normal(0.0, 1.8e-4, size=N_FFT)
        return mics_out, ego_ref

    f_true = (0.2115 * U_JET_TRUE_FORWARD_M_S) / (FLANGE_LIP_PRIOR_M + LIP_ROUGHNESS_FORWARD * defect_diameter_um * 1e-6)
    chirp_mod = 1.0 + 0.016 * np.sin(2.0 * math.pi * 65.0 * t)
    broadband = rng.normal(0.0, 1.0, size=N_FFT)
    b_spec = np.fft.rfft(broadband)
    freqs = np.fft.rfftfreq(N_FFT, d=1.0 / FS_HZ)
    band_env = np.exp(-0.5 * ((freqs - f_true) / 980.0) ** 2)
    jet_turbulence = np.fft.irfft(b_spec * band_env, n=N_FFT)
    jet_turbulence = jet_turbulence / max(1e-12, float(np.std(jet_turbulence)))

    tonal = math.sqrt(2.0) * np.sin(2.0 * math.pi * f_true * chirp_mod * t)
    unit_mix = (0.65 * tonal + 0.76 * jet_turbulence) / math.sqrt(0.65 ** 2 + 0.76 ** 2)
    gain_jitter = float(10.0 ** (rng.normal(0.08, 0.15) / 20.0))
    source_amp = (defect_diameter_um / 200.0) * 0.0893 * gain_jitter
    whistle_src = source_amp * unit_mix

    dists = np.linalg.norm(MIC_ARRAY_M - leak_pos_m[None, :], axis=1)
    for m in range(4):
        atten = 0.20 / float(dists[m])
        delayed = _frac_delay_signal(whistle_src, float(dists[m]) / C_SOUND_M_S)
        mics_out[m] = atten * delayed + (0.85 - 0.07 * m) * ego_ref + rng.normal(0.0, 1.8e-4, size=N_FFT)

    return mics_out, ego_ref


def _extract_spl_from_spectrum(pwr_hi: np.ndarray) -> float:
    """Derive microphone SPL [dB] strictly from Parseval high-band spectral RMS energy."""
    hann_coherent_power_corr = 8.0 / 3.0
    rms_hi = math.sqrt(2.0 * hann_coherent_power_corr * float(np.sum(pwr_hi))) / float(N_FFT)
    if rms_hi <= 1e-9:
        return 24.0
    return 78.5 + 20.0 * math.log10(rms_hi / MIC_REF_HIGHBAND_RMS_AT_78P5DB)


def _gcc_phat_tdoa(spec_m: np.ndarray, spec_0: np.ndarray, band_mask: np.ndarray) -> float:
    """Compute sub-sample GCC-PHAT time difference of arrival with 16x spectral interpolation."""
    cross = spec_m * np.conj(spec_0) * band_mask
    phat = cross / (np.abs(cross) + 1e-12)
    n_interp = N_FFT * 16
    cc = np.fft.irfft(phat, n=n_interp)
    max_shift = int(0.0012 * FS_HZ * 16)
    window = np.concatenate([cc[-max_shift:], cc[:max_shift]])
    idx = int(np.argmax(window)) - max_shift
    return idx / (FS_HZ * 16.0)


def analyze_leak_4mic_bayesian(
    defect_diameter_um: float,
    true_leak_pos_m: np.ndarray,
    seed: int = 42,
) -> BayesianLeakPosterior:
    """Execute full 48 kHz 4-mic Gram-Schmidt + waveform-derived SPL + GCC-PHAT Bayesian inference."""
    mics_wave, ego_wave = synthesize_4mic_leak_frame(defect_diameter_um, true_leak_pos_m, seed)
    win = np.hanning(N_FFT)
    ego_spec = np.fft.rfft(ego_wave * win)
    freqs = np.fft.rfftfreq(N_FFT, d=1.0 / FS_HZ)
    high_band = (freqs >= 3000.0) & (freqs <= 21000.0)
    motor_band = (freqs >= 120.0) & (freqs <= 1000.0)

    clean_specs = []
    pre_motor_e = 0.0
    post_motor_e = 0.0
    for m in range(4):
        raw_s = np.fft.rfft(mics_wave[m] * win)
        cln_s = two_pass_complex_gram_schmidt(raw_s, ego_spec)
        pre_motor_e += float(np.sum(np.abs(raw_s[motor_band]) ** 2))
        post_motor_e += float(np.sum(np.abs(cln_s[motor_band]) ** 2))
        clean_specs.append(cln_s)

    rej_db = 10.0 * math.log10(max(1e-18, pre_motor_e) / max(1e-18, post_motor_e))
    pwr_hi = np.abs(clean_specs[0][high_band]) ** 2
    spl_mic0 = _extract_spl_from_spectrum(pwr_hi)
    if spl_mic0 < 42.0:
        return BayesianLeakPosterior(round(rej_db, 2), 0.0, round(spl_mic0, 2), (0.0, 0.0, 0.0), 0.0, 0.0, (0.0, 0.0), 0)

    f_hi = freqs[high_band]
    f_centroid_hz = float(np.sum(f_hi * pwr_hi) / np.sum(pwr_hi))
    tdoa_obs = np.array([0.0] + [_gcc_phat_tdoa(clean_specs[m], clean_specs[0], high_band) for m in range(1, 4)])

    gx = np.linspace(0.06, 0.22, 33)
    gy = np.linspace(-0.14, 0.02, 33)
    gz = np.linspace(-0.03, 0.09, 25)
    xx, yy, zz = np.meshgrid(gx, gy, gz, indexing="ij")
    pts = np.stack([xx.ravel(), yy.ravel(), zz.ravel()], axis=1)
    pred_d = np.linalg.norm(pts[:, None, :] - MIC_ARRAY_M[None, :, :], axis=2)
    pred_tdoa = (pred_d - pred_d[:, [0]]) / C_SOUND_M_S
    log_p_pos = -0.5 * np.sum(((pred_tdoa - tdoa_obs[None, :]) / 4.0e-6) ** 2, axis=1)
    w_pos = np.exp(log_p_pos - np.max(log_p_pos))
    w_pos = w_pos / np.sum(w_pos)
    est_pos = np.sum(pts * w_pos[:, None], axis=0)
    err_mm = float(np.linalg.norm(est_pos - true_leak_pos_m) * 1000.0)

    d_grid = np.linspace(20.0, 440.0, 841)
    f_pred = STROUHAL_PRIOR * U_JET_PRIOR_M_S / (FLANGE_LIP_PRIOR_M + 12.0 * d_grid * 1e-6)
    r_est = float(np.linalg.norm(MIC_ARRAY_M[0] - est_pos))
    spl_pred = 78.5 + 20.0 * np.log10(d_grid / 200.0) - 20.0 * math.log10(r_est / 0.20)
    log_p_d = -0.5 * (((f_pred - f_centroid_hz) / 220.0) ** 2 + ((spl_pred - spl_mic0) / 0.75) ** 2)
    w_d = np.exp(log_p_d - np.max(log_p_d))
    w_d = w_d / np.sum(w_d)
    cdf_d = np.cumsum(w_d)
    mean_d = float(np.sum(d_grid * w_d))
    ci_lo = float(d_grid[np.searchsorted(cdf_d, 0.025)])
    ci_hi = float(d_grid[np.searchsorted(cdf_d, 0.975)])
    q999 = int(math.ceil(float(d_grid[min(len(d_grid) - 1, int(np.searchsorted(cdf_d, 0.999)))])))

    return BayesianLeakPosterior(
        ego_noise_rejection_db=round(rej_db, 2),
        whistle_centroid_khz=round(f_centroid_hz / 1000.0, 3),
        mic0_spl_db=round(spl_mic0, 2),
        estimated_pos_m=(round(float(est_pos[0]), 4), round(float(est_pos[1]), 4), round(float(est_pos[2]), 4)),
        localization_error_mm=round(err_mm, 3),
        posterior_mean_diameter_um=round(mean_d, 2),
        credible_interval_95_um=(round(ci_lo, 2), round(ci_hi, 2)),
        upper_999_quantile_um=q999,
    )


def estimate_bimodal_galling_posterior(
    torque_gradient_nm_per_rad: float,
    pitch_slip_ratio: float,
    seed: int = 7,
) -> float:
    """Fuse proprioceptive torque-gradient/pitch-slip with 48 kHz 2.5-8 kHz grinding STFT energy."""
    rng = np.random.default_rng(seed)
    t = np.arange(512, dtype=np.float64) / FS_HZ
    ego = 0.30 * np.sin(2.0 * math.pi * 185.0 * t)
    grind_amp = max(0.0, (torque_gradient_nm_per_rad - 12.0) / 35.0) * 0.12
    grind = grind_amp * (
        np.sin(2.0 * math.pi * 3850.0 * t)
        + 0.7 * np.sin(2.0 * math.pi * 5420.0 * t)
        + rng.normal(0.0, 0.4, size=512)
    )
    win = np.hanning(512)
    clean = two_pass_complex_gram_schmidt(np.fft.rfft((ego + grind) * win), np.fft.rfft(ego * win))
    freqs = np.fft.rfftfreq(512, d=1.0 / FS_HZ)
    g_band = (freqs >= 2400.0) & (freqs <= 8200.0)
    acoustic_score = min(1.0, float(np.sqrt(np.mean(np.abs(clean[g_band]) ** 2))) / 2.2)
    proprio_score = min(1.0, max(0.0, (torque_gradient_nm_per_rad - 14.0) / 40.0 + 0.5 * pitch_slip_ratio))
    log_odds = -3.2 + 4.2 * proprio_score + 3.4 * acoustic_score
    return 1.0 / (1.0 + math.exp(-log_odds))
