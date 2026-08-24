"""London Air Quality Network client — hyperlocal ground-truth pollution.

Sirocco's premise needs both of its axes to vary *within* a city. FortyGuard
delivers that for temperature (60 m tiles), but its air-quality layer is a
coarse atmospheric model: two points 5 km apart in central London differ by
0.5 AQI units, and CO2/methane are byte-identical. Good enough as a background
field, useless as street-level pollution.

LAQN closes that gap. Imperial College's Environmental Research Group runs
258 open monitoring sites across London, publishes hourly history back years,
and — critically for a one-week sprint — requires **no API key at all**.

The `SiteType` classification is the reason this source is worth more than its
station count suggests. Each site is tagged Kerbside, Roadside, Urban Background
or Suburban, which is a ready-made intra-city exposure gradient: a kerbside NO2
reading and an urban-background reading half a kilometre apart are the exact
contrast a city-average product cannot show.

Species coverage across open sites (measured, not documented):
    NO2 69 · PM10 51 · PM25 47 · O3 19 · SO2 8 · CO 3

Ozone sits at only 19 sites, which is the binding constraint on the heat-ozone
half of the analysis — a real limitation to state plainly rather than paper over.

Docs: https://www.londonair.org.uk/London/API
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE_URL = "https://api.erg.ic.ac.uk/AirQuality"

CONNECT_TIMEOUT = 15
READ_TIMEOUT = 60
TIMEOUT = (CONNECT_TIMEOUT, READ_TIMEOUT)

# LAQN species codes -> the pipeline's vocabulary.
SPECIES = {
    "NO2": "no2",
    "O3": "o3",
    "PM25": "pm25",
    "PM10": "pm10",
    "SO2": "so2",
    "CO": "co",
}

# Site types ordered from most traffic-exposed to least. Kept as an explicit
# ordering because "how exposed is this site" is a model feature, not just a label.
SITE_TYPE_EXPOSURE = {
    "Kerbside": 4,
    "Roadside": 3,
    "Urban Background": 2,
    "Suburban": 1,
    "Industrial": 3,
}


@dataclass(frozen=True)
class Site:
    """One monitoring station."""

    code: str
    name: str
    lat: float
    lon: float
    site_type: str
    la_name: str  # local authority / borough

    @property
    def exposure_rank(self) -> int:
        """Traffic exposure as an ordinal feature; 0 when the type is unknown."""
        return SITE_TYPE_EXPOSURE.get(self.site_type, 0)


def _make_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=4,
        connect=3,
        read=3,
        backoff_factor=2,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET"]),
    )
    session.mount("https://", HTTPAdapter(max_retries=retry, pool_maxsize=8))
    return session


_SESSION = _make_session()


def _get(path: str) -> dict:
    response = _SESSION.get(f"{BASE_URL}{path}", timeout=TIMEOUT)
    response.raise_for_status()
    return response.json()


def _as_list(value) -> list:
    """LAQN collapses single-element arrays into bare objects. Re-expand them."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def list_sites(open_only: bool = True) -> list[Site]:
    """Every London monitoring site, newest metadata."""
    payload = _get("/Information/MonitoringSites/GroupName=London/Json")
    sites = []
    for raw in _as_list(payload.get("Sites", {}).get("Site")):
        if open_only and raw.get("@DateClosed"):
            continue
        try:
            lat, lon = float(raw["@Latitude"]), float(raw["@Longitude"])
        except (KeyError, TypeError, ValueError):
            continue  # a handful of sites carry no usable coordinates
        if lat == 0.0 and lon == 0.0:
            continue
        sites.append(
            Site(
                code=raw.get("@SiteCode", ""),
                name=raw.get("@SiteName", ""),
                lat=lat,
                lon=lon,
                site_type=raw.get("@SiteType", ""),
                la_name=raw.get("@LocalAuthorityName", ""),
            )
        )
    return sites


def sites_measuring(species: str, open_only: bool = True) -> list[str]:
    """Site codes currently measuring one species, e.g. "O3".

    Uses the species endpoint rather than filtering `list_sites`, because a site
    can be open while a particular instrument at it has been decommissioned.
    """
    payload = _get("/Information/MonitoringSiteSpecies/GroupName=London/Json")
    codes = []
    for raw in _as_list(payload.get("Sites", {}).get("Site")):
        if open_only and raw.get("@DateClosed"):
            continue
        for entry in _as_list(raw.get("Species")):
            if entry.get("@SpeciesCode") != species:
                continue
            if open_only and entry.get("@DateMeasurementFinished"):
                continue
            codes.append(raw.get("@SiteCode", ""))
    return [code for code in codes if code]


def fetch_series(site_code: str, species: str, start: date, end: date) -> pd.DataFrame:
    """Hourly readings for one site and species over a date range.

    Returns columns `ts` (UTC) and the mapped species name. Nulls are dropped —
    LAQN returns an empty `@Value` for every hour an instrument was offline, and
    carrying those through to feature engineering only invites silent NaN spread.
    """
    path = (
        f"/Data/SiteSpecies/SiteCode={site_code}/SpeciesCode={species}"
        f"/StartDate={start.isoformat()}/EndDate={end.isoformat()}/Json"
    )
    payload = _get(path)
    rows = _as_list(payload.get("RawAQData", {}).get("Data"))

    column = SPECIES.get(species, species.lower())
    records = []
    for row in rows:
        value = row.get("@Value")
        if value in (None, ""):
            continue
        try:
            records.append(
                {
                    "ts": pd.to_datetime(row["@MeasurementDateGMT"], utc=True),
                    column: float(value),
                }
            )
        except (KeyError, ValueError):
            continue

    frame = pd.DataFrame(records)
    if not frame.empty:
        frame["site_code"] = site_code
    return frame


def fetch_site_species(
    site_code: str, species_list: list[str], start: date, end: date
) -> pd.DataFrame:
    """Several species for one site, merged onto a shared hourly timestamp axis.

    An outer merge on purpose: a site measuring NO2 but not O3 should still
    contribute its NO2 history rather than being dropped for the gap.
    """
    merged: pd.DataFrame | None = None
    for species in species_list:
        frame = fetch_series(site_code, species, start, end)
        if frame.empty:
            continue
        frame = frame.drop(columns=["site_code"])
        merged = frame if merged is None else merged.merge(frame, on="ts", how="outer")

    if merged is None:
        return pd.DataFrame()
    merged["site_code"] = site_code
    return merged.sort_values("ts").reset_index(drop=True)
