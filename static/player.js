// Radio player. Counts only the seconds the audio is really playing,
// then asks the server for a passport stamp. The server checks the time
// again on its side, so the stamp can't be claimed early from here.

const NEEDED_SECONDS = 30;

const player = document.querySelector(".player");
const audio = document.getElementById("stream");
const status = document.getElementById("player-status");

const loggedIn = player.dataset.loggedIn === "yes";

let sessionId = null;      // the listen session the server gave us
let secondsPlayed = 0;
let ticker = null;         // the 1-second timer, only runs while playing
let claimed = false;       // stop asking once we have an answer

function say(message) {
  status.textContent = message;
}

// Ask the server to open a listen session. We send only the station id;
// the server looks the country up itself.
async function startSession() {
  const body = new FormData();
  body.append("station_uuid", player.dataset.stationUuid);

  const response = await fetch("/listen/start", { method: "POST", body: body });
  const data = await response.json();

  if (data.session_id) {
    sessionId = data.session_id;
  }
}

// Ask for the stamp. The server decides; we just show the answer.
async function claimStamp() {
  claimed = true;

  const body = new FormData();
  body.append("session_id", sessionId);

  const response = await fetch("/listen/stamp", { method: "POST", body: body });
  const data = await response.json();

  // Say something for every answer, so a refused stamp is never silent.
  if (data.earned) {
    say("Passport stamped: " + data.country_name);
  } else if (data.reason === "already") {
    say("You already have this country in your passport.");
  } else if (data.reason === "too_soon") {
    say("That was not quite 30 seconds. Play it again to finish the stamp.");
  } else if (data.reason === "no_country") {
    say("This station lists no country, so it cannot be stamped.");
  } else {
    say("The stamp could not be saved. Try again.");
  }
}

function tick() {
  secondsPlayed = secondsPlayed + 1;

  if (secondsPlayed < NEEDED_SECONDS) {
    say("Listening... " + secondsPlayed + "s of " + NEEDED_SECONDS + "s");
    return;
  }

  stopTicker();

  if (sessionId && !claimed) {
    claimStamp();
  }
}

function startTicker() {
  if (ticker === null) {
    ticker = setInterval(tick, 1000);
  }
}

function stopTicker() {
  clearInterval(ticker);
  ticker = null;
}

audio.addEventListener("waiting", function () {
  say("Connecting...");
});

// "playing" fires when sound actually starts, not when play is pressed.
audio.addEventListener("playing", function () {
  if (!loggedIn) {
    say("Log in to collect a passport stamp for this country.");
    return;
  }

  if (sessionId === null) {
    startSession();
  }

  if (!claimed) {
    startTicker();
  }
});

// Pausing stops the count. The seconds already played are kept.
audio.addEventListener("pause", stopTicker);

audio.addEventListener("error", function () {
  stopTicker();
  say("Couldn't play this station. Try another one.");
});
