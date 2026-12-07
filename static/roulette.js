// The roulette wheel on the home page.
//
// Two spins: the first picks a country the user has not stamped, the second
// picks a station inside that country. The server chooses what goes on each
// wheel; this file only draws it, turns it and then follows the result.
//
// Without JavaScript the Spin button is an ordinary link to /roulette, which
// does the same job server side. Nothing here is required to use the site.

const SPIN_TURNS = 6;        // full turns before landing, so it looks like a spin
const SPIN_SECONDS = 5;

const RED = "#C1443B";
const CREAM = "#FAF7F0";

const button = document.getElementById("spin-button");
const dialog = document.getElementById("wheel-dialog");
const wheel = document.getElementById("wheel");
const title = document.getElementById("wheel-title");
const result = document.getElementById("wheel-result");

// Some people ask their system for less movement. Respect that: same
// result, no spinning.
const stillPlease = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

let turnsSoFar = 0;


// Shorten a label so it fits inside its slice.
function short(text, max) {
  return text.length > max ? text.slice(0, max - 1) + "." : text;
}


// Draw one wheel: red and cream slices, with a label on each.
function drawWheel(labels) {
  const slice = 360 / labels.length;

  // The slices are one conic gradient, alternating the two colours.
  const stops = labels.map(function (label, i) {
    const colour = i % 2 === 0 ? RED : CREAM;
    return colour + " " + (i * slice) + "deg " + ((i + 1) * slice) + "deg";
  });

  wheel.style.background = "conic-gradient(" + stops.join(", ") + ")";
  wheel.innerHTML = "";

  // Each label is a strip from the centre to the rim, turned to the middle
  // of its own slice. translateX(-50%) is what centres it on the slice.
  labels.forEach(function (label, i) {
    const span = document.createElement("span");
    span.className = "wheel-label";
    span.textContent = label;
    span.style.transform = "translateX(-50%) rotate(" + (i * slice + slice / 2) + "deg)";
    span.style.color = i % 2 === 0 ? CREAM : "#10243F";
    wheel.appendChild(span);
  });
}


// Turn the wheel so that slice `index` ends up under the pointer at the top.
function spinTo(index, count) {
  const slice = 360 / count;

  // The pointer is at the top, so the chosen slice has to end up there.
  const landing = 360 - (index * slice + slice / 2);

  turnsSoFar = turnsSoFar + SPIN_TURNS;
  const angle = turnsSoFar * 360 + landing;

  wheel.style.transition = stillPlease
    ? "none"
    : "transform " + SPIN_SECONDS + "s cubic-bezier(.12, .78, .12, 1)";
  wheel.style.transform = "rotate(" + angle + "deg)";

  // Wait for the spin to finish before announcing anything.
  return new Promise(function (done) {
    setTimeout(done, stillPlease ? 0 : SPIN_SECONDS * 1000);
  });
}


// A short pause, so a result can be read before the next thing happens.
function pause(ms) {
  return new Promise(function (done) { setTimeout(done, ms); });
}


// Show the landed result: a picture and a name. Built with textContent
// rather than HTML, because station names come from an outside API.
function showResult(imageUrl, text) {
  result.innerHTML = "";

  if (imageUrl) {
    const image = document.createElement("img");
    image.src = imageUrl;
    image.alt = "";
    result.appendChild(image);
  }

  const name = document.createElement("span");
  name.textContent = text;
  result.appendChild(name);
}


async function run() {
  title.textContent = "Spinning for a country";
  showResult("", "Loading countries...");

  const countries = await fetch("/roulette/countries").then(r => r.json());

  if (!countries.countries.length) {
    showResult("", "No countries available right now. Please try again.");
    return;
  }

  if (countries.passport_full) {
    title.textContent = "Your passport is full, so this spin is the whole world";
  }

  drawWheel(countries.countries.map(c => c.code));
  showResult("", "Spinning...");

  const countryIndex = Math.floor(Math.random() * countries.countries.length);
  const country = countries.countries[countryIndex];

  await spinTo(countryIndex, countries.countries.length);

  showResult("https://flagcdn.com/w80/" + country.code.toLowerCase() + ".png", country.name);
  await pause(1400);

  // Second spin: a station inside that country.
  title.textContent = "Spinning for a station in " + country.name;

  const stations = await fetch("/roulette/stations?code=" + country.code).then(r => r.json());

  if (!stations.stations || !stations.stations.length) {
    showResult("", country.name + " has no station answering right now. Spin again.");
    return;
  }

  drawWheel(stations.stations.map(s => short(s.name, 12)));
  showResult("", "Spinning...");

  const stationIndex = Math.floor(Math.random() * stations.stations.length);
  const station = stations.stations[stationIndex];

  await spinTo(stationIndex, stations.stations.length);

  showResult(station.favicon, station.name);
  title.textContent = "Opening the station...";
  await pause(1400);

  window.location.href = "/station/" + station.uuid;
}


button.addEventListener("click", function (event) {
  // Only take over the link once we know the dialog is usable.
  if (typeof dialog.showModal !== "function") {
    return;
  }

  event.preventDefault();
  dialog.showModal();
  run();
});
