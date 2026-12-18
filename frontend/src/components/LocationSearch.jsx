import React, { useEffect, useRef, useState } from 'react';
import { NCR_QUICK_CITIES, NOMINATIM_CONFIG } from '../data/mapConfig';

/**
 * Delhi-NCR location search powered by OpenStreetMap Nominatim,
 * with quick city presets and clear-search support.
 */
export default function LocationSearch({
  selectedLocation,
  onSelectLocation,
  onClearLocation,
}) {
  const [query, setQuery] = useState('');
  const [results, setResults] = useState([]);
  const [isOpen, setIsOpen] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const wrapperRef = useRef(null);
  const abortRef = useRef(null);

  useEffect(() => {
    const handleOutsideClick = (event) => {
      if (wrapperRef.current && !wrapperRef.current.contains(event.target)) {
        setIsOpen(false);
      }
    };
    document.addEventListener('mousedown', handleOutsideClick);
    return () => document.removeEventListener('mousedown', handleOutsideClick);
  }, []);

  const runNominatimSearch = async (searchText) => {
    const trimmed = searchText.trim();
    if (trimmed.length < NOMINATIM_CONFIG.minQueryLength) {
      setResults([]);
      setErrorMsg('');
      return;
    }

    if (abortRef.current) {
      abortRef.current.abort();
    }
    const controller = new AbortController();
    abortRef.current = controller;

    setIsLoading(true);
    setErrorMsg('');

    try {
      const params = new URLSearchParams({
        q: `${trimmed}, NCR, India`,
        format: 'jsonv2',
        addressdetails: '1',
        limit: String(NOMINATIM_CONFIG.limit),
        viewbox: NOMINATIM_CONFIG.viewbox,
        bounded: '0',
        countrycodes: NOMINATIM_CONFIG.countryCode,
      });

      const response = await fetch(
        `${NOMINATIM_CONFIG.endpoint}?${params.toString()}`,
        {
          signal: controller.signal,
          headers: {
            'Accept-Language': 'en',
          },
        }
      );

      if (!response.ok) {
        throw new Error(`Geocoding service returned ${response.status}`);
      }

      const data = await response.json();
      const mapped = (Array.isArray(data) ? data : []).map((item) => ({
        id: String(item.place_id),
        name: item.name || item.display_name.split(',')[0],
        displayName: item.display_name,
        lat: parseFloat(item.lat),
        lng: parseFloat(item.lon),
        source: 'nominatim',
      }));

      setResults(mapped);
      if (mapped.length === 0) {
        setErrorMsg('No matching Delhi-NCR locations found. Try a city below.');
      }
    } catch (err) {
      if (err.name === 'AbortError') return;
      const fallbackMatches = NCR_QUICK_CITIES.filter((c) =>
        c.name.toLowerCase().includes(trimmed.toLowerCase())
      ).map((c) => ({
        id: `preset-${c.name}`,
        name: c.name,
        displayName: `${c.name}, Delhi-NCR, India`,
        lat: c.lat,
        lng: c.lng,
        source: 'preset',
      }));
      setResults(fallbackMatches);
      setErrorMsg(
        fallbackMatches.length > 0
          ? 'Live geocoder unavailable; showing NCR city matches.'
          : 'Live geocoding request could not be completed. Use quick cities below.'
      );
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    const trimmed = query.trim();
    if (trimmed.length < NOMINATIM_CONFIG.minQueryLength) {
      setResults([]);
      setErrorMsg('');
      setIsLoading(false);
      return;
    }

    const timer = setTimeout(() => {
      runNominatimSearch(trimmed);
    }, NOMINATIM_CONFIG.debounceMs);

    return () => clearTimeout(timer);
  }, [query]);

  const handleSubmit = (event) => {
    event.preventDefault();
    setIsOpen(true);
    runNominatimSearch(query);
  };

  const handlePickLocation = (loc) => {
    setQuery(loc.name);
    setIsOpen(false);
    onSelectLocation(loc);
  };

  const handleClear = () => {
    if (abortRef.current) {
      abortRef.current.abort();
    }
    setQuery('');
    setResults([]);
    setErrorMsg('');
    setIsOpen(false);
    onClearLocation();
  };

  return (
    <div ref={wrapperRef} className="location-search-wrapper">
      <form className="location-search-form" onSubmit={handleSubmit} role="search">
        <span className="search-icon" aria-hidden="true">
          <svg
            width="16"
            height="16"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.1"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <circle cx="11" cy="11" r="8" />
            <line x1="21" y1="21" x2="16.65" y2="16.65" />
          </svg>
        </span>

        <input
          type="text"
          className="location-search-input"
          value={query}
          onFocus={() => setIsOpen(true)}
          onChange={(e) => {
            setQuery(e.target.value);
            setIsOpen(true);
          }}
          placeholder="Search Delhi-NCR (Delhi, Gurugram, Noida, Ghaziabad, Faridabad)..."
          aria-label="Search locations in Delhi-NCR"
        />

        {(query || selectedLocation) && (
          <button
            type="button"
            className="search-clear-btn"
            onClick={handleClear}
            aria-label="Clear search"
          >
            Clear
          </button>
        )}

        <button type="submit" className="search-submit-btn">
          Search
        </button>
      </form>

      {isOpen && (
        <div className="search-dropdown" role="listbox" aria-label="Search suggestions">
          <div className="search-dropdown-section">Delhi-NCR Quick Cities</div>
          <div className="search-quick-cities">
            {NCR_QUICK_CITIES.map((city) => (
              <button
                key={city.name}
                type="button"
                className="quick-city-chip"
                onClick={() =>
                  handlePickLocation({
                    id: `city-${city.name}`,
                    name: city.name,
                    displayName: `${city.name}, Delhi-NCR`,
                    lat: city.lat,
                    lng: city.lng,
                    source: 'preset',
                  })
                }
              >
                {city.name}
              </button>
            ))}
          </div>

          {query.trim().length >= NOMINATIM_CONFIG.minQueryLength && (
            <>
              <div className="search-dropdown-section">Search Results</div>
              {isLoading && (
                <div className="search-status-msg">Searching Delhi-NCR...</div>
              )}
              {!isLoading && errorMsg && (
                <div className="search-status-msg error">{errorMsg}</div>
              )}
              {!isLoading &&
                results.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className="search-result-item"
                    onClick={() => handlePickLocation(item)}
                  >
                    <span className="search-result-title">{item.name}</span>
                    <span className="search-result-sub">{item.displayName}</span>
                  </button>
                ))}
            </>
          )}

          <div className="search-attribution">{NOMINATIM_CONFIG.attribution}</div>
        </div>
      )}
    </div>
  );
}
