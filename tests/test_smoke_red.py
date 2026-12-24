"""Smoke test for the pr-comentario workflow. Fails on purpose; this pull request is never merged."""


def test_fails_on_purpose_for_the_comment_smoke():
    assert False, "red on purpose: proves the prevalidation comment and label after a failed test job"
