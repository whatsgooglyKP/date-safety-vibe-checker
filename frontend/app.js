// Date Safety Vibe Checker - frontend (scaffold).
// No backend calls are made yet. Nothing here invents people, profiles or posts.

(function () {
  "use strict";

  // ---------------------------------------------------------------------------
  // Geocoder for the location type-ahead.
  //
  // Option A (default): Photon by komoot, https://photon.komoot.io/api/?q=...
  //   Free, no API key, built on OpenStreetMap data, CORS-friendly for browsers.
  //   Public instance is fair-use; keep request rates low (we debounce below).
  //
  // Option B: OpenStreetMap Nominatim, https://nominatim.openstreetmap.org/search
  //   Free, no API key. Usage policy (https://operations.osmfoundation.org/policies/nominatim/):
  //     - absolute maximum of 1 request per second
  //     - must send an identifying HTTP User-Agent or Referer
  //     - no heavy/bulk use; cache results
  //   Browsers set Referer themselves but do not let JS set User-Agent, so if
  //   Nominatim is used in production it should be called from our backend,
  //   which can send an identifying User-Agent and enforce 1 req/sec.
  //
  // Both require attribution to OpenStreetMap contributors (shown in index.html).
  // ---------------------------------------------------------------------------
  var GEOCODER = "photon"; // "photon" | "nominatim"
  var MIN_CHARS = 3;
  var DEBOUNCE_MS = 400;
  var MIN_INTERVAL_MS = 1100; // keep under Nominatim's 1 req/sec if switched

  var locationInput = document.getElementById("location");
  var list = document.getElementById("location-list");
  var chosen = document.getElementById("location-chosen");
  var placeId = document.getElementById("place-id");
  var placeLat = document.getElementById("place-lat");
  var placeLon = document.getElementById("place-lon");

  var debounceTimer = null;
  var lastRequestAt = 0;
  var requestSeq = 0;
  var activeIndex = -1;

  function clearPlace() {
    placeId.value = "";
    placeLat.value = "";
    placeLon.value = "";
    chosen.textContent = "No location selected.";
  }

  function hideList() {
    list.hidden = true;
    list.innerHTML = "";
    activeIndex = -1;
    locationInput.setAttribute("aria-expanded", "false");
  }

  function buildUrl(q) {
    var enc = encodeURIComponent(q);
    if (GEOCODER === "nominatim") {
      return "https://nominatim.openstreetmap.org/search?format=jsonv2&addressdetails=1&limit=6&q=" + enc;
    }
    return "https://photon.komoot.io/api/?limit=6&q=" + enc;
  }

  // Normalize both providers to { id, label, lat, lon }.
  function normalize(data) {
    if (GEOCODER === "nominatim") {
      return (Array.isArray(data) ? data : []).map(function (r) {
        return {
          id: "nominatim:" + r.osm_type + ":" + r.osm_id,
          label: r.display_name,
          lat: parseFloat(r.lat),
          lon: parseFloat(r.lon),
        };
      });
    }
    var feats = data && Array.isArray(data.features) ? data.features : [];
    return feats.map(function (f) {
      var p = f.properties || {};
      var parts = [p.name, p.city && p.city !== p.name ? p.city : null, p.county, p.state, p.country];
      var label = parts.filter(Boolean).filter(function (v, i, a) { return a.indexOf(v) === i; }).join(", ");
      var c = (f.geometry && f.geometry.coordinates) || [];
      return {
        id: "osm:" + (p.osm_type || "?") + ":" + (p.osm_id != null ? p.osm_id : "?"),
        label: label || "(unnamed place)",
        lat: c[1],
        lon: c[0],
      };
    });
  }

  function render(results) {
    list.innerHTML = "";
    if (!results.length) {
      hideList();
      return;
    }
    results.forEach(function (r, i) {
      var li = document.createElement("li");
      li.setAttribute("role", "option");
      li.id = "location-opt-" + i;
      li.textContent = r.label;
      li.addEventListener("mousedown", function (e) {
        e.preventDefault();
        select(r);
      });
      list.appendChild(li);
    });
    list.hidden = false;
    locationInput.setAttribute("aria-expanded", "true");
  }

  function select(r) {
    locationInput.value = r.label;
    placeId.value = r.id;
    placeLat.value = r.lat != null ? String(r.lat) : "";
    placeLon.value = r.lon != null ? String(r.lon) : "";
    chosen.textContent = "Selected: " + r.label + " (place " + r.id + ", " +
      Number(r.lat).toFixed(4) + ", " + Number(r.lon).toFixed(4) + ")";
    hideList();
  }

  function lookup(q) {
    var wait = Math.max(0, MIN_INTERVAL_MS - (Date.now() - lastRequestAt));
    setTimeout(function () {
      if (locationInput.value.trim() !== q) return; // stale
      lastRequestAt = Date.now();
      var seq = ++requestSeq;
      fetch(buildUrl(q), { headers: { Accept: "application/json" } })
        .then(function (res) {
          if (!res.ok) throw new Error("Geocoder HTTP " + res.status);
          return res.json();
        })
        .then(function (data) {
          if (seq !== requestSeq) return;
          render(normalize(data));
        })
        .catch(function () {
          if (seq !== requestSeq) return;
          hideList();
          chosen.textContent = "Location lookup unavailable right now.";
        });
    }, wait);
  }

  locationInput.addEventListener("input", function () {
    clearPlace();
    var q = locationInput.value.trim();
    clearTimeout(debounceTimer);
    if (q.length < MIN_CHARS) {
      hideList();
      return;
    }
    debounceTimer = setTimeout(function () { lookup(q); }, DEBOUNCE_MS);
  });

  locationInput.addEventListener("keydown", function (e) {
    var items = list.querySelectorAll("li");
    if (list.hidden || !items.length) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      activeIndex = (activeIndex + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
      items.forEach(function (li, i) { li.classList.toggle("active", i === activeIndex); });
    } else if (e.key === "Enter" && activeIndex >= 0) {
      e.preventDefault();
      items[activeIndex].dispatchEvent(new MouseEvent("mousedown"));
    } else if (e.key === "Escape") {
      hideList();
    }
  });

  locationInput.addEventListener("blur", function () { setTimeout(hideList, 150); });

  // ---------------------------------------------------------------------------
  // Step navigation (placeholders). The backend is not connected yet.
  // ---------------------------------------------------------------------------
  var tabs = document.querySelectorAll(".step-tab");
  function showStep(name) {
    ["search", "pick", "scan", "report"].forEach(function (s) {
      document.getElementById("step-" + s).hidden = s !== name;
    });
    tabs.forEach(function (t) { t.classList.toggle("active", t.dataset.step === name); });
  }
  tabs.forEach(function (t) {
    t.addEventListener("click", function () { showStep(t.dataset.step); });
  });

  // ---------------------------------------------------------------------------
  // Search form validation.
  // ---------------------------------------------------------------------------
  var form = document.getElementById("search-form");
  var errors = document.getElementById("form-errors");

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var problems = [];
    if (!document.getElementById("first-name").value.trim()) problems.push("First name is required.");
    if (!document.getElementById("last-name").value.trim()) problems.push("Last name is required.");
    if (!locationInput.value.trim()) problems.push("Location is required.");
    else if (!placeId.value) problems.push("Pick a location from the suggestions so it has a place ID.");
    if (document.getElementById("reason").value.trim().length < 5) problems.push("Please state a reason for this search.");
    if (!document.getElementById("fcra-ack").checked) problems.push("Please acknowledge the FCRA notice.");

    if (problems.length) {
      errors.textContent = problems.join(" ");
      errors.hidden = false;
      return;
    }
    errors.hidden = true;
    // TODO: POST /api/search (backend stub currently returns 501).
    showStep("pick");
  });
})();
