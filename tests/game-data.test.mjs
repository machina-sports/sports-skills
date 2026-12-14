import test from "node:test";
import assert from "node:assert/strict";
import {
  gameKey,
  getGame,
  findGames,
} from "../skills/game-data/scripts/games.mjs";
test("only known provider game links yield keys", () => {
  assert.equal(
    gameKey("link https://www.nba.com/game/dal-vs-bos-0042300405/box-score"),
    "league:nba:0042300405",
  );
  assert.equal(
    gameKey("https://www.mlb.com/gameday/775296/final/box"),
    "league:mlb:775296",
  );
  assert.equal(
    gameKey("https://www.nhl.com/gamecenter/edm-vs-fla/2024/06/24/2023030417"),
    "league:nhl:2023030417",
  );
  assert.equal(
    gameKey("https://www.espn.com/soccer/match/_/gameId/671150/"),
    "espn:soccer/all:671150",
  );
  for (const link of [
    "https://www.espn.com.example.org/nba/game/_/gameId/401656363",
    "https://nba.com@localhost:8888/game/0042300405",
    "http://www.nba.com/game/0042300405",
    "https://127.0.0.1",
  ])
    assert.throws(() => gameKey(link));
});
test("US dates, direct source attribution, private query isolation and game ID checks", async (t) => {
  const game = {
    id: "12345",
    date: "2024-06-18T00:30:00Z",
    name: "Dallas Mavericks at Boston Celtics",
    competitions: [
      {
        id: "12345",
        competitors: [
          {
            homeAway: "home",
            team: { displayName: "Boston Celtics" },
            score: "106",
          },
          {
            homeAway: "away",
            team: { displayName: "Dallas Mavericks" },
            score: "88",
          },
        ],
      },
    ],
  };
  const urls = [];
  t.mock.method(global, "fetch", async (url, opts) => {
    assert.equal(opts.redirect, "error");
    urls.push(url);
    return Response.json({
      events: [game],
      header: { ...game, league: { slug: "nba" } },
    });
  });
  const [choice] = await findGames({
    query: "Link Celtics vs Dallas private coaching note",
    league: "NBA",
    date: "2024-06-17",
  });
  assert.equal(choice.date, "2024-06-17");
  const result = await getGame(choice.key);
  assert.equal(result.source, "ESPN");
  assert.equal(result.title, "Dallas Mavericks 88 · Boston Celtics 106");
  assert(!urls.some((x) => x.includes("private") || x.includes("Celtics")));
  await assert.rejects(getGame("espn:basketball/nba:99999"), /Unverified/);
  await assert.rejects(getGame("espn:basketball/../x:12345"), /Unknown/);
  assert.equal(urls.length, 3);
});
