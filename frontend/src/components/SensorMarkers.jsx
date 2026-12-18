import React, { useMemo } from 'react';
import L from 'leaflet';
import { Marker, Popup } from 'react-leaflet';

function createSensorIcon() {
  return L.divIcon({
    className: 'sensor-div-icon',
    html: `
      <div class="sensor-pin" title="Environmental Sensor Station">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
          <path d="M12 20v-6" />
          <circle cx="12" cy="11" r="2" />
          <path d="M7.5 15.5a6.5 6.5 0 1 1 9 0" />
          <path d="M4.5 18.5a10.5 10.5 0 1 1 15 0" />
        </svg>
      </div>
    `,
    iconSize: [28, 28],
    iconAnchor: [14, 14],
    popupAnchor: [0, -14],
  });
}

/**
 * Renders environmental sensor markers across Delhi-NCR with reading popups.
 */
export default function SensorMarkers({ sensors = [] }) {
  const sensorIcon = useMemo(() => createSensorIcon(), []);

  return (
    <>
      {sensors.map((sensor) => (
        <Marker
          key={sensor.id}
          position={[sensor.lat, sensor.lng]}
          icon={sensorIcon}
        >
          <Popup>
            <div className="sensor-popup-card">
              <span className="sensor-popup-badge">
                {sensor.isDemo ? 'Demo Sensor Reading' : 'Live Sensor'}
              </span>
              <h3 className="sensor-popup-title">{sensor.name}</h3>
              <p className="sensor-popup-sub">{sensor.location}</p>
              <table className="sensor-popup-table">
                <tbody>
                  <tr>
                    <td>Sensor ID</td>
                    <td>{sensor.id}</td>
                  </tr>
                  <tr>
                    <td>Temperature</td>
                    <td>{sensor.temperatureC} °C</td>
                  </tr>
                  <tr>
                    <td>Relative Humidity</td>
                    <td>{sensor.humidityPct}%</td>
                  </tr>
                  <tr>
                    <td>Wind Speed</td>
                    <td>{sensor.windSpeedKmh} km/h</td>
                  </tr>
                  <tr>
                    <td>PM2.5 Level</td>
                    <td>{sensor.pm25} µg/m³</td>
                  </tr>
                  <tr>
                    <td>Last Updated</td>
                    <td>{sensor.lastUpdated}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </Popup>
        </Marker>
      ))}
    </>
  );
}
