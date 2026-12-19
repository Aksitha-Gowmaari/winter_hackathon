
import React, { useEffect, useMemo } from 'react';
import L from 'leaflet';

import {
  MapContainer,
  Marker,
  Popup,
  TileLayer,
  useMap,
  useMapEvents,
} from 'react-leaflet';

import {
  INDIA_CENTER,
  INDIA_INITIAL_ZOOM,
  INDIA_MAX_ZOOM,
  INDIA_MIN_ZOOM,
  NCR_CENTER,
  NCR_INITIAL_ZOOM,
  NCR_MAX_ZOOM,
  NCR_MIN_ZOOM,
  OSM_ATTRIBUTION,
  OSM_TILE_URL,
} from '../data/mapConfig';

import RiskGrid from './RiskGrid';
import SensorMarkers from './SensorMarkers';
import MapControls from './MapControls';
import RiskLegend from './RiskLegend';

function createSearchMarkerIcon() {
  return L.divIcon({
    className: 'search-div-icon',
    html: '<div class="search-pin"><div class="search-pin-inner"></div></div>',
    iconSize: [30, 30],
    iconAnchor: [15, 30],
    popupAnchor: [0, -28],
  });
}

function MapViewController({
  searchedLocation,
  hasInspectorOpen,
  onMapBackgroundClick,
}) {
  const map = useMap();

  useEffect(() => {
    if (searchedLocation) {
      map.flyTo(
        [searchedLocation.lat, searchedLocation.lng],
        13,
        { duration: 0.85 }
      );
    }
  }, [map, searchedLocation]);

  useEffect(() => {
    const timer = setTimeout(() => {
      map.invalidateSize({ animate: true });
    }, 150);

    return () => clearTimeout(timer);
  }, [map, hasInspectorOpen]);

  useMapEvents({
    click: () => {
      onMapBackgroundClick?.();
    },
  });

  return null;
}

export default function RiskMap({
  gridData,
  predictionOverrides,
  sensors,
  showGrid,
  showSensors,
  selectedCell,
  hoveredCellId,
  searchedLocation,
  onSelectCell,
  onHoverCell,
  onClearSearchMarker,
  mapMode = 'ncr',
}) {
  const searchIcon = useMemo(
    () => createSearchMarkerIcon(),
    []
  );

  const isIndiaMode = mapMode === 'india';

  const center = isIndiaMode
    ? INDIA_CENTER
    : NCR_CENTER;

  const initialZoom = isIndiaMode
    ? INDIA_INITIAL_ZOOM
    : NCR_INITIAL_ZOOM;

  const minZoom = isIndiaMode
    ? INDIA_MIN_ZOOM
    : NCR_MIN_ZOOM;

  const maxZoom = isIndiaMode
    ? INDIA_MAX_ZOOM
    : NCR_MAX_ZOOM;

  return (
    <div className="map-stage">
      <div className="map-instruction-pill">
        <span>
          {isIndiaMode
            ? 'India-Wide Geographical Grid'
            : 'Delhi-NCR Fog Risk Grid'}
        </span>

        <span>·</span>

        <span>
          Click any cell or sensor marker to inspect
        </span>
      </div>

      <MapContainer
        key={mapMode}
        center={center}
        zoom={initialZoom}
        minZoom={minZoom}
        maxZoom={maxZoom}
        zoomControl={false}
        scrollWheelZoom={true}
        className="mistmap-leaflet-container"
      >
        <TileLayer
          url={OSM_TILE_URL}
          attribution={OSM_ATTRIBUTION}
        />

        <MapViewController
          searchedLocation={searchedLocation}
          hasInspectorOpen={Boolean(selectedCell)}
          onMapBackgroundClick={() => onSelectCell(null)}
        />

        {showGrid && (
          <RiskGrid
            gridData={gridData}
            predictionOverrides={predictionOverrides}
            selectedCellId={selectedCell?.cellId || null}
            hoveredCellId={hoveredCellId}
            onSelectCell={onSelectCell}
            onHoverCell={onHoverCell}
          />
        )}

        {showSensors && !isIndiaMode && (
          <SensorMarkers sensors={sensors} />
        )}

        {searchedLocation && (
          <Marker
            position={[
              searchedLocation.lat,
              searchedLocation.lng,
            ]}
            icon={searchIcon}
          >
            <Popup>
              <div className="sensor-popup-card">
                <span className="sensor-popup-badge">
                  Searched Location
                </span>

                <h3 className="sensor-popup-title">
                  {searchedLocation.name}
                </h3>

                <p className="sensor-popup-sub">
                  {searchedLocation.displayName}
                </p>

                <table className="sensor-popup-table">
                  <tbody>
                    <tr>
                      <td>Latitude</td>
                      <td>
                        {searchedLocation.lat.toFixed(4)}° N
                      </td>
                    </tr>

                    <tr>
                      <td>Longitude</td>
                      <td>
                        {searchedLocation.lng.toFixed(4)}° E
                      </td>
                    </tr>
                  </tbody>
                </table>

                <button
                  type="button"
                  onClick={onClearSearchMarker}
                  style={{
                    marginTop: '8px',
                    width: '100%',
                    padding: '5px 8px',
                    border: '1px solid #cbd5e1',
                    borderRadius: '6px',
                    background: '#f8fafc',
                    color: '#0f172a',
                    fontSize: '12px',
                    fontWeight: 600,
                    cursor: 'pointer',
                  }}
                >
                  Remove Marker
                </button>
              </div>
            </Popup>
          </Marker>
        )}

        <MapControls />

        {!isIndiaMode && <RiskLegend />}
      </MapContainer>
    </div>
  );
}
