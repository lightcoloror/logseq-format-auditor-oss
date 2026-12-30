import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from logseq_format_auditor import check_text
from logseq_format_auditor.cli import audit_paths, main, to_sarif

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
CLEAN = EXAMPLES / "clean.md"
REVIEW = EXAMPLES / "review.md"


def kinds(text, threshold=2000):
    return [issue["kind"] for issue in check_text(text, threshold)]


class CheckerTests(unittest.TestCase):
    def test_clean_composite(self):
        self.assertEqual(check_text(CLEAN.read_text("utf-8")), [])

    def test_review_example_locations(self):
        report = check_text(REVIEW.read_text("utf-8"))
        self.assertEqual(
            [(r["kind"], r["line"]) for r in report],
            [
                ("raw_markdown_outside_block", 1),
                ("split_property_run", 2),
                ("raw_markdown_inside_block", 4),
                ("property_parent_with_children", 6),
            ],
        )
        self.assertEqual(report[1]["lines"], [2, 3])
        self.assertEqual(report[3]["risk"], "high")

    def test_top_level_list_is_not_counted_twice(self):
        for marker in ("#", "1.", "*", "+"):
            self.assertEqual(kinds(f"- Trial\n{marker} Outside"), ["raw_markdown_outside_block"])

    def test_indented_raw_structure_is_attributed_to_parent(self):
        for marker in ("###", "1.", "*", "+"):
            self.assertEqual(kinds(f"- Test\n  {marker} child"), ["raw_markdown_inside_block"])

    def test_leaf_properties_and_continuations(self):
        self.assertEqual(kinds("- Test\n  - a:: x\n  - b:: y"), ["split_property_run"])
        self.assertEqual(kinds("- Test\n  a:: x\n  b:: y"), [])
        self.assertEqual(kinds("- a:: x\n  b:: y", 1), [])

    def test_separated_properties_do_not_merge(self):
        self.assertEqual(kinds("- a:: x\n\n- b:: y\n- Text\n- c:: z"), [])

    def test_properties_with_children_are_not_treated_as_leaf_runs(self):
        self.assertEqual(kinds("- a:: x\n- b:: y\n  - child"), ["property_parent_with_children"])

    def test_same_indent_run_at_end(self):
        report = check_text("- parent\n  - a:: x\n  - b:: y\n  - c:: z")
        self.assertEqual(len(report), 1)
        self.assertEqual(report[0]["lines"], [2, 3, 4])

    def test_large_multiline_threshold_includes_newline(self):
        self.assertEqual(kinds("- aa\n  bb", 6), [])
        self.assertEqual(kinds("- aa\n  bb", 5), ["large_multiline_block"])
        self.assertEqual(kinds("- longer single line", 5), [])
        for threshold in (0, -1, True):
            with self.assertRaises(ValueError):
                check_text("- test", threshold)

    def test_fence_markers_do_not_cross_close(self):
        body = """- ````text
~~~
# hidden
```
# hidden
````
# visible"""
        self.assertEqual([r["line"] for r in check_text(body)], [7])

    def test_fenced_property_text_is_not_a_child(self):
        body = """- type:: bridge
~~~
   - example
~~~
- sibling"""
        self.assertEqual(kinds(body), [])

    def test_front_matter_and_unpaired_separator(self):
        self.assertEqual(kinds("---\n# literal\n...\n- Child"), [])
        self.assertEqual(kinds("---\n# Keep checking"), ["raw_markdown_outside_block"])

    def test_bom_and_newlines_use_stable_line_numbers(self):
        for sep in ("\n", "\r\n", "\r"):
            result = check_text("\ufeff" + sep.join(["---", "# ignored", "---", "# review"]))
            self.assertEqual([r["line"] for r in result], [4])


class OutputTests(unittest.TestCase):
    def test_clean_and_issue_exit_codes(self):
        for target, code in [(CLEAN, 0), (REVIEW, 1), (EXAMPLES, 2)]:
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(main([str(target)]), code)
            self.assertEqual(json.loads(buf.getvalue())["ok"], code != 2)

    def test_diagnostics_hide_filenames_paths_and_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "private-title.md"
            path.write_text(
                "# private-sentence\n- sample:: secret-sample\n  - child", encoding="utf-8"
            )
            before = path.read_bytes(), path.stat().st_mtime_ns
            report = audit_paths([CLEAN, path])
            self.assertEqual(report["problem_files"][0]["file"], "input-2.md")
            for data in (report, to_sarif(report)):
                for phrase in (path.name, path.parent.name, "private-sentence", "secret-sample"):
                    self.assertNotIn(phrase, json.dumps(data))
            self.assertEqual(before, (path.read_bytes(), path.stat().st_mtime_ns))
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_sarif_rule_and_location_per_issue(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(main([str(CLEAN), str(REVIEW), "--format", "sarif"]), 1)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["version"], "2.1.0")
        run = data["runs"][0]
        rules = {r["id"] for r in run["tool"]["driver"]["rules"]}
        self.assertEqual(rules, {r["ruleId"] for r in run["results"]})
        locations = [r["locations"][0]["physicalLocation"] for r in run["results"]]
        self.assertEqual([loc["region"]["startLine"] for loc in locations], [1, 2, 4, 6])
        self.assertTrue(all(loc["artifactLocation"]["uri"] == "input-2.md" for loc in locations))

    def test_errors_are_never_counted_as_clean_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.md"
            bad.write_bytes(b"\xff")
            inputs = [
                bad,
                bad.with_suffix(".txt"),
                EXAMPLES,
                Path(tmp) / "missing.md",
                CLEAN,
                REVIEW,
            ]
            report = audit_paths(inputs)
            self.assertFalse(report["ok"])
            self.assertEqual(report["counts"]["errors"], 4)
            self.assertEqual(report["counts"]["checked"], 2)
            self.assertEqual(report["counts"]["files_with_issues"], 1)
            self.assertEqual(to_sarif(report)["runs"][0]["results"][0]["level"], "error")

    def test_empty_input_is_not_an_all_clear(self):
        with self.assertRaises(ValueError):
            audit_paths([])
