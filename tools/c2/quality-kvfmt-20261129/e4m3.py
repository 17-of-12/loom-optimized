"""Exact e4m3 fn rounding (4-bit exponent bias 7, 3-bit mantissa, no inf, max 448)."""
import numpy as np

EXP_BIAS = 7; MANT = 3; EMAX = 8; MAXVAL = 448.0

def to_e4m3(x):
    x = np.atleast_1d(np.asarray(x, dtype=np.float64))
    sign = np.signbit(x)
    a = np.abs(x)
    out = np.zeros_like(a)
    tiny = a < 2.0 ** (-9)                       # subnormal threshold 2^-6 * 2^-3
    out[tiny] = np.round(a[tiny] / 2.0 ** -9) * 2.0 ** -9   # subnormals: 1/8 step at 2^-6
    nz = ~tiny
    an = a[nz]
    e = np.floor(np.log2(np.maximum(an, 1e-300)))
    e = np.clip(e, 1 - EXP_BIAS, 8.0)   # e4m3 max exponent is 2^8 (values to 448)
    # round mantissa (round-half-even on the 3-bit grid)
    scale = 2.0 ** (e - MANT)
    m = np.round(an / scale) * scale
    # rounding may carry into the next exponent
    carry = m >= 2.0 ** (e + 1)
    m = np.where(carry, 2.0 ** (e + 1), m)
    out[nz] = m
    out = np.clip(out, 0.0, MAXVAL)
    out[sign] *= -1
    return out if out.size > 1 else out[0]

def hadamard(n, rng=None):
    """Normalised signed Hadamard: D·H/sqrt(n), rows orthonormal."""
    H = np.array([[1.0]])
    while H.shape[0] < n:
        H = np.block([[H, H], [H, -H]])
    H = H / np.sqrt(n)
    return H

def signed_hadamard(n, seed=0):
    H = hadamard(n)
    rng = np.random.default_rng(seed)
    d = rng.choice([-1.0, 1.0], size=n)
    return d[:, None] * H
