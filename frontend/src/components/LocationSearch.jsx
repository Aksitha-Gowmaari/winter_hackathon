
import React, { useEffect, useRef, useState } from 'react';
import { NCR_QUICK_CITIES, NOMINATIM_CONFIG } from '../data/mapConfig';

export default function LocationSearch({
  selectedLocation,
  onSelectLocation,
  onClearLocation,
  mapMode = 'ncr',
}) {
  const isIndiaMode = mapMode === 'india';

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

    abortRef.current?.abort();

    const controller = new AbortController();
    abortRef.current = controller;

    setIsLoading(true);
    setErrorMsg('');

    try {
      const params = new URLSearchParams({
        q: isIndiaMode ? `${trimmed}, India` : `${trimmed}, NCR, India`,
        format: 'jsonv2',
        addressdetails: '1',
        limit: String(NOMINATIM_CONFIG.limit),
        bounded: '0',
        countrycodes: NOMINATIM_CONFIG.countryCode,
      });

      if (!isIndiaMode && NOMINATIM_CONFIG.viewbox) {
        params.set('viewbox', NOMINATIM_CONFIG.viewbox);
      }

      const response = await fetch(
        `${NOMINATIM_CONFIG.endpoint}?${params.toString()}`,
        {
          signal: controller.signal,
          headers: { 'Accept-Language': 'en' },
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
        setErrorMsg(
          isIndiaMode
            ? 'No matching Indian locations found. Try another search.'
            : 'No matching Delhi-NCR locations found. Try a city below.'
        );
      }
    } catch (err) {
      if (err.name === 'AbortError') return;

      const fallbackMatches = !isIndiaMode
        ? NCR_QUICK_CITIES.filter((city) =>
            city.name.toLowerCase().includes(trimmed.toLowerCase())
          ).map((city) => ({
            id: `preset-${city.name}`,
            name: city.name,
            displayName: `${city.name}, Delhi-NCR, India`,
            lat: city.lat,
            lng: city.lng,
            source: 'preset',
          }))
        : [];

      setResults(fallbackMatches);
      setErrorMsg(
        fallbackMatches.length > 0
          ? 'Live geocoder unavailable; showing NCR city matches.'
          : 'Live geocoding request could not be completed. Please try again.'
      );
    } finally {
      if (abortRef.current === controller) {
        setIsLoading(false);
      }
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
  }, [query, mapMode]);

  const handleSubmit = (event) => {
    event.preventDefault();
    setIsOpen(true);
    runNominatimSearch(query);
  };

  const handlePickLocation = (location) => {
    setQuery(location.name);
    setIsOpen(false);
    onSelectLocation(location);
  };

  const handleClear = () => {
    abortRef.current?.abort();
    setQuery('');
    setResults([]);
    setErrorMsg('');
    setIsOpen(false);
    onClearLocation();
  };

  return (
    <div ref={wrapperRef} className="location-search-wrapper">
      <form
        className="location-search-form"
        onSubmit={handleSubmit}
        role="search"
      >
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
          onChange={(event) => {
            setQuery(event.target.value);
            setIsOpen(true);
          }}
          placeholder={
            isIndiaMode
              ? 'Search anywhere in India (Delhi, Mumbai, Chennai...)'
              : 'Search Delhi-NCR (Delhi, Gurugram, Noida...)'
          }
          aria-label={
            isIndiaMode ? 'Search locations in India' : 'Search locations in Delhi-NCR'
          }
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
          {!isIndiaMode && (
            <>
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
            </>
          )}

          {query.trim().length >= NOMINATIM_CONFIG.minQueryLength && (
            <>
              <div className="search-dropdown-section">Search Results</div>

              {isLoading && (
                <div className="search-status-msg">
                  Searching {isIndiaMode ? 'India' : 'Delhi-NCR'}...
                </div>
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

          <div className="search-attribution">
            {NOMINATIM_CONFIG.attribution}
          </div>
        </div>
      )}
    </div>
  );
}
