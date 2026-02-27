# =============================================================================
# MIT License
# Copyright (c) 2025 Santiago Cepeda
# Specialized Group in Biomedical Imaging and Computational Analysis (GEIBAC)
# =============================================================================
#
# dicom_utils/retrieve_series.py
# ------------------------------
# MR pipeline: retrieves DICOM series from the PACS via C-MOVE, stores them
# locally, runs the RH-GlioSeg segmentation and DICOM overlay fusion scripts,
# sends the result back to the PACS, and cleans up temporary files.
#
# Series classification
# ---------------------
# Received series are automatically sorted into sub-folders (flair, t2, t1,
# t1ce, dwi, otros) based on exact name matching first, then keyword search.
# Adapt EXACT_SERIES_MAP and PARTIAL_KEYWORDS to your scanner protocol names.
# =============================================================================

import os
import time
import shutil
import subprocess

from pydicom.dataset import Dataset
from pynetdicom import AE, evt
from pynetdicom._globals import DEFAULT_TRANSFER_SYNTAXES
from pynetdicom.presentation import AllStoragePresentationContexts

from config import (
    PACS_IP, PACS_PORT, PACS_AET,
    MY_AET, MY_IP, MY_PORT,
    OUTPUT_DIR_MR,
    MR_SEGMENTATION_SCRIPT, MR_SEGMENTATION_CWD,
    MR_FUSION_SCRIPT, MR_OUTPUT_FINAL_DIR,
    PYTHON_VENV_EXECUTABLE,
)
from dicom_utils.send_to_pacs import send_dicom_series

# Study Root - MOVE SOP Class
_MOVE_SOP_CLASS = "1.2.840.10008.5.1.4.1.2.1.2"

# Tracks patient IDs that have received files in this session
_received_patient_ids: set[str] = set()

# ---------------------------------------------------------------------------
# Series classification maps
# Adapt these tables to match your site's MR protocol naming conventions.
# ---------------------------------------------------------------------------
EXACT_SERIES_MAP: dict[str, list[str]] = {
    "flair": ["Ax T2 FLAIR", "3D SG FLAIR T2", "SAG 3D T2 FLAIR"],
    "t2":    ["Ax T2 FRFSE", "Ax T2", "AX T2 TSE"],
    "t1":    ["Ax T1 FSE", "T1W_TSE", "AX T1 TSE"],
    "t1ce":  ["Ax T1 3d NAV", "AX T1 3D +C", "SAG T1 3D +C"],
    "dwi":   ["DIFUSION 2000b", "DWI_EPI_SPIR_TRA", "AX DIFF"],
}

PARTIAL_KEYWORDS: dict[str, list[str]] = {
    "flair": ["flair"],
    "t2":    ["t2"],
    "t1":    ["t1"],
    "t1ce":  ["+c", "neuronavegador", "nav", "dixon"],
    "dwi":   ["dwi", "difusion", "epi", "2000b"],
}


def classify_series(description: str) -> str:
    """
    Map a SeriesDescription string to one of the canonical category folders.

    Priority: exact match → keyword match → "otros" (others).
    """
    desc_clean = description.strip().lower()

    # 1. Exact match (case-insensitive)
    for category, names in EXACT_SERIES_MAP.items():
        if desc_clean in [n.lower().strip() for n in names]:
            return category

    # 2. Partial keyword match
    for category, keywords in PARTIAL_KEYWORDS.items():
        for kw in keywords:
            if kw.lower() in desc_clean:
                return category

    return "otros"


# ---------------------------------------------------------------------------
# DICOM C-STORE handler
# ---------------------------------------------------------------------------
def handle_store(event) -> int:
    """
    EVT_C_STORE callback: saves each incoming DICOM file to the appropriate
    sub-folder based on its SeriesDescription.

    Folder layout:
        OUTPUT_DIR_MR/<PatientID>/0/<series_category>/<timestamp>.dcm
    """
    ds = event.dataset
    ds.file_meta = event.file_meta

    patient_id  = getattr(ds, "PatientID", "unknown")
    series_desc = getattr(ds, "SeriesDescription", "unknown").replace("/", "-")
    category    = classify_series(series_desc)

    target_dir = os.path.join(OUTPUT_DIR_MR, patient_id, "0", category)
    os.makedirs(target_dir, exist_ok=True)

    # Use a nanosecond timestamp as filename to avoid collisions
    filename = f"{time.time_ns()}.dcm"
    ds.save_as(os.path.join(target_dir, filename), write_like_original=False)

    _received_patient_ids.add(patient_id)
    print(f"[C-STORE] Saved → {target_dir}/{filename}")
    return 0x0000  # Success


# ---------------------------------------------------------------------------
# Inference + export pipeline
# ---------------------------------------------------------------------------
def run_segmentation_and_export() -> None:
    """
    After all DICOM files have been received:
      1. Run the MR segmentation script (RH-GlioSeg or equivalent).
      2. Run the DICOM overlay fusion script.
      3. Send the fused series back to the PACS.
      4. Clean up the temporary input folder.
    """
    input_path  = OUTPUT_DIR_MR
    output_path = MR_OUTPUT_FINAL_DIR
    os.makedirs(output_path, exist_ok=True)

    # --- Step 1: Segmentation ---
    seg_cmd = [
        PYTHON_VENV_EXECUTABLE,
        MR_SEGMENTATION_SCRIPT,
        "-i", input_path,
        "-o", output_path,
        "--separate_segmentation",      # adjust flags to your script's interface
    ]
    print(f"[Pipeline] Running MR segmentation: {' '.join(seg_cmd)}")
    try:
        subprocess.run(seg_cmd, cwd=MR_SEGMENTATION_CWD, check=True)
        print("[Pipeline] MR segmentation completed.")
    except subprocess.CalledProcessError as exc:
        print(f"[Pipeline] ERROR during MR segmentation: {exc}")
        return

    # --- Step 2: DICOM overlay fusion ---
    fusion_cmd = [PYTHON_VENV_EXECUTABLE, MR_FUSION_SCRIPT]
    print(f"[Pipeline] Running DICOM fusion: {' '.join(fusion_cmd)}")
    try:
        subprocess.run(fusion_cmd, check=True)
        print("[Pipeline] DICOM fusion completed.")
    except subprocess.CalledProcessError as exc:
        print(f"[Pipeline] ERROR during DICOM fusion: {exc}")
        return

    # --- Step 3: Send results to PACS ---
    try:
        send_dicom_series(base_output_dir=MR_OUTPUT_FINAL_DIR)
        print("[Pipeline] Results sent to PACS successfully.")
    except Exception as exc:
        print(f"[Pipeline] ERROR sending to PACS: {exc}")

    # --- Step 4: Clean up temporary input directories ---
    for pid in _received_patient_ids:
        patient_dir = os.path.join(OUTPUT_DIR_MR, pid)
        if os.path.exists(patient_dir):
            try:
                shutil.rmtree(patient_dir)
                print(f"[Pipeline] Removed temp folder: {patient_dir}")
            except Exception as exc:
                print(f"[Pipeline] WARNING — could not remove {patient_dir}: {exc}")


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------
def retrieve_series(study_uid: str, series_uids: list[str]) -> None:
    """
    Retrieve one or more DICOM series from the PACS via C-MOVE and run the
    full MR inference pipeline once the transfer is complete.

    Parameters
    ----------
    study_uid : str
        StudyInstanceUID of the parent study.
    series_uids : list[str]
        One or more SeriesInstanceUIDs to retrieve.
    """
    # --- Start a local SCP to receive incoming C-STORE requests ---
    scp_ae = AE(ae_title=MY_AET)
    for context in AllStoragePresentationContexts:
        scp_ae.add_supported_context(context.abstract_syntax, DEFAULT_TRANSFER_SYNTAXES)

    handlers = [(evt.EVT_C_STORE, handle_store)]
    server = scp_ae.start_server((MY_IP, MY_PORT), block=False, evt_handlers=handlers)

    # --- Associate with the PACS as SCU and issue C-MOVE for each series ---
    scu_ae = AE(ae_title=MY_AET)
    scu_ae.add_requested_context(_MOVE_SOP_CLASS, DEFAULT_TRANSFER_SYNTAXES)
    assoc = scu_ae.associate(PACS_IP, PACS_PORT, ae_title=PACS_AET)

    if assoc.is_established:
        for series_uid in series_uids:
            move_ds = Dataset()
            move_ds.QueryRetrieveLevel = "SERIES"
            move_ds.StudyInstanceUID   = study_uid
            move_ds.SeriesInstanceUID  = series_uid

            for status, _ in assoc.send_c_move(move_ds, MY_AET, _MOVE_SOP_CLASS):
                print(f"[C-MOVE] Status: {status}")

        assoc.release()
    else:
        print("[C-MOVE] ERROR — could not associate with PACS.")

    # Allow enough time for all C-STORE sub-operations to complete
    # Increase this value if you are retrieving very large series.
    time.sleep(30)
    server.shutdown()
    print("[C-MOVE] Transfer complete. Starting inference pipeline.")

    # Run the full pipeline and clear the session set
    run_segmentation_and_export()
    _received_patient_ids.clear()
