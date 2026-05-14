#!/usr/bin/env python3
"""Web UI for the CSV pressure plotter. Run then upload CSVs in the browser."""

import io
import json
import os
import tempfile
import uuid
from pathlib import Path

import pandas as pd
from flask import Flask, request, render_template_string
import plotly.io as pio

from plot import (
    load_csv, build_figure, build_analysis_page,
    RIGHT_PANEL_HTML, EXTRACT_PANEL_HTML, DIV_ID,
)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 256 * 1024 * 1024  # 256 MB total upload

# In-memory session store: token → list of (df, pressure_col, label)
# Intentionally simple — this is a local single-user tool.
_SESSION_STORE: dict[str, list] = {}

# ---------------------------------------------------------------------------
# Upload page
# ---------------------------------------------------------------------------

UPLOAD_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>CSV Plotter</title>
<style>
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    background: #f5f6fa;
    display: flex;
    align-items: center;
    justify-content: center;
    min-height: 100vh;
    padding: 24px;
  }
  .card {
    background: white;
    border-radius: 12px;
    box-shadow: 0 4px 24px rgba(0,0,0,0.08);
    padding: 36px 40px;
    width: 100%;
    max-width: 560px;
  }
  h1 { margin: 0 0 6px; font-size: 22px; color: #1a1a2e; }
  .subtitle { color: #666; font-size: 14px; margin-bottom: 28px; }

  /* Drop zone */
  #dropzone {
    border: 2px dashed #c0c8d8;
    border-radius: 8px;
    padding: 36px 20px;
    text-align: center;
    cursor: pointer;
    transition: border-color 0.2s, background 0.2s;
    position: relative;
  }
  #dropzone.dragover { border-color: #4a90e2; background: #f0f6ff; }
  #dropzone input[type=file] {
    position: absolute; inset: 0; opacity: 0; cursor: pointer; width: 100%; height: 100%;
  }
  #dropzone .icon { font-size: 36px; margin-bottom: 10px; }
  #dropzone p { margin: 0; color: #555; font-size: 14px; }
  #dropzone p strong { color: #4a90e2; }
  #file-list {
    margin-top: 12px;
    display: none;
    background: #f8f9fc;
    border-radius: 6px;
    padding: 10px 14px;
    font-size: 13px;
    color: #333;
    max-height: 140px;
    overflow-y: auto;
  }
  #file-list .file-item {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 3px 0;
    border-bottom: 1px solid #eee;
  }
  #file-list .file-item:last-child { border-bottom: none; }
  #file-list .fname { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  #file-list .fsize { color: #999; font-size: 11px; flex-shrink: 0; }
  #file-list .remove-btn {
    cursor: pointer; color: #e05; font-size: 14px; padding: 0 4px;
    background: none; border: none; line-height: 1;
  }

  /* Options */
  details {
    margin: 18px 0 0;
    border: 1px solid #e8e8e8;
    border-radius: 6px;
    overflow: hidden;
  }
  summary {
    padding: 10px 14px;
    cursor: pointer;
    font-size: 13px;
    font-weight: 600;
    color: #555;
    background: #fafafa;
    user-select: none;
    list-style: none;
  }
  summary::-webkit-details-marker { display: none; }
  summary::before { content: "▶ "; font-size: 10px; }
  details[open] summary::before { content: "▼ "; }
  .options-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 10px 16px;
    padding: 14px;
  }
  .field label { display: block; font-size: 11px; font-weight: 600; color: #888; margin-bottom: 4px; text-transform: uppercase; letter-spacing: 0.04em; }
  .field input {
    width: 100%;
    padding: 6px 10px;
    border: 1px solid #ddd;
    border-radius: 5px;
    font-size: 13px;
    color: #333;
    outline: none;
    transition: border-color 0.15s;
  }
  .field input:focus { border-color: #4a90e2; }
  .field-full { grid-column: span 2; }

  /* Submit */
  button[type=submit] {
    margin-top: 22px;
    width: 100%;
    padding: 12px;
    background: #4a90e2;
    color: white;
    border: none;
    border-radius: 8px;
    font-size: 15px;
    font-weight: 600;
    cursor: pointer;
    transition: background 0.15s;
  }
  button[type=submit]:hover { background: #357abd; }
  button[type=submit]:disabled { background: #a0bde0; cursor: not-allowed; }

  /* Error */
  .error-box {
    background: #fff0f0;
    border: 1px solid #f5c6c6;
    border-radius: 6px;
    padding: 12px 16px;
    color: #c0392b;
    font-size: 13px;
    margin-bottom: 20px;
  }
</style>
</head>
<body>
<div class="card">
  <h1>CSV Pressure Plotter</h1>
  <p class="subtitle">Upload one or more CSV files to plot pressure vs time.</p>

  {% if error %}
  <div class="error-box">{{ error }}</div>
  {% endif %}

  <form method="POST" action="/plot" enctype="multipart/form-data" id="plotform">
    <div id="dropzone">
      <input type="file" name="csvfiles" id="fileinput" multiple accept=".csv,.tsv,.txt">
      <div class="icon">📂</div>
      <p><strong>Click to browse</strong> or drag &amp; drop CSV files here</p>
      <p style="margin-top:6px;color:#aaa;font-size:12px;">Multiple files supported &mdash; tab, space, or comma separated</p>
    </div>
    <div id="file-list"></div>

    <details>
      <summary>Axis bounds (optional)</summary>
      <div class="options-grid">
        <div class="field">
          <label>Y Min</label>
          <input type="number" name="ymin" step="any" placeholder="auto">
        </div>
        <div class="field">
          <label>Y Max</label>
          <input type="number" name="ymax" step="any" placeholder="auto">
        </div>
        <div class="field field-full">
          <label>X Min (ISO 8601)</label>
          <input type="text" name="xmin" placeholder="e.g. 2026-04-15T03:00:00">
        </div>
        <div class="field field-full">
          <label>X Max (ISO 8601)</label>
          <input type="text" name="xmax" placeholder="e.g. 2026-04-15T04:00:00">
        </div>
        <div class="field field-full">
          <label>Column name override</label>
          <input type="text" name="column" placeholder="auto-detect (leave blank)">
        </div>
        <div class="field field-full">
          <label>Max points per trace</label>
          <input type="number" name="max_points" min="1000" step="1000" placeholder="100000 (leave blank for default)">
        </div>
      </div>
    </details>

    <button type="submit" id="plotbtn" disabled>Select files to plot</button>
  </form>
</div>

<script>
  const dropzone = document.getElementById('dropzone');
  const fileinput = document.getElementById('fileinput');
  const fileList = document.getElementById('file-list');
  const plotBtn = document.getElementById('plotbtn');
  // Use a DataTransfer to hold a mutable file list
  let dt = new DataTransfer();

  function formatSize(bytes) {
    if (bytes < 1024) return bytes + ' B';
    if (bytes < 1024*1024) return (bytes/1024).toFixed(1) + ' KB';
    return (bytes/(1024*1024)).toFixed(1) + ' MB';
  }

  function renderFileList() {
    fileList.innerHTML = '';
    if (dt.files.length === 0) {
      fileList.style.display = 'none';
      plotBtn.disabled = true;
      plotBtn.textContent = 'Select files to plot';
      return;
    }
    fileList.style.display = 'block';
    plotBtn.disabled = false;
    plotBtn.textContent = `Plot ${dt.files.length} file${dt.files.length > 1 ? 's' : ''}`;
    Array.from(dt.files).forEach((f, i) => {
      const row = document.createElement('div');
      row.className = 'file-item';
      row.innerHTML = `<span class="fname" title="${f.name}">📄 ${f.name}</span><span class="fsize">${formatSize(f.size)}</span><button class="remove-btn" data-idx="${i}" title="Remove">✕</button>`;
      fileList.appendChild(row);
    });
    // Sync back to input
    fileinput.files = dt.files;
  }

  function addFiles(newFiles) {
    // Deduplicate by name
    const existing = new Set(Array.from(dt.files).map(f => f.name));
    Array.from(newFiles).forEach(f => {
      if (!existing.has(f.name)) dt.items.add(f);
    });
    renderFileList();
  }

  fileinput.addEventListener('change', () => { addFiles(fileinput.files); });

  fileList.addEventListener('click', e => {
    const btn = e.target.closest('.remove-btn');
    if (!btn) return;
    const idx = parseInt(btn.dataset.idx);
    const newDt = new DataTransfer();
    Array.from(dt.files).forEach((f, i) => { if (i !== idx) newDt.items.add(f); });
    dt = newDt;
    renderFileList();
  });

  dropzone.addEventListener('dragover', e => { e.preventDefault(); dropzone.classList.add('dragover'); });
  dropzone.addEventListener('dragleave', () => dropzone.classList.remove('dragover'));
  dropzone.addEventListener('drop', e => {
    e.preventDefault();
    dropzone.classList.remove('dragover');
    addFiles(e.dataTransfer.files);
  });

  document.getElementById('plotform').addEventListener('submit', () => {
    plotBtn.disabled = true;
    plotBtn.textContent = 'Processing…';
  });
</script>
</body>
</html>
"""

# ---------------------------------------------------------------------------
# Back-nav bar injected into plot HTML
# ---------------------------------------------------------------------------

BACK_NAV = """
<div id="backnav" style="
    position: fixed;
    bottom: 14px;
    left: 14px;
    z-index: 2000;
">
  <a href="/" style="
    display: inline-block;
    padding: 8px 16px;
    background: rgba(30,30,50,0.82);
    color: white;
    border-radius: 6px;
    text-decoration: none;
    font-family: sans-serif;
    font-size: 13px;
    backdrop-filter: blur(4px);
  ">&#8592; Upload more</a>
</div>
"""

# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/", methods=["GET"])
def index():
    return render_template_string(UPLOAD_PAGE, error=None)


@app.route("/plot", methods=["POST"])
def plot():
    files = request.files.getlist("csvfiles")
    files = [f for f in files if f.filename]

    if not files:
        return render_template_string(UPLOAD_PAGE, error="Please select at least one CSV file.")

    ymin = request.form.get("ymin", "").strip() or None
    ymax = request.form.get("ymax", "").strip() or None
    xmin = request.form.get("xmin", "").strip() or None
    xmax = request.form.get("xmax", "").strip() or None
    column = request.form.get("column", "").strip() or None
    max_points_raw = request.form.get("max_points", "").strip() or None

    try:
        ymin = float(ymin) if ymin is not None else None
        ymax = float(ymax) if ymax is not None else None
    except ValueError:
        return render_template_string(UPLOAD_PAGE, error="Y Min / Y Max must be numbers.")

    try:
        max_points = int(max_points_raw) if max_points_raw is not None else None
        if max_points is not None and max_points < 1:
            raise ValueError
    except ValueError:
        return render_template_string(UPLOAD_PAGE, error="Max points must be a positive integer.")

    traces = []
    try:
        for upload in files:
            suffix = Path(upload.filename).suffix or ".csv"
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                upload.save(tmp.name)
                tmp_path = tmp.name
            try:
                df, pressure_col = load_csv(tmp_path, column)
            finally:
                os.unlink(tmp_path)
            label = Path(upload.filename).stem
            traces.append((df, pressure_col, label))
    except SystemExit:
        return render_template_string(UPLOAD_PAGE, error="Failed to parse one or more CSV files. Make sure each has a 'time' column and at least one data column.")
    except Exception as exc:
        return render_template_string(UPLOAD_PAGE, error=f"Error loading files: {exc}")

    try:
        fig = build_figure(traces, xmin, xmax, ymin, ymax, max_points=max_points)
    except Exception as exc:
        return render_template_string(UPLOAD_PAGE, error=f"Error building plot: {exc}")

    # Store traces in session store for extract feature
    session_token = str(uuid.uuid4())
    _SESSION_STORE[session_token] = [(df.copy(), col, lbl) for df, col, lbl in traces]

    config = {
        "scrollZoom": True,
        "displayModeBar": True,
        "displaylogo": False,
        "toImageButtonOptions": {"format": "png", "scale": 2},
    }

    html_str = pio.to_html(
        fig,
        full_html=True,
        include_plotlyjs="cdn",
        div_id=DIV_ID,
        config=config,
    )

    # Build series options for the extract dropdown
    series_options = "".join(
        f'<option value="{lbl}">{lbl}</option>'
        for _, _, lbl in traces
    )

    # Build extract panel and inject into right panel
    extract_panel = (
        EXTRACT_PANEL_HTML
        .replace("{session_token}", session_token)
        .replace("{div_id}", DIV_ID)
        .replace("{series_options}", series_options)
    )
    controls = (
        RIGHT_PANEL_HTML
        .replace("{div_id}", DIV_ID)
        .replace("{extract_panel}", extract_panel)
    )

    html_str = html_str.replace("</body>", controls + BACK_NAV + "\n</body>")

    return html_str


@app.route("/extract", methods=["POST"])
def extract():
    token        = request.form.get("session_token", "")
    series_label = request.form.get("series_label", "")
    t_start_str  = request.form.get("t_start", "").strip()
    t_end_str    = request.form.get("t_end", "").strip()

    if token not in _SESSION_STORE:
        return (
            "<html><body style='font-family:sans-serif;padding:40px'>"
            "<h2>Session expired</h2>"
            "<p>Please go back and re-upload your CSV files, then extract again.</p>"
            "</body></html>",
            400,
        )

    stored = _SESSION_STORE[token]
    target = next(((df, col, lbl) for df, col, lbl in stored if lbl == series_label), None)
    if target is None:
        return f"Series '{series_label}' not found in session.", 400

    df, col, label = target

    try:
        t_start = pd.to_datetime(t_start_str)
        t_end   = pd.to_datetime(t_end_str)
    except Exception as e:
        return f"Could not parse time range: {e}", 400

    # Strip timezone for comparison if needed
    if hasattr(df["time"].dt, "tz") and df["time"].dt.tz is not None:
        df = df.copy()
        df["time"] = df["time"].dt.tz_localize(None)

    mask = (df["time"] >= t_start) & (df["time"] <= t_end)
    extracted = df[mask].copy()

    if len(extracted) == 0:
        return (
            "<html><body style='font-family:sans-serif;padding:40px'>"
            "<h2>No data in range</h2>"
            f"<p>No points found between <b>{t_start_str}</b> and <b>{t_end_str}</b> "
            f"for series <b>{label}</b>.</p>"
            "</body></html>",
            400,
        )

    # Zero-shift time to seconds from start
    t0 = extracted["time"].iloc[0]
    extracted["seconds"] = (extracted["time"] - t0).dt.total_seconds()

    x_vals = extracted["seconds"].tolist()
    y_vals = extracted[col].tolist()

    return build_analysis_page(x_vals, y_vals, label)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import webbrowser, threading

    port = int(os.environ.get("PORT", 5000))
    url = f"http://localhost:{port}"

    def _open():
        import time; time.sleep(0.8)
        webbrowser.open(url)

    threading.Thread(target=_open, daemon=True).start()
    print(f"Starting CSV Plotter at {url}  (Ctrl+C to stop)")
    app.run(host="0.0.0.0", port=port, debug=False)
