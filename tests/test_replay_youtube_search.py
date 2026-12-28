import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bootstrap"))
from replay_youtube_search import top_visible_result


class FakeResult:
    def __init__(self, text: str, href: str, y: float, visible: bool = True) -> None:
        self.text = text
        self.href = href
        self.y = y
        self.visible = visible

    def is_visible(self) -> bool:
        return self.visible

    def bounding_box(self) -> dict[str, float]:
        return {"y": self.y}

    def inner_text(self) -> str:
        return self.text

    def get_attribute(self, name: str) -> str | None:
        return {"href": self.href, "aria-label": None}.get(name)


class FakeResults:
    def __init__(self, results: list[FakeResult]) -> None:
        self.results = results

    def count(self) -> int:
        return len(self.results)

    def nth(self, index: int) -> FakeResult:
        return self.results[index]


class FakePage:
    def __init__(self, results: list[FakeResult]) -> None:
        self.results = FakeResults(results)

    def locator(self, selector: str) -> FakeResults:
        self.assert_selector = selector
        return self.results


class TopVisibleResultTests(unittest.TestCase):
    def test_selects_the_highest_visible_result_in_the_viewport(self) -> None:
        first = FakeResult("First", "/watch?v=first", -20)
        top = FakeResult("Top visible", "/watch?v=top", 120)
        lower = FakeResult("Lower", "/watch?v=lower", 500)
        outside = FakeResult("Below viewport", "/watch?v=outside", 720)

        result, title, url = top_visible_result(
            FakePage([first, lower, outside, top]), viewport_height=720
        )

        self.assertIs(result, top)
        self.assertEqual(title, "Top visible")
        self.assertEqual(url, "https://www.youtube.com/watch?v=top")

    def test_fails_when_no_result_is_visible(self) -> None:
        page = FakePage([FakeResult("Offscreen", "/watch?v=one", -50)])

        with self.assertRaisesRegex(RuntimeError, "No video title is visible"):
            top_visible_result(page, viewport_height=720)


if __name__ == "__main__":
    unittest.main()
