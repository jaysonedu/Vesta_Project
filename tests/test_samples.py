import subprocess
import sys
import unittest
from pathlib import Path


class SampleTranscriptTests(unittest.TestCase):
    def test_all_samples_match_reference_transcripts(self) -> None:
        repository_root = Path(__file__).resolve().parents[1]
        samples_directory = repository_root / "backend-interview-new-grad" / "samples"
        sample_directories = sorted(
            path for path in samples_directory.iterdir() if path.is_dir()
        )
        self.assertTrue(sample_directories, "No example samples were found")

        for sample_directory in sample_directories:
            with self.subTest(sample=sample_directory.name):
                result = subprocess.run(
                    [
                        sys.executable,
                        str(repository_root / "main.py"),
                        str(sample_directory / "tasks.json"),
                        str(sample_directory / "actions.json"),
                    ],
                    cwd=repository_root,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    check=False,
                )
                expected = (sample_directory / "sample-output.txt").read_text(
                    encoding="utf-8"
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), expected.strip())


if __name__ == "__main__":
    unittest.main()
