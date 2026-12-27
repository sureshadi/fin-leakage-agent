"""Pinecone connections are closed: by connect() for the index-management client, and by
Store, ItemIndex and the CLI for the index connection."""

import contextlib
import io
import os
import unittest
from unittest import mock

from app import cli
from ingestion import sync_contract_items, vector_store
from tests.fakes import FakeIndex
from tests.tools.helpers import SAMPLE_CONTRACT, SAMPLE_INVOICE


class ClosableIndex(FakeIndex):
    """A fake index that counts close() calls, like a real Pinecone index connection."""

    def __init__(self):
        super().__init__()
        self.closed = 0

    def close(self):
        self.closed += 1


class CloseTests(unittest.TestCase):
    def test_store_and_item_index_close_their_index_once(self):
        for wrapper in (vector_store.Store, sync_contract_items.ItemIndex):
            with self.subTest(wrapper=wrapper.__name__):
                index = ClosableIndex()
                connection = wrapper(index)
                connection.close()
                connection.close()
                self.assertEqual(index.closed, 1)

    def test_with_closes_even_after_an_error(self):
        index = ClosableIndex()
        with self.assertRaises(RuntimeError), vector_store.Store(index):
            raise RuntimeError("boom")
        self.assertEqual(index.closed, 1)

    def test_an_index_without_close_is_fine(self):
        vector_store.Store(FakeIndex()).close()

    def test_connect_closes_the_management_client_but_not_the_index(self):
        client = mock.MagicMock()
        client.__enter__.return_value = client
        with mock.patch("pinecone.Pinecone", return_value=client), \
                mock.patch.object(vector_store, "missing_keys", return_value=[]), \
                mock.patch.object(vector_store, "ensure_index") as ensure, \
                mock.patch.dict(os.environ, {"PINECONE_API_KEY": "test-key"}):
            store = vector_store.connect("some-index")
        ensure.assert_called_once_with(client, "some-index")
        client.__exit__.assert_called_once()
        self.assertIs(store.index, client.index.return_value)
        store.index.close.assert_not_called()


class CliConnectionTests(unittest.TestCase):
    def setUp(self):
        self.index = ClosableIndex()
        self.connect = mock.Mock(side_effect=lambda: vector_store.Store(self.index))
        for p in (mock.patch.object(cli.vector_store, "connect", self.connect),
                  mock.patch.object(cli.config, "missing_keys", return_value=[])):
            p.start()
            self.addCleanup(p.stop)

    def run_cli(self, args):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return cli.main(args)

    def test_contracts_share_one_connection_and_close_it(self):
        contract = mock.Mock()
        with cli.make_matcher("any-model") as matchers:
            first, second = matchers(contract), matchers(contract)
            self.assertIs(first.items(), second.items())
        self.assertEqual(self.connect.call_count, 1)
        self.assertEqual(self.index.closed, 1)

    def test_no_connection_when_no_line_needs_one(self):
        with cli.make_matcher("any-model") as matchers:
            matchers(mock.Mock())
        self.connect.assert_not_called()

    def test_check_closes_the_connection_after_an_error(self):
        # The contract's items were never synced, so matching stops with an error.
        code = self.run_cli(["check", str(SAMPLE_INVOICE), "--contract", str(SAMPLE_CONTRACT)])
        self.assertEqual(code, 1)
        self.assertEqual(self.index.closed, 1)

    def test_items_sync_closes_the_connection(self):
        self.assertEqual(self.run_cli(["items", "sync", str(SAMPLE_CONTRACT)]), 0)
        self.assertEqual(self.index.closed, 1)

    def test_store_commands_close_the_connection(self):
        self.assertEqual(self.run_cli(["list"]), 0)
        self.assertEqual(self.index.closed, 1)


if __name__ == "__main__":
    unittest.main()
