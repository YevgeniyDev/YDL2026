"""Places (Wikipedia) + web (Tavily) tools — mock HTTP in each module namespace."""

import httpx

from travel_workshop.tools.places import _place_info
from travel_workshop.tools.web import _web_images, _web_search


def test_place_info_from_wikipedia(mocker):
    mocker.patch("travel_workshop.tools.places.get_json", return_value={
        "extract": "Hagia Sophia is a former church and mosque in Istanbul.",
        "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Hagia_Sophia"}},
    })
    mocker.patch("travel_workshop.tools.places.place_image",
                 return_value="https://upload.wikimedia.org/x.jpg")
    out = _place_info("Hagia Sophia")
    assert "former church" in out and "upload.wikimedia.org" in out and "wikipedia.org/wiki" in out


def test_place_info_fallback_when_missing(mocker):
    mocker.patch("travel_workshop.tools.places.get_json",
                 side_effect=httpx.HTTPError("boom"))
    mocker.patch("travel_workshop.tools.places.place_image", return_value="")
    assert "web_search" in _place_info("Nonexistent Place XYZ")


def test_web_search_formats_results(mocker):
    fake = mocker.Mock()
    fake.json.return_value = {
        "answer": "Istanbul highlights.",
        "results": [{"title": "Top things", "url": "https://x.com", "content": "Visit the old town."}],
    }
    fake.raise_for_status.return_value = None
    mocker.patch("travel_workshop.tools.web.httpx.post", return_value=fake)
    mocker.patch("travel_workshop.tools.web.settings.tavily_api_key", "tvly-test")
    out = _web_search("things to do in Istanbul")
    assert "https://x.com" in out and "Top things" in out


def test_web_images_returns_urls(mocker):
    fake = mocker.Mock()
    fake.json.return_value = {"images": [{"url": "https://img/1.jpg", "description": "mosque"}]}
    fake.raise_for_status.return_value = None
    mocker.patch("travel_workshop.tools.web.httpx.post", return_value=fake)
    mocker.patch("travel_workshop.tools.web.settings.tavily_api_key", "tvly-test")
    out = _web_images("Blue Mosque")
    assert "https://img/1.jpg" in out
