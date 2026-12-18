import React, { useEffect, useState } from 'react';
import MapDashboard from '../components/MapDashboard';
import { getRisk, isBackendConfigured } from '../services/api';

/**
 * LiveMap page container.
 * Connects to the backend risk endpoint when VITE_API_BASE_URL is configured,
 * while preserving the Phase 1 OpenStreetMap + GeoJSON experience when offline.
 */
export default function LiveMap() {
  const [predictionOverrides, setPredictionOverrides] = useState(null);

  useEffect(() => {
    if (!isBackendConfigured()) return;

    let cancelled = false;
    getRisk()
      .then((data) => {
        if (cancelled || !data) return;
        const cells = Array.isArray(data.cells)
          ? data.cells
          : Array.isArray(data)
            ? data
            : null;
        if (!cells) return;

        const mapById = {};
        for (const item of cells) {
          if (item?.cellId) {
            mapById[item.cellId] = item;
          }
        }
        if (Object.keys(mapById).length > 0) {
          setPredictionOverrides(mapById);
        }
      })
      .catch(() => {
        // Keep baseline GeoJSON grid active if backend is unreachable.
      });

    return () => {
      cancelled = true;
    };
  }, []);

  return <MapDashboard predictionOverrides={predictionOverrides} />;
}
