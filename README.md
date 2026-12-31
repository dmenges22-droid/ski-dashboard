# Mid-Atlantic Ski Dashboard: live data setup

This repository holds the JSON feed for the Google Sites dashboard. A GitHub Actions workflow runs every 3 hours and updates `data.json` from the seven Vail Resorts status pages.

## Files
- `data.json`: dashboard-readable feed, seeded with resort IDs and null live values.
- `scripts/update_conditions.py`: best-effort scraper for the official lift/trail status page data.
- `.github/workflows/refresh.yml`: scheduled runner that commits changes back to the repository.

## Set up GitHub Pages
1. Open the repository's **Settings** tab.
2. Click **Pages** in the left menu.
3. Under **Build and deployment**, choose **Deploy from a branch**.
4. Set branch to **main**, folder to **/(root)**, and click **Save**.
5. After Pages publishes, the JSON feed should be available at:
   `https://dmenges22-droid.github.io/ski-dashboard/data.json`

## Run the updater once
1. Click the **Actions** tab.
2. Select **Refresh ski conditions**.
3. Click **Run workflow**, then the green **Run workflow** button.
4. Open the run and check whether each resort reports `OK` or `ERROR`.
5. If the first run errors for a resort, its previous values remain intact. The resort page may have changed its embedded JSON format; don't treat missing data as zero.

## Dashboard embed
In the Google Sites HTML, use this exact feed URL:
`https://dmenges22-droid.github.io/ski-dashboard/data.json`

The data loader should map `data.resorts[resort.id]` onto the existing `RESORT_DATA` entries and then call `updateKPIs()` and `renderResorts()`. If the live feed is unavailable, keep the existing snapshot.

This is a personal dashboard scraper of public status pages, not an official resort API. Verify directly with the resort before skiing. Status page formats and page availability can change.
