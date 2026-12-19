
import React, { useEffect, useMemo, useRef } from 'react';
import { Polygon, Tooltip } from 'react-leaflet';
import {
  getRiskCellStyle,
  resolveCategoryFromScore,
} from '../data/mapConfig';

function convertRing(ring) {
  return ring.map(([lng, lat]) => [lat, lng]);
}

function convertGeometry(geometry) {
  if (!geometry?.coordinates) return [];

  if (geometry.type === 'Polygon') {
    return geometry.coordinates.map(convertRing);
  }

  if (geometry.type === 'MultiPolygon') {
    return geometry.coordinates.map((polygon) =>
      polygon.map(convertRing)
    );
  }

  console.warn('Unsupported grid geometry:', geometry.type);
  return [];
}

function GridCellPolygon({
  feature,
  isSelected,
  isHovered,
  onSelectCell,
  onHoverCell,
}) {
  const polygonRef = useRef(null);

  const properties = feature?.properties || {};
  const geometry = feature?.geometry;

  const positions = useMemo(
    () => convertGeometry(geometry),
    [geometry]
  );

  const hasPrediction =
    typeof properties.riskScore === 'number' &&
    Number.isFinite(properties.riskScore);

  const pathOptions = useMemo(() => {
    if (!hasPrediction) {
      return {
        fillColor: '#94A3B8',
        fillOpacity: isSelected ? 0.35 : isHovered ? 0.25 : 0.10,
        color: isSelected
          ? '#0F172A'
          : isHovered
            ? '#0284C7'
            : '#64748B',
        weight: isSelected ? 2.5 : isHovered ? 2 : 0.7,
        opacity: 0.7,
      };
    }

    return getRiskCellStyle(properties.riskCategory, {
      isSelected,
      isHovered,
    });
  }, [
    hasPrediction,
    properties.riskCategory,
    isSelected,
    isHovered,
  ]);

  useEffect(() => {
    if (isSelected && polygonRef.current) {
      polygonRef.current.bringToFront();
    }
  }, [isSelected]);

  if (!feature || !properties.cellId || !positions.length) {
    return null;
  }

  return (
    <Polygon
      ref={polygonRef}
      positions={positions}
      pathOptions={pathOptions}
      eventHandlers={{
        click: (event) => {
          event.originalEvent?.stopPropagation?.();

          onSelectCell({
            ...properties,
            lat: properties.centerLat,
            lng: properties.centerLon,
          });
        },
        mouseover: () => onHoverCell(properties.cellId),
        mouseout: () => onHoverCell(null),
      }}
    >
      <Tooltip sticky direction="top" opacity={0.95}>
        <div style={{ fontSize: '12px', lineHeight: 1.5 }}>
          <strong>{properties.cellId}</strong>
          <br />
          Centre: {properties.centerLat?.toFixed(4)}°,{' '}
          {properties.centerLon?.toFixed(4)}°
          <br />
          {hasPrediction
            ? `Risk score: ${properties.riskScore}/100`
            : 'Fog prediction: Not available'}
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
        override.riskCategory ||
        (typeof updatedScore === 'number'
          ? resolveCategoryFromScore(updatedScore)
          : null);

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
      {features.filter(Boolean).map((feature) => {
        const cellId = feature.properties?.cellId;

        if (!cellId) return null;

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
