import React, { useEffect, useRef, useState } from 'react';
import L from 'leaflet';
import { useMap, useMapEvents } from 'react-leaflet';
import { NCR_BOUNDS } from '../data/mapConfig';

/**
 * Custom GeoCommand map zoom and reset controls bound directly to the active Leaflet map.
 */
export default function MapControls() {
  const map = useMap();
  const containerRef = useRef(null);
  const [zoomLevel, setZoomLevel] = useState(() => map.getZoom());

  useMapEvents({
    zoomend: () => {
      setZoomLevel(map.getZoom());
    },
  });

  useEffect(() => {
    if (containerRef.current) {
      L.DomEvent.disableClickPropagation(containerRef.current);
      L.DomEvent.disableScrollPropagation(containerRef.current);
    }
  }, []);

  const handleZoomIn = () => {
    map.zoomIn();
  };

  const handleZoomOut = () => {
    map.zoomOut();
  };

  const handleResetView = () => {
    map.flyToBounds(NCR_BOUNDS, { padding: [18, 18], duration: 0.7 });
  };

  return (
    <div
      ref={containerRef}
      className="map-controls-panel"
      role="group"
      aria-label="Map zoom and view controls"
    >
      <div className="map-zoom-badge" title="Current zoom level">
        Z{zoomLevel}
      </div>
      <button
        type="button"
        className="map-ctrl-btn"
        onClick={handleZoomIn}
        title="Zoom in"
        aria-label="Zoom in"
      >
        +
      </button>
      <button
        type="button"
        className="map-ctrl-btn"
        onClick={handleZoomOut}
        title="Zoom out"
        aria-label="Zoom out"
      >
        −
      </button>
      <button
        type="button"
        className="map-ctrl-btn"
        onClick={handleResetView}
        title="Reset view to Delhi-NCR"
        aria-label="Reset view to Delhi-NCR"
      >
        <svg
          width="15"
          height="15"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2.1"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <circle cx="12" cy="12" r="7" />
          <line x1="12" y1="2" x2="12" y2="5" />
          <line x1="12" y1="19" x2="12" y2="22" />
          <line x1="2" y1="12" x2="5" y2="12" />
          <line x1="19" y1="12" x2="22" y2="12" />
        </svg>
      </button>
    </div>
  );
}
