"""Courants CMEMS — catalogue, décodage NetCDF et garde-fous de currents()."""

import io

import numpy as np
import pytest

from weather_desk.analysis import checksum
from weather_desk.data import (
    CMEMS_CURRENT_DATASET,
    CURRENT_FIELDS,
    DOMAIN,
    CurrentsFrame,
    WeatherData,
    contours,
    decode_current_netcdf,
)

VALID = "2026-12-08T12:00:00Z"


def make_cmems_netcdf(
    valid_time=VALID,
    units="m s-1",
    land_mask=True,
    coverage=1.0,
    uo=0.8,
    vo=0.6,
    ramp=False,
):
    """Construit un NetCDF synthétique calqué sur la structure CMEMS phy-cur :
    dims (time, latitude, longitude), variables uo/vo en m s-1, masque terre
    en NaN, grilles couvrant largement DOMAIN. `ramp` fait varier uo selon la
    longitude pour que les isolignes aient des croisements à tracer."""
    import xarray as xr

    stamp = valid_time.replace("Z", "")
    lon = np.arange(DOMAIN[0] - 5, DOMAIN[2] + 5, 1.0)
    lat = np.arange(DOMAIN[1] - 5, DOMAIN[3] + 5, 1.0)
    if ramp:
        uo_grid = np.broadcast_to(0.3 + 0.01 * np.arange(lon.size), (lat.size, lon.size))
    else:
        uo_grid = np.full((lat.size, lon.size), uo)
    uo_grid = np.asarray(uo_grid, dtype="float32").copy()
    vo_grid = np.full((lat.size, lon.size), vo, dtype="float32")
    if land_mask:
        uo_grid[10:14, 20:24] = np.nan
        vo_grid[10:14, 20:24] = np.nan
    if coverage < 1.0:
        n_nan = int((1.0 - coverage) * uo_grid.size)
        flat = uo_grid.reshape(-1)
        flat[:n_nan] = np.nan
        uo_grid = flat.reshape(uo_grid.shape).copy()
        flat = vo_grid.reshape(-1)
        flat[:n_nan] = np.nan
        vo_grid = flat.reshape(vo_grid.shape).copy()
    dataset = xr.Dataset(
        data_vars={
            "uo": (("time", "latitude", "longitude"), np.stack([uo_grid])),
            "vo": (("time", "latitude", "longitude"), np.stack([vo_grid])),
        },
        coords={
            "time": [np.datetime64(stamp)],
            "latitude": lat,
            "longitude": lon,
        },
        attrs={"dataset_id": CMEMS_CURRENT_DATASET},
    )
    dataset["uo"].attrs["units"] = units
    dataset["vo"].attrs["units"] = units
    buffer = io.BytesIO()
    dataset.to_netcdf(buffer, engine="h5netcdf")
    return buffer.getvalue()


def test_catalogue_current_fields():
    spec = CURRENT_FIELDS["currents"]
    assert spec.parameters == ("uo", "vo")
    assert spec.units == "m/s"
    assert spec.interval == 0.25


def test_decode_current_netcdf_speed_and_domain():
    lon, lat, speed = decode_current_netcdf(make_cmems_netcdf(), VALID)
    west, south, east, north = DOMAIN
    assert lon.min() >= west and lon.max() <= east
    assert lat.min() >= south and lat.max() <= north
    # Norme de (0.8, 0.6) = 1.0 m/s sur les cellules océan.
    finite = np.isfinite(speed)
    assert (~finite).any()  # masque terre bien transmis
    ocean = speed[finite]
    assert ocean.size > 0
    assert np.allclose(ocean, 1.0)


def test_decode_current_netcdf_rejects_wrong_units():
    content = make_cmems_netcdf(units="cm/s")
    with pytest.raises(ValueError, match="Unités"):
        decode_current_netcdf(content, VALID)


def test_decode_current_netcdf_rejects_missing_time():
    content = make_cmems_netcdf()
    with pytest.raises(ValueError, match="Échéance"):
        decode_current_netcdf(content, "2026-12-08T18:00:00Z")


def test_decode_current_netcdf_rejects_low_coverage():
    content = make_cmems_netcdf(coverage=0.3)
    with pytest.raises(ValueError, match="Couverture"):
        decode_current_netcdf(content, VALID)


def test_decode_current_netcdf_rejects_missing_variable():
    import xarray as xr

    dataset = xr.Dataset(
        data_vars={"uo": (("latitude", "longitude"), np.zeros((4, 4), dtype="float32"))},
        coords={
            "latitude": [30.0, 31.0, 32.0, 33.0],
            "longitude": [-10.0, -9.0, -8.0, -7.0],
        },
    )
    buffer = io.BytesIO()
    dataset.to_netcdf(buffer, engine="h5netcdf")
    with pytest.raises(ValueError, match="absentes"):
        decode_current_netcdf(buffer.getvalue(), VALID)


def test_contours_tolerate_nan_mask():
    values = np.tile(np.linspace(0.2, 1.4, 4), (4, 1))
    values[1, 1] = np.nan
    data = contours(np.linspace(-10, -7, 4), np.linspace(30, 33, 4), values, 0.25)
    assert data["level"]  # des niveaux existent malgré le NaN


def test_currents_frame_metadata_and_caching(monkeypatch, tmp_path):
    from weather_desk import data as data_module

    content = make_cmems_netcdf(ramp=True)
    calls = []

    def fake_fetch(vt):
        calls.append(vt)
        return content

    monkeypatch.setattr(data_module, "cmems_currents_netcdf", fake_fetch)
    weather = WeatherData(data_module.DiskCache(tmp_path / "cache"))

    frame = weather.currents(VALID)
    assert isinstance(frame, CurrentsFrame)
    assert frame.fields["currents"]["level"]  # isolignes calculées
    metadata = frame.metadata()
    assert metadata["frame_id"] == f"cmems-currents/{VALID}"
    assert metadata["kind"] == "netcdf_contours"
    assert CMEMS_CURRENT_DATASET in metadata["provider"]
    assert metadata["artifacts"]["live/cmems-currents.nc"]["sha256"] == checksum(content)
    assert "vers où va le courant" in metadata["notes"]

    # Cache disque : un seul téléchargement pour la même échéance.
    weather.currents(VALID)
    assert len(calls) == 1


def test_currents_actionnable_error_without_credentials(monkeypatch, tmp_path):
    from weather_desk import data as data_module

    def boom(valid_time):
        raise RuntimeError("401 Unauthorized")

    monkeypatch.setattr(data_module, "cmems_currents_netcdf", boom)
    monkeypatch.delenv("COPERNICUSMARINE_USERNAME", raising=False)
    monkeypatch.delenv("COPERNICUSMARINE_PASSWORD", raising=False)
    weather = WeatherData(data_module.DiskCache(tmp_path / "cache"))
    with pytest.raises(ValueError, match="data.marine.copernicus.eu/register"):
        weather.currents(VALID)
