const { fetchVehicles, FeedError, reply } = require("./feed");

exports.handler = async (event) => {
  const mode = String((event.queryStringParameters && event.queryStringParameters.mode) || "buses").toLowerCase();

  try {
    const data = await fetchVehicles(mode);
    // Edge-cached so a room full of refreshing browsers never stampedes the feed.
    return reply(200, data, "public, max-age=10, s-maxage=10, stale-while-revalidate=25");
  } catch (error) {
    if (error instanceof FeedError) {
      return reply(error.status, { error: error.message, hint: error.hint });
    }
    return reply(500, { error: "Could not decode the feed.", detail: String(error) });
  }
};