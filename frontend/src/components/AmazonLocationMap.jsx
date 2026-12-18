
import { useEffect, useRef } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";

const AWS_REGION = import.meta.env.VITE_AWS_REGION;
const API_KEY = import.meta.env.VITE_LOCATION_API_KEY;

export default function AmazonLocationMap() {
  const mapContainer = useRef(null);
  const mapInstance = useRef(null);

  useEffect(() => {
    if (!mapContainer.current || mapInstance.current) return;

    if (!API_KEY || !AWS_REGION) {
      console.error("Amazon Location configuration is missing.");
      return;
    }

    const map = new maplibregl.Map({
      container: mapContainer.current,

      style: `https://maps.geo.${AWS_REGION}.amazonaws.com/v2/styles/Standard/descriptor?key=${API_KEY}`,

      center: [77.2090, 28.6139],

      zoom: 8,

      attributionControl: true
    });

    map.addControl(
      new maplibregl.NavigationControl(),
      "top-right"
    );

    map.on("load", () => {
      console.log("MistMap: Amazon Location map loaded!");

      new maplibregl.Marker({ color: "#16A36A" })
        .setLngLat([77.2090, 28.6139])
        .setPopup(
          new maplibregl.Popup().setText("Delhi - MistMap Pilot Region")
        )
        .addTo(map);
    });

    map.on("error", (event) => {
      console.error("Amazon Location map error:", event.error);
    });

    mapInstance.current = map;

    return () => {
      map.remove();
      mapInstance.current = null;
    };
  }, []);

  return (
    <div
      ref={mapContainer}
      style={{
        width: "100%",
        height: "100%",
        minHeight: "450px",
        borderRadius: "12px",
        overflow: "hidden"
      }}
    />
  );
}
