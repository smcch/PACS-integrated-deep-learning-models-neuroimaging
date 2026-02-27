# =============================================================================
# MIT License
# Copyright (c) 2025 Santiago Cepeda
# Specialized Group in Biomedical Imaging and Computational Analysis (GEIBAC)
# =============================================================================
#
# dicom_utils/send_to_pacs.py
# ---------------------------
# Sends a processed DICOM series back to the PACS via C-STORE, then moves
# the source directory to a timestamped backup folder.
#
# Expected output directory layout
# ---------------------------------
# For MR (RH-GlioSeg):
#   MR_OUTPUT_FINAL_DIR/<subject_id>/0/DICOM_SERIE_FUSIONADA_FINAL/*.dcm
#
# For CT (CEREBLEED):
#   CT_OUTPUT_FINAL_DIR/<subject_id>/DICOM_SERIE_FUSIONADA_FINAL/*.dcm
#
# Adapt the MODEL_PATH_MAP dictionary if your fusion scripts produce a
# different folder layout.
# =============================================================================

import os
import shutil
import datetime
from pathlib import Path

import pydicom
from pynetdicom import AE
from pynetdicom._globals import DEFAULT_TRANSFER_SYNTAXES
from pynetdicom.sop_class import CTImageStorage, MRImageStorage, SecondaryCaptureImageStorage

from config import (
    PACS_IP, PACS_PORT, PACS_AET,
    MY_AET,
    MR_OUTPUT_FINAL_DIR, CT_OUTPUT_FINAL_DIR,
)

# ---------------------------------------------------------------------------
# Map each model's output root to a short label used for backup naming
# ---------------------------------------------------------------------------
MODEL_PATH_MAP: dict[str, str] = {
    MR_OUTPUT_FINAL_DIR: "rhglioseg",
    CT_OUTPUT_FINAL_DIR: "cerebleed",
}

# Sub-folder (relative to <output_root>/<subject_id>/) that contains the
# final fused DICOM files.  Adjust if your fusion script uses a different name.
_FUSED_SERIES_SUBDIR_MR = os.path.join("0", "DICOM_SERIE_FUSIONADA_FINAL")
_FUSED_SERIES_SUBDIR_CT = "DICOM_SERIE_FUSIONADA_FINAL"


def send_dicom_series(base_output_dir: str | None = None) -> None:
    """
    Send the final fused DICOM series to the PACS, then back up the source.

    Parameters
    ----------
    base_output_dir : str or None
        Root directory that was passed by the calling pipeline
        (MR_OUTPUT_FINAL_DIR or CT_OUTPUT_FINAL_DIR).
        When None, the function auto-detects the first non-empty known output
        directory.
    """
    # -----------------------------------------------------------------------
    # 1. Resolve the output root and identify the model
    # -----------------------------------------------------------------------
    resolved_dir: Path
    model_label: str | None = None

    if base_output_dir is None:
        # Auto-detect: use the first non-empty known output directory
        for path_str, label in MODEL_PATH_MAP.items():
            candidate = Path(path_str).resolve()
            if candidate.exists() and any(candidate.iterdir()):
                resolved_dir = candidate
                model_label  = label
                break
        if model_label is None:
            print("[PACS-SEND] ERROR — no processed subjects found in any output directory.")
            return
    else:
        resolved_dir = Path(base_output_dir).resolve()
        for path_str, label in MODEL_PATH_MAP.items():
            if str(resolved_dir).startswith(str(Path(path_str).resolve())):
                model_label = label
                break
        if model_label is None:
            print(f"[PACS-SEND] ERROR — '{base_output_dir}' does not match any known model output path.")
            return

    # -----------------------------------------------------------------------
    # 2. Find the subject ID (first sub-directory in the output root)
    # -----------------------------------------------------------------------
    subjects = [d for d in os.listdir(resolved_dir)
                if (resolved_dir / d).is_dir()]
    if not subjects:
        print(f"[PACS-SEND] ERROR — no subject folders found in {resolved_dir}")
        return
    subject_id = subjects[0]

    # -----------------------------------------------------------------------
    # 3. Locate the fused DICOM series directory
    # -----------------------------------------------------------------------
    if model_label == "rhglioseg":
        serie_dir = resolved_dir / subject_id / _FUSED_SERIES_SUBDIR_MR
    elif model_label == "cerebleed":
        serie_dir = resolved_dir / subject_id / _FUSED_SERIES_SUBDIR_CT
    else:
        print(f"[PACS-SEND] ERROR — unknown model label: {model_label}")
        return

    if not serie_dir.exists():
        print(f"[PACS-SEND] ERROR — fused DICOM series not found at: {serie_dir}")
        return

    # -----------------------------------------------------------------------
    # 4. Scan the directory to collect all SOP Class UIDs (for context setup)
    # -----------------------------------------------------------------------
    sop_classes: set[str] = set()
    for fname in sorted(os.listdir(serie_dir)):
        if fname.lower().endswith(".dcm"):
            try:
                ds = pydicom.dcmread(str(serie_dir / fname), stop_before_pixels=True)
                sop_classes.add(ds.SOPClassUID)
            except Exception as exc:
                print(f"[PACS-SEND] WARNING — could not read {fname}: {exc}")

    # -----------------------------------------------------------------------
    # 5. Establish DICOM association and send all files via C-STORE
    # -----------------------------------------------------------------------
    ae = AE(ae_title=MY_AET)
    ae.add_requested_context(CTImageStorage,               DEFAULT_TRANSFER_SYNTAXES)
    ae.add_requested_context(MRImageStorage,               DEFAULT_TRANSFER_SYNTAXES)
    ae.add_requested_context(SecondaryCaptureImageStorage, DEFAULT_TRANSFER_SYNTAXES)
    for sop_uid in sop_classes:
        ae.add_requested_context(sop_uid, DEFAULT_TRANSFER_SYNTAXES)

    assoc = ae.associate(PACS_IP, PACS_PORT, ae_title=PACS_AET)
    if not assoc.is_established:
        print(f"[PACS-SEND] ERROR — could not connect to PACS at {PACS_IP}:{PACS_PORT}")
        return

    print(f"[PACS-SEND] Connected to PACS ({PACS_AET}). Sending series from: {serie_dir}")
    for fname in sorted(os.listdir(serie_dir)):
        if not fname.lower().endswith(".dcm"):
            continue
        filepath = serie_dir / fname
        try:
            ds     = pydicom.dcmread(str(filepath))
            status = assoc.send_c_store(ds)
            if status and status.Status == 0x0000:
                print(f"[PACS-SEND] Sent: {fname}")
            else:
                code = f"0x{status.Status:04x}" if status else "N/A"
                print(f"[PACS-SEND] FAILED to send {fname} (status: {code})")
        except Exception as exc:
            print(f"[PACS-SEND] ERROR sending {fname}: {exc}")

    assoc.release()
    print("[PACS-SEND] All files sent.")

    # -----------------------------------------------------------------------
    # 6. Move the processed subject folder to a timestamped backup location
    # -----------------------------------------------------------------------
    timestamp   = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_root = resolved_dir.parent / f"backup_{model_label}"
    os.makedirs(backup_root, exist_ok=True)

    source_path = resolved_dir / subject_id
    backup_path = backup_root / f"{subject_id}_{timestamp}"

    try:
        shutil.move(str(source_path), str(backup_path))
        print(f"[PACS-SEND] Subject folder moved to backup: {backup_path}")
    except Exception as exc:
        print(f"[PACS-SEND] WARNING — could not move to backup: {exc}")


# ---------------------------------------------------------------------------
# Manual / debugging entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    send_dicom_series()
