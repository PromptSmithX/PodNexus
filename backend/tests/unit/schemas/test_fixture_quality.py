from app.scripts.data_quality_report import build_report


async def test_fixture_extraction_report_is_offline_and_covers_all_sets():
    report = await build_report()
    for name in ["foundation", "pawfecthouse", "pawfecthouse_dynamic", "pawfecthouse_live"]:
        assert "## " + name in report
    assert "Round ceramic ornament fixtures exist:" in report
    assert "pawfecthouse: best-friends-ceramic-ornament" in report
    assert "Live: **0 / not run**" in report
    assert "Product pages extracted: 4." in report
