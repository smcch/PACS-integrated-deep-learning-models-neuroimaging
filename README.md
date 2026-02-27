# GEIBAC PACS Tool — NeuroRIS-AI

**MIT License** | Copyright (c) 2025 Santiago Cepeda — [GEIBAC](https://geibac.org)  
*Specialized Group in Biomedical Imaging and Computational Analysis*

---

## Overview

A Flask-based web application that integrates deep learning models into a hospital PACS (Picture Archiving and Communication System) workflow via DICOM networking (C-FIND / C-MOVE / C-STORE).

Two AI pipelines are currently supported:

| Modality | Pipeline | Description |
|----------|----------|-------------|
| **MR**   | RH-GlioSeg | Postoperative glioblastoma segmentation |
| **CT**   | CEREBLEED  | Intracranial haemorrhage detection and severity scoring |

### Workflow

```
Browser UI → Flask API → C-FIND (query PACS) → C-MOVE (retrieve DICOM series)
          → Deep learning inference → Fused DICOM overlay → C-STORE (push back to PACS)
```

---

## Project Structure

```
geibac_pacs_tool/
├── app.py                        # Flask application + job queue manager
├── config.py                     # ⚙️  All settings you need to edit
├── dicom_utils/
│   ├── __init__.py
│   ├── find_studies.py           # C-FIND at STUDY level
│   ├── find_series.py            # C-FIND at SERIES level
│   ├── retrieve_series.py        # C-MOVE + MR inference pipeline
│   ├── retrieve_series_ct.py     # C-MOVE + CT inference pipeline
│   └── send_to_pacs.py           # C-STORE results back to PACS
├── templates/
│   └── index.html                # Web UI
├── static/
│   └── logo-geibac.png           # (place your logo here)
├── requirements.txt
└── README.md
```

---

## Quick Start

### 1. Clone and install dependencies

```bash
git clone https://github.com/YOUR_USERNAME/geibac_pacs_tool.git
cd geibac_pacs_tool
pip install -r requirements.txt
```

### 2. Configure your environment

Open **`config.py`** and fill in your values:

```python
PACS_IP   = "YOUR_PACS_IP"
PACS_PORT = 104
PACS_AET  = "YOUR_PACS_AET"

MY_AET    = "YOUR_AE_TITLE"
MY_IP     = "YOUR_MACHINE_IP"
MY_PORT   = 11112

OUTPUT_DIR_MR  = "/path/to/mr_output"
OUTPUT_DIR_CT  = "/path/to/ct_output"

MR_SEGMENTATION_SCRIPT  = "/path/to/your/mr_inference_script.py"
CT_SEGMENTATION_SCRIPT  = "/path/to/your/ct_inference_script.py"
MR_FUSION_SCRIPT        = "/path/to/your/mr_fusion_script.py"
CT_FUSION_SCRIPT        = "/path/to/your/ct_fusion_script.py"
MR_OUTPUT_FINAL_DIR     = "/path/to/rhglioseg_output"
CT_OUTPUT_FINAL_DIR     = "/path/to/cerebleed_output"
PYTHON_VENV_EXECUTABLE  = "/path/to/your/venv/python"
```

### 3. Run the server

```bash
python app.py
```

Navigate to `http://localhost:5000` in your browser.

---

## Requirements

- Python 3.9+
- A DICOM-compliant PACS (tested with Impax / GE Centricity)
- Your inference pipelines must accept `-i` (input dir) and `-o` (output dir) arguments
- Your local AE title must be registered in the PACS as a known SCU/SCP

---

## Citation

If you use this tool in your research, please cite:

```
Santiago Cepeda, GEIBAC — NeuroRIS-AI PACS Integration Tool, 2025.
https://github.com/YOUR_USERNAME/geibac_pacs_tool
```

---

## License

[MIT License](LICENSE) — © 2025 Santiago Cepeda, GEIBAC.
