# =============================================================================
# MIT License
# Copyright (c) 2025 Santiago Cepeda
# Specialized Group in Biomedical Imaging and Computational Analysis (GEIBAC)
# =============================================================================
#
# dicom_utils/retrieve_series_ct.py
# ---------------------------------
# CT pipeline: retrieves DICOM series from the PACS via C-MOVE, stores them
# locally, runs the CEREBLEED intracranial haemorrhage scoring script and the
# DICOM overlay fusion script, sends the result back to the PACS, and cleans
# up temporary files.
# =============================================================================

import os
import time
import shutil
import subprocess

from pydicom.dataset import Dataset
from pynetdicom import AE, evt
from pynetdicom._globals import DEFAULT_TRANSFER_SYNTAXES
from pynetdicom.sop_class import CTImageStorage

from config import (
    PACS_IP, PACS_PORT, PACS_AET,
    MY_AET, MY_IP, MY_PORT,
    OUTPUT_DIR_CT,
    CT_SEGMENTATION_SCRIPT, CT_FUSION_SCRIPT,
    CT_OUTPUT_FINAL_DIR,
    PYTHON_VENV_EXECUTABLE,
)
from dicom_utils.send_to_pacs import send_dicom_series

# Study Root - MOVE SOP Class
_MOVE_SOP_CLASS = "1.2.840.10008.5.1.4.1.2.1.2"

# Tracks patient IDs that have received files in this session
_received_patient_ids: set[str] = set()


# ---------------------------------------------------------------------------
# DICOM C-STORE handler
# ---------------------------------------------------------------------------
def handle_store(event) -> int:
    """
    EVT_C_STORE callback: saves each incoming CT DICOM file to a per-patient
    sub-folder inside OUTPUT_DIR_CT.

    Folder layout:
        OUTPUT_DIR_CT/<PatientID>/<SOPInstanceUID>.dcm
    """
    ds = event.dataset
    ds.file_meta = event.file_meta

    patient_id = getattr(ds, "PatientID", "unknown")
    target_dir = os.path.join(OUTPUT_DIR_CT, patient_id)
    os.makedirs(target_dir, exist_ok=True)

    filename = f"{ds.SOPInstanceUID}.dcm"
    ds.save_as(os.path.join(target_dir, filename), write_like_original=False)

    _received_patient_ids.add(patient_id)
    print(f"[C-STORE] Saved → {target_dir}/{filename}")
    return 0x0000  # Success


# ---------------------------------------------------------------------------
# Inference + export pipeline
# ---------------------------------------------------------------------------
def run_segmentation_and_export(patient_id: str) -> None:
    """
    After all DICOM files have been received for a patient:
      1. Run the CT haemorrhage segmentation script (CEREBLEED or equivalent).
         Expected interface: script.py -i <input_dir> -o <output_dir>
      2. Run the DICOM overlay fusion script.
         Expected interface: script.py <patient_id>
      3. Send the fused series back to the PACS.
      4. Clean up the temporary input folder for this patient.

    Parameters
    ----------
    patient_id : str
        PatientID string used to locate the temporary input folder.
    """
    input_path  = OUTPUT_DIR_CT
    output_path = CT_OUTPUT_FINAL_DIR
    os.makedirs(output_path, exist_ok=True)

    # --- Step 1: Segmentation ---
    seg_cmd = [
        PYTHON_VENV_EXECUTABLE,
        CT_SEGMENTATION_SCRIPT,
        "-i", input_path,
        "-o", output_path,
    ]
    print(f"[Pipeline] Running CT segmentation: {' '.join(seg_cmd)}")
    try:
        subprocess.run(seg_cmd, check=True)
        print("[Pipeline] CT segmentation completed.")
    except subprocess.CalledProcessError as exc:
        print(f"[Pipeline] ERROR during CT segmentation: {exc}")
        return

    # --- Step 2: DICOM overlay fusion ---
    fusion_cmd = [PYTHON_VENV_EXECUTABLE, CT_FUSION_SCRIPT, patient_id]
    print(f"[Pipeline] Running DICOM fusion: {' '.join(fusion_cmd)}")
    try:
        subprocess.run(fusion_cmd, check=True)
        print("[Pipeline] DICOM fusion completed.")
    except subprocess.CalledProcessError as exc:
        print(f"[Pipeline] ERROR during DICOM fusion: {exc}")
        return

    # --- Step 3: Send results to PACS ---
    try:
        send_dicom_series(base_output_dir=CT_OUTPUT_FINAL_DIR)
        print("[Pipeline] Results sent to PACS successfully.")
    except Exception as exc:
        print(f"[Pipeline] ERROR sending to PACS: {exc}")

    # --- Step 4: Clean up temporary input directory for this patient ---
    patient_temp_dir = os.path.join(OUTPUT_DIR_CT, patient_id)
    try:
        shutil.rmtree(patient_temp_dir)
        print(f"[Pipeline] Removed temp folder: {patient_temp_dir}")
    except Exception as exc:
        print(f"[Pipeline] WARNING — could not remove {patient_temp_dir}: {exc}")


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------
def retrieve_series(study_uid: str, series_uids: list[str]) -> None:
    """
    Retrieve one or more CT DICOM series from the PACS via C-MOVE and run the
    full CT inference pipeline once the transfer is complete.

    Parameters
    ----------
    study_uid : str
        StudyInstanceUID of the parent study.
    series_uids : list[str]
        One or more SeriesInstanceUIDs to retrieve.
    """
    # --- Start a local SCP to receive incoming C-STORE requests ---
    scp_ae = AE(ae_title=MY_AET)
    scp_ae.add_supported_context(CTImageStorage, DEFAULT_TRANSFER_SYNTAXES)
    scp_ae.add_supported_context(_MOVE_SOP_CLASS, DEFAULT_TRANSFER_SYNTAXES)
    scp_ae.add_requested_context(_MOVE_SOP_CLASS, DEFAULT_TRANSFER_SYNTAXES)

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

    # Allow enough time for all C-STORE sub-operations to complete.
    # Increase this value if you are retrieving very large series.
    time.sleep(30)
    server.shutdown()
    print("[C-MOVE] Transfer complete. Starting inference pipeline.")

    # Run the pipeline for every patient ID received in this session
    for pid in _received_patient_ids:
        run_segmentation_and_export(pid)

    _received_patient_ids.clear()
