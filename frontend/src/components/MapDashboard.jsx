import React, { useMemo, useState } from 'react';
import riskCellsRaw from '../data/risk_cells.geojson?raw';
import sensorsDataset from '../data/sensors.json';
import {
  RISK_CATEGORIES,
  RISK_CATEGORY_ORDER,
  resolveCategoryFromScore,
} from '../data/mapConfig';
import LocationSearch from './LocationSearch';
import RiskMap from './RiskMap';
import CellPopup from './CellPopup';

/**
 * Top-level MistMap Geospatial Risk Mapping Dashboard (Phase 1).
 */
export default function MapDashboard({ predictionOverrides = null }) {
  const gridData = useMemo(() => JSON.parse(riskCellsRaw), []);
  const sensors = sensorsDataset.sensors || [];

  const [selectedCell, setSelectedCell] = useState(null);
  const [hoveredCellId, setHoveredCellId] = useState(null);
  const [searchedLocation, setSearchedLocation] = useState(null);
  const [showGrid, setShowGrid] = useState(true);
  const [showSensors, setShowSensors] = useState(true);

  const categoryCounts = useMemo(() => {
    const counts = { VERY_HIGH: 0, HIGH: 0, MODERATE: 0, LOW: 0 };
    for (const feature of gridData.features || []) {
      const props = feature.properties || {};
      const override = predictionOverrides?.[props.cellId];
      const key =
        override?.riskCategory ||
        (typeof override?.riskScore === 'number'
          ? resolveCategoryFromScore(override.riskScore)
          : props.riskCategory);
      if (key && key in counts) {
        counts[key] += 1;
      }
    }
    return counts;
  }, [gridData, predictionOverrides]);

  return (
    <div className="mistmap-shell">
      <header className="mistmap-header">
        <div className="mistmap-brand">
          <div className="mistmap-logo" aria-hidden="true">
            <svg
              width="20"
              height="20"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.1"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M3 15h18" />
              <path d="M5 19h14" />
              <path d="M6.5 11a5.5 5.5 0 0 1 11 0" />
              <line x1="12" y1="2" x2="12" y2="4" />
            </svg>
          </div>
          <div className="mistmap-title-group">
            <div className="mistmap-title-row">
              <h1 className="mistmap-title">MistMap</h1>
              <span className="mistmap-phase-badge">Phase 1 · Map Foundation</span>
            </div>
            <p className="mistmap-subtitle">
              Delhi-NCR Winter Fog Prediction &amp; Geospatial Risk Intelligence
            </p>
          </div>
        </div>

        <div className="mistmap-header-meta">
          <div
            className="demo-pill"
            title="Simulated baseline grid and sensor data for Phase 1"
          >
            <span className="demo-dot" aria-hidden="true" />
            <span>DEMO DATA · Not Live Forecast</span>
          </div>
        </div>
      </header>

      <div className="mistmap-toolbar">
        <LocationSearch
          selectedLocation={searchedLocation}
          onSelectLocation={(loc) => setSearchedLocation(loc)}
          onClearLocation={() => setSearchedLocation(null)}
        />

        <div className="toolbar-controls">
          <button
            type="button"
            className={`layer-toggle-btn ${showGrid ? 'active' : ''}`}
            onClick={() => setShowGrid((prev) => !prev)}
            aria-pressed={showGrid}
          >
            Risk Grid ({gridData.features?.length || 0})
          </button>

          <button
            type="button"
            className={`layer-toggle-btn ${showSensors ? 'active' : ''}`}
            onClick={() => setShowSensors((prev) => !prev)}
            aria-pressed={showSensors}
          >
            Sensors ({sensors.length})
          </button>

          <div className="risk-summary-strip" aria-label="Grid cell risk distribution">
            {RISK_CATEGORY_ORDER.map((key) => {
              const cat = RISK_CATEGORIES[key];
              return (
                <span
                  key={key}
                  className="risk-count-chip"
                  style={{
                    backgroundColor: cat.badgeBg,
                    color: cat.badgeText,
                    borderColor: cat.badgeBorder,
                  }}
                  title={`${cat.label}: ${categoryCounts[key]} cells`}
                >
                  <span
                    className="risk-count-dot"
                    style={{ backgroundColor: cat.fillColor }}
                  />
                  {categoryCounts[key]}
                </span>
              );
            })}
          </div>
        </div>
      </div>

      <main className="mistmap-workspace">
        <RiskMap
          gridData={gridData}
          predictionOverrides={predictionOverrides}
          sensors={sensors}
          showGrid={showGrid}
          showSensors={showSensors}
          selectedCell={selectedCell}
          hoveredCellId={hoveredCellId}
          searchedLocation={searchedLocation}
          onSelectCell={(cell) => setSelectedCell(cell)}
          onHoverCell={(cellId) => setHoveredCellId(cellId)}
          onClearSearchMarker={() => setSearchedLocation(null)}
        />

        <CellPopup cell={selectedCell} onClose={() => setSelectedCell(null)} />
      </main>
    </div>
  );
}
