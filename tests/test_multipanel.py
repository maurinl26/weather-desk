"""Panneaux indépendants et caméras déliables — issue #1, spec « Workspace et panneaux »."""

from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace

from weather_desk.ui import WeatherDesk
from weather_desk.workspace import SQLiteWorkspaceRepository, WorkspaceService


def _two_panel_service(tmp_path):
    service = WorkspaceService(SQLiteWorkspaceRepository(Path(tmp_path) / "workspace.sqlite3"))
    state = service.read()
    state = service.apply(
        [{"op": "set_layout", "layout": "2-horizontal"}], expected_revision=state.revision
    )
    state = service.apply(
        [
            {
                "op": "configure_panel",
                "panel_id": state.panels[0].panel_id,
                "changes": {"fields": ["msl"], "satellite_product": "msg_fes:wv062"},
            },
            {
                "op": "configure_panel",
                "panel_id": state.panels[1].panel_id,
                "changes": {"fields": ["t2m"], "satellite_product": "msg_fes:ir108"},
            },
        ],
        expected_revision=state.revision,
    )
    return service, state


def test_two_panels_keep_independent_sources_and_fields(tmp_path):
    service, state = _two_panel_service(tmp_path)

    desk = WeatherDesk(service)

    first, second = desk.live_panels[0], desk.live_panels[1]
    # Chaque panneau a restauré SA configuration, pas celle du panneau 1.
    assert first.model_fields.value == ["msl"]
    assert second.model_fields.value == ["t2m"]
    assert first.current_product == "msg_fes:wv062"
    assert second.current_product == "msg_fes:ir108"
    # Les sources de données sont distinctes : modifier un panneau ne réécrit
    # pas les couches de l'autre.
    assert first.sat_data is not second.sat_data
    assert first.field_data["msl"] is not second.field_data["msl"]
    assert first.sat_renderers[0].data_source is not second.sat_renderers[0].data_source


def test_failure_of_one_panel_does_not_block_the_other():
    desk = WeatherDesk()
    failing, working = desk.live_panels[0], desk.live_panels[1]
    failed_future = Future()
    failed_future.set_exception(RuntimeError("réseau coupé"))

    # Le panneau 1 échoue : son statut porte l'erreur, sans lever d'exception.
    failing.pending["model"] = (failed_future, failing.apply_model)
    failing.poll()
    assert "indisponible" in failing.model_status.object
    assert failing.model is None
    # Le panneau 2 charge et affiche ses données normalement.
    frame = SimpleNamespace(
        run="2026-10-02T12:00:00Z",
        step=6,
        fields={"msl": {"xs": [[0, 10]], "ys": [[0, 20]], "level": [1000]}},
        msl={"xs": [[0, 10]], "ys": [[0, 20]], "level": [1000]},
        gh={"xs": [], "ys": [], "level": []},
        wind=None,
        metadata=lambda: {"valid_time": "2026-10-02T18:00:00Z"},
    )
    working.apply_model(frame)
    assert working.model is frame
    assert "IFS +6 h" in working.model_status.object
    # La carte du panneau 2 affiche bien les contours reçus.
    assert working.field_data["msl"].data["xs"] == [[0, 10]]


def test_camera_synced_by_default_can_delink_and_resync(tmp_path):
    service, state = _two_panel_service(tmp_path)
    desk = WeatherDesk(service)

    # Synchronisée par défaut : chaque carte a ses propres ranges, mais un
    # mouvement du panneau 1 les entraîne toutes.
    assert desk.camera_sync is True
    assert desk.camera_sync_toggle.value is True
    assert desk.maps[1].x_range is not desk.maps[0].x_range
    desk.maps[0].x_range.start += 150_000
    assert desk.maps[1].x_range.start == desk.maps[0].x_range.start

    # Déliaison : le panneau 2 explore sa propre vue sans bouger les autres.
    desk.camera_sync_toggle.value = False
    assert desk.camera_sync is False
    assert service.read().camera_sync is False
    reference = desk.maps[0].x_range.start
    desk.maps[1].x_range.start += 400_000
    assert desk.maps[0].x_range.start == reference
    assert desk.maps[2].x_range.start == reference
    assert desk.maps[1].x_range.start != reference

    # Resynchronisation : toutes les caméras reviennent sur celle du panneau 1.
    desk._resync_cameras(None)
    assert desk.maps[1].x_range.start == desk.maps[0].x_range.start == reference


def test_camera_sync_setting_is_restored_across_sessions(tmp_path):
    service, state = _two_panel_service(tmp_path)
    state = service.apply(
        [{"op": "set_camera_sync", "enabled": False}], expected_revision=state.revision
    )
    assert state.camera_sync is False

    desk = WeatherDesk(service)
    assert desk.camera_sync is False
    assert desk.camera_sync_toggle.value is False


def test_active_panel_configuration_persists_to_that_panel(tmp_path):
    service, state = _two_panel_service(tmp_path)
    desk = WeatherDesk(service)

    # L'utilisateur sélectionne le panneau 2 et change ses champs : seul ce
    # panneau est enregistré, le panneau 1 reste sur "msl".
    desk.active_panel.value = 1
    desk.live_panels[1].model_fields.value = ["wind10m"]

    saved = service.read()
    assert saved.panels[0].fields == ("msl",)
    assert saved.panels[1].fields == ("wind10m",)

    reopened = WeatherDesk(
        WorkspaceService(SQLiteWorkspaceRepository(tmp_path / "workspace.sqlite3"))
    )
    assert reopened.live_panels[0].model_fields.value == ["msl"]
    assert reopened.live_panels[1].model_fields.value == ["wind10m"]


def test_panel_failure_keeps_other_panel_displayable_in_manifest(tmp_path):
    """L'échec du chargeur d'un panneau n'empêche pas d'exporter les métadonnées de l'autre."""
    desk = WeatherDesk()
    failed_future = Future()
    failed_future.set_exception(RuntimeError("satellite coupé"))
    desk.live_panels[0].pending["satellite"] = (failed_future, desk.live_panels[0].apply_satellite)
    desk.live_panels[0].poll()

    # Les données du panneau 2 restent disponibles dans le manifeste.
    working = desk.live_panels[1]
    frame = SimpleNamespace(
        run="2026-10-02T12:00:00Z",
        step=6,
        fields={"msl": {"xs": [[0, 10]], "ys": [[0, 20]], "level": [1000]}},
        msl={"xs": [[0, 10]], "ys": [[0, 20]], "level": [1000]},
        gh={"xs": [], "ys": [], "level": []},
        wind=None,
        metadata=lambda: {"valid_time": "2026-10-02T18:00:00Z", "kind": "model"},
    )
    working.apply_model(frame)
    entries = desk._live_sources_metadata()
    panels_with_entries = {entry["panel"] for entry in entries if entry.get("kind") == "model"}
    assert 2 in panels_with_entries
