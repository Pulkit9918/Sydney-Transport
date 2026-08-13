const GtfsRealtimeBindings = require("gtfs-realtime-bindings");

// Verify each path on the Open Data Hub before enabling it. TfNSW moved
// Sydney Trains, Metro and Inner West Light Rail to a v2 feed.
const FEEDS = {
  buses: "https://api.transport.nsw.gov.au/v1/gtfs/vehiclepos/buses",
  ferries: "https://api.transport.nsw.gov.au/v1/gtfs/vehiclepos/ferries/sydneyferries",
  lightrail: "https://api.transport.nsw.gov.au/v1/gtfs/vehiclepos/lightrail/cbdandsoutheast",
  nswtrains: "https://api.transport.nsw.gov.au/v1/gtfs/vehiclepos/nswtrains",
  sydneytrains: "https://api.transport.nsw.gov.au/v2/gtfs/vehiclepos/sydneytrains",
  metro: "https://api.transport.nsw.gov.au/v2/gtfs/vehiclepos/metro",
};

// Greater Sydney, roughly. Drops obviously bad GPS fixes and keeps payloads small.
const BOUNDS = { minLat: -34.3, maxLat: -33.4, minLon: 150.3, maxLon: 151.6 };

const round = (n, dp = 5) => Math.round(n * 10 ** dp) / 10 ** dp;

class FeedError extends Error {
  constructor(status, message, hint) {
    super(message);
    this.status = status;
    this.hint = hint;
  }
}

async function fetchVehicles(mode) {
  const url = FEEDS[mode];
  if (!url) {
    throw new FeedError(400, `Unknown mode "${mode}".`, `Try one of: ${Object.keys(FEEDS).join(", ")}`);
  }

  const apiKey = process.env.TFNSW_API_KEY;
  if (!apiKey) {
    throw new FeedError(500, "TFNSW_API_KEY is not set on the server.");
  }

  const upstream = await fetch(url, { headers: { Authorization: `apikey ${apiKey}` } });
  if (!upstream.ok) {
    throw new FeedError(
      502,
      `Feed returned ${upstream.status}.`,
      upstream.status === 401 ? "Check the API key." : "Check the feed path."
    );
  }

  const buffer = Buffer.from(await upstream.arrayBuffer());
  const feed = GtfsRealtimeBindings.transit_realtime.FeedMessage.decode(buffer);

  const vehicles = [];
  let dropped = 0;

  for (const entity of feed.entity) {
    const position = entity.vehicle && entity.vehicle.position;
    if (!position) continue;

    const lat = position.latitude;
    const lon = position.longitude;

    if (
      !Number.isFinite(lat) || !Number.isFinite(lon) ||
      lat < BOUNDS.minLat || lat > BOUNDS.maxLat ||
      lon < BOUNDS.minLon || lon > BOUNDS.maxLon
    ) {
      dropped += 1;
      continue;
    }

    vehicles.push({
      id: entity.id,
      route: (entity.vehicle.trip && entity.vehicle.trip.routeId) || null,
      lat: round(lat),
      lon: round(lon),
      bearing: position.bearing != null ? Math.round(position.bearing) : null,
      speed: position.speed != null ? round(position.speed, 1) : null,
    });
  }

  return {
    mode,
    feedTimestamp: Number(feed.header && feed.header.timestamp) || null,
    fetchedAt: Math.floor(Date.now() / 1000),
    count: vehicles.length,
    dropped,
    vehicles,
  };
}

const reply = (statusCode, body, cache) => ({
  statusCode,
  headers: { "Content-Type": "application/json", "Cache-Control": cache || "no-store" },
  body: JSON.stringify(body),
});

module.exports = { FEEDS, fetchVehicles, FeedError, reply };