
import React, { useMemo, useState, useEffect } from 'react';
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

export default function MapDashboard({ predictionOverrides = null }) {
  const ncrGridData = useMemo(() => JSON.parse(riskCellsRaw), []);

  const [indiaGridData, setIndiaGridData] = useState(null);
  const [indiaGridError, setIndiaGridError] = useState('');

  const sensors = sensorsDataset.sensors || [];

  const [mapMode, setMapMode] = useState('ncr');
  const [selectedCell, setSelectedCell] = useState(null);
  const [hoveredCellId, setHoveredCellId] = useState(null);
  const [searchedLocation, setSearchedLocation] = useState(null);
  const [showGrid, setShowGrid] = useState(true);
  const [showSensors, setShowSensors] = useState(true);

  const isIndiaMode = mapMode === 'india';
  const gridData = isIndiaMode ? indiaGridData : ncrGridData;

  useEffect(() => {
    if (!isIndiaMode || indiaGridData) return;

    let cancelled = false;

    import('../data/india_grid_clipped.geojson?raw')
      .then((module) => {
        if (!cancelled) {
          setIndiaGridData(JSON.parse(module.default));
          setIndiaGridError('');
        }
      })
      .catch((error) => {
        console.error('India grid loading failed:', error);
        if (!cancelled) {
          setIndiaGridError('Unable to load the India geographical grid.');
        }
      });

    return () => {
      cancelled = true;
    };
  }, [isIndiaMode, indiaGridData]);

  useEffect(() => {
    setSelectedCell(null);
    setHoveredCellId(null);
    setSearchedLocation(null);
    setShowGrid(true);
    setShowSensors(!isIndiaMode);
  }, [mapMode, isIndiaMode]);

  const categoryCounts = useMemo(() => {
    const counts = {
      VERY_HIGH: 0,
      HIGH: 0,
      MODERATE: 0,
      LOW: 0,
    };

    if (isIndiaMode || !gridData) return counts;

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
  }, [gridData, predictionOverrides, isIndiaMode]);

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
              <span className="mistmap-phase-badge">
                Phase 1 Â· Map Foundation
              </span>
            </div>

            <p className="mistmap-subtitle">
              {isIndiaMode
                ? 'India-wide Winter Fog Geospatial Monitoring'
                : 'Delhi-NCR Winter Fog Prediction & Geospatial Risk Intelligence'}
            </p>
          </div>
        </div>

        <div className="mistmap-header-meta">
          <div
            className="demo-pill"
            title="The geographical grid is not a live fog forecast"
          >
            <span className="demo-dot" aria-hidden="true" />
            <span>DEMO DATA Â· Not Live Forecast</span>
          </div>
        </div>
      </header>

      <div className="mistmap-toolbar">
        <div className="map-mode-switch" role="group" aria-label="Map coverage">
          <button
            type="button"
            className={`layer-toggle-btn ${isIndiaMode ? 'active' : ''}`}
            onClick={() => setMapMode('india')}
            aria-pressed={isIndiaMode}
          >
            India-wide Map
          </button>

          <button
            type="button"
            className={`layer-toggle-btn ${!isIndiaMode ? 'active' : ''}`}
            onClick={() => setMapMode('ncr')}
            aria-pressed={!isIndiaMode}
          >
            Delhi-NCR Demo
          </button>
        </div>

        <LocationSearch
          selectedLocation={searchedLocation}
          onSelectLocation={setSearchedLocation}
          onClearLocation={() => setSearchedLocation(null)}
          mapMode={mapMode}
        />

        <div className="toolbar-controls">
          <button
            type="button"
            className={`layer-toggle-btn ${showGrid ? 'active' : ''}`}
            onClick={() => setShowGrid((prev) => !prev)}
            aria-pressed={showGrid}
          >
            {isIndiaMode ? 'India Grid' : 'Risk Grid'} (
            {gridData?.features?.length || (isIndiaMode ? 'Loading...' : 0)})
          </button>

          {!isIndiaMode && (
            <button
              type="button"
              className={`layer-toggle-btn ${showSensors ? 'active' : ''}`}
              onClick={() => setShowSensors((prev) => !prev)}
              aria-pressed={showSensors}
            >
              Sensors ({sensors.length})
            </button>
          )}

          {!isIndiaMode && (
            <div
              className="risk-summary-strip"
              aria-label="Grid cell risk distribution"
            >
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
          )}
        </div>
      </div>

      {isIndiaMode && (
        <div className="india-grid-notice">
          {indiaGridError ||
            (indiaGridData
              ? `India-wide geographical grid Â· ${indiaGridData.features.length} cells Â· Fog predictions are not yet available for these cells.`
              : 'Loading India geographical grid...')}
        </div>
      )}

      <main className="mistmap-workspace">
        {isIndiaMode && !indiaGridData ? (
          <div className="india-grid-loading">
            {indiaGridError || 'Loading India map data...'}
          </div>
        ) : (
          <RiskMap
            gridData={gridData}
            predictionOverrides={isIndiaMode ? null : predictionOverrides}
            sensors={sensors}
            showGrid={showGrid}
            showSensors={!isIndiaMode && showSensors}
            mapMode={mapMode}
            selectedCell={selectedCell}
            hoveredCellId={hoveredCellId}
            searchedLocation={searchedLocation}
            onSelectCell={setSelectedCell}
            onHoverCell={setHoveredCellId}
            onClearSearchMarker={() => setSearchedLocation(null)}
          />
        )}

        <CellPopup
          cell={selectedCell}
          onClose={() => setSelectedCell(null)}
        />
      </main>
    </div>
  );
}
