// Paste this function near the bottom of your existing dashboard <script>,
// before the "Initialize" section. Then replace the old initialize calls with
// createSnow(); loadLiveData(); (updateKPIs/renderResorts run after fetch or fallback.)

async function loadLiveData() {
    const feedUrl = "https://dmenges22-droid.github.io/ski-dashboard/data.json";
    const label = document.getElementById("last-updated");
    try {
        const response = await fetch(feedUrl + "?t=" + Date.now(), { cache: "no-store" });
        if (!response.ok) throw new Error("Feed HTTP " + response.status);
        const feed = await response.json();

        let changed = 0;
        RESORT_DATA.forEach(resort => {
            const live = feed.resorts && feed.resorts[resort.id];
            if (!live || !Number.isFinite(live.liftsOpen) || !Number.isFinite(live.trailsOpen)) return;

            ["status", "liftsOpen", "liftsTotal", "trailsOpen", "trailsTotal",
             "baseDepth", "snow24h", "surface", "sampleTrails"].forEach(key => {
                if (live[key] !== null && live[key] !== undefined) resort[key] = live[key];
            });
            changed++;
        });

        if (label) {
            const time = feed.updatedAt ? new Date(feed.updatedAt).toLocaleString() : "unknown";
            label.textContent = "Live conditions updated: " + time + " (" + changed + "/7 resorts)";
        }
    } catch (err) {
        console.warn("Live ski conditions unavailable; using the saved dashboard snapshot.", err);
        if (label) label.textContent = "Live feed unavailable — showing saved snapshot";
    }
    updateKPIs();
    renderResorts();
}
