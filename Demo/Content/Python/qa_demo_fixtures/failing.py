"""``QADemoFixtures.Fail``: a fixture test that always fails with the same message."""
import unittest


class FailingTest(unittest.TestCase):
    def test_fails(self):
        self.fail("QADemoFixtures.Fail fails on purpose")
