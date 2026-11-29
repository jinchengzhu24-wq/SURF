"""Tests for self-hosted /tutorial/ interactive player guide and legacy PDF 307 redirect."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from server.main import create_app
from server.settings import SokobanSettings


def test_tutorial_static_mount_no_cache_and_legacy_pdf_redirect(tmp_path: Path) -> None:
    static_dir = tmp_path / "dist"
    dashboard_dir = static_dir / "dashboard"
    dashboard_dir.mkdir(parents=True)
    (dashboard_dir / "index.html").write_text(
        "<!doctype html><html><body>Dashboard</body></html>",
        encoding="utf-8",
    )

    tutorial_dir = static_dir / "tutorial"
    (tutorial_dir / "assets").mkdir(parents=True)
    (tutorial_dir / "index.html").write_text(
        "<!doctype html><html><body><div id='app'>Tutorial</div></body></html>",
        encoding="utf-8",
    )
    (tutorial_dir / "assets" / "app.js").write_text(
        "console.log('tutorial');",
        encoding="utf-8",
    )

    settings = SokobanSettings(
        data_dir=tmp_path / "data",
        db_path=tmp_path / "data" / "tutorial_static.sqlite3",
        static_dir=static_dir,
        token_secret="unit-test-strong-secret-key-987654",
        reaper_enabled=False,
    )
    assert settings.tutorial_dist_dir == tutorial_dir

    app = create_app(settings=settings)
    with TestClient(app) as client:
        entry = client.get("/tutorial/")
        assert entry.status_code == 200
        assert "Tutorial" in entry.text
        assert entry.headers.get("cache-control") == "no-cache, must-revalidate"

        no_slash = client.get("/tutorial", follow_redirects=False)
        assert no_slash.status_code in (307, 308)
        assert no_slash.headers["location"].endswith("/tutorial/")
        assert no_slash.headers.get("cache-control") == "no-cache, must-revalidate"

        asset = client.get("/tutorial/assets/app.js")
        assert asset.status_code == 200
        assert "tutorial" in asset.text
        assert asset.headers.get("cache-control") != "no-cache, must-revalidate"

        legacy_pdf = client.get(
            "/frontend/tutorial/Sokoban_Tutorial_Bilingual.pdf",
            follow_redirects=False,
        )
        assert legacy_pdf.status_code == 307
        assert legacy_pdf.headers["location"] == "/tutorial/"
        assert legacy_pdf.headers.get("cache-control") == "no-cache, must-revalidate"
