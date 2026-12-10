import unittest

from fixture_traffic import delta, parse_netdev


class FixtureTrafficTests(unittest.TestCase):
    def test_exact_interface_bytes_and_no_double_count(self):
        a = parse_netdev('Inter-| Receive | Transmit\nlo: 100 1 0 0 0 0 0 0 100 1 0 0 0 0 0 0\neth0: 200 1 0 0 0 0 0 0 300 1 0 0 0 0 0 0')
        b = parse_netdev('lo: 150 1 0 0 0 0 0 0 150 1 0 0 0 0 0 0\neth0: 210 1 0 0 0 0 0 0 400 1 0 0 0 0 0 0')
        self.assertEqual(delta(a,b), {'loopback_tx_bytes':50,'external_rx_bytes':10,'external_tx_bytes':100})
        with self.assertRaises(ValueError):
            delta(b,a)
        with self.assertRaises(ValueError):
            parse_netdev('lo: 1 2')
