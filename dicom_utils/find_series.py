# =============================================================================
# MIT License
# Copyright (c) 2025 Santiago Cepeda
# Specialized Group in Biomedical Imaging and Computational Analysis (GEIBAC)
# =============================================================================
#
# dicom_utils/find_series.py
# --------------------------
# Performs a DICOM C-FIND at SERIES level against the configured PACS.
# Given a StudyInstanceUID, it returns the list of series available within
# that study, with an optional modality filter.
# =============================================================================

from pydicom.dataset import Dataset
from pynetdicom import AE
from pynetdicom._globals import DEFAULT_TRANSFER_SYNTAXES

from config import PACS_IP, PACS_PORT, PACS_AET, MY_AET

# Study Root Query/Retrieve Information Model - FIND SOP Class
_FIND_SOP_CLASS = "1.2.840.10008.5.1.4.1.2.1.1"


def find_series(study_uid: str, modality_filter: str = None) -> list[dict]:
    """
    Query the PACS for all series belonging to a given study.

    Parameters
    ----------
    study_uid : str
        StudyInstanceUID of the parent study.
    modality_filter : str, optional
        If provided, only series whose Modality matches this value are returned
        (e.g. "MR", "CT").

    Returns
    -------
    list[dict]
        Each dict contains:
          - "series_uid"  : SeriesInstanceUID
          - "description" : SeriesDescription
          - "modality"    : Modality tag value
    """
    # --- Build the DICOM Application Entity ---
    ae = AE(ae_title=MY_AET)
    ae.add_requested_context(_FIND_SOP_CLASS, DEFAULT_TRANSFER_SYNTAXES)

    # --- Build the C-FIND query dataset at SERIES level ---
    query = Dataset()
    query.QueryRetrieveLevel = "SERIES"
    query.StudyInstanceUID   = study_uid
    query.SeriesInstanceUID  = ""   # empty = return this attribute
    query.SeriesDescription  = ""
    query.Modality           = ""   # empty = return this attribute for all modalities

    # --- Perform the association and C-FIND ---
    series_list = []
    assoc = ae.associate(PACS_IP, PACS_PORT, ae_title=PACS_AET)

    if assoc.is_established:
        for status, dataset in assoc.send_c_find(query, _FIND_SOP_CLASS):
            if status and dataset:
                modality = getattr(dataset, "Modality", "")
                # Skip series that do not match the requested modality
                if modality_filter and modality != modality_filter:
                    continue
                series_list.append({
                    "series_uid":  getattr(dataset, "SeriesInstanceUID", ""),
                    "description": getattr(dataset, "SeriesDescription", ""),
                    "modality":    modality,
                })
        assoc.release()

    return series_list
