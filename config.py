# =============================================================================
# MIT License
# Copyright (c) 2025 Santiago Cepeda
# Specialized Group in Biomedical Imaging and Computational Analysis (GEIBAC)
# =============================================================================
#
# config.py
# ---------
# Central configuration file for the GEIBAC PACS Tool.
# Edit ALL values below to match your local environment before running the app.
# =============================================================================

# ---------------------------------------------------------------------------
# PACS (remote DICOM server) settings
# ---------------------------------------------------------------------------
PACS_IP   = "YOUR_PACS_IP_ADDRESS"   # e.g. "192.168.1.100"
PACS_PORT = 104                       # Standard DICOM port (104) or 804, etc.
PACS_AET  = "YOUR_PACS_AE_TITLE"     # Application Entity Title of the PACS

# ---------------------------------------------------------------------------
# Local DICOM node settings (this machine acting as SCU/SCP)
# ---------------------------------------------------------------------------
MY_AET  = "YOUR_LOCAL_AE_TITLE"      # AE Title you registered in the PACS
MY_IP   = "YOUR_LOCAL_IP_ADDRESS"    # IP of the machine running this service
MY_PORT = 11112                       # Port to listen on for incoming C-STORE

# ---------------------------------------------------------------------------
# Temporary output directories for received DICOM files
# ---------------------------------------------------------------------------
OUTPUT_DIR_MR = "/path/to/mr_receive_dir"   # Incoming MR DICOM files
OUTPUT_DIR_CT = "/path/to/ct_receive_dir"   # Incoming CT DICOM files

# ---------------------------------------------------------------------------
# Python virtual environment used by the inference pipelines
# Both MR and CT pipelines are expected to share the same venv, or you can
# define separate executables if needed.
# ---------------------------------------------------------------------------
PYTHON_VENV_EXECUTABLE = "/path/to/your/venv/bin/python"
# Windows example: r"C:\Projects\MyVenv\Scripts\python.exe"

# ---------------------------------------------------------------------------
# MR pipeline (RH-GlioSeg — postoperative glioblastoma segmentation)
# ---------------------------------------------------------------------------
# Script that runs segmentation; must accept:  -i <input_dir> -o <output_dir>
MR_SEGMENTATION_SCRIPT = "/path/to/mr_segmentation/main.py"
# Working directory for the segmentation script
MR_SEGMENTATION_CWD    = "/path/to/mr_segmentation/"
# Script that creates the fused DICOM overlay series
MR_FUSION_SCRIPT       = "/path/to/mr_segmentation/fusion_overlay_dicom.py"
# Directory where the final fused series will be stored before PACS upload
MR_OUTPUT_FINAL_DIR    = "/path/to/rhglioseg_output"

# ---------------------------------------------------------------------------
# CT pipeline (CEREBLEED — intracranial haemorrhage scoring)
# ---------------------------------------------------------------------------
# Script that runs segmentation; must accept:  -i <input_dir> -o <output_dir>
CT_SEGMENTATION_SCRIPT = "/path/to/ct_segmentation/hemorragia.py"
# Script that creates the fused DICOM overlay series; receives patient_id as arg
CT_FUSION_SCRIPT       = "/path/to/ct_segmentation/fusion_overlay_ct.py"
# Directory where the final fused series will be stored before PACS upload
CT_OUTPUT_FINAL_DIR    = "/path/to/cerebleed_output"
