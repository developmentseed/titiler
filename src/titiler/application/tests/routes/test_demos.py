"""test demos."""


def test_cog_viewer(app):
    """Test COG Viewer."""
    response = app.get("/cog/viewer", headers={"accept-encoding": "gzip"})
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert response.headers["content-encoding"] == "gzip"
    assert "const validate_endpoint = 'http://testserver/cog/validate'" in response.text
    assert "id='btn-metadata-toggle'" in response.text
    assert "id='metadata-panel'" in response.text


def test_stac_viewer(app):
    """Test STAC Viewer."""
    response = app.get("/stac/viewer", headers={"accept-encoding": "gzip"})
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert response.headers["content-encoding"] == "gzip"
