# =============================================================================
# MIT License
# Copyright (c) 2025 Santiago Cepeda
# Specialized Group in Biomedical Imaging and Computational Analysis (GEIBAC)
# =============================================================================
#
# app.py
# ------
# Flask application for the GEIBAC PACS Tool (NeuroRIS-AI).
#
# Exposes a simple browser UI and four REST endpoints:
#   POST /find_studies        — C-FIND studies for a patient
#   POST /find_series         — C-FIND series within a study
#   POST /retrieve_series     — Enqueue a C-MOVE + inference job
#   GET  /job_status/<job_id> — Poll the status of an enqueued job
#
# Jobs are processed one at a time via an in-process queue backed by a
# background daemon thread, so the UI remains responsive while long-running
# DICOM transfers and AI inference are in progress.
# =============================================================================

import os
import uuid
import time
import threading
from queue import Queue

from flask import Flask, render_template, request, jsonify
from werkzeug import serving as _wserv

from dicom_utils.find_studies    import find_studies
from dicom_utils.find_series     import find_series
from dicom_utils.retrieve_series    import retrieve_series as retrieve_series_mr
from dicom_utils.retrieve_series_ct import retrieve_series as retrieve_series_ct

# ---------------------------------------------------------------------------
# Silence Werkzeug access-log noise from frequent /job_status polling
# ---------------------------------------------------------------------------
if hasattr(_wserv, "WSGIRequestHandler"):
    _ORIG_LOG = _wserv.WSGIRequestHandler.log

    def _quiet_log(self, type, message, *args):
        try:
            if "GET /job_status/" in str(message):
                return  # suppress polling noise
        except Exception:
            pass
        return _ORIG_LOG(self, type, message, *args)

    _wserv.WSGIRequestHandler.log = _quiet_log

# ---------------------------------------------------------------------------
# Flask application
# ---------------------------------------------------------------------------
app = Flask(__name__, template_folder="templates", static_folder="static")


# ===========================================================================
#  Job Manager
#  -----------
#  Maintains an in-memory queue of retrieve+inference jobs and processes them
#  sequentially in a single background thread.  This guarantees that only one
#  DICOM C-MOVE is active at a time, preventing port conflicts on the local
#  SCP listener.
# ===========================================================================
class JobManager:
    def __init__(self, app_ref: Flask) -> None:
        self.queue        = Queue()
        self.status: dict = {}          # job_id → status dict
        self.lock         = threading.Lock()
        self.worker_thread: threading.Thread | None = None
        self.app_ref      = app_ref
        self._start_worker_once()

    # -----------------------------------------------------------------------
    def _start_worker_once(self) -> None:
        """
        Start the background worker thread exactly once.
        Under Flask's debug reloader, two processes are launched; we only
        start the worker in the child (WERKZEUG_RUN_MAIN == "true") to avoid
        duplicate workers competing on the same DICOM port.
        """
        if self.worker_thread and self.worker_thread.is_alive():
            return
        if self.app_ref.debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
            return

        self.worker_thread = threading.Thread(
            target=self._worker_loop, daemon=True, name="job-worker"
        )
        self.worker_thread.start()

    # -----------------------------------------------------------------------
    def enqueue(self, modality: str, study_uid: str, series_uids: list[str]) -> str:
        """Add a new job to the queue and return its UUID."""
        job_id = str(uuid.uuid4())
        with self.lock:
            self.status[job_id] = {
                "status":       "queued",
                "message":      "Queued",
                "created_at":   time.time(),
                "started_at":   None,
                "finished_at":  None,
                "modality":     modality,
                "study_uid":    study_uid,
                "series_uids":  series_uids,
            }
        self.queue.put(job_id)
        return job_id

    # -----------------------------------------------------------------------
    def _set_status(self, job_id: str, **kwargs) -> None:
        """Thread-safe update of arbitrary fields in a job's status dict."""
        with self.lock:
            if job_id in self.status:
                self.status[job_id].update(kwargs)

    # -----------------------------------------------------------------------
    def _worker_loop(self) -> None:
        """
        Background worker: blocks on the queue and processes jobs one by one.
        Each job runs a full C-MOVE + inference + C-STORE cycle.
        """
        while True:
            job_id = self.queue.get()   # blocks until a job is available

            with self.lock:
                job = self.status.get(job_id)
            if not job:
                self.queue.task_done()
                continue

            try:
                self._set_status(
                    job_id,
                    status="running",
                    message="Processing...",
                    started_at=time.time(),
                )
                modality    = job["modality"]
                study_uid   = job["study_uid"]
                series_uids = job["series_uids"]

                # Dispatch to the appropriate pipeline
                if modality == "MR":
                    retrieve_series_mr(study_uid, series_uids)
                elif modality == "CT":
                    retrieve_series_ct(study_uid, series_uids)
                else:
                    raise ValueError(f"Unsupported modality: {modality}")

                self._set_status(
                    job_id,
                    status="finished",
                    message="Transfer and analysis completed successfully.",
                    finished_at=time.time(),
                )

            except Exception as exc:
                self._set_status(
                    job_id,
                    status="failed",
                    message=f"Error: {exc}",
                    finished_at=time.time(),
                )
            finally:
                self.queue.task_done()

    # -----------------------------------------------------------------------
    def get_status(self, job_id: str) -> dict | None:
        """
        Return the current status dict for a job, augmented with:
          - queue_size         : total pending jobs
          - position_in_queue  : 1-based position (only when status == "queued")
        """
        with self.lock:
            data = self.status.get(job_id)
            if not data:
                return None

            position = None
            if data["status"] == "queued":
                queued = sorted(
                    [(jid, v["created_at"]) for jid, v in self.status.items()
                     if v["status"] == "queued"],
                    key=lambda x: x[1],
                )
                ids = [jid for jid, _ in queued]
                if job_id in ids:
                    position = ids.index(job_id) + 1

            resp = dict(data)
            resp["queue_size"]        = self.queue.qsize()
            resp["position_in_queue"] = position
            return resp


# Global job manager instance
job_manager = JobManager(app)


# ===========================================================================
#  Routes
# ===========================================================================

@app.route("/")
def index():
    """Serve the main web UI."""
    return render_template("index.html")


@app.route("/find_studies", methods=["POST"])
def handle_find_studies():
    """
    Query the PACS for studies matching the submitted form fields.

    Form parameters
    ---------------
    patient_id  : str  (required)
    study_date  : str  (optional, YYYY-MM-DD)
    modality    : str  (optional, default "MR")
    """
    patient_id = request.form.get("patient_id")
    study_date = request.form.get("study_date")
    modality   = request.form.get("modality", "MR")

    if not patient_id:
        return jsonify({"status": "error", "message": "Missing patient_id"}), 400

    results = find_studies(patient_id, study_date, modality)
    return jsonify(results)


@app.route("/find_series", methods=["POST"])
def handle_find_series():
    """
    Query the PACS for series within the given study.

    Form parameters
    ---------------
    study_uid : str  (required)
    modality  : str  (optional, default "MR")
    """
    study_uid = request.form.get("study_uid")
    modality  = request.form.get("modality", "MR")

    if not study_uid:
        return jsonify({"status": "error", "message": "Missing study_uid"}), 400

    series = find_series(study_uid, modality_filter=modality)
    return jsonify(series)


@app.route("/retrieve_series", methods=["POST"])
def handle_retrieve():
    """
    Enqueue a retrieve + inference job.

    JSON body
    ---------
    study_uid   : str           (required)
    series_uids : list[str]     (required, at least one element)
    modality    : str           (required, "MR" or "CT")

    Returns
    -------
    JSON with job_id that the client can poll via /job_status/<job_id>.
    """
    data           = request.get_json(silent=True) or {}
    study_uid      = data.get("study_uid")
    selected_series = data.get("series_uids", [])
    modality       = data.get("modality", "MR")

    if not study_uid:
        return jsonify({"status": "error", "message": "Missing study_uid"}), 400
    if not isinstance(selected_series, list) or len(selected_series) == 0:
        return jsonify({"status": "error", "message": "Select at least one series"}), 400
    if modality not in ("MR", "CT"):
        return jsonify({"status": "error", "message": f"Unsupported modality: {modality}"}), 400

    job_id = job_manager.enqueue(modality, study_uid, selected_series)
    return jsonify({
        "status":  "queued",
        "job_id":  job_id,
        "message": "Job queued. It will be processed when its turn arrives.",
    })


@app.route("/job_status/<job_id>", methods=["GET"])
def job_status(job_id: str):
    """Return the current status of a job as JSON."""
    st = job_manager.get_status(job_id)
    if not st:
        return jsonify({"status": "not_found", "message": "Job not found"}), 404
    return jsonify(st)


# ===========================================================================
#  Entry point
# ===========================================================================
if __name__ == "__main__":
    # Set debug=True during development; always use debug=False in production.
    app.run(host="0.0.0.0", port=5000, debug=False)
