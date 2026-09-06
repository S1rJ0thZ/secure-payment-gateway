import json
import unittest
from unittest.mock import Mock, patch

from requests import RequestException

from control.acra_control import verify_acra_business


def _response_with(records):
    response = Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = {"success": True, "result": {"records": records}}
    return response


class AcraVerificationTests(unittest.TestCase):
    @patch("control.acra_control.requests.get")
    def test_accepts_registered_matching_business(self, mock_get):
        mock_get.return_value = _response_with(
            [
                {
                    "uen": "201912345A",
                    "uen_status_desc": "Registered",
                    "entity_name": "EXAMPLE COMPANY PTE. LTD.",
                    "entity_type_desc": "Local Company",
                }
            ]
        )

        result = verify_acra_business(
            uen="201912345a", business_name="Example Company Pte Ltd"
        )

        self.assertTrue(result.verified)
        self.assertEqual(result.entity_name, "EXAMPLE COMPANY PTE. LTD.")
        self.assertEqual(mock_get.call_args.kwargs["timeout"], 8)
        self.assertEqual(
            json.loads(mock_get.call_args.kwargs["params"]["filters"]),
            {"uen": "201912345A"},
        )

    @patch("control.acra_control.requests.get")
    def test_rejects_unknown_uen(self, mock_get):
        mock_get.return_value = _response_with([])

        result = verify_acra_business(uen="UNKNOWN", business_name="Example")

        self.assertFalse(result.verified)
        self.assertIn("could not be found", result.message)

    @patch("control.acra_control.requests.get")
    def test_rejects_deregistered_business(self, mock_get):
        mock_get.return_value = _response_with(
            [
                {
                    "uen_status_desc": "Deregistered",
                    "entity_name": "EXAMPLE COMPANY PTE LTD",
                }
            ]
        )

        result = verify_acra_business(
            uen="201912345A", business_name="Example Company Pte Ltd"
        )

        self.assertFalse(result.verified)
        self.assertIn("not currently registered", result.message)

    @patch("control.acra_control.requests.get")
    def test_rejects_name_mismatch(self, mock_get):
        mock_get.return_value = _response_with(
            [
                {
                    "uen_status_desc": "Registered",
                    "entity_name": "DIFFERENT COMPANY PTE LTD",
                }
            ]
        )

        result = verify_acra_business(
            uen="201912345A", business_name="Example Company Pte Ltd"
        )

        self.assertFalse(result.verified)
        self.assertIn("does not match", result.message)

    @patch("control.acra_control.requests.get", side_effect=RequestException)
    def test_reports_service_failure_without_calling_uen_invalid(self, _mock_get):
        result = verify_acra_business(
            uen="201912345A", business_name="Example Company Pte Ltd"
        )

        self.assertFalse(result.verified)
        self.assertIn("temporarily unavailable", result.message)


if __name__ == "__main__":
    unittest.main()
