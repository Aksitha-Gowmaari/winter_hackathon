import React, { useEffect, useMemo, useRef } from 'react';
import { Polygon, Tooltip } from 'react-leaflet';
import { getRiskCellStyle, resolveCategoryFromScore } from '../data/mapConfig';

/**
 * Renders individual grid cell polygons from GeoJSON data.
 * Supports dynamic updates via optional predictionOverrides map for future AI integration.
 */
function GridCellPolygon({ feature, isSelected, isHovered, onSelectCell, onHoverCell }) {
  const polygonRef = useRef(null);
  const { properties, geometry } = feature;

  const positions = useMemo(() => {
    const outerRing = geometry?.coordinates?.[0] || [];
    return outerRing.map(([lng, lat]) => [lat, lng]);
  }, [geometry]);

  const pathOptions = useMemo(
    () => getRiskCellStyle(properties.riskCategory, { isSelected, isHovered }),
    [properties.riskCategory, isSelected, isHovered]
  );

  useEffect(() => {
    if (isSelected && polygonRef.current) {
      polygonRef.current.bringToFront();
    }
  }, [isSelected]);

  return (
    <Polygon
      ref={polygonRef}
      positions={positions}
      pathOptions={pathOptions}
      eventHandlers={{
        click: (event) => {
          event.originalEvent?.stopPropagation?.();
          onSelectCell(properties);
        },
        mouseover: () => onHoverCell(properties.cellId),
        mouseout: () => onHoverCell(null),
      }}
    >
      <Tooltip sticky direction="top" opacity={0.95}>
        <div style={{ fontSize: '12px', lineHeight: 1.35 }}>
          <strong>{properties.cellId}</strong> · {properties.areaName}
          <br />
          Score: <strong>{properties.riskScore}/100</strong>
        </div>
      </Tooltip>
    </Polygon>
  );
}

export default function RiskGrid({
  gridData,
  predictionOverrides = null,
  selectedCellId,
  hoveredCellId,
  onSelectCell,
  onHoverCell,
}) {
  const features = useMemo(() => {
    const baseFeatures = gridData?.features || [];
    if (!predictionOverrides) return baseFeatures;

    return baseFeatures.map((feature) => {
      const override = predictionOverrides[feature.properties.cellId];
      if (!override) return feature;

      const updatedScore =
        typeof override.riskScore === 'number'
          ? override.riskScore
          : feature.properties.riskScore;
      const updatedCategory =
        override.riskCategory || resolveCategoryFromScore(updatedScore);

      return {
        ...feature,
        properties: {
          ...feature.properties,
          ...override,
          riskScore: updatedScore,
          riskCategory: updatedCategory,
        },
      };
    });
  }, [gridData, predictionOverrides]);

  return (
    <>
      {features.map((feature) => {
        const cellId = feature.properties.cellId;
        return (
          <GridCellPolygon
            key={cellId}
            feature={feature}
            isSelected={selectedCellId === cellId}
            isHovered={hoveredCellId === cellId}
            onSelectCell={onSelectCell}
            onHoverCell={onHoverCell}
          />
        );
      })}
    </>
  );
}
