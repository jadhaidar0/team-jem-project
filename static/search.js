// While a search is being fetched the browser keeps showing the old page,
// which looks frozen on a slow connection. When the form is submitted the
// results are replaced with grey placeholder cards, so something changes
// straight away. The real page then loads over the top as usual.

const SKELETON_CARDS = 8;

const form = document.querySelector(".search-form");
const results = document.getElementById("results");

if (form) {
  form.addEventListener("submit", function () {

    // No results on screen yet, so there is nothing to replace.
    if (!results) {
      return;
    }

    results.innerHTML = "";

    for (let i = 0; i < SKELETON_CARDS; i++) {
      const item = document.createElement("li");

      item.innerHTML =
        '<div class="card">' +
        '  <div class="skeleton skeleton-thumb"></div>' +
        '  <div class="skeleton skeleton-line"></div>' +
        '  <div class="skeleton skeleton-line short"></div>' +
        '</div>';

      results.appendChild(item);
    }
  });
}
