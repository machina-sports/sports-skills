// Read-only bridge for Node hosts. Competition paths mirror the Python connectors.
// User URLs identify a game only. Requests use fixed provider hosts and verified IDs.
import competitions from "./competitions.json" with { type: "json" };
export const leagues = Object.keys(competitions);
const paths = Object.values(competitions);
const espn = "https://site.api.espn.com/apis/site/v2/sports/";
const mlb = "https://statsapi.mlb.com/api/v1/";
const clean = (x) =>
  String(x ?? "")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 95);
const fields = (x, keys) =>
  keys
    .split(" ")
    .filter((k) => x?.[k] != null)
    .map((k) => k + " " + clean(x[k]))
    .join(", ");
const sportFor = (s) =>
  ({ football: "american football", hockey: "ice hockey" })[s] || s;
async function request(url) {
  const response = await fetch(url, {
    signal: AbortSignal.timeout(9000),
    redirect: "error",
    headers: {
      Accept: "application/json",
      "User-Agent": "Mozilla/5.0",
      ...(url.startsWith("https://cdn.nba.com/")
        ? { Referer: "https://www.nba.com/" }
        : {}),
    },
  });
  if (!response.ok) throw Error("Source unavailable");
  const chunks = [];
  let size = 0;
  for await (const chunk of response.body) {
    size += chunk.length;
    if (size > 8_000_000) throw Error("Record too large");
    chunks.push(chunk);
  }
  return JSON.parse(Buffer.concat(chunks).toString());
}
function record(
  key,
  source,
  league,
  sport,
  date,
  away,
  home,
  status,
  url,
  rows = [],
) {
  if (!away.name || !home.name || !date || !Number.isFinite(Date.parse(date)))
    throw Error("No fixture");
  const teams = [away, home].map((t) => ({
    name: clean(t.name),
    score: t.score != null ? clean(t.score) : "",
  }));
  return {
    key,
    source,
    league,
    sport,
    teams,
    title: teams.map((t) => (t.name + " " + t.score).trim()).join(" · "),
    date: date.slice(0, 10),
    status: clean(status),
    url,
    asOf: new Date().toISOString(),
    rows: rows
      .filter(Boolean)
      .slice(0, 100)
      .map((s) => s.slice(0, 300)),
  };
}
function event(league, e, details) {
  const c = e.competitions[0],
    slug = competitions[league],
    section = slug.split("/")[1];
  if (!/^\d{4,12}$/.test(e.id) || !c || String(c.id) !== String(e.id))
    throw Error("No fixture");
  const team = (side) => {
    const t = c.competitors.find((x) => x.homeAway === side);
    return {
      name: t.team.displayName,
      score: t.score?.displayValue ?? t.score,
    };
  };
  const sport = slug.split("/")[0];
  const url =
    "https://www.espn.com/" +
    (sport === "soccer" ? "soccer/match" : section + "/game") +
    "/_/gameId/" +
    e.id;
  const rows = [];
  for (const group of details?.boxscore?.teams || [])
    rows.push(
      clean(group.team?.displayName) +
        " " +
        (group.statistics || [])
          .map((s) => clean(s.label || s.name) + " " + clean(s.displayValue))
          .join(", "),
    );
  for (const group of details?.boxscore?.players || [])
    for (const table of group.statistics || []) {
      for (const player of table.athletes || []) {
        if (!player.stats?.length) continue;
        rows.push(
          clean(player.athlete?.displayName) +
            " " +
            player.stats
              .map(
                (v, i) =>
                  clean(table.labels?.[i] || table.keys?.[i]) + " " + clean(v),
              )
              .join(" "),
        );
      }
    }
  for (const item of details?.keyEvents || [])
    if (item.scoringPlay)
      rows.unshift(clean(item.clock?.displayValue) + " " + clean(item.text));
  const start = c.date || e.date;
  const date =
    sport === "soccer"
      ? start
      : new Intl.DateTimeFormat("en-CA", {
          timeZone: "America/New_York",
          year: "numeric",
          month: "2-digit",
          day: "2-digit",
        }).format(new Date(start));
  return record(
    "espn:" + slug + ":" + e.id,
    "ESPN",
    league,
    sportFor(sport),
    date,
    team("away"),
    team("home"),
    c.status?.type?.description || e.status?.type?.description,
    url,
    rows,
  );
}

export async function getGame(key) {
  const [provider, path, id, ...rest] = String(key).split(":");
  if (rest.length || !/^[0-9]{4,12}$/.test(id)) throw Error("Invalid ID");
  if (provider === "espn" && (paths.includes(path) || path === "soccer/all")) {
    const data = await request(espn + path + "/summary?event=" + id);
    const h = data.header;
    const league = leagues.find(
      (l) => competitions[l] === path.split("/")[0] + "/" + h?.league?.slug,
    );
    if (
      !league ||
      String(h.id) !== id ||
      !(path === "soccer/all" || competitions[league] === path)
    )
      throw Error("Unverified game");
    return event(league, h, data);
  }
  if (provider !== "league") throw Error("Unknown source");
  if (path === "nba" && id.length === 10) {
    const { game: g } = await request(
      "https://cdn.nba.com/static/json/liveData/boxscore/boxscore_" +
        id +
        ".json",
    );
    if (g?.gameId !== id) throw Error("Wrong fixture");
    const teams = [g.awayTeam, g.homeTeam],
      side = (t) => ({ name: t.teamName, score: t.score });
    const rows = teams.flatMap((t) =>
      t.players
        .filter((p) => p.played === "1" || p.played === true)
        .map(
          (p) =>
            clean(p.name) +
            " " +
            fields(
              p.statistics,
              "points reboundsTotal assists steals blocks minutes",
            ),
        ),
    );
    return record(
      key,
      "NBA.com",
      "NBA",
      "basketball",
      g.gameTimeLocal || g.gameTimeUTC,
      side(g.awayTeam),
      side(g.homeTeam),
      g.gameStatusText,
      "https://www.nba.com/game/" + id + "/box-score",
      rows,
    );
  }
  if (path === "nhl" && id.length === 10) {
    const g = await request(
      "https://api-web.nhle.com/v1/gamecenter/" + id + "/boxscore",
    );
    if (String(g.id) !== id) throw Error("Wrong fixture");
    const side = (t) => ({ name: t.commonName.default, score: t.score });
    const rows = Object.values(g.playerByGameStats || {})
      .flatMap((team) => Object.values(team).flat())
      .map(
        (p) =>
          clean(p.name?.default) +
          " " +
          fields(p, "goals assists points sog saves toi"),
      );
    return record(
      key,
      "NHL Gamecenter",
      "NHL",
      "ice hockey",
      g.gameDate,
      side(g.awayTeam),
      side(g.homeTeam),
      g.gameState,
      "https://www.nhl.com/gamecenter/" + id,
      rows,
    );
  }
  if (path === "mlb" && id.length === 6) {
    const [schedule, box] = await Promise.all([
      request(mlb + "schedule?sportId=1&gamePk=" + id),
      request(mlb + "game/" + id + "/boxscore"),
    ]);
    const g = schedule.dates?.[0]?.games?.[0];
    if (String(g?.gamePk) !== id) throw Error("Wrong fixture");
    const side = (t) => ({ name: t.team.name, score: t.score });
    const rows = Object.values(box.teams).flatMap((t) =>
      Object.values(t.players)
        .filter(
          (p) =>
            p.stats?.batting?.gamesPlayed || p.stats?.pitching?.gamesPlayed,
        )
        .map(
          (p) =>
            clean(p.person.fullName) +
            " " +
            fields(p.stats.batting, "hits atBats runs rbi homeRuns") +
            " " +
            fields(p.stats.pitching, "inningsPitched strikeOuts earnedRuns"),
        ),
    );
    return record(
      key,
      "MLB Gameday",
      "MLB",
      "baseball",
      g.officialDate,
      side(g.teams.away),
      side(g.teams.home),
      g.status.detailedState,
      "https://www.mlb.com/gameday/" + id,
      rows,
    );
  }
  throw Error("Unsupported game");
}
export function gameKey(text) {
  const link = text.match(/https?:\/\/[^\s"<>]+/i)?.[0];
  if (!link) return null;
  const u = new URL(link.replace(/[.,?!)]*$/, ""));
  if (u.protocol !== "https:" || u.port || u.username || u.password)
    throw Error("Invalid link");
  const host = u.hostname.replace(/^www\./, ""),
    p = u.pathname;
  const source = {
    "nba.com": ["nba", /^\/game\/(?:[a-z0-9-]+-)?(\d{10})(?:\/|$)/i],
    "nhl.com": ["nhl", /^\/gamecenter\/(?:[a-z0-9-]+\/)*(\d{10})(?:\/|$)/i],
    "mlb.com": ["mlb", /^\/gameday\/(?:[a-z0-9-]+\/)*(\d{6})(?:\/|$)/i],
  }[host];
  if (source) {
    const id = p.match(source[1])?.[1];
    if (id) return "league:" + source[0] + ":" + id;
  }
  if (host === "espn.com") {
    const x = p.match(
      /^\/([\w-]+)\/(?:game|match|boxscore|playbyplay|recap|report|story)\/_\/gameId\/(\d{4,12})(?:\/|$)/i,
    );
    const path =
      x?.[1] === "soccer"
        ? "soccer/all"
        : paths.find((v) => v.split("/")[1] === x?.[1]);
    if (x && path) return "espn:" + path + ":" + x[2];
  }
  throw Error("Unsupported link");
}
export function summary({ rows, ...card }) {
  return card;
}
export async function findGames({ query = "", league, date }) {
  if (typeof query !== "string" || query.length > 360)
    throw Error("Invalid search");
  const key = gameKey(query);
  if (key) return [summary(await getGame(key))];
  if (
    !leagues.includes(league) ||
    !/^\d{4}-\d\d-\d\d$/.test(date) ||
    new Date(date).toISOString().slice(0, 10) !== date
  )
    throw Error("Invalid competition or date");
  const board = await request(
    espn +
      competitions[league] +
      "/scoreboard?dates=" +
      date.replaceAll("-", "") +
      "&limit=200",
  );
  const tokens = query
    .toLowerCase()
    .replace(league.toLowerCase(), "")
    .replace(
      /\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2},?\s+\d{4}\b/g,
      "",
    )
    .replace(date, "")
    .split(/[^\p{L}0-9]+/u)
    .filter(
      (t) =>
        t.length > 1 &&
        ![
          "vs",
          "at",
          "the",
          "game",
          "games",
          "link",
          "and",
          "find",
          "connect",
          "match",
          "on",
          "please",
          "today",
          "yesterday",
          "for",
          "look",
          "up",
          "fixture",
        ].includes(t),
    );
  return (board.events || [])
    .map((e) => {
      const terms = (e.name + " " + e.shortName).toLowerCase();
      return { score: tokens.filter((t) => terms.includes(t)).length, e };
    })
    .filter((x) => !tokens.length || x.score)
    .sort((a, b) => b.score - a.score)
    .slice(0, 20)
    .map(({ e }) => summary(event(league, e)));
}
