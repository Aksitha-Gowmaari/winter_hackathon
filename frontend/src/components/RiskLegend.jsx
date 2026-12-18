import React, { useEffect, useRef, useState } from 'react';
import L from 'leaflet';
import { RISK_CATEGORIES, RISK_CATEGORY_ORDER } from '../data/mapConfig';

/**
 * Floating four-tier fog risk legend positioned inside the map container.
 */
export default function RiskLegend() {
  const [collapsed, setCollapsed] = useState(false);
  const cardRef = useRef(null);

  useEffect(() => {
    if (cardRef.current) {
      L.DomEvent.disableClickPropagation(cardRef.current);
      L.DomEvent.disableScrollPropagation(cardRef.current);
    }
  }, []);

  return (
    <aside
      ref={cardRef}
      className="risk-legend-card"
      aria-label="Fog risk classification legend"
    >
      <div className="risk-legend-header">
        <h2 className="risk-legend-title">Fog Risk Index</h2>
        <button
          type="button"
          className="risk-legend-toggle"
          onClick={() => setCollapsed((prev) => !prev)}
          aria-expanded={!collapsed}
        >
          {collapsed ? 'Show' : 'Hide'}
        </button>
      </div>

      {!collapsed && (
        <>
          <ul className="risk-legend-list">
            {RISK_CATEGORY_ORDER.map((key) => {
              const item = RISK_CATEGORIES[key];
              return (
                <li key={item.key} className="risk-legend-item">
                  <div className="risk-legend-left">
                    <span
                      className="risk-legend-swatch"
                      style={{
                        backgroundColor: item.fillColor,
                        borderColor: item.borderColor,
                        opacity: 0.85,
                      }}
                    />
                    <span className="risk-legend-name">
                      {item.colorLabel} – {item.label}
                    </span>
                  </div>
                  <span className="risk-legend-range">{item.scoreRange}</span>
                </li>
              );
            })}
          </ul>
          <div className="risk-legend-footer">
            Demo risk grid · Click any cell to inspect
          </div>
        </>
      )}
    </aside>
  );
}
