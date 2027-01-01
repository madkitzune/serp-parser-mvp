"""SerpApi provider: fills the top-10 from page 2 when page 1 has fewer organic results."""

import dataclasses

from serp_parser.serp.serpapi import SerpApiProvider


def test_fill_to_depth_from_page_two(mock_settings, monkeypatch):
    settings = dataclasses.replace(mock_settings, serpapi_key="k", serp_provider="serpapi")
    prov = SerpApiProvider(settings)
    calls = []

    def fake_get(params):
        calls.append(params.get("start"))
        if params.get("start") == 10:
            return {"organic_results": [{"link": f"https://p2-{i}.com/"} for i in range(5)]}
        return {"search_parameters": {"api_key": "k"}, "serpapi_pagination": {"next": "x"},
                "organic_results": [{"link": f"https://p1-{i}.com/"} for i in range(8)]}

    monkeypatch.setattr(prov, "_get", fake_get)
    results, raw = prov.search("q")
    assert calls == [None, 10]
    assert [r.position for r in results] == list(range(1, 11))
    assert results[8].url == "https://p2-0.com/" and len(results) == 10
    assert "search_parameters" not in raw
