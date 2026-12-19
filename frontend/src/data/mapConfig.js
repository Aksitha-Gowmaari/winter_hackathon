
/**
 * MistMap Configuration & Risk Taxonomy
 * Supports India-wide geographical grid and Delhi-NCR demo map.
 */

// ==========================================
// INDIA-WIDE MAP CONFIGURATION
// ==========================================

export const INDIA_CENTER = [22.9734, 78.6569];
export const INDIA_INITIAL_ZOOM = 5;
export const INDIA_MIN_ZOOM = 4;
export const INDIA_MAX_ZOOM = 18;

export const INDIA_BOUNDS = [
  [6.0, 67.0],
  [38.5, 99.0],
];

// ==========================================
// DELHI-NCR MAP CONFIGURATION
// ==========================================

export const NCR_CENTER = [28.55, 77.265];
export const NCR_INITIAL_ZOOM = 10;
export const NCR_MIN_ZOOM = 9;
export const NCR_MAX_ZOOM = 18;

export const NCR_BOUNDS = [
  [28.32, 76.92],
  [28.78, 77.60],
];

// ==========================================
// MAP TILE CONFIGURATION
// ==========================================

export const OSM_TILE_URL =
  'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png';

export const OSM_ATTRIBUTION =
  '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

// ==========================================
// LOCATION SEARCH CONFIGURATION
// ==========================================

export const NOMINATIM_CONFIG = {
  endpoint: 'https://nominatim.openstreetmap.org/search',
  viewbox: '76.80,28.90,77.70,28.20',
  countryCode: 'in',
  limit: 6,
  debounceMs: 500,
  minQueryLength: 2,
  attribution: 'Search powered by OpenStreetMap Nominatim',
};

// ==========================================
// DELHI-NCR QUICK CITIES
// ==========================================

export const NCR_QUICK_CITIES = [
  { name: 'New Delhi', lat: 28.6139, lng: 77.209 },
  { name: 'Gurugram', lat: 28.4595, lng: 77.0266 },
  { name: 'Noida', lat: 28.5355, lng: 77.391 },
  { name: 'Greater Noida', lat: 28.4744, lng: 77.504 },
  { name: 'Ghaziabad', lat: 28.6692, lng: 77.4538 },
  { name: 'Faridabad', lat: 28.4089, lng: 77.3178 },
];

// ==========================================
// RISK CATEGORY CONFIGURATION
// ==========================================

export const RISK_CATEGORY_ORDER = [
  'VERY_HIGH',
  'HIGH',
  'MODERATE',
  'LOW',
];

export const RISK_CATEGORIES = {
  VERY_HIGH: {
    key: 'VERY_HIGH',
    colorLabel: 'Red',
    label: 'Very High Risk',
    shortLabel: 'Very High',
    scoreRange: '75 - 100',
    fillColor: '#DC2626',
    borderColor: '#991B1B',
    badgeBg: '#FEE2E2',
    badgeText: '#991B1B',
    badgeBorder: '#FCA5A5',
    advisory:
      'Dense fog conditions; severe visibility drop expected (< 50 m).',
  },

  HIGH: {
    key: 'HIGH',
    colorLabel: 'Orange',
    label: 'High Risk',
    shortLabel: 'High',
    scoreRange: '50 - 74',
    fillColor: '#EA580C',
    borderColor: '#9A3412',
    badgeBg: '#FFEDD5',
    badgeText: '#9A3412',
    badgeBorder: '#FDBA74',
    advisory:
      'Thick fog patches likely; exercise caution on expressways.',
  },

  MODERATE: {
    key: 'MODERATE',
    colorLabel: 'Yellow',
    label: 'Moderate Risk',
    shortLabel: 'Moderate',
    scoreRange: '25 - 49',
    fillColor: '#EAB308',
    borderColor: '#A16207',
    badgeBg: '#FEF9C3',
    badgeText: '#854D0E',
    badgeBorder: '#FDE047',
    advisory:
      'Shallow mist or haze; localized visibility reduction possible.',
  },

  LOW: {
    key: 'LOW',
    colorLabel: 'Green',
    label: 'Low Risk',
    shortLabel: 'Low',
    scoreRange: '0 - 24',
    fillColor: '#16A34A',
    borderColor: '#166534',
    badgeBg: '#DCFCE7',
    badgeText: '#166534',
    badgeBorder: '#86EFAC',
    advisory:
      'Clear to light mist; normal winter travel conditions.',
  },
};

// ==========================================
// RISK SCORE TO CATEGORY
// ==========================================

export function resolveCategoryFromScore(score) {
  if (score >= 75) return 'VERY_HIGH';
  if (score >= 50) return 'HIGH';
  if (score >= 25) return 'MODERATE';
  return 'LOW';
}

// ==========================================
// GRID CELL STYLING
// ==========================================

export function getRiskCellStyle(
  riskCategory,
  {
    isSelected = false,
    isHovered = false,
  } = {}
) {
  const category =
    RISK_CATEGORIES[riskCategory] || RISK_CATEGORIES.MODERATE;

  if (isSelected) {
    return {
      fillColor: category.fillColor,
      fillOpacity: 0.56,
      color: '#0F172A',
      weight: 3.5,
      opacity: 1,
      dashArray: '',
    };
  }

  if (isHovered) {
    return {
      fillColor: category.fillColor,
      fillOpacity: 0.48,
      color: '#0284C7',
      weight: 2.5,
      opacity: 0.95,
      dashArray: '',
    };
  }

  return {
    fillColor: category.fillColor,
    fillOpacity: 0.34,
    color: category.borderColor,
    weight: 1.4,
    opacity: 0.85,
    dashArray: '',
  };
}
