import React from 'react';
import { RISK_CATEGORIES } from '../data/mapConfig';

/**
 * Side inspector panel displaying detailed fog-risk and meteorological
 * metrics for the currently selected Delhi-NCR grid cell.
 */
export default function CellPopup({ cell, onClose }) {
  if (!cell) return null;

  const category = RISK_CATEGORIES[cell.riskCategory] || RISK_CATEGORIES.MODERATE;

  return (
    <aside className="cell-inspector-panel" aria-label="Selected grid cell details">
      <div className="cell-inspector-header">
        <div>
          <span className="cell-id-tag">CELL {cell.cellId}</span>
          <h2 className="cell-area-title">{cell.areaName}</h2>
          <div className="cell-coords-text">
            {cell.lat.toFixed(4)}° N, {cell.lng.toFixed(4)}° E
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
        <div className="cell-risk-card">
          <div className="cell-risk-top">
            <span
              className="cell-risk-badge"
              style={{
                backgroundColor: category.badgeBg,
                color: category.badgeText,
                borderColor: category.badgeBorder,
              }}
            >
              {category.colorLabel} · {category.label}
            </span>
            <div className="cell-risk-score">
              {cell.riskScore}
              <span> / 100</span>
            </div>
          </div>

          <div className="risk-progress-track" aria-hidden="true">
            <div
              className="risk-progress-fill"
              style={{
                width: `${Math.min(100, Math.max(0, cell.riskScore))}%`,
                backgroundColor: category.fillColor,
              }}
            />
          </div>

          <p className="cell-advisory-text">{category.advisory}</p>
        </div>

        <div className="cell-metrics-grid">
          <div className="metric-box">
            <div className="metric-label">Cell ID</div>
            <div className="metric-value">{cell.cellId}</div>
          </div>
          <div className="metric-box">
            <div className="metric-label">Fog Risk Score</div>
            <div className="metric-value">{cell.riskScore} / 100</div>
          </div>
          <div className="metric-box">
            <div className="metric-label">Latitude</div>
            <div className="metric-value">{cell.lat.toFixed(4)}° N</div>
          </div>
          <div className="metric-box">
            <div className="metric-label">Longitude</div>
            <div className="metric-value">{cell.lng.toFixed(4)}° E</div>
          </div>
          <div className="metric-box">
            <div className="metric-label">Temperature</div>
            <div className="metric-value">{cell.temperatureC} °C</div>
          </div>
          <div className="metric-box">
            <div className="metric-label">Relative Humidity</div>
            <div className="metric-value">{cell.humidityPct}%</div>
          </div>
          <div className="metric-box">
            <div className="metric-label">Wind Speed</div>
            <div className="metric-value">{cell.windSpeedKmh} km/h</div>
          </div>
          <div className="metric-box">
            <div className="metric-label">Dew Point</div>
            <div className="metric-value">{cell.dewPointC} °C</div>
          </div>
          <div className="metric-box">
            <div className="metric-label">PM2.5 Level</div>
            <div className="metric-value">{cell.pm25} µg/m³</div>
          </div>
          <div className="metric-box">
            <div className="metric-label">Last Updated</div>
            <div className="metric-value" style={{ fontSize: '0.78rem' }}>
              {cell.lastUpdated}
            </div>
          </div>
        </div>

        <div className="cell-meta-footer">
          <strong>DEMO DATA NOTICE:</strong> Values shown for{' '}
          <strong>{cell.areaName}</strong> are simulated Phase 1 baseline figures and
          do not represent live meteorological or AI model predictions.
        </div>
      </div>
    </aside>
  );
}
