"""``QADemoFixtures.Pass``: a fixture test that always passes."""
import unittest


class PassingTest(unittest.TestCase):
    def test_passes(self):
        self.assertEqual(1 + 1, 2)
