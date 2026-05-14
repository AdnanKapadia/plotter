#!/usr/bin/env python3
"""Plot pressure vs time from N CSV files with interactive zoom/pan/box-select."""

import argparse
import json
import math
import sys
import tempfile
import webbrowser
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio

# ---------------------------------------------------------------------------
# Right-side control panel (Y-axis bounds + click-value table) injected into HTML
# {extract_panel} placeholder filled by web app; empty string for CLI.
# ---------------------------------------------------------------------------
RIGHT_PANEL_HTML = """
<div id="rightpanel" style="
    position: fixed;
    top: 12px;
    right: 12px;
    display: flex;
    flex-direction: column;
    gap: 8px;
    z-index: 1000;
    width: 230px;
    max-height: calc(100vh - 24px);
    overflow-y: auto;
    font-family: sans-serif;
    font-size: 13px;
">

  <!-- Y Axis Bounds -->
  <div id="ycontrols" style="
      background: rgba(255,255,255,0.95);
      border: 1px solid #bbb;
      padding: 10px 12px;
      border-radius: 6px;
      box-shadow: 0 2px 8px rgba(0,0,0,0.15);
  ">
    <div style="font-weight:bold;margin-bottom:6px;">Y Axis Bounds</div>
    <div style="margin-bottom:4px;">
      <label>Max:&nbsp;<input id="ymax_in" type="number" step="any"
        style="width:72px;padding:2px 4px;border:1px solid #ccc;border-radius:3px;"></label>
    </div>
    <div style="margin-bottom:8px;">
      <label>Min:&nbsp;<input id="ymin_in" type="number" step="any"
        style="width:72px;padding:2px 4px;border:1px solid #ccc;border-radius:3px;"></label>
    </div>
    <button onclick="applyY()" style="
      margin-right:4px;padding:3px 10px;cursor:pointer;
      background:#4a90e2;color:white;border:none;border-radius:3px;">Apply</button>
    <button onclick="autoY()" style="
      padding:3px 10px;cursor:pointer;
      background:#eee;border:1px solid #bbb;border-radius:3px;">Auto</button>
  </div>

  <!-- Clicked Values Table -->
  <div id="clickpanel" style="
      background: rgba(255,255,255,0.95);
      border: 1px solid #bbb;
      padding: 10px 12px;
      border-radius: 6px;
      box-shadow: 0 2px 8px rgba(0,0,0,0.15);
  ">
    <div style="font-weight:bold;margin-bottom:6px;display:flex;justify-content:space-between;align-items:center;">
      <span>Clicked Values</span>
      <div style="display:flex;gap:4px;">
        <button onclick="expandClicks()" style="
          padding:2px 8px;cursor:pointer;font-size:11px;
          background:#eee;border:1px solid #bbb;border-radius:3px;">&#x26F6;</button>
        <button onclick="copyClicks()" id="ct_copybtn" style="
          padding:2px 8px;cursor:pointer;font-size:11px;
          background:#4a90e2;color:white;border:none;border-radius:3px;">Copy</button>
        <button onclick="clearClicks()" style="
          padding:2px 8px;cursor:pointer;font-size:11px;
          background:#eee;border:1px solid #bbb;border-radius:3px;">Clear</button>
      </div>
    </div>
    <div id="ct_wrap" style="max-height:340px;overflow-y:auto;overflow-x:auto;">
      <div id="ct_empty" style="color:#999;font-size:12px;">Click on the plot to record values.</div>
      <table id="ct" style="display:none;border-collapse:collapse;font-size:12px;width:100%;cursor:default;">
        <thead id="ct_head"></thead>
        <tbody id="ct_body"></tbody>
      </table>
    </div>
  </div>

  {extract_panel}

</div><!-- end rightpanel -->

<!-- Expanded modal -->
<div id="ct_modal" style="
    display:none;position:fixed;inset:0;z-index:9999;
    background:rgba(0,0,0,0.45);
    align-items:center;justify-content:center;
">
  <div style="
      background:#fff;border-radius:8px;
      box-shadow:0 8px 40px rgba(0,0,0,0.3);
      width:90vw;max-width:1100px;
      max-height:85vh;
      display:flex;flex-direction:column;
      font-family:sans-serif;font-size:13px;
  ">
    <div style="padding:14px 18px;border-bottom:1px solid #ddd;display:flex;justify-content:space-between;align-items:center;">
      <span style="font-weight:bold;font-size:15px;">Clicked Values</span>
      <div style="display:flex;gap:6px;align-items:center;">
        <button onclick="copyClicks()" id="ct_modal_copybtn" style="
          padding:4px 14px;cursor:pointer;font-size:12px;
          background:#4a90e2;color:white;border:none;border-radius:4px;">Copy</button>
        <button onclick="closeModal()" style="
          padding:4px 14px;cursor:pointer;font-size:12px;
          background:#eee;border:1px solid #bbb;border-radius:4px;">Close</button>
      </div>
    </div>
    <div id="ct_modal_wrap" style="overflow:auto;padding:12px 18px;flex:1;">
      <table id="ct_modal_table" style="border-collapse:collapse;font-size:13px;width:100%;"></table>
    </div>
  </div>
</div>

<script>
(function() {
  var gd = document.getElementById('{div_id}');

  // ---- Y Axis Controls ----
  gd.on('plotly_afterplot', function() {
    var layout = gd.layout;
    if (layout && layout.yaxis && layout.yaxis.range) {
      var r = layout.yaxis.range;
      document.getElementById('ymin_in').value = parseFloat(r[0]).toPrecision(6);
      document.getElementById('ymax_in').value = parseFloat(r[1]).toPrecision(6);
    }
  });
  gd.on('plotly_relayout', function(ed) {
    if (ed['yaxis.range[0]'] !== undefined)
      document.getElementById('ymin_in').value = parseFloat(ed['yaxis.range[0]']).toPrecision(6);
    if (ed['yaxis.range[1]'] !== undefined)
      document.getElementById('ymax_in').value = parseFloat(ed['yaxis.range[1]']).toPrecision(6);
  });
  window.applyY = function() {
    var lo = parseFloat(document.getElementById('ymin_in').value);
    var hi = parseFloat(document.getElementById('ymax_in').value);
    if (!isNaN(lo) && !isNaN(hi))
      Plotly.relayout(gd, {'yaxis.range': [lo, hi], 'yaxis.autorange': false});
  };
  window.autoY = function() {
    Plotly.relayout(gd, {'yaxis.autorange': true});
  };
  ['ymin_in', 'ymax_in'].forEach(function(id) {
    document.getElementById(id).addEventListener('keydown', function(e) {
      if (e.key === 'Enter') window.applyY();
    });
  });

  // ---- Click Table ----
  var tableBuilt = false;

  function fmtTime(xVal) {
    var s = String(xVal);
    var m = s.match(/^(\\d{4}-\\d{2}-\\d{2})[T ](\\d{2}:\\d{2}:\\d{2}(\\.\\d+)?)/);
    return m ? m[1] + ' ' + m[2] : s;
  }

  var CELL = 'padding:4px 7px;border:1px solid #d0d0d0;white-space:nowrap;';
  var CELL_NUM = CELL + 'text-align:right;';
  var HEAD_CELL = CELL + 'background:#e8edf2;font-weight:600;position:sticky;top:0;';
  var HEAD_CELL_NUM = HEAD_CELL + 'text-align:right;';

  // Stored rows as arrays of strings for clipboard export (newest first)
  var rowData = [];
  var colHeaders = [];

  function buildHeader() {
    colHeaders = ['Time'].concat(gd.data.map(function(t) { return t.name; }));
    var thead = document.getElementById('ct_head');
    thead.innerHTML = '';
    var tr = document.createElement('tr');
    colHeaders.forEach(function(txt, i) {
      var th = document.createElement('th');
      th.textContent = txt;
      th.style.cssText = i === 0 ? HEAD_CELL : HEAD_CELL_NUM;
      tr.appendChild(th);
    });
    thead.appendChild(tr);
  }

  function addRow(points) {
    if (!tableBuilt) {
      buildHeader();
      document.getElementById('ct').style.display = 'table';
      document.getElementById('ct_empty').style.display = 'none';
      tableBuilt = true;
    }

    var yByCurve = {};
    points.forEach(function(pt) { yByCurve[pt.curveNumber] = pt.y; });

    var timeStr = fmtTime(points[0].x);
    var cells = [timeStr];
    gd.data.forEach(function(_, i) {
      var y = yByCurve[i];
      cells.push((y !== null && y !== undefined) ? parseFloat(y).toFixed(4) : '');
    });
    rowData.unshift(cells); // newest first

    var tbody = document.getElementById('ct_body');
    var tr = document.createElement('tr');
    tr.style.background = tbody.children.length % 2 === 0 ? '#fff' : '#f5f8ff';

    cells.forEach(function(val, i) {
      var td = document.createElement('td');
      td.textContent = val;
      td.style.cssText = i === 0 ? CELL : CELL_NUM;
      tr.appendChild(td);
    });

    tbody.insertBefore(tr, tbody.firstChild);
    document.getElementById('ct_wrap').scrollTop = 0;
  }

  window.clearClicks = function() {
    document.getElementById('ct_body').innerHTML = '';
    document.getElementById('ct_head').innerHTML = '';
    document.getElementById('ct').style.display = 'none';
    document.getElementById('ct_empty').style.display = 'block';
    tableBuilt = false;
    rowData = [];
    colHeaders = [];
  };

  window.copyClicks = function() {
    if (rowData.length === 0) return;
    var tsv = [colHeaders].concat(rowData).map(function(r) {
      return r.join('\t');
    }).join('\n');
    navigator.clipboard.writeText(tsv).then(function() {
      ['ct_copybtn', 'ct_modal_copybtn'].forEach(function(id) {
        var btn = document.getElementById(id);
        if (!btn) return;
        var orig = btn.textContent;
        btn.textContent = 'Copied!';
        setTimeout(function() { btn.textContent = orig; }, 1500);
      });
    });
  };

  window.expandClicks = function() {
    if (rowData.length === 0) return;
    // Rebuild the modal table from rowData
    var tbl = document.getElementById('ct_modal_table');
    tbl.innerHTML = '';
    // Header
    var thead = document.createElement('thead');
    var htr = document.createElement('tr');
    colHeaders.forEach(function(txt, i) {
      var th = document.createElement('th');
      th.textContent = txt;
      th.style.cssText = (i === 0 ? HEAD_CELL : HEAD_CELL_NUM) + 'font-size:13px;';
      htr.appendChild(th);
    });
    thead.appendChild(htr);
    tbl.appendChild(thead);
    // Body
    var tbody = document.createElement('tbody');
    rowData.forEach(function(cells, ri) {
      var tr = document.createElement('tr');
      tr.style.background = ri % 2 === 0 ? '#fff' : '#f5f8ff';
      cells.forEach(function(val, i) {
        var td = document.createElement('td');
        td.textContent = val;
        td.style.cssText = (i === 0 ? CELL : CELL_NUM) + 'font-size:13px;';
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
    tbl.appendChild(tbody);
    var modal = document.getElementById('ct_modal');
    modal.style.display = 'flex';
  };

  window.closeModal = function() {
    document.getElementById('ct_modal').style.display = 'none';
  };

  // Close on backdrop click
  document.getElementById('ct_modal').addEventListener('click', function(e) {
    if (e.target === this) window.closeModal();
  });

  // Close on Escape
  document.addEventListener('keydown', function(e) {
    if (e.key === 'Escape') window.closeModal();
  });

  gd.on('plotly_click', function(ev) {
    if (!ev || !ev.points || ev.points.length === 0) return;
    addRow(ev.points);
  });

})();
</script>
"""

# ---------------------------------------------------------------------------
# Extract range panel — injected by the web app only (not CLI).
# Placeholders: {session_token}, {div_id}, {series_options}
# ---------------------------------------------------------------------------
EXTRACT_PANEL_HTML = """
  <!-- Extract Time Range -->
  <div id="extractpanel" style="
      background: rgba(255,255,255,0.95);
      border: 1px solid #bbb;
      padding: 10px 12px;
      border-radius: 6px;
      box-shadow: 0 2px 8px rgba(0,0,0,0.15);
  ">
    <div style="font-weight:bold;margin-bottom:8px;">Extract Range</div>
    <div style="margin-bottom:6px;">
      <div style="font-size:11px;font-weight:600;color:#888;margin-bottom:2px;text-transform:uppercase;letter-spacing:.04em;">Series</div>
      <select id="ex_series" style="width:100%;padding:3px 5px;border:1px solid #ccc;border-radius:3px;font-size:12px;">
        {series_options}
      </select>
    </div>
    <div style="margin-bottom:6px;">
      <div style="font-size:11px;font-weight:600;color:#888;margin-bottom:2px;text-transform:uppercase;letter-spacing:.04em;">Start Time</div>
      <div style="display:flex;gap:4px;">
        <input id="ex_start" type="text" placeholder="click plot, then Set"
          style="flex:1;min-width:0;padding:3px 5px;border:1px solid #ccc;border-radius:3px;font-size:11px;">
        <button onclick="captureExStart()" title="Use last clicked time"
          style="padding:2px 7px;font-size:11px;background:#eee;border:1px solid #bbb;border-radius:3px;cursor:pointer;flex-shrink:0;">Set</button>
      </div>
    </div>
    <div style="margin-bottom:10px;">
      <div style="font-size:11px;font-weight:600;color:#888;margin-bottom:2px;text-transform:uppercase;letter-spacing:.04em;">End Time</div>
      <div style="display:flex;gap:4px;">
        <input id="ex_end" type="text" placeholder="click plot, then Set"
          style="flex:1;min-width:0;padding:3px 5px;border:1px solid #ccc;border-radius:3px;font-size:11px;">
        <button onclick="captureExEnd()" title="Use last clicked time"
          style="padding:2px 7px;font-size:11px;background:#eee;border:1px solid #bbb;border-radius:3px;cursor:pointer;flex-shrink:0;">Set</button>
      </div>
    </div>
    <button onclick="extractRange()"
      style="width:100%;padding:5px;background:#27ae60;color:white;border:none;border-radius:4px;font-size:12px;font-weight:600;cursor:pointer;">
      Extract &amp; Open Analysis
    </button>
  </div>

<script>
(function() {
  var SESSION_TOKEN = '{session_token}';
  var lastClickedX = null;
  var gd2 = document.getElementById('{div_id}');

  gd2.on('plotly_click', function(ev) {
    if (ev && ev.points && ev.points.length > 0) {
      lastClickedX = String(ev.points[0].x);
    }
  });

  window.captureExStart = function() {
    if (lastClickedX) document.getElementById('ex_start').value = lastClickedX;
  };
  window.captureExEnd = function() {
    if (lastClickedX) document.getElementById('ex_end').value = lastClickedX;
  };
  window.extractRange = function() {
    var series = document.getElementById('ex_series').value;
    var start  = document.getElementById('ex_start').value.trim();
    var end    = document.getElementById('ex_end').value.trim();
    if (!start || !end) { alert('Please set both start and end times (click the plot then press Set).'); return; }
    var form = document.createElement('form');
    form.method = 'POST';
    form.action = '/extract';
    form.target = '_blank';
    [['session_token', SESSION_TOKEN], ['series_label', series], ['t_start', start], ['t_end', end]].forEach(function(kv) {
      var inp = document.createElement('input');
      inp.type = 'hidden'; inp.name = kv[0]; inp.value = kv[1];
      form.appendChild(inp);
    });
    document.body.appendChild(form);
    form.submit();
    document.body.removeChild(form);
  };
})();
</script>
"""

# ---------------------------------------------------------------------------
# Analysis page — standalone HTML, served by /extract.
# Placeholders: {label}, {extracted_x}, {extracted_y}, {extracted_label}
# ---------------------------------------------------------------------------
ANALYSIS_PAGE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Analysis \u2013 {label}</title>
<script src="https://cdn.plot.ly/plotly-latest.min.js"></script>
<style>
* { box-sizing: border-box; margin: 0; padding: 0; }
body {
  display: flex; height: 100vh; overflow: hidden;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  background: #f5f6fa;
}
#plot-area { flex: 1; min-width: 0; }
#sidebar {
  width: 264px; flex-shrink: 0;
  background: #fff; border-left: 1px solid #ddd;
  display: flex; flex-direction: column;
  overflow-y: auto; padding: 12px; gap: 10px;
  font-size: 13px;
}
.panel {
  background: #f8f9fc; border: 1px solid #e0e4ec;
  border-radius: 6px; padding: 10px 12px;
}
.panel-title {
  font-weight: 700; font-size: 11px; color: #555;
  margin-bottom: 8px; text-transform: uppercase; letter-spacing: 0.05em;
  display: flex; align-items: center; gap: 5px;
}
.field-label {
  display: block; font-size: 10px; font-weight: 700; color: #888;
  margin-bottom: 3px; text-transform: uppercase; letter-spacing: 0.04em;
}
input[type=number], input[type=text] {
  width: 100%; padding: 4px 7px; border: 1px solid #ccc;
  border-radius: 4px; font-size: 12px; color: #333; outline: none;
}
input[type=number]:focus, input[type=text]:focus { border-color: #4a90e2; }
.row2 { display: flex; gap: 6px; margin-bottom: 6px; }
.half { flex: 1; min-width: 0; }
.btn-primary {
  width: 100%; padding: 6px; background: #4a90e2; color: white;
  border: none; border-radius: 4px; font-size: 12px; font-weight: 600; cursor: pointer;
}
.btn-primary:hover { background: #357abd; }
.btn-sm {
  padding: 3px 10px; font-size: 11px; background: #eee;
  border: 1px solid #bbb; border-radius: 3px; cursor: pointer;
}
.btn-sm:hover { background: #e0e0e0; }
.eq-display {
  font-family: monospace; font-size: 11px; color: #333;
  background: #eef4ff; border: 1px solid #c8d8f0; border-radius: 4px;
  padding: 5px 7px; margin-top: 6px; word-break: break-all; min-height: 28px;
  line-height: 1.4;
}
.eq-display:empty { display: none; }
.toggle-row {
  display: flex; align-items: center; gap: 7px; margin-bottom: 8px;
}
.toggle-row input[type=checkbox] { cursor: pointer; width: 14px; height: 14px; }
.toggle-row label { margin: 0; font-size: 12px; color: #333; cursor: pointer; }
.dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; flex-shrink: 0; }
.sep { border: none; border-top: 1px solid #e0e4ec; margin: 2px 0; }
</style>
</head>
<body>
<div id="plot-area"></div>
<div id="sidebar">

  <div style="display:flex;align-items:center;justify-content:space-between;padding-bottom:8px;border-bottom:1px solid #e0e4ec;">
    <span style="font-weight:700;font-size:14px;color:#1a1a2e;">Analysis</span>
    <a href="javascript:window.close()" style="font-size:12px;color:#4a90e2;text-decoration:none;">Close</a>
  </div>

  <div style="font-size:11px;color:#666;font-style:italic;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"
       title="{label}">{label}</div>

  <!-- Y Axis Bounds -->
  <div class="panel">
    <div class="panel-title">Y Axis</div>
    <div class="row2">
      <div class="half">
        <span class="field-label">Min</span>
        <input type="number" id="ay_min" step="any" placeholder="auto">
      </div>
      <div class="half">
        <span class="field-label">Max</span>
        <input type="number" id="ay_max" step="any" placeholder="auto">
      </div>
    </div>
    <div style="display:flex;gap:6px;">
      <button class="btn-primary" style="flex:1;" onclick="applyAY()">Apply</button>
      <button class="btn-sm" style="flex:1;" onclick="autoAY()">Auto</button>
    </div>
  </div>

  <!-- Extracted series fit -->
  <div class="panel">
    <div class="panel-title">
      <span class="dot" style="background:#4a90e2;"></span>
      Extracted Fit
    </div>
    <div class="toggle-row">
      <input type="checkbox" id="ex-fit-toggle" onchange="analysisUpdatePlot()">
      <label for="ex-fit-toggle">Enable fit</label>
    </div>
    <div class="row2">
      <div class="half">
        <span class="field-label">Fit X Min (s)</span>
        <input type="number" id="ex-xmin" step="any" placeholder="auto" oninput="analysisUpdatePlot()">
      </div>
      <div class="half">
        <span class="field-label">Fit X Max (s)</span>
        <input type="number" id="ex-xmax" step="any" placeholder="auto" oninput="analysisUpdatePlot()">
      </div>
    </div>
    <div class="eq-display" id="ex-eq"></div>
  </div>

  <!-- Reference CSV -->
  <div class="panel">
    <div class="panel-title">Reference CSV</div>
    <p style="font-size:11px;color:#888;margin-bottom:8px;line-height:1.4;">
      Expected columns:<br>
      <code style="font-size:11px;">Time (s) &nbsp; LOX (psi) &nbsp; Fuel (psi)</code>
    </p>
    <input type="file" id="ref-csv-input" accept=".csv,.tsv,.txt" style="display:none">
    <button class="btn-primary" onclick="document.getElementById('ref-csv-input').click()">Load CSV</button>
    <div id="ref-csv-name" style="font-size:11px;color:#888;margin-top:6px;line-height:1.4;"></div>
  </div>

  <!-- LOX -->
  <div class="panel" id="lox-panel" style="display:none;">
    <div class="panel-title">
      <span class="dot" style="background:#e74c3c;"></span>
      LOX (P_tank_O)
    </div>
    <div class="toggle-row">
      <input type="checkbox" id="lox-show" checked onchange="analysisUpdatePlot()">
      <label for="lox-show">Show data</label>
    </div>
    <hr class="sep">
    <div class="toggle-row" style="margin-top:6px;">
      <input type="checkbox" id="lox-fit-toggle" onchange="analysisUpdatePlot()">
      <label for="lox-fit-toggle">Enable fit</label>
    </div>
    <div class="row2">
      <div class="half">
        <span class="field-label">Fit X Min (s)</span>
        <input type="number" id="lox-xmin" step="any" placeholder="auto" oninput="analysisUpdatePlot()">
      </div>
      <div class="half">
        <span class="field-label">Fit X Max (s)</span>
        <input type="number" id="lox-xmax" step="any" placeholder="auto" oninput="analysisUpdatePlot()">
      </div>
    </div>
    <div class="eq-display" id="lox-eq"></div>
  </div>

  <!-- Fuel -->
  <div class="panel" id="fuel-panel" style="display:none;">
    <div class="panel-title">
      <span class="dot" style="background:#27ae60;"></span>
      Fuel (P_tank_F)
    </div>
    <div class="toggle-row">
      <input type="checkbox" id="fuel-show" checked onchange="analysisUpdatePlot()">
      <label for="fuel-show">Show data</label>
    </div>
    <hr class="sep">
    <div class="toggle-row" style="margin-top:6px;">
      <input type="checkbox" id="fuel-fit-toggle" onchange="analysisUpdatePlot()">
      <label for="fuel-fit-toggle">Enable fit</label>
    </div>
    <div class="row2">
      <div class="half">
        <span class="field-label">Fit X Min (s)</span>
        <input type="number" id="fuel-xmin" step="any" placeholder="auto" oninput="analysisUpdatePlot()">
      </div>
      <div class="half">
        <span class="field-label">Fit X Max (s)</span>
        <input type="number" id="fuel-xmax" step="any" placeholder="auto" oninput="analysisUpdatePlot()">
      </div>
    </div>
    <div class="eq-display" id="fuel-eq"></div>
  </div>

</div><!-- end sidebar -->

<script>
(function() {

  // --- Embedded data from server ---
  var extractedX     = {extracted_x};
  var extractedY     = {extracted_y};
  var extractedLabel = {extracted_label};

  // --- State ---
  var loxX = [], loxY = [], fuelX = [], fuelY = [];

  // --- Layout (shared, mutated for y-range) ---
  var layout = {
    xaxis: {
      title: 'Time (s)',
      rangeslider: {visible: true, thickness: 0.05},
    },
    yaxis: {title: 'Pressure (psi)', fixedrange: false},
    hovermode: 'x unified',
    margin: {t: 30, r: 20, b: 80, l: 60},
    dragmode: 'zoom',
    legend: {orientation: 'h', yanchor: 'bottom', y: 1.01, xanchor: 'left', x: 0},
  };

  // --- Fit model: P(t) = a * (1 - t/b)^c  (isentropic blowdown power law) ---
  // Fitted with Levenberg-Marquardt nonlinear least squares.
  // a = initial pressure, b = blowdown timescale (b > max t), c = polytropic exponent.

  // Solve a 3×3 linear system M*x = rhs via Gaussian elimination with partial pivoting.
  // Gaussian elimination with partial pivoting — works for any NxN system.
  function solveLinear(M, rhs) {
    var n = rhs.length;
    var A = M.map(function(r, i) { return r.slice().concat([rhs[i]]); });
    for (var col = 0; col < n; col++) {
      var best = col;
      for (var row = col+1; row < n; row++) {
        if (Math.abs(A[row][col]) > Math.abs(A[best][col])) best = row;
      }
      var tmp = A[col]; A[col] = A[best]; A[best] = tmp;
      if (Math.abs(A[col][col]) < 1e-30) return null;
      for (var row = col+1; row < n; row++) {
        var f = A[row][col] / A[col][col];
        for (var j = col; j <= n; j++) A[row][j] -= f * A[col][j];
      }
    }
    var x = new Array(n).fill(0);
    for (var i = n-1; i >= 0; i--) {
      x[i] = A[i][n];
      for (var j = i+1; j < n; j++) x[i] -= A[i][j]*x[j];
      x[i] /= A[i][i];
    }
    return x;
  }

  // Fit model: P(t) = a*(1 - t/b)^c + k
  // 4 parameters fitted with Levenberg-Marquardt.
  // a = pressure amplitude, b = blowdown timescale (b > max t),
  // c = polytropic exponent, k = residual pressure offset.
  function powerLawFit(xs, ys, xMin, xMax) {
    var xlo = (xMin !== null && xMin !== '') ? parseFloat(xMin) : -Infinity;
    var xhi = (xMax !== null && xMax !== '') ? parseFloat(xMax) : Infinity;
    var px = [], py = [];
    for (var i = 0; i < xs.length; i++) {
      if (xs[i] >= xlo && xs[i] <= xhi) { px.push(xs[i]); py.push(ys[i]); }
    }
    if (px.length < 4) return null;
    var n = px.length;
    var xmax = Math.max.apply(null, px);

    // Initial guess:
    // k ≈ last few points average (residual floor)
    var tail = Math.max(1, Math.floor(n * 0.05));
    var k = 0;
    for (var i = n-tail; i < n; i++) k += py[i];
    k /= tail;
    k *= 0.5;  // conservative: start at half the tail value
    // a = P(0) - k ≈ first value minus floor
    var a = Math.max(py[0] - k, 1e-6);
    var b = xmax * 2;
    // c via log-log regression (with k subtracted)
    var sumXY = 0, sumX2 = 0;
    for (var i = 0; i < n; i++) {
      var adj = py[i] - k;
      if (adj <= 0) continue;
      var lt = Math.log(1 - px[i]/b);
      var lp = Math.log(adj/a);
      if (!isFinite(lt) || !isFinite(lp)) continue;
      sumXY += lt*lp; sumX2 += lt*lt;
    }
    var c = sumX2 > 1e-12 ? sumXY/sumX2 : 1.2;
    if (c <= 0 || c > 50 || !isFinite(c)) c = 1.2;

    function modelVal(x_, a_, b_, c_, k_) {
      var t = 1 - x_/b_;
      return t > 0 ? a_*Math.pow(t, c_) + k_ : k_;
    }
    function cost(a_, b_, c_, k_) {
      var s = 0;
      for (var i = 0; i < n; i++) {
        var t = 1 - px[i]/b_;
        if (t <= 0) return Infinity;
        s += Math.pow(py[i] - (a_*Math.pow(t,c_) + k_), 2);
      }
      return s;
    }

    var NP = 4;
    var lambda = 0.01, prevCost = cost(a, b, c, k);

    for (var iter = 0; iter < 400; iter++) {
      var JtJ = [], Jtr = new Array(NP).fill(0);
      for (var p = 0; p < NP; p++) { JtJ.push(new Array(NP).fill(0)); }
      var valid = true;

      for (var ki = 0; ki < n; ki++) {
        var t = 1 - px[ki]/b;
        if (t <= 0) { valid = false; break; }
        var tc  = Math.pow(t, c);
        var tc1 = c > 0 ? Math.pow(t, c-1) : 0;
        var lnt = Math.log(t);
        var res = py[ki] - (a*tc + k);
        var jv = [
          -tc,                        // ∂r/∂a
          -a*c*px[ki]/(b*b)*tc1,      // ∂r/∂b
          -a*tc*lnt,                  // ∂r/∂c
          -1                          // ∂r/∂k
        ];
        for (var p = 0; p < NP; p++) {
          Jtr[p] += jv[p]*res;
          for (var q = 0; q < NP; q++) JtJ[p][q] += jv[p]*jv[q];
        }
      }
      if (!valid) { lambda = Math.min(lambda*10, 1e10); continue; }

      var Md = JtJ.map(function(row, i) {
        return row.map(function(v, j) { return i === j ? v*(1+lambda) : v; });
      });
      var neg_Jtr = Jtr.map(function(v) { return -v; });
      var delta = solveLinear(Md, neg_Jtr);
      if (!delta) { lambda = Math.min(lambda*10, 1e10); continue; }

      var a2 = a + delta[0];
      var b2 = b + delta[1];
      var c2 = c + delta[2];
      var k2 = k + delta[3];
      if (a2 <= 0)      a2 = a * 0.5;
      if (b2 <= xmax)   b2 = xmax * 1.001;
      if (c2 <= 0)      c2 = 0.01;
      // k is unconstrained (can be negative)

      var nc = cost(a2, b2, c2, k2);
      if (nc < prevCost) {
        a = a2; b = b2; c = c2; k = k2; prevCost = nc;
        lambda = Math.max(lambda * 0.3, 1e-12);
        if (prevCost < 1e-20) break;
      } else {
        lambda = Math.min(lambda * 10, 1e10);
      }
    }
    return {a: a, b: b, c: c, k: k};
  }

  function fitCurve(fit, xs, xMin, xMax) {
    var xlo = (xMin !== null && xMin !== '') ? parseFloat(xMin) : Math.min.apply(null, xs);
    var xhi = (xMax !== null && xMax !== '') ? parseFloat(xMax) : Math.max.apply(null, xs);
    xhi = Math.min(xhi, fit.b * 0.9999);
    if (isNaN(xlo) || isNaN(xhi) || xlo >= xhi) return null;
    var npts = 400, step = (xhi - xlo) / (npts - 1), fx = [], fy = [];
    for (var i = 0; i < npts; i++) {
      var x = xlo + i * step;
      var t = 1 - x / fit.b;
      if (t <= 0) break;
      fx.push(x);
      fy.push(fit.a * Math.pow(t, fit.c) + fit.k);
    }
    return fx.length >= 2 ? {x: fx, y: fy} : null;
  }

  function computeR2(xs, ys, fit, xMin, xMax) {
    var xlo = (xMin !== null && xMin !== '') ? parseFloat(xMin) : -Infinity;
    var xhi = (xMax !== null && xMax !== '') ? parseFloat(xMax) : Infinity;
    var px = [], py = [];
    for (var i = 0; i < xs.length; i++) {
      if (xs[i] >= xlo && xs[i] <= xhi) { px.push(xs[i]); py.push(ys[i]); }
    }
    if (px.length < 2) return null;
    var mean = py.reduce(function(s,v){return s+v;}, 0) / py.length;
    var ssTot = 0, ssRes = 0;
    for (var i = 0; i < px.length; i++) {
      var t = 1 - px[i]/fit.b;
      var pred = t > 0 ? fit.a*Math.pow(t, fit.c) + fit.k : fit.k;
      ssTot += Math.pow(py[i] - mean, 2);
      ssRes += Math.pow(py[i] - pred, 2);
    }
    return ssTot > 0 ? 1 - ssRes/ssTot : null;
  }

  // --- CSV parser (handles tab, comma, and whitespace delimiters) ---
  function parseRefCSV(text) {
    var lines = text.trim().split(/\\r?\\n/).filter(function(l) { return l.trim(); });
    if (lines.length < 2) return null;

    // Detect delimiter from header row
    var hdr = lines[0];
    var delim;
    if (hdr.indexOf('\\t') !== -1) delim = '\\t';
    else if (hdr.indexOf(',')  !== -1) delim = ',';
    else delim = null;  // whitespace-separated

    function splitRow(line) {
      if (delim) return line.split(delim).map(function(s) { return s.trim(); });
      // Try 2+ spaces first (preserves column names that have single spaces)
      var parts = line.trim().split(/  +/);
      if (parts.length >= 2) return parts.map(function(s) { return s.trim(); });
      return line.trim().split(/\\s+/);
    }

    var headers = splitRow(hdr);
    var ti = -1, li = -1, fi = -1;
    headers.forEach(function(h, idx) {
      var hl = h.toLowerCase();
      if (ti === -1 && hl.indexOf('time')  !== -1) ti = idx;
      else if (li === -1 && (hl.indexOf('lox') !== -1 || hl.indexOf('_o') !== -1)) li = idx;
      else if (fi === -1 && (hl.indexOf('fuel') !== -1 || hl.indexOf('_f') !== -1)) fi = idx;
    });
    if (ti === -1) return null;

    var lx = [], ly = [], fx = [], fy = [];
    for (var i = 1; i < lines.length; i++) {
      if (!lines[i].trim()) continue;
      var parts = splitRow(lines[i]);
      var t = parseFloat(parts[ti]);
      if (isNaN(t)) continue;
      if (li !== -1 && li < parts.length) { lx.push(t); ly.push(parseFloat(parts[li])); }
      if (fi !== -1 && fi < parts.length) { fx.push(t); fy.push(parseFloat(parts[fi])); }
    }
    return {loxX: lx, loxY: ly, fuelX: fx, fuelY: fy};
  }

  // --- Build traces and re-render ---
  // Assigned to both a local var (for IIFE-internal calls) and window (for inline HTML handlers)
  var updatePlot = window.analysisUpdatePlot = function() {
    var traces = [];

    // Helper: run power-law fit, add curve trace, update equation + R² display
    function maybeAddFit(xs, ys, xMinId, xMaxId, eqId, fitLabel, fitColor) {
      var xMin = document.getElementById(xMinId).value || null;
      var xMax = document.getElementById(xMaxId).value || null;
      var eqEl = document.getElementById(eqId);
      var fit = powerLawFit(xs, ys, xMin, xMax);
      if (fit) {
        var curve = fitCurve(fit, xs, xMin, xMax);
        if (curve) {
          traces.push({
            x: curve.x, y: curve.y, mode: 'lines',
            name: fitLabel,
            line: {color: fitColor, dash: 'dash', width: 2},
            hovertemplate: '<b>' + fitLabel + '</b><br>t: %{x:.3f} s<br>%{y:.4f}<extra></extra>'
          });
        }
        var r2 = computeR2(xs, ys, fit, xMin, xMax);
        var kSign = fit.k >= 0 ? ' + ' : ' \u2212 ';
        eqEl.innerHTML = 'P = ' + fit.a.toExponential(4)
          + ' &times; (1 &minus; t&nbsp;/&nbsp;' + fit.b.toFixed(4) + ')<sup>' + fit.c.toFixed(4) + '</sup>'
          + kSign + Math.abs(fit.k).toExponential(4)
          + (r2 !== null ? '<br>R&sup2; = ' + r2.toFixed(5) : '');
      } else {
        eqEl.textContent = 'Fit failed \u2014 need \u22653 points in range';
      }
    }

    // Extracted trace
    traces.push({
      x: extractedX, y: extractedY, mode: 'lines',
      name: extractedLabel,
      line: {color: '#4a90e2', width: 1.5},
      hovertemplate: '<b>' + extractedLabel + '</b><br>t: %{x:.3f} s<br>%{y:.4f} psi<extra></extra>'
    });
    if (document.getElementById('ex-fit-toggle').checked) {
      maybeAddFit(extractedX, extractedY, 'ex-xmin', 'ex-xmax', 'ex-eq',
                  extractedLabel + ' fit', '#1a5276');
    } else {
      document.getElementById('ex-eq').textContent = '';
    }

    // LOX data + optional fit
    if (loxX.length > 0) {
      if (document.getElementById('lox-show').checked) {
        traces.push({
          x: loxX, y: loxY, mode: 'lines',
          name: 'LOX (psi)',
          line: {color: '#e74c3c', width: 1.5},
          hovertemplate: '<b>LOX</b><br>t: %{x:.3f} s<br>%{y:.4f} psi<extra></extra>'
        });
        if (document.getElementById('lox-fit-toggle').checked) {
          maybeAddFit(loxX, loxY, 'lox-xmin', 'lox-xmax', 'lox-eq', 'LOX fit', '#c0392b');
        } else {
          document.getElementById('lox-eq').textContent = '';
        }
      } else {
        document.getElementById('lox-eq').textContent = '';
      }
    }

    // Fuel data + optional fit
    if (fuelX.length > 0) {
      if (document.getElementById('fuel-show').checked) {
        traces.push({
          x: fuelX, y: fuelY, mode: 'lines',
          name: 'Fuel (psi)',
          line: {color: '#27ae60', width: 1.5},
          hovertemplate: '<b>Fuel</b><br>t: %{x:.3f} s<br>%{y:.4f} psi<extra></extra>'
        });
        if (document.getElementById('fuel-fit-toggle').checked) {
          maybeAddFit(fuelX, fuelY, 'fuel-xmin', 'fuel-xmax', 'fuel-eq', 'Fuel fit', '#1e8449');
        } else {
          document.getElementById('fuel-eq').textContent = '';
        }
      } else {
        document.getElementById('fuel-eq').textContent = '';
      }
    }

    Plotly.react('plot-area', traces, layout, {
      scrollZoom: true, displayModeBar: true, displaylogo: false,
      toImageButtonOptions: {format: 'png', scale: 2}
    });
  }

  // --- Y-axis controls ---
  var plotDiv = document.getElementById('plot-area');
  window.applyAY = function() {
    var lo = parseFloat(document.getElementById('ay_min').value);
    var hi = parseFloat(document.getElementById('ay_max').value);
    if (!isNaN(lo) && !isNaN(hi)) {
      layout.yaxis.range = [lo, hi];
      layout.yaxis.autorange = false;
      updatePlot();
    }
  };
  window.autoAY = function() {
    delete layout.yaxis.range;
    layout.yaxis.autorange = true;
    updatePlot();
  };
  ['ay_min', 'ay_max'].forEach(function(id) {
    document.getElementById(id).addEventListener('keydown', function(e) {
      if (e.key === 'Enter') window.applyAY();
    });
  });

  // --- CSV file input ---
  var csvInput = document.getElementById('ref-csv-input');
  var csvStatus = document.getElementById('ref-csv-name');
  csvInput.addEventListener('change', function(e) {
    var file = e.target.files[0];
    if (!file) return;
    csvStatus.textContent = 'Reading \u2026';
    var reader = new FileReader();
    reader.onerror = function() {
      csvStatus.textContent = '\u26a0 Could not read file.';
    };
    reader.onload = function(ev) {
      var result;
      try { result = parseRefCSV(ev.target.result); } catch(err) { result = null; }
      // Reset so the same file can be re-loaded
      csvInput.value = '';
      if (!result) {
        csvStatus.textContent = '\u26a0 Parse failed \u2014 no Time column found.';
        return;
      }
      loxX = result.loxX; loxY = result.loxY;
      fuelX = result.fuelX; fuelY = result.fuelY;
      if (loxX.length === 0 && fuelX.length === 0) {
        csvStatus.textContent = '\u26a0 Loaded but found no LOX or Fuel data. Check column names.';
        return;
      }
      var info = file.name + ' \u2014 ';
      if (loxX.length > 0)  info += 'LOX: ' + loxX.length + ' pts  ';
      if (fuelX.length > 0) info += 'Fuel: ' + fuelX.length + ' pts';
      csvStatus.textContent = info;
      if (loxX.length > 0)  document.getElementById('lox-panel').style.display  = '';
      if (fuelX.length > 0) document.getElementById('fuel-panel').style.display = '';
      updatePlot();
    };
    reader.readAsText(file);
  });

  // --- Initial render ---
  updatePlot();

  // Set up Plotly event listeners AFTER initial render (plotDiv.on requires Plotly to be initialized)
  plotDiv.on('plotly_afterplot', function() {
    var ly = plotDiv.layout;
    if (ly && ly.yaxis && ly.yaxis.range) {
      document.getElementById('ay_min').value = parseFloat(ly.yaxis.range[0]).toPrecision(6);
      document.getElementById('ay_max').value = parseFloat(ly.yaxis.range[1]).toPrecision(6);
    }
  });
  plotDiv.on('plotly_relayout', function(ed) {
    if (ed['yaxis.range[0]'] !== undefined)
      document.getElementById('ay_min').value = parseFloat(ed['yaxis.range[0]']).toPrecision(6);
    if (ed['yaxis.range[1]'] !== undefined)
      document.getElementById('ay_max').value = parseFloat(ed['yaxis.range[1]']).toPrecision(6);
  });

})();
</script>
</body>
</html>
"""


def build_analysis_page(x_vals: list, y_vals: list, label: str) -> str:
    """Render the standalone analysis page with embedded extracted data."""
    return (
        ANALYSIS_PAGE_HTML
        .replace("{extracted_x}", json.dumps(x_vals))
        .replace("{extracted_y}", json.dumps(y_vals))
        .replace("{extracted_label}", json.dumps(label))
        .replace("{label}", label)
    )


# ---------------------------------------------------------------------------
# CSV loading
# ---------------------------------------------------------------------------

def load_csv(path: str, column_override: str | None = None) -> tuple[pd.DataFrame, str]:
    """Load a CSV file, auto-detect delimiter, parse timestamps.

    Returns (dataframe_with_time_and_pressure, pressure_column_name).
    """
    p = Path(path)
    if not p.exists():
        print(f"Error: file not found: {path}", file=sys.stderr)
        sys.exit(1)

    # Try auto-sniff first, fall back to explicit whitespace regex
    try:
        df = pd.read_csv(str(p), sep=None, engine="python")
        if len(df.columns) < 2:
            raise ValueError("too few columns after sniff")
    except Exception:
        df = pd.read_csv(str(p), sep=r"\s+", engine="python")

    if "time" not in df.columns:
        # Case-insensitive fallback
        col_map = {c.lower(): c for c in df.columns}
        if "time" in col_map:
            df = df.rename(columns={col_map["time"]: "time"})
        else:
            print(f"Error: no 'time' column found in {path}. Columns: {list(df.columns)}", file=sys.stderr)
            sys.exit(1)

    # Parse timestamps
    try:
        df["time"] = pd.to_datetime(df["time"], format="ISO8601")
    except Exception:
        df["time"] = pd.to_datetime(df["time"], infer_datetime_format=True)

    # Strip timezone info for consistent comparison across files
    if hasattr(df["time"].dt, "tz") and df["time"].dt.tz is not None:
        df["time"] = df["time"].dt.tz_localize(None)

    df = df.sort_values("time").reset_index(drop=True)

    # Determine pressure column
    if column_override:
        if column_override not in df.columns:
            print(f"Error: column '{column_override}' not in {path}. Available: {list(df.columns)}", file=sys.stderr)
            sys.exit(1)
        pressure_col = column_override
    else:
        non_time = [c for c in df.columns if c != "time"]
        if not non_time:
            print(f"Error: no data column found in {path}", file=sys.stderr)
            sys.exit(1)
        pressure_col = non_time[0]
        if len(non_time) > 1:
            print(f"Warning: {p.name} has multiple data columns {non_time}; plotting '{pressure_col}'. Use --column to override.")

    df[pressure_col] = pd.to_numeric(df[pressure_col], errors="coerce")
    return df[["time", pressure_col]], pressure_col


# ---------------------------------------------------------------------------
# Figure building
# ---------------------------------------------------------------------------

MAX_POINTS_PER_TRACE = 100_000

def build_figure(
    traces: list[tuple[pd.DataFrame, str, str]],  # (df, pressure_col, label)
    xmin: str | None,
    xmax: str | None,
    ymin: float | None,
    ymax: float | None,
    max_points: int | None = MAX_POINTS_PER_TRACE,
) -> go.Figure:
    fig = go.Figure()

    for df, pressure_col, label in traces:
        n = len(df)
        if max_points is not None and n > max_points:
            stride = math.ceil(n / max_points)
            df = df.iloc[::stride].copy()
            print(f"Warning: '{label}' downsampled from {n} to {len(df)} points (stride={stride}).")

        fig.add_trace(go.Scatter(
            x=df["time"],
            y=df[pressure_col],
            mode="lines",
            name=label,
            hovertemplate=(
                "<b>" + label + "</b><br>"
                "Time: %{x}<br>"
                "Pressure: %{y:.4f} psi"
                "<extra></extra>"
            ),
        ))

    # X axis
    x_range = None
    if xmin or xmax:
        x_range = [xmin or None, xmax or None]

    fig.update_xaxes(
        title_text="Time",
        type="date",
        range=x_range,
        rangeslider=dict(visible=True, thickness=0.05),
        rangeselector=dict(
            buttons=[
                dict(count=1,  label="1m",  step="minute", stepmode="backward"),
                dict(count=5,  label="5m",  step="minute", stepmode="backward"),
                dict(count=30, label="30m", step="minute", stepmode="backward"),
                dict(count=1,  label="1h",  step="hour",   stepmode="backward"),
                dict(count=6,  label="6h",  step="hour",   stepmode="backward"),
                dict(step="all", label="All"),
            ],
            bgcolor="#f0f0f0",
            activecolor="#4a90e2",
        ),
    )

    # Y axis
    y_range = None
    if ymin is not None or ymax is not None:
        y_range = [ymin, ymax]

    fig.update_yaxes(
        title_text="Pressure (psi)",
        range=y_range,
        fixedrange=False,
    )

    fig.update_layout(
        title="Pressure vs Time",
        hovermode="x unified",
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="left",
            x=0,
        ),
        margin=dict(t=80, r=250),  # right margin leaves room for right-side panel
        dragmode="zoom",           # default: box-zoom by dragging
    )

    return fig


# ---------------------------------------------------------------------------
# HTML rendering
# ---------------------------------------------------------------------------

DIV_ID = "pressure_plot"

def render_html(
    fig: go.Figure,
    output_path: str | None,
    no_browser: bool,
    offline: bool,
) -> None:
    include_js = True if offline else "cdn"

    config = {
        "scrollZoom": True,
        "displayModeBar": True,
        "modeBarButtonsToRemove": [],
        "displaylogo": False,
        "toImageButtonOptions": {"format": "png", "scale": 2},
    }

    html_str = pio.to_html(
        fig,
        full_html=True,
        include_plotlyjs=include_js,
        div_id=DIV_ID,
        config=config,
    )

    # Inject the floating right-side control panel (no extract panel in CLI mode)
    controls = RIGHT_PANEL_HTML.replace("{div_id}", DIV_ID).replace("{extract_panel}", "")
    html_str = html_str.replace("</body>", controls + "\n</body>")

    if output_path:
        Path(output_path).write_text(html_str, encoding="utf-8")
        print(f"Saved to {output_path}")

    if not no_browser:
        with tempfile.NamedTemporaryFile(suffix=".html", delete=False, mode="w", encoding="utf-8") as f:
            f.write(html_str)
            tmp = f.name
        webbrowser.open(f"file://{tmp}")
        print(f"Opened in browser (temp file: {tmp})")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Plot pressure vs time from one or more CSV files.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python plot.py run1.csv run2.csv
  python plot.py *.csv --ymin -1.0 --ymax 5.0
  python plot.py data.csv --xmin 2026-04-15T03:00:00 --xmax 2026-04-15T04:00:00
  python plot.py data.csv --output report.html --no-browser
  python plot.py data.csv --offline   # bundle plotly.js for offline use
        """,
    )
    parser.add_argument("files", nargs="+", metavar="CSV", help="CSV files to plot")
    parser.add_argument("--xmin", metavar="TIMESTAMP", help="Initial x-axis minimum (ISO 8601)")
    parser.add_argument("--xmax", metavar="TIMESTAMP", help="Initial x-axis maximum (ISO 8601)")
    parser.add_argument("--ymin", type=float, metavar="FLOAT", help="Initial y-axis minimum")
    parser.add_argument("--ymax", type=float, metavar="FLOAT", help="Initial y-axis maximum")
    parser.add_argument("--output", metavar="PATH", help="Save HTML output to this file")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open the browser")
    parser.add_argument("--offline", action="store_true", help="Bundle plotly.js (larger file, works offline)")
    parser.add_argument("--column", metavar="NAME", help="Override pressure column name (applied to all files)")

    args = parser.parse_args()

    if not args.output and args.no_browser:
        print("Error: --no-browser requires --output (nothing would be produced otherwise).", file=sys.stderr)
        sys.exit(1)

    traces = []
    for path in args.files:
        df, pressure_col = load_csv(path, args.column)
        label = Path(path).stem
        traces.append((df, pressure_col, label))
        print(f"Loaded {path}: {len(df)} rows, column '{pressure_col}'")

    fig = build_figure(traces, args.xmin, args.xmax, args.ymin, args.ymax)
    render_html(fig, args.output, args.no_browser, args.offline)


if __name__ == "__main__":
    main()
