# =============================================================================
# MIT License
# Copyright (c) 2025 Santiago Cepeda
# Specialized Group in Biomedical Imaging and Computational Analysis (GEIBAC)
# =============================================================================
#
# dicom_utils/find_studies.py
# ---------------------------
# Performs a DICOM C-FIND at STUDY level against the configured PACS.
# Returns a list of matching studies for a given patient ID, optional date,
# and modality filter.
# =============================================================================

from pydicom.dataset import Dataset
from pynetdicom import AE
from pynetdicom._globals import DEFAULT_TRANSFER_SYNTAXES

from config import PACS_IP, PACS_PORT, PACS_AET, MY_AET

# Study Root Query/Retrieve Information Model - FIND SOP Class
_FIND_SOP_CLASS = "1.2.840.10008.5.1.4.1.2.1.1"


def find_studies(patient_id: str, study_date: str = None, modality: str = "MR") -> list[dict]:
    """
    Query the PACS for studies matching the given criteria.

    Parameters
    ----------
    patient_id : str
        Hospital patient identifier (PatientID DICOM tag).
    study_date : str, optional
        Date string in HTML format (YYYY-MM-DD) or DICOM format (YYYYMMDD).
        If omitted, no date filter is applied.
    modality : str, optional
        ModalitiesInStudy filter, e.g. "MR" or "CT".  Defaults to "MR".

    Returns
    -------
    list[dict]
        Each dict contains:
          - "study_uid"   : StudyInstanceUID
          - "description" : StudyDescription
          - "date"        : StudyDate (YYYYMMDD)
    """
    # --- Build the DICOM Application Entity ---
    ae = AE(ae_title=MY_AET)
    ae.add_requested_context(_FIND_SOP_CLASS, DEFAULT_TRANSFER_SYNTAXES)

    # --- Build the C-FIND query dataset ---
    query = Dataset()
    query.QueryRetrieveLevel = "STUDY"
    query.PatientID = str(patient_id)
    query.StudyInstanceUID = ""   # empty = return this attribute
    query.StudyDescription = ""

    # Normalise date: HTML inputs deliver YYYY-MM-DD; DICOM needs YYYYMMDD
    if study_date:
        study_date = study_date.replace("-", "")
        query.StudyDate = study_date
    else:
        query.StudyDate = ""

    if modality:
        query.ModalitiesInStudy = modality

    # --- Perform the association and C-FIND ---
    results = []
    assoc = ae.associate(PACS_IP, PACS_PORT, ae_title=PACS_AET)

    if assoc.is_established:
        for status, dataset in assoc.send_c_find(query, _FIND_SOP_CLASS):
            if status and dataset:
                results.append({
                    "study_uid":   getattr(dataset, "StudyInstanceUID", ""),
                    "description": getattr(dataset, "StudyDescription", ""),
                    "date":        getattr(dataset, "StudyDate", ""),
                })
        assoc.release()

    return results
