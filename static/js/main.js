document.addEventListener("DOMContentLoaded", () => {
  // 1. Mobile Navigation Toggle
  const navToggle = document.getElementById("navToggle");
  const navInner = document.getElementById("navInner");
  if (navToggle && navInner) {
    navToggle.addEventListener("click", () => {
      navInner.classList.toggle("open");
    });
  }

  // 2. Dashboard / Admin Tabs
  document.querySelectorAll("[data-tab-group]").forEach((group) => {
    const buttons = group.querySelectorAll(".tab-btn");
    buttons.forEach((btn) => {
      btn.addEventListener("click", () => {
        const targetId = btn.getAttribute("data-tab-target");
        const container = group.parentElement;
        buttons.forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        container.querySelectorAll(":scope > .tab-panel").forEach((panel) => {
          panel.classList.toggle("active", panel.id === targetId);
        });
      });
    });
  });

  // 3. Password Match Validation on Register Page
  const regForm = document.getElementById("registerForm");
  if (regForm) {
    regForm.addEventListener("submit", (e) => {
      const pw = document.getElementById("password").value;
      const cpw = document.getElementById("confirm_password").value;
      if (pw !== cpw) {
        e.preventDefault();
        alert("Passwords do not match. Please re-enter carefully.");
      }
    });
  }

  // 4. Report Page: Live Image Preview + AI Auto-Classifier
  const imageInput = document.getElementById("itemImageInput");
  const previewWrap = document.getElementById("imagePreviewWrap");
  const previewImg = document.getElementById("imagePreview");
  const aiPanel = document.getElementById("aiClassifyPanel");
  const aiResultText = document.getElementById("aiClassifyResult");
  const aiTagsContainer = document.getElementById("aiTagsContainer");
  const categorySelect = document.getElementById("categorySelect");
  const titleInput = document.getElementById("titleInput");
  const descInput = document.getElementById("descInput");

  async function runAIClassifier() {
    if (!aiPanel || !aiResultText) return;
    const formData = new FormData();
    if (imageInput && imageInput.files && imageInput.files[0]) {
      formData.append("image", imageInput.files[0]);
    }
    if (titleInput) formData.append("title", titleInput.value);
    if (descInput) formData.append("description", descInput.value);

    aiPanel.style.display = "block";
    aiResultText.textContent = "Analyzing visual features & keywords with ReFind AI...";

    try {
      const res = await fetch("/api/ai/classify", { method: "POST", body: formData });
      const data = await res.json();
      aiResultText.innerHTML = `Suggested Category: <strong>${data.suggested_category}</strong> (${data.confidence}% confidence) &bull; Color: <strong>${data.dominant_color}</strong>`;
      if (aiTagsContainer && Array.isArray(data.tags)) {
        aiTagsContainer.innerHTML = data.tags
          .map((t) => `<span class="badge badge-info">${t}</span>`)
          .join(" ");
      }
      if (categorySelect && data.suggested_category && !categorySelect.dataset.userEdited) {
        categorySelect.value = data.suggested_category;
      }
    } catch (err) {
      aiResultText.textContent = "AI preview unavailable offline; classification will run on submit.";
    }
  }

  if (categorySelect) {
    categorySelect.addEventListener("change", () => {
      categorySelect.dataset.userEdited = "true";
    });
  }

  if (imageInput) {
    imageInput.addEventListener("change", () => {
      const file = imageInput.files[0];
      if (file && previewImg && previewWrap) {
        const reader = new FileReader();
        reader.onload = (ev) => {
          previewImg.src = ev.target.result;
          previewWrap.style.display = "block";
        };
        reader.readAsDataURL(file);
        runAIClassifier();
      }
    });
  }

  const aiTriggerBtn = document.getElementById("aiSuggestBtn");
  if (aiTriggerBtn) {
    aiTriggerBtn.addEventListener("click", runAIClassifier);
  }

  // 5. OpenStreetMap Picker on Report Lost / Found Forms
  const pickerEl = document.getElementById("locationMapPicker");
  if (pickerEl) {
    const latInput = document.getElementById("latitudeInput");
    const lngInput = document.getElementById("longitudeInput");
    const locNameInput = document.getElementById("locationNameInput");
    const defaultLat = 28.6139;
    const defaultLng = 77.2090;

    let mapInstance = null;
    let marker = null;

    if (typeof L !== "undefined") {
      mapInstance = L.map("locationMapPicker").setView([defaultLat, defaultLng], 15);
      L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: "&copy; OpenStreetMap contributors",
      }).addTo(mapInstance);

      function setPin(lat, lng) {
        latInput.value = lat.toFixed(6);
        lngInput.value = lng.toFixed(6);
        if (marker) {
          marker.setLatLng([lat, lng]);
        } else {
          marker = L.marker([lat, lng]).addTo(mapInstance);
        }
        mapInstance.setView([lat, lng], 16);
      }

      mapInstance.on("click", (e) => {
        setPin(e.latlng.lat, e.latlng.lng);
      });

      document.querySelectorAll("[data-preset-loc]").forEach((chip) => {
        chip.addEventListener("click", () => {
          const lat = parseFloat(chip.dataset.lat);
          const lng = parseFloat(chip.dataset.lng);
          const label = chip.dataset.label;
          if (locNameInput) locNameInput.value = label;
          setPin(lat, lng);
        });
      });
    } else {
      pickerEl.innerHTML =
        '<div style="padding:1.25rem;color:#475569;font-size:0.9rem;">Interactive OpenStreetMap tiles require internet. You can still type the location name or click a quick campus preset below to attach GPS coordinates.</div>';
      document.querySelectorAll("[data-preset-loc]").forEach((chip) => {
        chip.addEventListener("click", () => {
          if (locNameInput) locNameInput.value = chip.dataset.label;
          if (latInput) latInput.value = chip.dataset.lat;
          if (lngInput) lngInput.value = chip.dataset.lng;
        });
      });
    }
  }

  // 6. Search Page OpenStreetMap Results Map
  const searchMapEl = document.getElementById("searchResultsMap");
  if (searchMapEl && typeof L !== "undefined" && window.REFIND_MAP_ITEMS) {
    const items = window.REFIND_MAP_ITEMS;
    const center = items.length ? [items[0].lat, items[0].lng] : [28.6139, 77.2090];
    const map = L.map("searchResultsMap").setView(center, 14);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap contributors",
    }).addTo(map);

    items.forEach((it) => {
      const m = L.marker([it.lat, it.lng]).addTo(map);
      m.bindPopup(
        `<strong>${it.report_type.toUpperCase()}: ${it.title}</strong><br>${it.location_name}<br><a href="${it.url}">View & AI Matches &rarr;</a>`
      );
    });
  }

  // 7. Single Item Detail Map + Nearby Matching Items
  const detailMapEl = document.getElementById("itemDetailMap");
  if (detailMapEl && typeof L !== "undefined") {
    const lat = parseFloat(detailMapEl.dataset.lat);
    const lng = parseFloat(detailMapEl.dataset.lng);
    const title = detailMapEl.dataset.title || "Item Location";
    if (!isNaN(lat) && !isNaN(lng)) {
      const map = L.map("itemDetailMap").setView([lat, lng], 15);
      L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: "&copy; OpenStreetMap contributors",
      }).addTo(map);
      const bounds = [[lat, lng]];
      L.marker([lat, lng]).addTo(map).bindPopup(`<strong>This Item:</strong> ${title}`).openPopup();

      const nearby = window.REFIND_NEARBY_MATCHES || [];
      nearby.forEach((m) => {
        if (m.lat != null && m.lng != null) {
          bounds.push([m.lat, m.lng]);
          const distLabel = m.distance_km != null ? ` (${m.distance_km} km away)` : "";
          L.circleMarker([m.lat, m.lng], {
            radius: 8,
            color: "#7c3aed",
            fillColor: "#7c3aed",
            fillOpacity: 0.85,
          })
            .addTo(map)
            .bindPopup(
              `<strong>${m.overall_score}% Match: ${m.title}</strong><br>${m.location_name}${distLabel}<br><a href="${m.url}">View Match &rarr;</a>`
            );
        }
      });

      if (bounds.length > 1) {
        map.fitBounds(bounds, { padding: [25, 25], maxZoom: 16 });
      }
    }
  }

  // 8. Lost-Item Location Heatmap
  const heatmapEl = document.getElementById("lostHeatmapMap");
  if (heatmapEl && typeof L !== "undefined" && window.REFIND_HEAT_POINTS) {
    const pts = window.REFIND_HEAT_POINTS;
    const center = pts.length ? [pts[0].lat, pts[0].lng] : [28.6139, 77.2090];
    const map = L.map("lostHeatmapMap").setView(center, 14);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap contributors",
    }).addTo(map);

    const heatData = pts
      .filter((p) => p.type === "lost")
      .map((p) => [p.lat, p.lng, 0.9]);

    if (typeof L.heatLayer === "function" && heatData.length) {
      L.heatLayer(heatData, { radius: 32, blur: 20, maxZoom: 17 }).addTo(map);
    }

    const bounds = [];
    pts.forEach((p) => {
      bounds.push([p.lat, p.lng]);
      const isLost = p.type === "lost";
      L.circle([p.lat, p.lng], {
        radius: isLost ? 140 : 85,
        color: isLost ? "#e11d48" : "#059669",
        fillColor: isLost ? "#e11d48" : "#059669",
        fillOpacity: isLost ? 0.25 : 0.16,
        weight: 1.5,
      })
        .addTo(map)
        .bindPopup(
          `<strong>${p.type.toUpperCase()}: ${p.title}</strong><br>${p.location_name}<br><a href="${p.url}">Inspect Item &rarr;</a>`
        );
    });
    if (bounds.length > 1) {
      map.fitBounds(bounds, { padding: [24, 24], maxZoom: 15 });
    }
  }

  // 9. Return Option Helper on Report Found Page
  const returnSelect = document.getElementById("return_option");
  const collLoc = document.getElementById("collection_location");
  const collDt = document.getElementById("collection_datetime");
  const retInstr = document.getElementById("return_instructions");
  if (returnSelect && collLoc && collDt && retInstr) {
    const updatePlaceholders = () => {
      const val = returnSelect.value;
      if (val === "direct_collection") {
        collLoc.placeholder = "Safe public spot (e.g., Library Main Entrance / Cafeteria Desk)";
        collDt.placeholder = "Proposed Date & Time (e.g., 2026-12-15 04:00 PM)";
        retInstr.placeholder = "How owner & finder will meet safely after verification";
      } else if (val === "college_office") {
        collLoc.placeholder = "e.g., Central Campus Security & Lost and Found Office, Block A";
        collDt.placeholder = "Office Hours (e.g., Mon-Sat 9:00 AM - 6:00 PM)";
        retInstr.placeholder = "e.g., Present Student ID card and hidden identifying proof at desk";
      } else {
        collLoc.placeholder = "City / Pickup area for manual courier dispatch";
        collDt.placeholder = "Estimated dispatch window (e.g., Within 24 hours of verification)";
        retInstr.placeholder = "Arrange courier manually via secure messaging (no automatic charges)";
      }
    };
    returnSelect.addEventListener("change", updatePlaceholders);
    updatePlaceholders();
  }
});
