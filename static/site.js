// The header starts transparent over the hero photograph on the home page.
// Once the page is scrolled it becomes solid so the links stay readable.
// Without this file the header is simply solid from the start, which is also
// what every other page does.

const header = document.getElementById("site-header");

function updateHeader() {
  header.classList.toggle("scrolled", window.scrollY > 24);
}

updateHeader();
window.addEventListener("scroll", updateHeader, { passive: true });


// Station logos are hosted by the stations themselves and some of the
// addresses are dead. An image that fails to load swaps to our own tile.
// Image errors do not bubble, so this listens during the capture phase.
document.addEventListener("error", function (event) {
  const image = event.target;

  if (image.tagName === "IMG" && image.dataset.fallback) {
    image.src = image.dataset.fallback;
    delete image.dataset.fallback;
  }
}, true);


// On the countries page, mark which continent is on screen in the jump
// nav. IntersectionObserver tells us when a section enters or leaves the
// viewport, which is far cheaper than measuring positions on every scroll.
const continentNav = document.getElementById("continent-nav");

if (continentNav) {
  const links = continentNav.querySelectorAll("a");

  const watcher = new IntersectionObserver(function (entries) {
    entries.forEach(function (entry) {
      if (!entry.isIntersecting) {
        return;
      }

      links.forEach(function (link) {
        link.classList.toggle(
          "current",
          link.getAttribute("href") === "#" + entry.target.id
        );
      });
    });
  }, { rootMargin: "-140px 0px -70% 0px" });

  document.querySelectorAll(".continent").forEach(function (section) {
    watcher.observe(section);
  });
}
