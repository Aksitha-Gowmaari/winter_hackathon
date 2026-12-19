
import React from 'react';
import { RISK_CATEGORIES } from '../data/mapConfig';

export default function CellPopup({ cell, onClose }) {
  if (!cell) return null;

  const hasPrediction =
    typeof cell.riskScore === 'number' &&
    Number.isFinite(cell.riskScore);

  const category = hasPrediction
    ? RISK_CATEGORIES[cell.riskCategory]
    : null;

  const latitude = cell.centerLat ?? cell.lat;
  const longitude = cell.centerLon ?? cell.lng;

  return (
    <aside className="cell-inspector-panel" aria-label="Selected grid cell details">
      <div className="cell-inspector-header">
        <div>
          <span className="cell-id-tag">CELL {cell.cellId}</span>
          <h2 className="cell-area-title">
            {cell.areaName || 'India Geographical Grid'}
          </h2>
          <div className="cell-coords-text">
            {latitude?.toFixed(4)}° N, {longitude?.toFixed(4)}° E
          </div>
        </div>

        <button
          type="button"
          className="cell-close-btn"
          onClick={onClose}
          title="Close cell inspector"
          aria-label="Close cell inspector"
        >
          ×
        </button>
      </div>

      <div className="cell-inspector-body">
        {hasPrediction ? (
          <div className="cell-risk-card">
            <div className="cell-risk-top">
              <span
                className="cell-risk-badge"
                style={{
                  backgroundColor: category?.badgeBg,
                  color: category?.badgeText,
                  borderColor: category?.badgeBorder,
                }}
              >
                {category?.label || 'Prediction available'}
              </span>

              <div className="cell-risk-score">
                {cell.riskScore}
                <span> / 100</span>
              </div>
            </div>

            <p className="cell-advisory-text">
              {category?.advisory || 'Risk prediction available.'}
            </p>
          </div>
        ) : (
          <div className="cell-risk-card">
            <div className="cell-risk-top">
              <span className="cell-risk-badge">
                Geographical Grid Only
              </span>
            </div>

            <p className="cell-advisory-text">
              AI fog-risk prediction is not available for this cell yet.
            </p>
          </div>
        )}

        <div className="cell-metrics-grid">
          <div className="metric-box">
            <div className="metric-label">Cell ID</div>
            <div className="metric-value">{cell.cellId}</div>
          </div>

          <div className="metric-box">
            <div className="metric-label">Grid Spacing</div>
            <div className="metric-value">
              {cell.gridSpacingDegrees ?? '—'}°
            </div>
          </div>

          <div className="metric-box">
            <div className="metric-label">Latitude</div>
            <div className="metric-value">
              {latitude?.toFixed(4)}° N
            </div>
          </div>

          <div className="metric-box">
            <div className="metric-label">Longitude</div>
            <div className="metric-value">
              {longitude?.toFixed(4)}° E
            </div>
          </div>

          <div className="metric-box">
            <div className="metric-label">Data Status</div>
            <div className="metric-value">
              {cell.dataStatus || 'Not specified'}
            </div>
          </div>

          <div className="metric-box">
            <div className="metric-label">Fog Prediction</div>
            <div className="metric-value">
              {hasPrediction ? `${cell.riskScore}/100` : 'Not available'}
            </div>
          </div>
        </div>

        <div className="cell-meta-footer">
          <strong>DATA NOTICE:</strong> Geographical grid information only.
          Weather measurements and AI risk predictions will appear when
          validated data and trained models are integrated.
        </div>
      </div>
    </aside>
  );
}
