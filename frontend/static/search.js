// Sagashi search frontend logic.
//
// One script serves all three pages:
//   /          landing (no query → nothing to fetch)
//   /web/?q=…  web tab: renders /api/search results
//   /images/…  image tab: renders /api/image-search thumbnails
//
// The browser only ever talks to Sagashi's own API routes — never to
// Uruky — so the incognito token stays on the server.

(function () {
  "use strict";

  const resultsContainer = document.getElementById("results");
  const metaRow = document.getElementById("meta-row");
  const metaStats = document.getElementById("meta-stats");
  const searchInput = document.getElementById("search-input");
  if (!resultsContainer) return; // landing page: nothing to do

  // The active kind is stamped on #results by the page template (the kohaku
  // theme's base.html owns <body>, so it carries no data attribute).
  const kind = resultsContainer.dataset.kind || document.body.dataset.kind || "web";
  const params = new URLSearchParams(window.location.search);
  const query = (params.get("q") || "").trim();
  if (searchInput) searchInput.value = query;

  // --- Filter chips (declared before anything reads them) ---------------

  // Language and country persist across visits in localStorage (never on
  // the server — Sagashi stores no queries). An explicit URL parameter
  // wins over the stored choice, so shared links stay accurate.
  const CHIP_STORE_KEYS = {
    language: "sagashi-language",
    country: "sagashi-country",
  };

  function storedFilter(name) {
    try {
      return window.localStorage.getItem(CHIP_STORE_KEYS[name]);
    } catch (error) {
      return null;
    }
  }

  function storeFilter(name, value) {
    try {
      if (value) {
        window.localStorage.setItem(CHIP_STORE_KEYS[name], value);
      } else {
        window.localStorage.removeItem(CHIP_STORE_KEYS[name]);
      }
    } catch (error) {
      /* storage unavailable: chips just won't persist */
    }
  }

  const languageSelect = document.getElementById("chip-language");
  const countrySelect = document.getElementById("chip-country");
  const safeCheckbox = document.getElementById("chip-safe");
  if (languageSelect) {
    languageSelect.value =
      params.get("language") || storedFilter("language") || "";
  }
  if (countrySelect) {
    countrySelect.value = params.get("country") || storedFilter("country") || "";
  }
  if (safeCheckbox) safeCheckbox.checked = params.get("safe") === "1";

  function currentFilterParams() {
    const filters = new URLSearchParams();
    if (languageSelect && languageSelect.value) {
      filters.set("language", languageSelect.value);
    }
    if (countrySelect && countrySelect.value) {
      filters.set("country", countrySelect.value);
    }
    if (safeCheckbox && safeCheckbox.checked) {
      filters.set("safe", "1");
    }
    return filters;
  }

  // --- Tabs keep the query when switching Web // Images -----------------

  document.querySelectorAll("a[data-tab]").forEach(function (link) {
    const shared = currentFilterParams();
    shared.set("q", query);
    link.href = "/" + link.dataset.tab + "/?" + shared.toString();
  });

  // --- "Try in" links open the same query on other engines -------------

  const TRY_LINKS = {
    uruky:
      kind === "images"
        ? "https://uruky.com/image-search?q="
        : "https://uruky.com/search?q=",
    google:
      kind === "images"
        ? "https://www.google.com/search?q=&udm=2"
        : "https://www.google.com/search?q=",
    ddg:
      kind === "images"
        ? "https://duckduckgo.com/?q=&iax=images&ia=images"
        : "https://duckduckgo.com/?q=",
  };

  document.querySelectorAll("a[data-try]").forEach(function (link) {
    const base = TRY_LINKS[link.dataset.try];
    if (!base) return;
    link.href = base + encodeURIComponent(query);
  });

  // Changing a chip re-fetches in place, persists the choice, and updates
  // the address bar so the view stays shareable.
  [languageSelect, countrySelect, safeCheckbox].forEach(function (control) {
    if (!control) return;
    control.addEventListener("change", function () {
      if (control === languageSelect) {
        storeFilter("language", languageSelect.value);
      } else if (control === countrySelect) {
        storeFilter("country", countrySelect.value);
      }
      const next = currentFilterParams();
      next.set("q", query);
      window.history.replaceState(null, "", "?" + next.toString());
      load();
    });
  });

  // "/" focuses the search box, like the big engines.
  document.addEventListener("keydown", function (event) {
    if (event.key === "/" && document.activeElement !== searchInput) {
      event.preventDefault();
      searchInput.focus();
      searchInput.select();
    }
  });

  // --- Rendering ---------------------------------------------------------

  function clearChildren(element) {
    while (element.firstChild) {
      element.removeChild(element.firstChild);
    }
  }

  function elementWithText(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined && text !== null) element.textContent = text;
    return element;
  }

  function showError(message) {
    clearChildren(resultsContainer);
    resultsContainer.appendChild(
      elementWithText("p", "state state--error", message)
    );
  }

  function renderMeta(payload) {
    if (!metaRow || !metaStats) return;
    const meta = payload.meta || {};
    const total = meta.totalResults;
    const seconds =
      typeof meta.elapsedMs === "number" ? (meta.elapsedMs / 1000).toFixed(1) : null;
    const parts = [];
    if (typeof total === "number") parts.push("Found " + total + " results");
    if (seconds !== null) parts.push("in " + seconds + "s");
    if (meta.providers && meta.providers.length) {
      parts.push("Providers used: " + meta.providers.join(", "));
    }
    metaStats.textContent = parts.join(" \u00b7 ");
    metaRow.hidden = parts.length === 0;
  }

  function renderWebResults(payload) {
    clearChildren(resultsContainer);
    const results = payload.results || [];
    if (!results.length) {
      resultsContainer.appendChild(
        elementWithText("p", "muted", "No results found.")
      );
      return;
    }
    const list = document.createElement("ol");
    list.className = "result-list";
    results.forEach(function (result) {
      const item = document.createElement("li");
      item.className = "result";

      const title = elementWithText("a", "result-title");
      title.href = result.url;
      title.textContent = result.title || result.url;
      item.appendChild(title);

      const urlLine = elementWithText("span", "result-url muted", result.url);
      item.appendChild(urlLine);

      if (result.snippet) {
        item.appendChild(
          elementWithText("p", "result-snippet", result.snippet)
        );
      }
      if (result.date) {
        item.appendChild(elementWithText("span", "result-date muted", result.date));
      }
      list.appendChild(item);
    });
    resultsContainer.appendChild(list);
  }

  function renderImageResults(payload) {
    clearChildren(resultsContainer);
    const results = payload.results || [];
    if (!results.length) {
      resultsContainer.appendChild(
        elementWithText("p", "muted", "No image results found.")
      );
      return;
    }
    const grid = document.createElement("div");
    grid.className = "image-grid";
    results.forEach(function (result) {
      const cell = document.createElement("a");
      cell.className = "image-cell";
      cell.href = result.source_url;
      cell.target = "_blank";
      cell.rel = "noopener";

      const image = document.createElement("img");
      image.className = "image-thumb";
      image.src = result.thumbnail_url || result.image_url;
      image.alt = result.title || "image result";
      image.loading = "lazy";
      image.width = result.width || undefined;
      image.height = result.height || undefined;
      cell.appendChild(image);

      const caption = elementWithText("span", "image-caption", result.title);
      cell.appendChild(caption);
      if (result.credit) {
        cell.appendChild(
          elementWithText("span", "image-credit muted", result.credit)
        );
      }
      grid.appendChild(cell);
    });
    resultsContainer.appendChild(grid);
  }

  async function load() {
    if (!query) return;
    const api = kind === "images" ? "/api/image-search" : "/api/search";
    const apiParams = currentFilterParams();
    apiParams.set("q", query);
    resultsContainer.appendChild(
      elementWithText("p", "muted", "Searching…")
    );
    try {
      const response = await fetch(api + "?" + apiParams.toString());
      const payload = await response.json();
      if (!response.ok) {
        showError(payload.error || "Search failed (" + response.status + ").");
        return;
      }
      renderMeta(payload);
      if (kind === "images") {
        renderImageResults(payload);
      } else {
        renderWebResults(payload);
      }
    } catch (error) {
      showError("Search failed: " + error.message);
    }
  }

  load();
})();
