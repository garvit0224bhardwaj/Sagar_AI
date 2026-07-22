import { useEffect, useState } from 'react';
import { MapContainer, TileLayer, Marker, Popup, Polyline, CircleMarker } from 'react-leaflet';
import 'leaflet/dist/leaflet.css';
import L from 'leaflet';
import { fetchPorts, fetchChokepoints, fetchAlternativeRoutes } from '../services/api';

// Fix Leaflet's default icon path issues
delete (L.Icon.Default.prototype as any)._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-icon-2x.png',
  iconUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-icon.png',
  shadowUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-shadow.png',
});

const SHADOW_URL = 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.7.1/images/marker-shadow.png';
const MARKER_BASE = 'https://raw.githubusercontent.com/pointhi/leaflet-color-markers/master/img';

/** Safe / Operational port — blue */
const portIconSafe = new L.Icon({
  iconUrl:     `${MARKER_BASE}/marker-icon-blue.png`,
  shadowUrl:   SHADOW_URL,
  iconSize:    [25, 41],
  iconAnchor:  [12, 41],
  popupAnchor: [1, -34],
  shadowSize:  [41, 41],
});

/** Critical / Exposed port — red */
const portIconAffected = new L.Icon({
  iconUrl:     `${MARKER_BASE}/marker-icon-red.png`,
  shadowUrl:   SHADOW_URL,
  iconSize:    [25, 41],
  iconAnchor:  [12, 41],
  popupAnchor: [1, -34],
  shadowSize:  [41, 41],
});

/** Chokepoint marker — orange */
const chokepointIcon = new L.Icon({
  iconUrl:     `${MARKER_BASE}/marker-icon-orange.png`,
  shadowUrl:   SHADOW_URL,
  iconSize:    [25, 41],
  iconAnchor:  [12, 41],
  popupAnchor: [1, -34],
  shadowSize:  [41, 41],
});

// Hardcoded primary corridor waypoints
const PRIMARY_CORRIDORS: Record<string, [number, number][]> = {
  hormuz: [
    [18.95, 72.95],    // JNPA
    [22.84, 69.72],    // Mundra
    [26.5667, 56.25],  // Hormuz
  ],
  red_sea_suez: [
    [18.95, 72.95],      // JNPA
    [12.5833, 43.3333],  // Bab-el-Mandeb
    [27.5, 34.0],        // Red Sea / Suez
  ],
  malacca: [
    [13.08, 80.30],  // Chennai
    [1.43, 103.23],  // Malacca Strait
  ],
};

interface MapProps {
  activeCorridor:    string;
  isManualMode:      boolean;
  activeAlternatives: string[];
  /** Raw port IDs from impact_summary.ports_affected — used for red pin coloring */
  portsAffected:     string[];
}

export default function GeospatialMap({
  activeCorridor,
  isManualMode,
  activeAlternatives,
  portsAffected,
}: MapProps) {
  const [ports,      setPorts]      = useState<any>({});
  const [chokepoints, setChokepoints] = useState<any>({});
  const [altRoutes,  setAltRoutes]  = useState<any>({});

  useEffect(() => {
    Promise.all([fetchPorts(), fetchChokepoints(), fetchAlternativeRoutes()]).then(
      ([pData, cData, aData]) => {
        setPorts(pData.ports || {});
        setChokepoints(cData.chokepoints || {});
        setAltRoutes(aData.alternatives || {});
      }
    );
  }, []);

  // Normalise the affected set to lowercase for reliable comparison
  const affectedSet = new Set(
    portsAffected.map(id => id.trim().toLowerCase())
  );

  const isPortAffected = (port: any): boolean => {
    const id = (port.id ?? '').toLowerCase();
    const name = (port.display_name ?? '').toLowerCase().replace(/\s+/g, '_');
    return affectedSet.has(id) || affectedSet.has(name);
  };

  // Determine the KB key for the corridor
  const kbCorridor = activeCorridor === 'red_sea' ? 'red_sea_suez' : activeCorridor;

  return (
    <div className={`map-container ${isManualMode ? 'faded-mode' : ''}`}>
      <MapContainer
        center={[15, 65]}
        zoom={4}
        style={{ height: '100%', width: '100%' }}
        zoomControl={false}
      >
        <TileLayer
          url="https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png"
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions">CARTO</a>'
        />

        {/* Render Ports — red if in portsAffected, blue otherwise */}
        {Object.values(ports).map((p: any) => {
          const affected = isPortAffected(p);
          return (
            <Marker
              key={p.id}
              position={[p.coordinates.lat, p.coordinates.lon]}
              icon={affected ? portIconAffected : portIconSafe}
            >
              <Popup>
                <strong>{p.display_name}</strong>
                {affected && (
                  <span style={{
                    display: 'inline-block',
                    marginLeft: 6,
                    padding: '1px 5px',
                    borderRadius: 3,
                    background: 'rgba(239,68,68,0.15)',
                    color: '#ef4444',
                    fontSize: 10,
                    fontWeight: 700,
                    border: '1px solid rgba(239,68,68,0.3)',
                  }}>
                    ⚠ Exposed
                  </span>
                )}
                <br />
                Throughput: {p.throughput_mmt_fy2526} MMT<br />
                Status: {affected ? '🔴 Disrupted' : '🔵 Operational'}<br />
                {p.operator}
              </Popup>
            </Marker>
          );
        })}

        {/* Render Chokepoints */}
        {Object.values(chokepoints).map((c: any) => (
          <Marker
            key={c.id}
            position={[c.coordinates.lat, c.coordinates.lon]}
            icon={chokepointIcon}
          >
            <Popup>
              <strong>{c.display_name}</strong><br />
              {c.region}
            </Popup>
          </Marker>
        ))}

        {/* Highlight active chokepoint with pulsing circle */}
        {chokepoints[kbCorridor] && (
          <CircleMarker
            center={[chokepoints[kbCorridor].coordinates.lat, chokepoints[kbCorridor].coordinates.lon]}
            radius={30}
            pathOptions={{ color: '#ef4444', fillColor: '#ef4444', fillOpacity: 0.12, weight: 2 }}
          />
        )}

        {/* Render Primary Corridor Line */}
        {PRIMARY_CORRIDORS[kbCorridor] && (
          <Polyline
            positions={PRIMARY_CORRIDORS[kbCorridor]}
            pathOptions={{ color: '#f59e0b', weight: 4, dashArray: '10, 10' }}
          />
        )}

        {/* Render Active Alternative Routes */}
        {activeAlternatives.map(routeId => {
          const r = altRoutes[routeId];
          if (!r || !r.waypoints) return null;
          const positions = r.waypoints.map((w: any) => [w.lat, w.lon]);
          return (
            <Polyline
              key={routeId}
              positions={positions}
              pathOptions={{ color: '#3b82f6', weight: 3, opacity: 0.85 }}
            >
              <Popup>{r.display_name}</Popup>
            </Polyline>
          );
        })}

      </MapContainer>
    </div>
  );
}
