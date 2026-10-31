"""Base class for unittest-style tests ported from ``django.test.TestCase``.

The conftest truncates every table after each test, so ``setUp`` can create
rows freely. ``self.client`` is an ``ApiTestClient`` bound to a fresh app.
"""

from __future__ import annotations

import unittest

from tests.client import ApiTestClient


class DBTestCase(unittest.TestCase):
    client: ApiTestClient

    def setUp(self):
        super().setUp()
        from apis.main import create_app

        self.client = ApiTestClient(create_app())

    def tearDown(self):
        self.client.close()
        super().tearDown()

    # django.test.TestCase assertion helpers the old tests use
    def assertQuerySetEqual(self, qs, values, transform=lambda x: x, ordered=True):  # noqa: N802
        items = [transform(x) for x in qs]
        if ordered:
            self.assertEqual(items, list(values))
        else:
            self.assertCountEqual(items, list(values))
