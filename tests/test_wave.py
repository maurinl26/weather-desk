"""Houle (ECMWF HRES wave) — catalogue, décodage GRIB et garde-fous de wave()."""

import numpy as np
import pytest

from weather_desk.data import DATA, WAVE_FIELDS, decode_field


def make_wave_grib(parameter: str):
    import eccodes as ec

    handle = ec.codes_grib_new_from_samples("regular_ll_sfc_grib2")
    try:
        settings = {
            "Ni": 72,
            "Nj": 10,
            "latitudeOfFirstGridPointInDegrees": 70,
            "latitudeOfLastGridPointInDegrees": 25,
            "longitudeOfFirstGridPointInDegrees": 0,
            "longitudeOfLastGridPointInDegrees": 355,
            "iDirectionIncrementInDegrees": 5,
            "jDirectionIncrementInDegrees": 5,
            "dataDate": 20260930,
            "dataTime": 0,
            "forecastTime": 6,
        }
        for key, value in settings.items():
            ec.codes_set(handle, key, value)
        ec.codes_set(handle, "shortName", parameter)
        bases = {"swh": 2.0, "mwd": 240.0, "mwp": 8.0}
        ec.codes_set_values(handle, np.full(72 * 10, bases[parameter]))
        return ec.codes_get_message(handle)
    finally:
        ec.codes_release(handle)


@pytest.mark.parametrize("parameter,expected", [("swh", 2.0), ("mwd", 240.0), ("mwp", 8.0)])
def test_wave_grib_decodes_without_unit_conversion(parameter, expected):
    grib = make_wave_grib(parameter)
    lon, lat, values = decode_field(grib, parameter, "2026-09-30T00:00:00Z", 6)
    assert values[0, 0] == pytest.approx(expected)


def test_wave_fields_catalogue_is_distinct_from_atmospheric_fields():
    from weather_desk.data import MODEL_FIELDS

    assert set(WAVE_FIELDS) & set(MODEL_FIELDS) == set()
    assert set(WAVE_FIELDS) == {"swh", "mwd", "mwp"}


def test_wave_rejects_unknown_field():
    with pytest.raises(ValueError, match="inconnu"):
        DATA.wave("2026-09-30T00:00:00Z", 6, ("not_a_field",))


def test_wave_rejects_step_not_on_the_3h_grid():
    with pytest.raises(ValueError, match="Échéance houle"):
        DATA.wave("2026-09-30T00:00:00Z", 2, ("swh",))


def test_wave_frame_metadata_identifies_the_wave_stream_distinctly_from_model():
    from weather_desk.data import ModelFrame

    frame = ModelFrame("2026-09-30T00:00:00Z", 6, {}, {}, {}, {})
    assert frame.metadata()["source"] != "ECMWF HRES wave Open Data 0.25°"
