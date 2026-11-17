"""
Bilinear 8×{15|24} Drug MoA ranker — loads crispro_8d_bilinear_decoder_v1.json or v2,
receives Evo2 8D patient vector + Drug MoA weights (sparse dict).
Per `.cursor/ayesha/debrief/UNIFIED_RANKER_8D_CONTRACT.md`.

Contract: library `sci-oncology-arbiter` (src/oncology_arbiter/arbiter/ml_8d_trial_decoder.py).
Do not reimplement 8D bilinear logic here.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import numpy as np

SIGNED_AXES_8D: tuple[str, ...] = (
    "DDR",
    "MAPK",
    "VEGF",
    "HER2",
    "IO",
    "Efflux",
    "Evasion",
    "E2F",
)

MOA_CLASSES_15: tuple[str, ...] = (
    "PARP",
    "ATR",
    "WEE1",
    "MEK",
    "BRAF",
    "RTK",
    "VEGF",
    "HER2",
    "IO",
    "Topo1",
    "Topo2",
    "Alkylating",
    "Anthracycline",
    "Platinum",
    "BCLxL_Dasatinib_Senolytic",
)

SUPPORTED_MOA_WIDTHS: tuple[int, ...] = (15, 24)

# Ordered list of keys that may hold the MoA class names in decoder JSON
_MOA_CLASS_LIST_KEYS: tuple[str, ...] = (
    "moa_classes_24",
    "moa_classes",
    "moa_classes_15",
    "moa_classes_15d",
)


def contract_path() -> Path:
  return Path(__file__).resolve().parent / "models" / "crispro_8d_bilinear_decoder_v1.json"


def contract_path_v2() -> Path:
  return Path(__file__).resolve().parent / "models" / "crispro_8d_bilinear_decoder_v2.json"


def resolve_moa_class_list(data: Dict[str, Any]) -> List[str]:
  """Return MoA class names from contract JSON (15 or 24 columns)."""
  explicit_width = data.get("moa_width")
  for key in _MOA_CLASS_LIST_KEYS:
    val = data.get(key)
    if not isinstance(val, list) or not val:
      continue
    classes = [str(x) for x in val]
    if len(classes) not in SUPPORTED_MOA_WIDTHS:
      continue
    if isinstance(explicit_width, int) and explicit_width != len(classes):
      raise ValueError(f"{key} length {len(classes)} != moa_width {explicit_width}")
    return classes
  raise ValueError(
    f"contract missing a MoA class list ({'/'.join(_MOA_CLASS_LIST_KEYS)}) with width in {SUPPORTED_MOA_WIDTHS}"
  )


def resolve_moa_width(data: Dict[str, Any]) -> int:
  w = data.get("moa_width")
  if isinstance(w, int) and w in SUPPORTED_MOA_WIDTHS:
    return w
  return len(resolve_moa_class_list(data))


def resolve_w_moa_matrix(data: Dict[str, Any]) -> np.ndarray:
  """Return W_MoA as (8, N) float array; N resolved via resolve_moa_width."""
  width = data.get("_resolved_moa_width")
  if width is None:
    width = resolve_moa_width(data)
  matrix = data.get("W_MoA_matrix") or data.get("W_MoA_matrix_8x15")
  if matrix is None:
    matrix = data.get("W_MoA_matrix_8x24")
  if matrix is None:
    raise ValueError("contract missing W_MoA_matrix (or W_MoA_matrix_8x15 / _8x24)")
  w = np.asarray(matrix, dtype=float)
  if w.shape != (8, int(width)):
    raise ValueError(f"W_MoA_matrix shape {w.shape} is not (8, {width})")
  return w


def load_bilinear_contract(path: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
  """Load decoder JSON and validate 8 signed axes + (8 × N) matrix, N ∈ {15, 24}."""
  contract_file = Path(path) if path is not None else contract_path()
  if not contract_file.is_file():
    raise FileNotFoundError(f"bilinear contract not found: {contract_file}")
  import json

  with open(contract_file, encoding="utf-8") as f:
    data = json.load(f)

  axes = data.get("signed_axes_8d") or data.get("latent_axes_8d")
  if not isinstance(axes, list) or len(axes) != 8:
    raise ValueError("contract missing signed_axes_8d (or latent_axes_8d) with length 8")

  classes = resolve_moa_class_list(data)
  width = len(classes)

  # v2: prefix must match embedded moa_classes_15 when both are present
  if width == 24:
    legacy_15 = data.get("moa_classes_15")
    if isinstance(legacy_15, list) and len(legacy_15) == 15:
      if classes[:15] != [str(x) for x in legacy_15]:
        raise ValueError(
          "v2 contract moa class list must retain moa_classes_15 as prefix (cols 0–14)"
        )

  w = resolve_w_moa_matrix({**data, "_resolved_moa_width": width})

  data = dict(data)
  data["_resolved_moa_classes"] = classes
  data["_resolved_moa_width"] = width
  data["_contract_path"] = str(contract_file)
  data["_W_MoA_np"] = w
  return data


def load_bilinear_contract_prefer_v2(
  *,
  strict_v2: bool = False,
) -> Dict[str, Any]:
  """Load v2 (8×24) when present on disk, else frozen v1 (8×15). Does not refit W_MoA."""
  v2_path = contract_path_v2()
  if v2_path.is_file():
    return load_bilinear_contract(v2_path)
  if strict_v2:
    raise FileNotFoundError(f"bilinear v2 contract absent: {v2_path}")
  return load_bilinear_contract(contract_path())


def _patient_vector(
  patient_8d: Dict[str, float],
  axes: List[str],
) -> np.ndarray:
  vec = np.zeros(len(axes), dtype=float)
  for i, ax in enumerate(axes):
    val = patient_8d.get(ax)
    if val is not None:
      vec[i] = float(val)
  return vec


def _validate_patient_vector(patient_8d: Dict[str, float]) -> np.ndarray:
  return _patient_vector(patient_8d, list(SIGNED_AXES_8D))


def _moa_vec(moa_classes: List[str], moa_weights: Dict[str, float]) -> np.ndarray:
  n = len(moa_classes)
  vec = np.zeros(n, dtype=float)
  idx_map = {name: i for i, name in enumerate(moa_classes)}
  for k, v in moa_weights.items():
    if k in idx_map:
      vec[idx_map[k]] = float(v)
  return vec


def _matmul_w_moa(w_moa: np.ndarray, moa: np.ndarray) -> np.ndarray:
  return np.matmul(w_moa, moa)


def score_bilinear_ml_loto(
  patient_8d: Dict[str, float],
  moa_weights: Dict[str, float],
  *,
  contract: Optional[Dict[str, Any]] = None,
  contract_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
  """
  Bilinear ranker: raw = patient_8d @ (W_MoA @ moa_vec).
  Returns raw score, rank score (sigmoid), components, and provenance.
  """
  data = contract or load_bilinear_contract(contract_path)

  classes = data.get("_resolved_moa_classes") or resolve_moa_class_list(data)
  moa_width = int(data.get("_resolved_moa_width") or len(classes))

  w_moa = data.get("_W_MoA_np")
  if w_moa is None:
    matrix = (
      data.get("W_MoA_matrix")
      or data.get("W_MoA_matrix_8x15")
      or data.get("W_MoA_matrix_8x24")
    )
    w_moa = np.asarray(matrix, dtype=float)

  axes_raw = data.get("signed_axes_8d") or data.get("latent_axes_8d")
  axes = [str(a) for a in axes_raw] if isinstance(axes_raw, list) else list(SIGNED_AXES_8D)

  unknown = [str(k) for k in moa_weights.keys() if k not in classes]
  if unknown:
    raise ValueError(
      f"unknown MoA class keys not in decoder roster ({moa_width} columns): {unknown}"
    )

  patient = _patient_vector(patient_8d, axes)
  moa = _moa_vec(classes, moa_weights)
  contrib = _matmul_w_moa(w_moa, moa)
  raw = float(np.dot(patient, contrib))

  rank_score = 1.0 / (1.0 + np.exp(-raw))

  weights_path = data.get("_contract_path") or str(
    Path(__file__).resolve().parent / "models" / "crispro_8d_bilinear_decoder_v1.json"
  )
  if contract_path is not None:
    weights_path = str(contract_path)
  elif contract is not None and contract.get("_contract_path"):
    weights_path = str(contract["_contract_path"])

  model_version = data.get("model_version") or (
    "crispro_8d_bilinear_decoder_v2" if moa_width == 24 else "crispro_8d_bilinear_decoder_v1"
  )

  return {
    "score_raw": raw,
    "rank_score": float(rank_score),
    "score_v3_bilinear_8d_raw": raw,
    "patient_8d_contribution": contrib.tolist(),
    "moa_width": moa_width,
    "moa_classes_active": classes,
    "scoring_provenance": {
      "method": "bilinear_8xm_moa_weights",
      "contract_anchor": ".cursor/ayesha/debrief/UNIFIED_RANKER_8D_CONTRACT.md",
      "weights_source": weights_path,
      "model_version": model_version,
      "signed_axes_8d": list(SIGNED_AXES_8D),
      "moa_width": moa_width,
    },
  }


__all__ = [
  "SIGNED_AXES_8D",
  "MOA_CLASSES_15",
  "SUPPORTED_MOA_WIDTHS",
  "contract_path",
  "contract_path_v2",
  "resolve_moa_class_list",
  "resolve_moa_width",
  "resolve_w_moa_matrix",
  "load_bilinear_contract",
  "load_bilinear_contract_prefer_v2",
  "score_bilinear_ml_loto",
]