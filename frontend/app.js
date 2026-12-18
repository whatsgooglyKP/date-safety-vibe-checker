// Date Safety Vibe Checker - frontend.
// Calls the local FastAPI backend for Steps 1-2 (Search -> Pick).
// Nothing here invents people, profiles, posts, or prediction scores.

(function () {
  "use strict";

  var API_BASE = window.DSVC_API_BASE || "http://127.0.0.1:8000";

  // ---------------------------------------------------------------------------
  // Geocoder for the location type-ahead (Photon by komoot, OSM attribution).
  // ---------------------------------------------------------------------------
  var GEOCODER = "photon"; // "photon" | "nominatim"
  var MIN_CHARS = 3;
  var DEBOUNCE_MS = 400;
  var MIN_INTERVAL_MS = 1100;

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
      if (locationInput.value.trim() !== q) return;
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
  // Step navigation.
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
  // Pick step rendering (real candidates only).
  // ---------------------------------------------------------------------------
  var pickSection = document.getElementById("step-pick");
  var cardsContainer = pickSection.querySelector(".cards");
  var emptyStateEl = pickSection.querySelector(".empty-state");
  var noneBtn = pickSection.querySelector("button.secondary");

  var metaEl = document.createElement("div");
  metaEl.className = "pick-meta";
  metaEl.hidden = true;
  cardsContainer.parentNode.insertBefore(metaEl, cardsContainer);

  noneBtn.addEventListener("click", function () {
    showStep("search");
  });

  function renderCandidateCard(cand) {
    var card = document.createElement("article");
    card.className = "card candidate-card";

    if (cand.avatar_url) {
      var img = document.createElement("img");
      img.className = "avatar avatar-img";
      img.src = cand.avatar_url;
      img.alt = (cand.display_name || cand.handle) + " profile picture";
      img.loading = "lazy";
      card.appendChild(img);
    } else {
      var placeholder = document.createElement("div");
      placeholder.className = "avatar";
      placeholder.setAttribute("aria-hidden", "true");
      card.appendChild(placeholder);
    }

    var badge = document.createElement("span");
    badge.className = "source-badge";
    badge.textContent = cand.source;
    card.appendChild(badge);

    var nameEl = document.createElement("h3");
    nameEl.className = "candidate-name";
    nameEl.textContent = cand.display_name || cand.handle;
    card.appendChild(nameEl);

    var handleEl = document.createElement("p");
    handleEl.className = "candidate-handle";
    handleEl.textContent = "@" + cand.handle;
    card.appendChild(handleEl);

    if (cand.bio) {
      var bioEl = document.createElement("p");
      bioEl.className = "candidate-bio";
      bioEl.textContent = cand.bio.length > 160 ? cand.bio.slice(0, 157) + "..." : cand.bio;
      card.appendChild(bioEl);
    }

    if (Array.isArray(cand.match_signals) && cand.match_signals.length) {
      var sigTitle = document.createElement("p");
      sigTitle.className = "card-section-label";
      sigTitle.textContent = "Match signals";
      card.appendChild(sigTitle);

      var sigList = document.createElement("ul");
      sigList.className = "signal-list";
      cand.match_signals.forEach(function (s) {
        var li = document.createElement("li");
        li.textContent = s.detail;
        sigList.appendChild(li);
      });
      card.appendChild(sigList);
    }

    if (Array.isArray(cand.uncertainty_notes) && cand.uncertainty_notes.length) {
      var uncTitle = document.createElement("p");
      uncTitle.className = "card-section-label";
      uncTitle.textContent = "Uncertainty notes";
      card.appendChild(uncTitle);

      var uncList = document.createElement("ul");
      uncList.className = "uncertainty-list";
      cand.uncertainty_notes.forEach(function (note) {
        var li = document.createElement("li");
        li.textContent = note;
        uncList.appendChild(li);
      });
      card.appendChild(uncList);
    }

    var link = document.createElement("a");
    link.className = "profile-link";
    link.href = cand.profile_url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = "Open public profile";
    card.appendChild(link);

    return card;
  }

  function renderSearchResult(data) {
    cardsContainer.innerHTML = "";
    metaEl.innerHTML = "";

    var sourcesChecked = Array.isArray(data.sources_checked) ? data.sources_checked : [];
    var warnings = Array.isArray(data.warnings) ? data.warnings : [];
    var candidates = Array.isArray(data.candidates) ? data.candidates : [];

    var metaParts = [];
    metaParts.push("Sources checked: " + (sourcesChecked.length ? sourcesChecked.join(", ") : "none"));
    if (data.trace_id) metaParts.push("Trace: " + data.trace_id);
    var p = document.createElement("p");
    p.className = "hint";
    p.textContent = metaParts.join(" · ");
    metaEl.appendChild(p);

    if (warnings.length) {
      var warnBox = document.createElement("div");
      warnBox.className = "banner";
      warnBox.setAttribute("role", "status");
      warnBox.textContent = warnings.join(" ");
      metaEl.appendChild(warnBox);
    }
    metaEl.hidden = false;

    if (!candidates.length) {
      emptyStateEl.textContent = "No matching public profiles were returned for this search.";
      emptyStateEl.hidden = false;
      noneBtn.disabled = false;
      return;
    }

    emptyStateEl.hidden = true;
    candidates.forEach(function (cand) {
      cardsContainer.appendChild(renderCandidateCard(cand));
    });
    noneBtn.disabled = false;
  }

  // ---------------------------------------------------------------------------
  // Search form submission -> POST /api/search.
  // ---------------------------------------------------------------------------
  var form = document.getElementById("search-form");
  var errors = document.getElementById("form-errors");
  var submitBtn = form.querySelector('button[type="submit"]');

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var firstName = document.getElementById("first-name").value.trim();
    var lastName = document.getElementById("last-name").value.trim();
    var cityVal = document.getElementById("city").value.trim();
    var ageVal = document.getElementById("age").value.trim();
    var phoneVal = document.getElementById("phone").value.trim();
    var reasonVal = document.getElementById("reason").value.trim();
    var fcraAck = document.getElementById("fcra-ack").checked;

    var problems = [];
    if (!firstName) problems.push("First name is required.");
    if (!lastName) problems.push("Last name is required.");
    if (!locationInput.value.trim()) problems.push("Location is required.");
    else if (!placeId.value) problems.push("Pick a location from the suggestions so it has a place ID.");
    if (reasonVal.length < 5) problems.push("Please state a reason for this search.");
    if (!fcraAck) problems.push("Please acknowledge the FCRA notice.");

    if (problems.length) {
      errors.textContent = problems.join(" ");
      errors.hidden = false;
      return;
    }
    errors.hidden = true;

    var payload = {
      first_name: firstName,
      last_name: lastName,
      location: {
        place_id: placeId.value,
        label: locationInput.value.trim(),
        lat: placeLat.value ? parseFloat(placeLat.value) : null,
        lon: placeLon.value ? parseFloat(placeLon.value) : null,
      },
      city: cityVal || null,
      approx_age: ageVal ? parseInt(ageVal, 10) : null,
      phone: phoneVal || null,
      reason: reasonVal,
      fcra_acknowledged: fcraAck,
    };

    submitBtn.disabled = true;
    submitBtn.textContent = "Searching public sources...";

    fetch(API_BASE + "/api/search", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(payload),
    })
      .then(function (res) {
        return res.json().then(function (body) {
          if (!res.ok) {
            throw new Error((body && body.detail) || ("Search failed (HTTP " + res.status + ")"));
          }
          return body;
        });
      })
      .then(function (data) {
        renderSearchResult(data);
        showStep("pick");
      })
      .catch(function (err) {
        errors.textContent = err && err.message ? err.message : "Could not reach backend API.";
        errors.hidden = false;
      })
      .finally(function () {
        submitBtn.disabled = false;
        submitBtn.textContent = "Search";
      });
  });
})();
