const fs = require("fs");
const path = require("path");
const { fetchVehicles, reply } = require("./feed");

const MODEL = "claude-haiku-4-5-20251001";
const BUNCH_METRES = 250;

// Prompt lives in ai/briefing_prompt.md so it can be versioned and reviewed
// alongside the rest of the AI work. netlify.toml bundles the ai/ folder.
const FALLBACK_PROMPT =
  "You write a two-sentence status note about the Sydney bus network from live telemetry. " +
  "State only what the numbers support. Never invent causes, delays or incidents. Plain sentences, no lists.";

function loadPrompt() {
  const candidates = [
    path.join(process.cwd(), "ai", "briefing_prompt.md"),
    path.join(__dirname, "..", "ai", "briefing_prompt.md"),
  ];
  for (const file of candidates) {
    try {
      return fs.readFileSync(file, "utf8");
    } catch (_) {
      /* try the next path */
    }
  }
  return FALLBACK_PROMPT;
}

// Equirectangular approximation. Accurate enough at these distances and far
// cheaper than haversine when comparing thousands of pairs.
function metresBetween(a, b) {
  const x = (a.lon - b.lon) * 92500;
  const y = (a.lat - b.lat) * 111320;
  return Math.sqrt(x * x + y * y);
}

function summarise(feed) {
  const byRoute = new Map();
  for (const v of feed.vehicles) {
    if (!v.route) continue;
    if (!byRoute.has(v.route)) byRoute.set(v.route, []);
    byRoute.get(v.route).push(v);
  }

  const busiest = [...byRoute.entries()]
    .map(([route, vehicles]) => ({ route, vehicles: vehicles.length }))
    .sort((a, b) => b.vehicles - a.vehicles)
    .slice(0, 5);

  // Bunching: same route, two vehicles closer together than they should be.
  const bunched = [];
  for (const [route, vehicles] of byRoute) {
    if (vehicles.length < 2) continue;
    let pairs = 0;
    for (let i = 0; i < vehicles.length; i++) {
      for (let j = i + 1; j < vehicles.length; j++) {
        if (metresBetween(vehicles[i], vehicles[j]) < BUNCH_METRES) pairs += 1;
      }
    }
    if (pairs > 0) bunched.push({ route, pairs });
  }
  bunched.sort((a, b) => b.pairs - a.pairs);

  const moving = feed.vehicles.filter((v) => v.speed != null);
  const stationary = moving.filter((v) => v.speed < 1).length;

  return {
    totalVehicles: feed.count,
    activeRoutes: byRoute.size,
    droppedBadFixes: feed.dropped,
    feedAgeSeconds: feed.feedTimestamp
      ? feed.fetchedAt - feed.feedTimestamp
      : null,
    stationaryShare: moving.length
      ? Math.round((stationary / moving.length) * 100)
      : null,
    busiestRoutes: busiest,
    bunchedRoutes: bunched.slice(0, 5),
    localTime: new Date(feed.fetchedAt * 1000).toLocaleString("en-AU", {
      timeZone: "Australia/Sydney",
      weekday: "long",
      hour: "numeric",
      minute: "2-digit",
    }),
  };
}

// Runs when there is no Anthropic key, and when the model call fails. The page
// should never show an empty panel just because an optional service is down.
function deterministicBriefing(stats) {
  const parts = [
    `${stats.totalVehicles.toLocaleString("en-AU")} buses are reporting across ` +
      `${stats.activeRoutes} routes at ${stats.localTime}.`,
  ];

  if (stats.bunchedRoutes.length) {
    const worst = stats.bunchedRoutes[0];
    parts.push(
      `Vehicles on route ${worst.route} are running closest together, ` +
        `with ${worst.pairs} pair${worst.pairs === 1 ? "" : "s"} within ${BUNCH_METRES} m.`,
    );
  } else if (stats.busiestRoutes.length) {
    const busiest = stats.busiestRoutes[0];
    parts.push(
      `Route ${busiest.route} has the most vehicles out, at ${busiest.vehicles}.`,
    );
  }

  if (stats.stationaryShare != null) {
    parts.push(`About ${stats.stationaryShare}% are currently stationary.`);
  }

  return parts.join(" ");
}

exports.handler = async () => {
  let stats;
  try {
    stats = summarise(await fetchVehicles("buses"));
  } catch (error) {
    return reply(502, {
      error: "Could not read the feed.",
      detail: String(error),
    });
  }

  const apiKey = process.env.ANTHROPIC_API_KEY;
  if (!apiKey) {
    return reply(
      200,
      { briefing: deterministicBriefing(stats), stats, source: "rules" },
      "public, max-age=300, s-maxage=300",
    );
  }

  try {
    const response = await fetch("https://api.anthropic.com/v1/messages", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "x-api-key": apiKey,
        "anthropic-version": "2023-06-01",
      },
      body: JSON.stringify({
        model: MODEL,
        max_tokens: 200,
        system: loadPrompt(),
        messages: [{ role: "user", content: JSON.stringify(stats) }],
      }),
    });

    if (!response.ok) throw new Error(`Model returned ${response.status}`);

    const data = await response.json();
    const text = (data.content || [])
      .filter((block) => block.type === "text")
      .map((block) => block.text)
      .join(" ")
      .trim();

    if (!text) throw new Error("Empty completion");

    // Cached for five minutes: the network does not change meaningfully faster
    // than that, and it keeps the cost per visitor at effectively zero.
    return reply(
      200,
      { briefing: text, stats, source: "model" },
      "public, max-age=300, s-maxage=300",
    );
  } catch (error) {
    return reply(
      200,
      { briefing: deterministicBriefing(stats), stats, source: "rules" },
      "public, max-age=120, s-maxage=120",
    );
  }
};
