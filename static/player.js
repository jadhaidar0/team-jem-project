// Radio player. Counts only the seconds the audio is really playing and
// fills the ring around the play button as it goes. At thirty seconds it
// asks the server for a passport stamp; the server checks the time again
// on its side, so the stamp can't be claimed early from here.

const NEEDED_SECONDS = 30;

const panel = document.querySelector(".player-panel");
const audio = document.getElementById("stream");
const playButton = document.getElementById("play");
const ring = document.getElementById("ring");
const status = document.getElementById("player-status");
const chip = document.getElementById("stamped-chip");
const volume = document.getElementById("volume");

const loggedIn = panel.dataset.loggedIn === "yes";

// Every POST carries this, so the server knows the request came from a
// page it served and not from another site.
const csrf = document.querySelector('meta[name="csrf-token"]').content;

let sessionId = null;      // the listen session the server gave us
let secondsPlayed = 0;
let ticker = null;         // the 1-second timer, only runs while playing
let claimed = false;       // stop asking once we have an answer


function say(message) {
  status.textContent = message;
}

// Turn the ring red and show the little chip next to it.
function showStamp(label) {
  ring.classList.add("stamped");
  chip.textContent = label;
  chip.hidden = false;
}

// The ring is a conic gradient. Setting this one number redraws it.
function showProgress() {
  const percent = Math.min(100, (secondsPlayed / NEEDED_SECONDS) * 100);
  ring.style.setProperty("--progress", percent);
}


// Ask the server to open a listen session. We send only the station id;
// the server looks the country up itself.
async function startSession() {
  const body = new FormData();
  body.append("csrf_token", csrf);
  body.append("station_uuid", panel.dataset.stationUuid);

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
  body.append("csrf_token", csrf);
  body.append("session_id", sessionId);

  const response = await fetch("/listen/stamp", { method: "POST", body: body });
  const data = await response.json();

  // Say something for every answer, so a refused stamp is never silent.
  if (data.earned) {
    showStamp("Stamped: " + data.country_name);
    say("That country is now in your passport.");
  } else if (data.reason === "already") {
    showStamp("Already in your passport");
    say("You collected this country before.");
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
  showProgress();

  if (secondsPlayed < NEEDED_SECONDS) {
    say(NEEDED_SECONDS - secondsPlayed + " seconds to a stamp");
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


// ---------- controls ----------

playButton.addEventListener("click", function () {
  if (audio.paused) {
    audio.play();
  } else {
    audio.pause();
  }
});

volume.addEventListener("input", function () {
  audio.volume = volume.value / 100;
});

audio.volume = volume.value / 100;


// ---------- what the audio itself reports ----------

audio.addEventListener("waiting", function () {
  say("Connecting...");
});

// "playing" fires when sound actually starts, not when play is pressed.
audio.addEventListener("playing", function () {
  panel.classList.add("is-playing");
  playButton.setAttribute("aria-label", "Pause this station");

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
audio.addEventListener("pause", function () {
  panel.classList.remove("is-playing");
  playButton.setAttribute("aria-label", "Play this station");
  stopTicker();

  if (!claimed && secondsPlayed > 0) {
    say("Paused at " + secondsPlayed + " of " + NEEDED_SECONDS + " seconds.");
  }
});

audio.addEventListener("error", function () {
  panel.classList.remove("is-playing");
  stopTicker();
  say("Couldn't play this station. Try another one.");
});
