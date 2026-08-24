"""EPA AirData client — hyperlocal ground-truth pollution for US cities.

Sirocco needs measured pollution at real monitors, because FortyGuard's
air-quality layer is a coarse atmospheric model: sampled points kilometres
apart differ by a fraction of an AQI unit and report identical CO2. Fine as a
background field, useless as street-level exposure.

Why the bulk archive rather than an API
----------------------------------------
EPA exposes the same data three ways, and only one of them works on a sprint:

  AQS API      requires an emailed key; fast queries, but the signup round-trip
               is a hard dependency we cannot schedule around
  AirNow API   also key-gated, and oriented at current conditions rather than
               the multi-year history the interaction fit needs
  AirData ZIP  pre-generated national hourly files, **no key at all**

The bulk files are 13-65 MB per pollutant-year, cached once and filtered
locally. That trades a one-time download for zero credentials and zero rate
limits, which is the right trade when the alternative blocks the whole
pipeline on an email arriving.

Parameter codes are EPA's own:
    44201 ozone · 88101 PM2.5 FRM/FEM · 42602 NO2 · 81102 PM10

A caution carried over from the earlier London build: a monitor appearing in a
site list is not a promise of data. Ranking London sites on their advertised
species found six of nineteen claimed ozone sites returning nothing at all —
~209,000 credits of context that would have been paired against empty columns.
EPA site metadata is worse in this respect, since it still lists monitors
decommissioned years ago.

`list_monitors` therefore derives the monitor set from the observation files
themselves, so a monitor only exists if it produced data. Prefer it over
anything metadata-derived when deciding where to spend.
"""
from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd
import requests

BASE_URL = "https://aqs.epa.gov/aqsweb/airdata"

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CACHE_DIR = PROJECT_ROOT / "data" / "epa_raw"

CONNECT_TIMEOUT = 15
READ_TIMEOUT = 900  # these are tens of megabytes over a slow public host
TIMEOUT = (CONNECT_TIMEOUT, READ_TIMEOUT)

# EPA parameter codes -> the pipeline's vocabulary.
PARAMETERS = {
    "O3": 44201,
    "PM25": 88101,
    "NO2": 42602,
    "PM10": 81102,
}

SPECIES_COLUMN = {
    "O3": "o3",
    "PM25": "pm25",
    "NO2": "no2",
    "PM10": "pm10",
}

# Ozone is reported in ppm and PM in ug/m3. The risk index compares against WHO
# guidelines stated in ug/m3, so ozone is converted at 25 C and 1 atm.
OZONE_PPM_TO_UGM3 = 1962.0

# Readings below this are treated as instrument malfunction rather than
# near-zero noise, and dropped. Chosen well below any plausible clean-air
# fluctuation so genuine noise is retained and clipped, not discarded.
NEGATIVE_NOISE_FLOOR = -5.0

# EPA land-use / location settings, mapped to a traffic-exposure ordinal the
# same way LAQN site types were. This is what lets the model distinguish a
# roadside monitor from a background one — the intra-city contrast a city
# average destroys.
EXPOSURE_BY_SETTING = {
    "URBAN AND CENTER CITY": 3,
    "SUBURBAN": 2,
    "RURAL": 1,
}
EXPOSURE_BY_LANDUSE = {
    "COMMERCIAL": 4,
    "INDUSTRIAL": 4,
    "MOBILE": 4,
    "RESIDENTIAL": 2,
    "AGRICULTURAL": 1,
    "FOREST": 1,
    "DESERT": 1,
    "BLIGHTED AREAS": 3,
}


@dataclass(frozen=True)
class Monitor:
    """One EPA monitoring site."""

    site_id: str  # "SS-CCC-NNNN": state-county-site, EPA's stable key
    name: str
    lat: float
    lon: float
    land_use: str
    location_setting: str
    county: str
    state: str

    @property
    def exposure_rank(self) -> int:
        """Traffic/urban exposure as an ordinal feature.

        Takes the stronger of the land-use and setting signals: a commercial
        parcel in a suburban setting is still traffic-exposed, and using the
        setting alone would wash that out.
        """
        return max(
            EXPOSURE_BY_LANDUSE.get(self.land_use.upper(), 0),
            EXPOSURE_BY_SETTING.get(self.location_setting.upper(), 0),
        )


def _cache_path(species: str, year: int) -> Path:
    return CACHE_DIR / f"hourly_{PARAMETERS[species]}_{year}.zip"


def download_year(species: str, year: int, force: bool = False) -> Path:
    """Fetch and cache one pollutant-year archive. Idempotent."""
    if species not in PARAMETERS:
        raise ValueError(f"unknown species {species!r}; expected one of {sorted(PARAMETERS)}")

    path = _cache_path(species, year)
    if path.exists() and not force:
        return path

    url = f"{BASE_URL}/hourly_{PARAMETERS[species]}_{year}.zip"
    path.parent.mkdir(parents=True, exist_ok=True)

    # An interrupted run leaves its .part behind. Clear it rather than resuming
    # into it: a partial file from a different session has no verified offset,
    # and appending to it would produce a corrupt archive that only fails much
    # later, during a read.
    stale = path.with_suffix(".part")
    stale.unlink(missing_ok=True)

    # Streamed to disk rather than held in memory: these run to 65 MB and there
    # is no reason to buffer the whole thing.
    with requests.get(url, stream=True, timeout=TIMEOUT) as response:
        response.raise_for_status()
        temporary = path.with_suffix(".part")
        with temporary.open("wb") as handle:
            for chunk in response.iter_content(chunk_size=1 << 20):
                handle.write(chunk)
        # Rename only once complete, so an interrupted download never leaves a
        # truncated file that later runs would treat as cached.
        temporary.replace(path)

    return path


def _read_archive(path: Path, bbox: dict | None) -> pd.DataFrame:
    """Read one archive, filtering to a bounding box while streaming.

    Filtering during the read rather than after keeps peak memory to the size
    of the retained subset. A national hourly file is millions of rows; one
    metro is a small fraction of that.
    """
    keep = [
        "State Code",
        "County Code",
        "Site Num",
        "Latitude",
        "Longitude",
        "Date GMT",
        "Time GMT",
        "Sample Measurement",
        "Units of Measure",
        "State Name",
        "County Name",
    ]

    with zipfile.ZipFile(path) as archive:
        member = archive.namelist()[0]
        with archive.open(member) as handle:
            text = io.TextIOWrapper(handle, encoding="utf-8", errors="replace")
            chunks = []
            for chunk in pd.read_csv(text, usecols=keep, chunksize=500_000, low_memory=False):
                if bbox:
                    chunk = chunk[
                        chunk["Latitude"].between(bbox["south"], bbox["north"])
                        & chunk["Longitude"].between(bbox["west"], bbox["east"])
                    ]
                if not chunk.empty:
                    chunks.append(chunk)

    if not chunks:
        return pd.DataFrame()
    return pd.concat(chunks, ignore_index=True)


def _subset_cache_path(species: str, year: int, bbox: dict | None) -> Path:
    """Cache path for one pollutant-year already filtered to a bounding box.

    Keyed on the rounded box so a caller that passes marginally different floats
    still hits the cache, while a genuinely different region does not.
    """
    if bbox is None:
        key = "all"
    else:
        key = "_".join(
            f"{bbox[edge]:.3f}" for edge in ("west", "south", "east", "north")
        )
    return CACHE_DIR / "subsets" / f"{species}_{year}_{key}.parquet"


def load_species(
    species: str,
    years: list[int],
    bbox: dict | None = None,
) -> pd.DataFrame:
    """Hourly observations for one pollutant across years, within a bbox.

    Returns `ts` (UTC), `site_id`, `lat`, `lon`, and the mapped species column.
    Ozone is converted from ppm to ug/m3 so every pollutant shares one unit.

    The bbox-filtered subset is cached to parquet. Without it, every caller
    re-decompresses and re-parses the national archive — 64 MB and millions of
    rows for a metro that occupies a fraction of a percent of it — and
    `build_grid` alone would do that twice per species before `backfill` even
    starts.
    """
    frames = []
    for year in years:
        cache = _subset_cache_path(species, year, bbox)
        if cache.exists():
            frames.append(pd.read_parquet(cache))
            continue

        path = download_year(species, year)
        frame = _read_archive(path, bbox)
        cache.parent.mkdir(parents=True, exist_ok=True)
        # Cache even an empty result: "this metro has no monitors for this
        # pollutant-year" is a useful answer, and re-deriving it is expensive.
        frame.to_parquet(cache, index=False)
        if not frame.empty:
            frames.append(frame)

    frames = [f for f in frames if not f.empty]
    if not frames:
        return pd.DataFrame()

    data = pd.concat(frames, ignore_index=True)

    data["ts"] = pd.to_datetime(
        data["Date GMT"] + " " + data["Time GMT"], utc=True, format="%Y-%m-%d %H:%M"
    )
    data["site_id"] = (
        data["State Code"].astype(str).str.zfill(2)
        + "-"
        + data["County Code"].astype(str).str.zfill(3)
        + "-"
        + data["Site Num"].astype(str).str.zfill(4)
    )

    column = SPECIES_COLUMN[species]
    values = pd.to_numeric(data["Sample Measurement"], errors="coerce")
    if species == "O3":
        # EPA reports ozone in ppm; everything downstream expects ug/m3.
        values = values * OZONE_PPM_TO_UGM3

    # EPA publishes small negative concentrations. They are not errors — they
    # are genuine instrument noise around zero on clean-air hours, and EPA's own
    # guidance is to retain rather than discard them so averages stay unbiased.
    # They are clipped to zero here because a negative pollutant concentration
    # is meaningless to the risk index and would score as "cleaner than clean".
    # Anything far below zero is a malfunction, not noise, so it is dropped.
    values = values.where(values >= NEGATIVE_NOISE_FLOOR)
    data[column] = values.clip(lower=0.0)

    result = data[["ts", "site_id", "Latitude", "Longitude", column]].rename(
        columns={"Latitude": "lat", "Longitude": "lon"}
    )
    # A null measurement means the instrument was down that hour; carrying it
    # forward only spreads NaN through feature engineering later.
    result = result.dropna(subset=[column])
    return result.sort_values(["site_id", "ts"]).reset_index(drop=True)


def list_monitors(species: str, years: list[int], bbox: dict | None = None) -> list[Monitor]:
    """Monitors that actually reported this pollutant in the given years.

    Derived from the observation files rather than EPA's site metadata, so a
    monitor only appears if it produced data. That is the cheapest possible
    guard against the phantom-site problem.
    """
    sites = load_sites_metadata()
    observed = load_species(species, years, bbox)
    if observed.empty:
        return []

    monitors = []
    for site_id, group in observed.groupby("site_id"):
        meta = sites.get(site_id, {})
        monitors.append(
            Monitor(
                site_id=site_id,
                name=meta.get("local_site_name") or site_id,
                lat=float(group["lat"].iloc[0]),
                lon=float(group["lon"].iloc[0]),
                land_use=meta.get("land_use", ""),
                location_setting=meta.get("location_setting", ""),
                county=meta.get("county_name", ""),
                state=meta.get("state_name", ""),
            )
        )
    return monitors


def load_sites_metadata() -> dict[str, dict]:
    """EPA's site descriptions, keyed by the same state-county-site id.

    Supplies land use and location setting, which become the exposure ordinal.
    Cached alongside the observation archives.
    """
    path = CACHE_DIR / "aqs_sites.zip"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with requests.get(f"{BASE_URL}/aqs_sites.zip", stream=True, timeout=TIMEOUT) as response:
            response.raise_for_status()
            temporary = path.with_suffix(".part")
            with temporary.open("wb") as handle:
                for chunk in response.iter_content(chunk_size=1 << 20):
                    handle.write(chunk)
            temporary.replace(path)

    with zipfile.ZipFile(path) as archive:
        member = archive.namelist()[0]
        with archive.open(member) as handle:
            frame = pd.read_csv(io.TextIOWrapper(handle, encoding="utf-8", errors="replace"), low_memory=False)

    frame["site_id"] = (
        frame["State Code"].astype(str).str.zfill(2)
        + "-"
        + frame["County Code"].astype(str).str.zfill(3)
        + "-"
        + frame["Site Number"].astype(str).str.zfill(4)
    )

    return {
        row["site_id"]: {
            "local_site_name": row.get("Local Site Name"),
            "land_use": str(row.get("Land Use") or ""),
            "location_setting": str(row.get("Location Setting") or ""),
            "county_name": str(row.get("County Name") or ""),
            "state_name": str(row.get("State Name") or ""),
        }
        for _, row in frame.iterrows()
    }


def years_covering(start: date, end: date) -> list[int]:
    """Which archive years a date range needs."""
    return list(range(start.year, end.year + 1))
